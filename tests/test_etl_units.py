"""Testy jednostkowe funkcji ETL (bez bazy)."""
from datetime import datetime


def test_round_to_15min_and_time_key():
    from db import round_to_15min, time_key
    dt = datetime(2026, 7, 15, 14, 37, 52)
    r = round_to_15min(dt)
    assert (r.minute, r.second) == (30, 0)
    assert time_key(r) == 202607151430


def test_value_validation_ranges():
    from transform import _valid
    assert _valid(25.0, -50, 60) == 25.0       # w zakresie
    assert _valid(120.0, -50, 60) is None       # poza zakresem
    assert _valid(None, 0, 100) is None          # brak danych


def test_alert_thresholds_consistency():
    """Progi w load.py musza odpowiadac progom w mikroserwisie ML."""
    from load import THRESH
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "ml_config", Path(__file__).resolve().parent.parent / "ml_service" / "config.py")
    ml_config = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ml_config)
    assert THRESH == ml_config.ALERT_THRESHOLDS


def test_fallback_thresholds_match_config(monkeypatch, tmp_path):
    """Kopie progow uzywane bez pliku config (ETL, ML, dashboard, mapa) nie moga sie z nim rozjechac."""
    import json
    import re
    from pathlib import Path
    import load
    root = Path(__file__).resolve().parent.parent
    cats = json.loads((root / "config" / "alert_thresholds.json").read_text(encoding="utf-8"))["category_thresholds"]
    expected = {int(c): (v["yellow"], v["orange"], v["red"]) for c, v in cats.items()}
    assert all(0 < y < o < r <= 100 for y, o, r in expected.values())
    assert load._DEFAULT_THRESH == expected

    ml = (root / "ml_service" / "config.py").read_text(encoding="utf-8")
    ml = ml[ml.index("_DEFAULT_THRESHOLDS"):ml.index("def load_alert_thresholds")]
    assert {int(c): (int(y), int(o), int(r)) for c, y, o, r in
            re.findall(r"(\d): \((\d+), (\d+), (\d+)\)", ml)} == expected

    names = {"heavy_rain": 1, "hail": 2, "thunderstorm": 3, "hurricane_wind": 4, "tornado": 5}
    for path in ("dashboard/server.py", "dashboard/index.html"):
        found = re.findall(r'"?(\w+)"?:\s*\{"?yellow"?:\s*(\d+),\s*"?orange"?:\s*(\d+),\s*"?red"?:\s*(\d+)\}',
                           (root / path).read_text(encoding="utf-8"))
        assert {names[n]: (int(y), int(o), int(r)) for n, y, o, r in found} == expected, path


def test_wind_shear_0_6km_vector():
    from transform import _calc_wind_shear_0_6km_ms
    # Wiatr z poludnia 10 m/s (36 km/h) vs z zachodu 20 m/s (72 km/h) -> ortogonalne: sqrt(10^2 + 20^2) ~= 22.36 m/s
    sh = _calc_wind_shear_0_6km_ms(36.0, 180.0, 72.0, 270.0)
    assert sh is not None and abs(sh - 22.36) < 0.05
    assert _calc_wind_shear_0_6km_ms(36.0, 180.0, None, 270.0) is None


def test_lapse_rate_and_normalize_cin():
    from transform import _calc_lapse_rate_850_500, _normalize_cin
    assert _calc_lapse_rate_850_500(12.5, -14.5) == 27.0
    assert _calc_lapse_rate_850_500(None, -14.5) is None
    assert _normalize_cin(45.0) == -45.0
    assert _normalize_cin(-60.0) == -60.0
    assert _normalize_cin(1000.0) == -300.0
    assert _normalize_cin(None) is None


def test_match_imgw_meteo_radius():
    from transform import _match_imgw_meteo
    stations = [
        {"nazwa_stacji": "BLISKA_OPAD", "lat": "52.25", "lon": "21.05", "opad_10min": "1.2"},
        {"nazwa_stacji": "BLISKA_TEMP", "lat": "52.28", "lon": "21.02", "temperatura_powietrza": "18.5", "wiatr_poryw_10min": "10.0"},
        {"nazwa_stacji": "DALEKA", "lat": "50.06", "lon": "19.94", "temperatura_powietrza": "25.0"},
    ]
    m = _match_imgw_meteo(52.23, 21.01, stations, max_km=30.0)
    assert m is not None
    assert m["opad_10min"] == 1.2
    assert m["wiatr_poryw_kmh"] == 36.0
    assert m["temperatura"] == 18.5
    # Lokalizacja bez stacji w promieniu 30 km
    assert _match_imgw_meteo(54.0, 14.0, stations, max_km=30.0) is None


def test_poland_polygon_and_imgw_parser():
    import io, zipfile
    from pathlib import Path
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "database"))
    from seed_dense_grid import _point_in_poland
    # Miasta wewnatrz granic Polski
    assert _point_in_poland(52.23, 21.01) is True   # Warszawa
    assert _point_in_poland(50.06, 19.94) is True   # Krakow
    assert _point_in_poland(53.43, 14.55) is True   # Szczecin
    # Poza Polska (Berlin, Kaliningrad, Baltyk)
    assert _point_in_poland(52.52, 13.40) is False
    assert _point_in_poland(55.20, 18.00) is False

    from fetch_imgw_history import parse_synop_zip_bytes
    row = [""] * 107
    row[0], row[1], row[2], row[3], row[4], row[5] = "354150100", "KOLOBRZEG", "2024", "07", "15", "15"
    row[27], row[29], row[48], row[52] = "22.0", "27.5", "18.0", "96"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("test.csv", ",".join(row))
    parsed = parse_synop_zip_bytes(buf.getvalue(), {"354150100": (54.17, 15.58)})
    assert len(parsed) == 1
    assert parsed[0]["thunderstorm"] == 1
    assert parsed[0]["hail"] == 1
    assert parsed[0]["heavy_rain"] == 1
    assert parsed[0]["hurricane_wind"] == 1


def test_verify_online_event_detection():
    from verify_online import _detect_live_events
    assert _detect_live_events({"weather_code": 96, "imgw_precip_10min": 6.0, "imgw_gust": 80.0}) == [1, 2, 3, 4]
    assert _detect_live_events({"weather_code": 95, "imgw_precip_10min": 0.0, "wind_gusts": 40.0}) == [3]
    assert _detect_live_events({"weather_code": 3, "precipitation": 0.2, "wind_gusts": 25.0}) == []


def test_build_odbc_string_local_and_sql_auth(monkeypatch):
    from db import build_odbc_string
    monkeypatch.delenv("NOWCASTING_DB_USER", raising=False)
    monkeypatch.delenv("NOWCASTING_DB_PASSWORD", raising=False)
    local_str = build_odbc_string(server=r"(localdb)\Nowcasting", database="Nowcasting", driver="ODBC Driver 17 for SQL Server")
    assert "Trusted_Connection=yes;" in local_str
    assert "UID=" not in local_str

    sql_str = build_odbc_string(server="db,1433", database="Nowcasting", driver="ODBC Driver 18 for SQL Server",
                                user="sa", password="Secret!")
    assert "UID={sa};PWD={Secret!};" in sql_str
    assert "TrustServerCertificate=yes;" in sql_str


def test_split_go_batches():
    from pathlib import Path
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "database"))
    from deploy_database import split_go_batches
    sql = "SELECT 1;\nGO\n\n  go  \nCREATE TABLE t (id INT);\nGO\n"
    batches = split_go_batches(sql)
    assert batches == ["SELECT 1;", "CREATE TABLE t (id INT);"]
