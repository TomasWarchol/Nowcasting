"""Testy regresji cyklu ETL: cache Open-Meteo, awarie API, blokada, przerwane cykle, powiadomienia.
Siec jest podstawiona; testy z baza dzialaja w wycofywanej transakcji (fixture tx_engine)."""
import json
import threading
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import text

UTC = timezone.utc


def _response(t0: datetime, hours: int = 13, offset: int = 3600, **override) -> dict:
    """Odpowiedz Open-Meteo: godziny od t0-1h; temperatura = numer godziny od pelnej godziny t0."""
    from db import CONFIG
    start = (t0.astimezone(UTC) + timedelta(seconds=offset)).replace(
        tzinfo=None, minute=0, second=0, microsecond=0) - timedelta(hours=1)
    hourly = {k: [1.0] * hours for k in CONFIG["open_meteo"]["hourly_params"]}
    hourly.update(time=[(start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(hours)],
                  temperature_2m=[float(i - 1) for i in range(hours)],
                  relative_humidity_2m=[50.0] * hours, pressure_msl=[1010.0] * hours, **override)
    return {"utc_offset_seconds": offset, "hourly": hourly}


class FakeNet:
    """Zastepuje httpx.get: Open-Meteo, stacje IMGW i ostrzezenia IMGW."""

    def __init__(self):
        self.nwp_status, self.points, self.calls = 200, 0, 0
        self.stations, self.warnings, self.override = [], [], {}

    def get(self, url, params=None, timeout=None):
        req = httpx.Request("GET", url)
        if "open-meteo" in url:
            self.calls += 1
            if self.nwp_status != 200:
                return httpx.Response(self.nwp_status, json={"reason": "limit testowy"}, request=req)
            n = len(params["latitude"].split(","))
            self.points += n
            body = _response(datetime.now(UTC), hours=int(params["forecast_hours"]) + 1, **self.override)
            return httpx.Response(200, json=[body] * n, request=req)
        return httpx.Response(200, json=self.warnings if "warnings" in url else self.stations, request=req)


@pytest.fixture
def net(monkeypatch):
    import extract
    fake = FakeNet()
    monkeypatch.setattr(extract.httpx, "get", fake.get)
    monkeypatch.setattr(extract.time, "sleep", lambda s: None)
    return fake


def _scalar(engine, sql, **params):
    with engine.begin() as conn:
        return conn.execute(text(sql), params).scalar()


def _run(engine, **kw):
    from run_pipeline import run_cycle
    return run_cycle(engine, use_api=False, package_name="Test", **kw)


def _clear_nwp_cache(engine):
    with engine.begin() as conn:
        conn.execute(text("UPDATE dsa.stg_RawApiResponse SET SourceAPI='Usuniete' WHERE SourceAPI='OpenMeteo'"))


def _age_nwp_cache(engine, minutes):
    with engine.begin() as conn:
        conn.execute(text("UPDATE dsa.stg_RawApiResponse SET RequestTimestamp="
                          "DATEADD(MINUTE, -CAST(:m AS INT), SYSDATETIME()) WHERE SourceAPI='OpenMeteo'"),
                     {"m": minutes})


# ---------- jednostkowe: czas ----------

def test_now_local_is_warsaw_regardless_of_system_tz(monkeypatch):
    import time
    from db import now_local
    from zoneinfo import ZoneInfo
    for tz in ("UTC", "Asia/Tokyo"):
        monkeypatch.setenv("TZ", tz)
        if hasattr(time, "tzset"):
            time.tzset()
        expected = datetime.now(ZoneInfo("Europe/Warsaw")).replace(tzinfo=None)
        assert now_local().tzinfo is None
        assert abs(now_local() - expected) < timedelta(seconds=5)
    monkeypatch.undo()
    if hasattr(time, "tzset"):
        time.tzset()


def test_add_hours_local_across_dst():
    from db import add_hours_local
    assert add_hours_local(datetime(2026, 12, 31, 23, 10), 2) == datetime(2027, 1, 1, 1, 10)
    assert add_hours_local(datetime(2026, 3, 29, 1, 30), 1) == datetime(2026, 3, 29, 3, 30)


@pytest.mark.parametrize("minute", [0, 10, 29, 31, 40, 59])
def test_hour_feature_matches_nwp_step(minute):
    """month/hour musza opisywac te sama godzine, z ktorej nwp_window wzial cechy."""
    from db import nwp_valid_time, to_local
    from extract import nwp_window
    t0 = datetime(2027, 1, 31, 22, minute, tzinfo=UTC)          # 23:xx lokalnie, koniec miesiaca
    payload = _response(t0)
    payload["hourly"]["cape"] = [float(t[11:13]) for t in payload["hourly"]["time"]]
    steps = nwp_window(payload, t0)["cape"][1:]
    assert steps == [nwp_valid_time(to_local(t0), h).hour for h in range(4)]
    assert nwp_valid_time(to_local(t0), 3).month == 2


def test_odbc_password_with_special_characters(monkeypatch):
    from db import build_odbc_string
    assert "PWD={Ab;1}}x=};" in build_odbc_string(server="s", database="d", user="sa", password="Ab;1}x=")


def test_time_dimension_row_convention():
    from db import time_dimension_row
    sunday, monday = time_dimension_row(datetime(2026, 7, 5)), time_dimension_row(datetime(2026, 7, 6))
    assert (sunday["dow"], sunday["down"], sunday["we"]) == (1, "Sunday", 1)
    assert (monday["dow"], monday["down"], monday["we"], monday["mn"]) == (2, "Monday", 0, "July")
    assert time_dimension_row(datetime(2026, 7, 4))["we"] == 1


# ---------- jednostkowe: okno prognozy i limit ----------

def test_nwp_window_follows_current_hour_of_older_forecast():
    from extract import nwp_window
    fetched = datetime(2026, 12, 24, 10, 5, tzinfo=UTC)
    payload = _response(fetched)
    assert nwp_window(payload, fetched)["temperature_2m"] == [-1.0, 0.0, 1.0, 2.0, 3.0]
    assert nwp_window(payload, fetched + timedelta(hours=3))["temperature_2m"] == [2.0, 3.0, 4.0, 5.0, 6.0]
    # okno konczy sie przed t0+3h
    assert nwp_window(payload, fetched + timedelta(hours=10)) is None
    assert nwp_window(payload, fetched - timedelta(hours=5)) is None


def test_nwp_window_uses_response_offset_not_wall_clock():
    """Odpowiedz pobrana przed zmiana czasu ma staly offset; po zmianie czasu t0 nadal trafia w swoja godzine."""
    from extract import nwp_window
    fetched = datetime(2026, 3, 29, 0, 5, tzinfo=UTC)          # 01:05 CET
    after_change = fetched + timedelta(hours=2)                 # 04:05 CEST
    assert nwp_window(_response(fetched, offset=3600), after_change)["temperature_2m"][1] == 2.0


def test_nwp_window_rejects_missing_core_values_and_old_format():
    from extract import nwp_window
    t0 = datetime(2026, 12, 24, 10, 5, tzinfo=UTC)
    gap = _response(t0)
    gap["hourly"]["pressure_msl"][3] = None
    assert nwp_window(gap, t0) is None
    old = {"current": {"time": "2026-12-24T11:05"}, "hourly": _response(t0)["hourly"]}
    assert nwp_window(old, t0) is None


def test_fetch_interval_fits_daily_limit(monkeypatch):
    import extract
    om = extract.CONFIG["open_meteo"]
    weight = len(om["hourly_params"]) / 10
    for n in (238, 1000):
        per_day = 1440 / extract.fetch_interval_minutes(n) * weight * n
        assert per_day <= 0.9 * om["free_daily_limit"] + 1e-6
    assert extract.fetch_interval_minutes(10) == 60
    # rzadsze pobrania wymagaja dluzszego okna i dluzej waznego cache'u
    age = extract._cache_max_age_minutes(extract.fetch_interval_minutes(1000))
    assert age >= extract.fetch_interval_minutes(1000)
    assert extract._forecast_hours(age) * 60 >= age + 180


@pytest.mark.parametrize("status,calls", [(400, 1), (404, 1), (429, 3), (503, 3)])
def test_http_retry_policy(monkeypatch, status, calls):
    import extract
    seen = []

    def get(url, params=None, timeout=None):
        seen.append(url)
        return httpx.Response(status, json={"reason": "powod"}, request=httpx.Request("GET", url))

    monkeypatch.setattr(extract.httpx, "get", get)
    monkeypatch.setattr(extract.time, "sleep", lambda s: None)
    with pytest.raises(httpx.HTTPStatusError, match=f"HTTP {status}: powod"):
        extract._get_with_retry("http://x", max_retries=3)
    assert len(seen) == calls


# ---------- jednostkowe: IMGW, wektory, laczenie predykcji ----------

def test_stale_imgw_values_are_ignored():
    from transform import _match_imgw_meteo, _prepare_imgw_index
    t0 = datetime(2026, 12, 24, 23, 35, tzinfo=UTC)
    station = {"nazwa_stacji": "X", "lat": "52.23", "lon": "21.01",
               "wiatr_poryw_10min": "30.0", "wiatr_poryw_10min_data": "2026-11-29 12:00:00",
               "opad_10min": "1.0", "opad_10min_data": "2026-12-24 23:10:00"}
    m = _match_imgw_meteo(52.23, 21.01, _prepare_imgw_index([station], t0))
    assert m["wiatr_poryw_kmh"] is None and m["opad_10min"] == 1.0


def test_missing_values_stay_null_in_vectors():
    from transform import _build_vectors
    step = {"temperature_2m": 10.0, "relative_humidity_2m": 50.0, "pressure_msl": 1010.0,
            "wind_speed_10m": 5.0, "cape": None, "lifted_index": None}
    vectors = _build_vectors(1, datetime(2026, 12, 24, 23, 0), [step] * 5, {})
    assert [v["fp"] for v in vectors] == ["+0h", "+1h", "+2h", "+3h"]
    assert vectors[0]["cape"] is None and vectors[0]["li"] is None and vectors[0]["ratio"] is None


def test_predictions_joined_by_vector_id():
    """Dwa cykle tej samej lokalizacji: kazda predykcja trafia do swojego wektora."""
    from inference import _prediction_rows
    old, new = datetime(2026, 12, 24, 10), datetime(2026, 12, 24, 11)
    meta = {(vid, "+0h"): {"location_id": 7, "gen_time": t, "data_source": "LIVE"}
            for vid, t in ((1, old), (2, new))}
    preds = [{"vector_id": vid, "location_id": 7, "forecast_period": "+0h",
              "categories": [{"category_id": 1, "probability_pct": 1.0}]} for vid in (2, 1)]
    assert {r["v"]: r["pt"] for r in _prediction_rows(meta, "v", preds)} == {1: old, 2: new}
    for bad in (preds[:1], [preds[0], preds[0]], [{**preds[0], "vector_id": None}, preds[1]]):
        with pytest.raises(RuntimeError):
            _prediction_rows(meta, "v", bad)


# ---------- jednostkowe: powiadomienia ----------

def test_notifier_post_checks_status_and_hides_token(monkeypatch, capsys):
    import notifier
    channel, url = notifier._channel({"telegram_bot_token": "SEKRET", "telegram_chat_id": "1"})
    assert channel == "telegram" and "SEKRET" in url

    def answer(status):
        return lambda u, json=None, timeout=None: httpx.Response(status, request=httpx.Request("POST", u))

    def boom(u, json=None, timeout=None):
        raise httpx.ConnectError(f"nie mozna polaczyc z {u}")

    monkeypatch.setattr(notifier.httpx, "post", answer(200))
    assert notifier._post(url, {}) is None
    monkeypatch.setattr(notifier.httpx, "post", answer(401))
    assert notifier._post(url, {}) == "HTTP 401"
    monkeypatch.setattr(notifier.httpx, "post", boom)
    assert "SEKRET" not in notifier._post(url, {})


# ---------- z baza: cykl ----------

def test_cached_forecast_is_reused_until_interval(tx_engine, model_artifact, net):
    _clear_nwp_cache(tx_engine)
    first = _run(tx_engine)
    assert (first["nwp_cached"], net.points) == (False, first["extracted"])
    second = _run(tx_engine)
    assert (second["nwp_cached"], net.points) == (True, first["extracted"])
    assert second["data_source"] == "LIVE" and second["loaded"] == first["loaded"]
    _age_nwp_cache(tx_engine, 90)
    assert _run(tx_engine)["nwp_cached"] is False


def test_api_failure_uses_cache_then_fails_without_fake_data(tx_engine, model_artifact, net):
    from extract import NwpUnavailableError
    _clear_nwp_cache(tx_engine)
    _run(tx_engine)
    net.nwp_status = 429
    _age_nwp_cache(tx_engine, 90)       # po terminie, ale przed limitem wieku
    assert _run(tx_engine)["nwp_cached"] is True

    _age_nwp_cache(tx_engine, 200)      # za stary
    facts = "SELECT COUNT(*) FROM dw.Fact_Predykcje_Modelu"
    before = _scalar(tx_engine, facts)
    net.warnings = [{"id": "W1", "nazwa_zdarzenia": "Wichura", "stopien": "2"}]
    with pytest.raises(NwpUnavailableError, match="limit testowy"):
        _run(tx_engine)
    assert _scalar(tx_engine, facts) == before
    with tx_engine.begin() as conn:
        status, err = conn.execute(text(
            "SELECT TOP 1 Status, ErrorMessage FROM dw.ETL_AuditLog ORDER BY AuditID DESC")).fetchone()
    assert status == "Failed" and "Open-Meteo" in err
    # ostrzezenia IMGW odswiezone mimo awarii prognozy
    assert _scalar(tx_engine, "SELECT MAX(ExternalID) FROM dw.Fact_Ostrzezenia_IMGW") == "W1"


def test_new_location_is_fetched_alone(tx_engine, net):
    from extract import extract_openmeteo
    _clear_nwp_cache(tx_engine)
    n = len(extract_openmeteo(tx_engine).items)
    with tx_engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO dw.Dim_Lokalizacja (Latitude, Longitude, GridCellID, CityName)
            VALUES (52.01234, 20.01234, 'TEST', 'Test')"""))
    net.points = 0
    batch = extract_openmeteo(tx_engine)
    assert (net.points, len(batch.items), batch.cached) == (1, n + 1, False)


def test_vectors_describe_validity_time_and_window(tx_engine, model_artifact, net):
    from extract import extract_openmeteo
    from inference import _load_vectors
    from transform import transform
    _clear_nwp_cache(tx_engine)
    t0 = datetime.now(UTC)
    transform(tx_engine, extract_openmeteo(tx_engine, t0=t0))
    with tx_engine.begin() as conn:
        vectors, meta = _load_vectors(conn)
    v3 = next(v for v in vectors if v["forecast_period"] == "+3h")
    v0 = next(v for v in vectors if v["forecast_period"] == "+0h")
    from db import nwp_valid_time
    valid = nwp_valid_time(datetime.fromisoformat(v3["generation_time"]), 3)
    assert (v3["month"], v3["hour"]) == (valid.month, valid.hour)
    assert v3["temperature"] - v0["temperature"] == 3.0
    assert (v3["vector_id"], "+3h") in meta


def test_demo_then_live_cycle_keeps_ground_truth_clean(tx_engine, model_artifact, net, monkeypatch, tmp_path):
    import notifier
    monkeypatch.setattr(notifier, "LOG_PATH", tmp_path / "log.jsonl")
    events = "SELECT COUNT(*) FROM dw.Fact_Zjawiska_Historyczne"
    notes = "SELECT COUNT(*) FROM dw.Alert_NotificationLog"
    _clear_nwp_cache(tx_engine)
    before = _scalar(tx_engine, events), _scalar(tx_engine, notes)
    _run(tx_engine, demo_storm=True)
    res = _run(tx_engine)
    assert res["data_source"] == "LIVE" and res["nwp_cached"] is False   # demo nie jest cache'em
    assert (_scalar(tx_engine, events), _scalar(tx_engine, notes)) == before
    assert _scalar(tx_engine, "SELECT TOP 1 DataSource FROM dw.Fact_Predykcje_Modelu ORDER BY PredictionID DESC") == "LIVE"


def test_interrupted_inference_leaves_no_orphans(tx_engine, model_artifact, net, monkeypatch):
    import run_pipeline
    _clear_nwp_cache(tx_engine)
    with monkeypatch.context() as m:
        m.setattr(run_pipeline, "run_inference", lambda *a, **k: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            _run(tx_engine)
    orphans = "SELECT COUNT(*) FROM dsa.stg_MLInputVectors WHERE IsSent = 0"
    assert _scalar(tx_engine, orphans) > 0
    measurements = "SELECT COUNT(*) FROM dw.Fact_Pomiary_API"
    before = _scalar(tx_engine, measurements)
    res = _run(tx_engine)
    assert res["predictions"] == res["extracted"] * 20
    assert _scalar(tx_engine, measurements) - before == res["extracted"]
    assert _scalar(tx_engine, orphans) == 0


def test_abandoned_audit_is_closed(tx_engine, model_artifact, net):
    from db import audit_start
    with tx_engine.begin() as conn:
        dead = audit_start(conn, "Test")
    _run(tx_engine, synthetic=True)
    assert _scalar(tx_engine, "SELECT Status FROM dw.ETL_AuditLog WHERE AuditID=:i", i=dead) == "Failed"


def test_cleanup_survives_unloaded_predictions(tx_engine, model_artifact, net, monkeypatch):
    """Niezaladowane predykcje po awarii loadu blokowaly (FK) kazde nastepne czyszczenie."""
    import run_pipeline
    from cleanup import cleanup
    _clear_nwp_cache(tx_engine)
    monkeypatch.setattr(run_pipeline, "load_dw", lambda e: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        _run(tx_engine)
    with tx_engine.begin() as conn:
        conn.execute(text("UPDATE dsa.stg_MLInputVectors SET GenerationTime = DATEADD(DAY, -3, GenerationTime)"))
        conn.execute(text("UPDATE dsa.stg_RawApiResponse SET RequestTimestamp = DATEADD(DAY, -3, RequestTimestamp)"))
    cleanup(tx_engine)
    for table in ("stg_MLPredictions", "stg_MLInputVectors", "stg_ParsedMeasurements", "stg_RawApiResponse"):
        assert _scalar(tx_engine, f"SELECT COUNT(*) FROM dsa.{table}") == 0


# ---------- z baza: ostrzezenia IMGW ----------

def _warnings_state(engine):
    return (_scalar(engine, "SELECT COUNT(*) FROM dw.Fact_Ostrzezenia_IMGW"),
            _scalar(engine, "SELECT COUNT(*) FROM dsa.stg_RawApiResponse WHERE SourceAPI='IMGW_Warnings'"))


def test_warnings_empty_list_clears_and_marks_fetch(tx_engine, net):
    from extract import extract_imgw_warnings
    net.warnings = [{"id": "W1", "nazwa_zdarzenia": "Burze", "stopien": "1"}]
    assert extract_imgw_warnings(tx_engine) == 1
    marks = _warnings_state(tx_engine)[1]
    net.warnings = []
    assert extract_imgw_warnings(tx_engine) == 0
    assert _warnings_state(tx_engine) == (0, marks + 1)
    with tx_engine.begin() as conn:
        raw, processed = conn.execute(text("""
            SELECT TOP 1 RawJSON, IsProcessed FROM dsa.stg_RawApiResponse
            WHERE SourceAPI='IMGW_Warnings' ORDER BY ResponseID DESC""")).fetchone()
    assert json.loads(raw) == [] and processed


@pytest.mark.parametrize("bad", [{"status": False}, None, "tekst", ["x"], [{"inne": 1}]])
def test_warnings_bad_format_keeps_previous(tx_engine, net, bad):
    from extract import extract_imgw_warnings
    net.warnings = [{"id": "W1", "nazwa_zdarzenia": "Burze", "stopien": "1"}]
    extract_imgw_warnings(tx_engine)
    before = _warnings_state(tx_engine)
    net.warnings = bad
    extract_imgw_warnings(tx_engine)
    assert _warnings_state(tx_engine) == before


# ---------- z baza: powiadomienia ----------

def _insert_red_alert(engine):
    """Jedyne alerty w bazie: realny (burza) i syntetyczny (deszcz), ktorego nie wolno wyslac."""
    from db import ensure_time_key, now_local
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM dw.Alert_NotificationLog"))
        conn.execute(text("UPDATE dw.Fact_Predykcje_Modelu SET AlertLevel='GREEN' WHERE AlertLevel IN ('ORANGE','RED')"))
        tk = ensure_time_key(conn, now_local())
        loc = conn.execute(text("SELECT MIN(LocationID) FROM dw.Dim_Lokalizacja WHERE IsActive=1")).scalar()
        for cat, source in ((3, "LIVE"), (1, "SYNTHETIC")):
            conn.execute(text("""
                INSERT INTO dw.Fact_Predykcje_Modelu
                    (LocationID, CategoryID, TimeKey, ForecastPeriod, Probability_Pct, AlertLevel, ModelVersion, DataSource)
                VALUES (:l, :c, :tk, '+0h', 90, 'RED', 'test', :s)"""), {"l": loc, "c": cat, "tk": tk, "s": source})


def test_logged_alert_does_not_silence_real_channel(tx_engine, monkeypatch, tmp_path):
    """Cykl z procesu bez kanalu (np. dashboard) zapisuje 'logged'; webhook i tak musi dostac alert."""
    import notifier
    _insert_red_alert(tx_engine)
    monkeypatch.setattr(notifier, "LOG_PATH", tmp_path / "log.jsonl")
    monkeypatch.setitem(notifier.CONFIG, "notifications", {"cooldown_minutes": 60})
    assert notifier.dispatch_alerts(tx_engine) == 1
    assert notifier.dispatch_alerts(tx_engine) == 0      # bez kanalu log tez ma cooldown
    monkeypatch.setitem(notifier.CONFIG, "notifications", {"webhook_url": "http://hook", "cooldown_minutes": 60})
    monkeypatch.setattr(notifier, "_post", lambda url, payload: None)
    assert notifier.dispatch_alerts(tx_engine) >= 1


def test_failed_notification_is_retried_and_success_starts_cooldown(tx_engine, monkeypatch, tmp_path):
    import notifier
    monkeypatch.setattr(notifier, "LOG_PATH", tmp_path / "log.jsonl")
    monkeypatch.setitem(notifier.CONFIG, "notifications", {"webhook_url": "http://hook", "cooldown_minutes": 60})
    answers = {"status": 500}
    monkeypatch.setattr(notifier.httpx, "post", lambda u, json=None, timeout=None: httpx.Response(
        answers["status"], request=httpx.Request("POST", u)))
    _insert_red_alert(tx_engine)
    assert notifier.dispatch_alerts(tx_engine) == 0
    answers["status"] = 200
    assert notifier.dispatch_alerts(tx_engine) == 1      # ponowiony; syntetyczny pominiety
    assert notifier.dispatch_alerts(tx_engine) == 0      # cooldown
    with tx_engine.begin() as conn:
        rows = [tuple(r) for r in conn.execute(text(
            "SELECT CategoryID, Status FROM dw.Alert_NotificationLog ORDER BY NotificationID"))]
    assert rows == [(3, "webhook_error"), (3, "sent")]


# ---------- z baza: blokada i Dim_Czas ----------

def test_cycle_lock_excludes_second_cycle_and_is_released(engine):
    from db import CycleBusyError, cycle_lock
    from run_pipeline import run_cycle
    audits = "SELECT COUNT(*) FROM dw.ETL_AuditLog"
    with cycle_lock(engine):
        before = _scalar(engine, audits)
        with pytest.raises(CycleBusyError):
            run_cycle(engine, synthetic=True, package_name="Test")
        assert _scalar(engine, audits) == before
    with pytest.raises(ValueError):
        with cycle_lock(engine):
            raise ValueError
    with cycle_lock(engine):
        pass


def test_ensure_time_key_race(engine):
    from db import ensure_time_key
    dt, errors = datetime(2001, 1, 1, 0, 0), []
    barrier = threading.Barrier(4)

    def insert():
        try:
            with engine.begin() as conn:
                conn.execute(text("SELECT 1"))
                barrier.wait(10)
                ensure_time_key(conn, dt)
        except Exception as e:
            errors.append(e)

    try:
        threads = [threading.Thread(target=insert) for _ in range(4)]
        [t.start() for t in threads]
        [t.join(30) for t in threads]
        assert not errors
        assert _scalar(engine, "SELECT COUNT(*) FROM dw.Dim_Czas WHERE TimeKey=200101010000") == 1
    finally:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM dw.Dim_Czas WHERE TimeKey=200101010000"))


def test_repeated_autumn_hour_uses_newest_prediction(tx_engine, monkeypatch):
    """Po cofnieciu zegara cykl 02:00 CET jest nowszy niz 02:45 CEST mimo mniejszego TimeKey."""
    import notifier
    from db import ensure_time_key
    monkeypatch.setattr(notifier, "now_local", lambda: datetime(2027, 10, 31, 2, 1))
    with tx_engine.begin() as conn:
        loc = conn.execute(text("SELECT MIN(LocationID) FROM dw.Dim_Lokalizacja WHERE IsActive=1")).scalar()
        for minute, prob, level in ((45, 5, "GREEN"), (0, 95, "RED")):
            conn.execute(text("""
                INSERT INTO dw.Fact_Predykcje_Modelu
                    (LocationID, CategoryID, TimeKey, ForecastPeriod, Probability_Pct, AlertLevel, ModelVersion)
                VALUES (:l, 3, :tk, '+0h', :p, :a, 'test')"""),
                {"l": loc, "tk": ensure_time_key(conn, datetime(2027, 10, 31, 2, minute)), "p": prob, "a": level})
        rows = notifier._pending_alerts(conn, ("ORANGE", "RED"), 60, "webhook")
    assert [(r[0], r[6]) for r in rows] == [(loc, "RED")]


def test_eswd_reimport_replaces_old_utc_event(tx_engine, monkeypatch):
    import db
    import pandas as pd
    from import_eswd import load_into_dw
    monkeypatch.setattr(db, "get_engine", lambda *a, **k: tx_engine)
    df = pd.DataFrame([{"event_time": "2024-07-01T14:00:00", "latitude": 52.2, "longitude": 21.0,
                        "category_id": 2, "source_id": "pytest-1", "info": "x"}])
    load_into_dw(df)
    with tx_engine.begin() as conn:      # stan po dawnej wersji: czas UTC wpisany jako lokalny
        conn.execute(text("UPDATE dw.Fact_Zjawiska_Historyczne SET EventTime='14:00' WHERE SourceReportID='pytest-1'"))
    load_into_dw(df)
    with tx_engine.begin() as conn:
        times = conn.execute(text(
            "SELECT EventTime FROM dw.Fact_Zjawiska_Historyczne WHERE SourceReportID='pytest-1'")).fetchall()
    assert [t[0].hour for t in times] == [16]
