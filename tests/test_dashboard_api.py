"""Testy API warstwy prezentacji (dashboard/server.py): czesc bez bazy (monkeypatch), czesc z baza."""
import json
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dashboard"))
sys.path.insert(0, str(ROOT / "etl"))
import db  # noqa: E402
import server as dash  # noqa: E402

SECRET = "UID=sa;PWD=TajneHaslo123"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(dash, "_last_refresh_ts", 0.0)
    with TestClient(dash.app) as c:
        yield c


def _broken_engine():
    raise RuntimeError(f"Login failed ({SECRET})")


def _fake_engine(results):
    """Silnik, ktory na kolejne zapytania zwraca kolejne wyniki."""
    queue = list(results)

    class Result:
        def __init__(self, value):
            self.value = value

        def scalar(self):
            return self.value

        def fetchone(self):
            return self.value

        def fetchall(self):
            return self.value

    class Conn:
        def execute(self, *_):
            return Result(queue.pop(0))

    class Engine:
        @contextmanager
        def begin(self):
            yield Conn()

    return lambda: Engine()


def _ml_health(loaded):
    def get(url, **_):
        return httpx.Response(200, json={"status": "ok", "model_loaded": loaded, "model_version": "v1"},
                              request=httpx.Request("GET", url))
    return get


def _no_ml(*_, **__):
    raise httpx.ConnectError("connection refused")


# ---------- bez bazy ----------
def test_health_is_liveness_only(client, monkeypatch):
    monkeypatch.setattr(dash, "engine", _broken_engine)
    assert client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("locs, age_min, source, loaded, reason", [
    (238, 10, "LIVE", True, None),
    (0, 10, "LIVE", True, "lokalizacji"),
    (238, 10, "LIVE", False, "model"),
    (238, 60, "LIVE", True, "sprzed 60"),
    (238, 10, "SYNTHETIC", True, "syntetycznych"),
    (238, None, None, True, "brak predykcji"),
])
def test_ready_returns_503_with_reason(client, monkeypatch, locs, age_min, source, loaded, reason):
    now = datetime(2026, 12, 24, 18, 0)
    monkeypatch.setattr(dash, "now_local", lambda: now)
    last = None if age_min is None else (now - timedelta(minutes=age_min), source)
    monkeypatch.setattr(dash, "engine", _fake_engine([locs, last]))
    monkeypatch.setattr(httpx, "get", _ml_health(loaded))
    r = client.get("/ready")
    body = r.json()
    if reason is None:
        assert (r.status_code, body["status"], body["reasons"]) == (200, "ready", [])
    else:
        assert (r.status_code, body["status"]) == (503, "not_ready")
        assert len(body["reasons"]) == 1 and reason in body["reasons"][0]


def test_ready_without_database(client, monkeypatch):
    monkeypatch.setattr(dash, "engine", _broken_engine)
    monkeypatch.setattr(httpx, "get", _ml_health(True))
    r = client.get("/ready")
    assert r.status_code == 503
    assert r.json()["db_ok"] is False


@pytest.mark.parametrize("path", [
    "/api/predictions", "/api/imgw_warnings", "/api/history?location_id=1",
    "/api/historical_events", "/api/explain?location_id=1", "/ready",
])
def test_errors_do_not_leak_connection_string(client, monkeypatch, path):
    monkeypatch.setattr(dash, "engine", _broken_engine)
    monkeypatch.setattr(httpx, "get", _no_ml)
    r = client.get(path)
    assert r.status_code in (500, 503)
    assert "PWD" not in r.text and "TajneHaslo" not in r.text


def test_warnings_error_is_not_reported_as_no_warnings(client, monkeypatch):
    monkeypatch.setattr(dash, "engine", _broken_engine)
    assert client.get("/api/imgw_warnings").json()["known"] is False


@pytest.mark.parametrize("age_sec, known", [(300, True), (None, False), (5 * 3600, False)])
def test_empty_warnings_known_only_when_fetched(client, monkeypatch, age_sec, known):
    monkeypatch.setattr(dash, "engine", _fake_engine([[], age_sec]))
    body = client.get("/api/imgw_warnings").json()
    assert body["count"] == 0
    assert body["known"] is known


