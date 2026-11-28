"""Testy endpointow health/ready warstwy prezentacji (dashboard/server.py)."""
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dashboard"))
import server as dash  # noqa: E402


def test_dashboard_health_and_ready():
    with TestClient(dash.app) as client:
        r_health = client.get("/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"

        r_ready = client.get("/ready")
        assert r_ready.status_code in (200, 503)
        if r_ready.status_code == 200:
            body = r_ready.json()
            assert body["db_ok"] is True
            assert body["active_locations"] >= 200
