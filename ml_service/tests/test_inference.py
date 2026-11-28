"""Testy inferencji i endpointow API (wymaga ml_service/models/model_v1.pkl)."""
import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from fastapi.testclient import TestClient

pytestmark = pytest.mark.skipif(
    not config.DEFAULT_MODEL.exists(),
    reason="Brak model_v1.pkl - uruchom ml_training/train_model.py")


@pytest.fixture(scope="module")
def client():
    from main import app
    with TestClient(app) as c:   # uruchamia lifespan -> laduje model
        yield c


SAMPLE = {
    "vectors": [{
        "location_id": 1,
        "temperature": 28.5, "humidity": 80, "pressure": 1006,
        "pressure_trend": -3.0, "wind_speed": 25, "wind_gusts": 65,
        "wind_shear": 30, "precipitation": 5, "cape": 3200,
        "lifted_index": -6.5, "cin": -20, "cloud_cover": 90,
        "dew_point_depression": 2.0, "generation_time": "2026-07-15T15:00:00"
    }]
}


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["model_loaded"] is True


def test_model_info(client):
    r = client.get("/model/info")
    assert r.status_code == 200
    assert len(r.json()["feature_names"]) == 19


def test_predict_schema(client):
    r = client.post("/predict", json=SAMPLE)
    assert r.status_code == 200
    body = r.json()
    # 1 wektor x 4 horyzonty
    assert len(body["predictions"]) == 4
    periods = {p["forecast_period"] for p in body["predictions"]}
    assert periods == {"+0h", "+1h", "+2h", "+3h"}
    for p in body["predictions"]:
        assert len(p["categories"]) == 5
        for c in p["categories"]:
            assert 0 <= c["probability_pct"] <= 100
            assert c["alert_level"] in {"GREEN", "YELLOW", "ORANGE", "RED"}


def test_severe_conditions_high_storm_prob(client):
    """Silnie konwekcyjne warunki -> wysokie prawdopodobienstwo burzy (+0h)."""
    r = client.post("/predict", json=SAMPLE)
    plus0 = next(p for p in r.json()["predictions"] if p["forecast_period"] == "+0h")
    storm = next(c for c in plus0["categories"] if c["category"] == "thunderstorm")
    assert storm["probability_pct"] > 50


def test_empty_vectors_rejected(client):
    r = client.post("/predict", json={"vectors": []})
    assert r.status_code == 400


def test_explain_returns_contributions(client):
    """Endpoint /explain zwraca wklady cech (SHAP) — CAPE powinien byc kluczowy dla burzy."""
    r = client.post("/explain", json=SAMPLE)
    assert r.status_code == 200
    exp = r.json()["explanations"][0]
    storm = next(c for c in exp["categories"] if c["category"] == "thunderstorm")
    assert len(storm["contributions"]) >= 5
    top_features = {c["feature"] for c in storm["contributions"]}
    assert "cape" in top_features  # CAPE musi byc wśród kluczowych czynników burzy


def test_model_list(client):
    r = client.get("/model/list")
    assert r.status_code == 200
    body = r.json()
    assert body["active_version"] == "v1"
    assert "v1" in body["available"]