def test_models_fallback_does_not_pretend_v1(client, monkeypatch):
    monkeypatch.setattr(httpx, "get", _no_ml)
    r = client.get("/api/models")
    assert r.status_code == 502
    assert r.json()["available"] == [] and r.json()["active_version"] is None


def test_model_switch_passes_client_error(client, monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda url, **_: httpx.Response(
        404, json={"detail": "x"}, request=httpx.Request("POST", url)))
    r = client.post("/api/models/switch", params={"version": "v9"})
    assert r.status_code == 404 and "v9" in r.json()["error"]


@pytest.mark.parametrize("tk, expected", [
    (202612241530, 202612231530),
    (202612010015, 202611300015),   # przelom miesiaca
    (202701010015, 202612310015),   # przelom roku
    (202403010000, 202402290000),   # rok przestepny
])
def test_window_is_24h_across_month_and_year(tk, expected):
    assert dash._day_before(tk) == expected


def test_refresh_maps_result_and_applies_cooldown(client, monkeypatch):
    import run_pipeline
    calls = []

    def cycle(_eng, **kw):
        calls.append(kw)
        return {"audit_id": 1, "extracted": 238, "transformed": 238, "predictions": 4760, "loaded": 4760,
                "imgw_stations": 700, "imgw_warnings": 2, "data_source": "LIVE", "nwp_cached": True,
                "duration_sec": 1.5}

    monkeypatch.setattr(dash, "engine", lambda: None)
    monkeypatch.setattr(run_pipeline, "run_cycle", cycle)
    r = client.post("/api/refresh")
    assert r.status_code == 200
    assert r.json()["predictions"] == 4760 and r.json()["data_source"] == "LIVE"
    assert calls == [{"package_name": "DashboardRefresh"}]   # nigdy synthetic
    assert client.post("/api/refresh").status_code == 429


def test_refresh_busy_is_409_without_cooldown(client, monkeypatch):
    import run_pipeline

    def busy(*_, **__):
        raise db.CycleBusyError("zajete")

    monkeypatch.setattr(dash, "engine", lambda: None)
    monkeypatch.setattr(run_pipeline, "run_cycle", busy)
    assert client.post("/api/refresh").status_code == 409
    assert client.post("/api/refresh").status_code == 409


def test_refresh_errors(client, monkeypatch):
    import extract
    import run_pipeline
    error = RuntimeError(SECRET)

    def fail(*_, **__):
        raise error

    monkeypatch.setattr(dash, "engine", lambda: None)
    monkeypatch.setattr(run_pipeline, "run_cycle", fail)
    r = client.post("/api/refresh")
    assert r.status_code == 500 and "PWD" not in r.text
    assert client.post("/api/refresh").status_code == 429   # nieudana proba tez zuzywa limit API

    monkeypatch.setattr(dash, "_last_refresh_ts", 0.0)
    error = extract.NwpUnavailableError("HTTP 429")
    r = client.post("/api/refresh")
    assert r.status_code == 503 and "Open-Meteo" in r.json()["error"]


@pytest.mark.parametrize("horizon, month, hour", [("+0h", 12, 22), ("+3h", 1, 1)])
def test_explain_sends_time_of_forecast(client, monkeypatch, horizon, month, hour):
    """month/hour dotycza t0+h (tu: przelom roku), a brak pomiaru idzie jako null, nie 0."""
    from inference import FEATURE_COLUMNS
    sent = {}

    def post(url, **kw):
        sent.update(kw["json"]["vectors"][0])
        return httpx.Response(200, json={"model_version": "v1", "explanations": [{"categories": []}]},
                              request=httpx.Request("POST", url))

    row = ("Warszawa", datetime(2026, 12, 31, 22, 10)) + (None,) * len(FEATURE_COLUMNS)
    monkeypatch.setattr(dash, "engine", _fake_engine([row]))
    monkeypatch.setattr(httpx, "post", post)
    r = client.get("/api/explain", params={"location_id": 7, "horizon": horizon})
    assert r.status_code == 200 and r.json()["model_version"] == "v1"
    assert (sent["month"], sent["hour"]) == (month, hour)
    assert sent["location_id"] == 7 and sent["lifted_index"] is None


def test_verification_passes_null_and_replaces_nan(client, monkeypatch, tmp_path):
    p = tmp_path / "v.json"
    p.write_text('{"horizons": {"+0h": {"tornado": {"BSS": null, "CSI": NaN}}}}', encoding="utf-8")
    monkeypatch.setattr(dash, "VERIFICATION_PATH", p)
    monkeypatch.setattr(dash, "engine", _broken_engine)
    body = client.get("/api/verification").json()
    assert body["horizons"]["+0h"]["tornado"] == {"BSS": None, "CSI": None}
    assert "dw_ground_truth" not in body


@pytest.mark.parametrize("headers,status", [
    ({"sec-fetch-site": "cross-site"}, 403), ({"origin": "http://zla.example"}, 403),
    ({"sec-fetch-site": "same-origin"}, 409), ({"origin": "http://testserver"}, 409), ({}, 409)])
def test_cross_site_post_is_rejected(client, monkeypatch, headers, status):
    import run_pipeline

    def busy(*a, **k):
        raise db.CycleBusyError("zajete")
    monkeypatch.setattr(run_pipeline, "run_cycle", busy)
    monkeypatch.setattr(dash, "engine", lambda: None)
    assert client.post("/api/refresh", headers=headers).status_code == status


# ---------- z baza ----------
def test_ready_on_real_database(client, engine):
    body = client.get("/ready").json()
    assert body["db_ok"] is True
    assert body["active_locations"] >= 200


def test_expired_warnings_are_hidden(client, tx_engine, monkeypatch):
    monkeypatch.setattr(dash, "engine", lambda: tx_engine)
    now = db.now_local()
    sql = text("""INSERT INTO dw.Fact_Ostrzezenia_IMGW (ExternalID, EventName, SeverityLevel, ValidFrom, ValidTo)
                  VALUES (:id, 'Test', 1, :vf, :vt)""")
    with tx_engine.begin() as conn:
        conn.execute(sql, [
            {"id": "pytest-stare", "vf": now - timedelta(hours=9), "vt": now - timedelta(minutes=5)},
            {"id": "pytest-wazne", "vf": now - timedelta(hours=1), "vt": now + timedelta(minutes=5)},
        ])
    body = client.get("/api/imgw_warnings").json()
    ids = {w["id"] for w in body["warnings"]}
    assert "pytest-wazne" in ids and "pytest-stare" not in ids
    assert body["known"] is True and body["fetched_age_minutes"] < 5


def test_synthetic_cycle_is_labelled_demo(client, tx_engine, model_artifact, monkeypatch):
    from run_pipeline import run_cycle
    monkeypatch.setattr(dash, "engine", lambda: tx_engine)   # wycofywane: demo nie zostaje na mapie uzytkownika
    run_cycle(tx_engine, synthetic=True, use_api=False, do_cleanup=False, package_name="pytest")

    body = client.get("/api/predictions").json()
    assert body["data_source"] == "SYNTHETIC"
    assert body["is_stale"] is False and body["data_age_minutes"] <= 16
    assert len(body["locations"]) >= 200

    ready = client.get("/ready")
    assert ready.status_code == 503 and ready.json()["data_source"] == "SYNTHETIC"

    precip = client.get("/api/precip_field").json()
    assert precip["data_source"] == "SYNTHETIC" and "demo" in precip["source"].lower()

    monkeypatch.setattr(httpx, "post", _no_ml)   # wyjasnienie liczone lokalnie
    loc = body["locations"][0]["location_id"]
    r = client.get("/api/explain", params={"location_id": loc, "horizon": "+2h"})
    assert r.status_code == 200, r.text
    assert len(r.json()["explanation"]["categories"]) == 5


def test_history_and_events_endpoints(client, engine):
    assert client.get("/api/history?location_id=1").status_code == 200
    body = client.get("/api/historical_events?limit=5").json()
    assert body["count"] <= 5 and body["total"] >= body["count"]
    json.dumps(body)
