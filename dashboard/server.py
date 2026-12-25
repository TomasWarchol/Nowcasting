"""
server.py
=========
Lekki serwer warstwy prezentacji (FastAPI) dla mapy nowcastingu (~350-400 lokalizacji).

Endpointy:
  - GET  /api/predictions      (predykcje + obserwacje + summary ekstremow + progi)
  - POST /api/refresh          (bezpieczne odswiezenie cyklu ETL z cooldownem 60s)
  - GET  /api/explain          (SHAP z pelnym wektorem cech dla wybranego horyzontu)
  - GET  /api/imgw_warnings    (oficjalne nieprzeterminowane ostrzezenia IMGW-PIB)
  - GET  /api/history          (historia ostatnich 24 pomiarow dla lokalizacji)
  - GET  /api/precip_field     (pole opadow NWP Open-Meteo per horyzont)
  - GET  /api/verification     (metryki walidacji CSI/POD/FAR/BSS)
  - GET  /health               (liveness: proces odpowiada)
  - GET  /ready                (readiness: 503, gdy system nie moze dawac prognoz)

Szczegoly bledow trafiaja tylko do logu serwera; przegladarka dostaje ogolny komunikat.
"""

from __future__ import annotations
import json
import logging
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "etl"))
from db import get_engine, CONFIG, CycleBusyError, now_local, nwp_valid_time, time_key  # noqa: E402

HERE = Path(__file__).resolve().parent
app = FastAPI(title="Nowcasting Dashboard")
_engine = None
_refresh_lock = threading.Lock()
_last_refresh_ts = 0.0
REFRESH_COOLDOWN_SEC = 60.0
# Cykl co 15 min + zaokraglenie TimeKey w dol do 15 min + czas trwania cyklu
FRESH_MAX_AGE_MIN = 35.0
WARNINGS_MAX_AGE_MIN = 120.0
HORIZONS = ("+0h", "+1h", "+2h", "+3h")
log = logging.getLogger("uvicorn.error")

CAT_KEY = {
    "Heavy Rain": "heavy_rain", "Hail": "hail", "Thunderstorm": "thunderstorm",
    "Hurricane Wind": "hurricane_wind", "Tornado": "tornado",
}
CAT_ID_TO_KEY = {
    1: "heavy_rain", 2: "hail", 3: "thunderstorm", 4: "hurricane_wind", 5: "tornado",
}
VERIFICATION_PATH = ROOT / "ml_training" / "verification.json"
REAL_VERIFICATION_PATH = ROOT / "ml_training" / "real_verification.json"
THRESHOLDS_PATH = ROOT / "config" / "alert_thresholds.json"
ML_SERVICE_URL = CONFIG["ml_service"]["predict_url"].rsplit("/", 1)[0]


def engine():
    global _engine
    if _engine is None:
        _engine = get_engine()
    return _engine


def _load_thresholds() -> dict[str, dict]:
    try:
        raw = json.loads(THRESHOLDS_PATH.read_text(encoding="utf-8"))
        out = {}
        for cid, v in raw.get("category_thresholds", {}).items():
            key = CAT_ID_TO_KEY.get(int(cid))
            if key:
                out[key] = {"yellow": v["yellow"], "orange": v["orange"], "red": v["red"]}
        if out:
            return out
    except Exception:
        pass
    return {
        "heavy_rain": {"yellow": 30, "orange": 60, "red": 80},
        "hail": {"yellow": 30, "orange": 60, "red": 80},
        "thunderstorm": {"yellow": 16, "orange": 60, "red": 80},
        "hurricane_wind": {"yellow": 30, "orange": 60, "red": 80},
        "tornado": {"yellow": 10, "orange": 30, "red": 50},
    }


def _cross_site(request: Request) -> bool:
    """Czy POST wyslala obca strona otwarta w przegladarce (CSRF)? Klienci spoza przegladarki
    (curl, skrypty) nie wysylaja tych naglowkow i dzialaja bez zmian."""
    site = request.headers.get("sec-fetch-site")
    if site:
        return site not in ("same-origin", "none")
    origin = request.headers.get("origin")
    return origin is not None and origin.split("://")[-1] != request.headers.get("host")


@app.middleware("http")
async def _block_cross_site_posts(request: Request, call_next):
    if request.method == "POST" and _cross_site(request):
        return JSONResponse({"error": "Zadanie z obcej strony odrzucone"}, status_code=403)
    return await call_next(request)


def _f(v):
    return float(v) if v is not None else None


def _server_error(what: str, status_code: int = 500, **extra) -> JSONResponse:
    """Loguje biezacy wyjatek, a do przegladarki wysyla komunikat bez szczegolow."""
    log.exception("%s", what)
    return JSONResponse({**extra, "error": f"{what} (szczegoly w logu serwera)"}, status_code=status_code)


def _age_minutes(dt: datetime | None) -> float | None:
    """Wiek chwili z Dim_Czas (czas polski) w minutach."""
    if dt is None:
        return None
    return round(max(0.0, (now_local() - dt).total_seconds() / 60.0), 1)


def _day_before(tk: int) -> int:
    """TimeKey sprzed 24 h. TimeKey to YYYYMMDDHHMM, wiec zwykle odejmowanie psuje przelom miesiaca."""
    return time_key(datetime.strptime(str(tk), "%Y%m%d%H%M") - timedelta(hours=24))


def _read_json(path: Path) -> dict:
    # NaN/Infinity nie sa poprawnym JSON-em dla przegladarki
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=lambda _: None)


def fetch_predictions() -> dict:
    """Najnowsze predykcje i obserwacje + summary ekstremow. "Najnowszy" = najwyzszy ID, a nie TimeKey:
    przy jesiennej zmianie czasu godzina 02:00-02:59 (czas lokalny) wystepuje dwa razy."""
    locations: dict[int, dict] = {}
    obs_by_loc: dict[int, dict] = {}
    last_update = None
    model_version = None
    synthetic = False

    with engine().begin() as conn:
        max_pred_tk = conn.execute(text(
            "SELECT MAX(TimeKey) FROM dw.Fact_Predykcje_Modelu WHERE ModelVersion <> 'demo-seq'"
        )).scalar()
        max_obs_tk = conn.execute(text(
            "SELECT MAX(TimeKey) FROM dw.Fact_Pomiary_API"
        )).scalar()

        if max_obs_tk is not None:
            sql_obs = text("""
                WITH ranked AS (
                    SELECT p.LocationID, t.FullDateTime AS ObsTime, p.SourceAPI,
                           p.Temperature_C, p.Humidity_Pct, p.Pressure_hPa,
                           p.WindSpeed_kmh, p.WindDirection_deg, p.WindGusts_kmh, p.Precipitation_mm,
                           p.CAPE_Jkg, p.LiftedIndex, p.CIN_Jkg, p.CloudCover_Pct, p.DewPoint_C,
                           p.WeatherCode_WMO, p.WindShear_0_6km_ms, p.LapseRate_850_500_C,
                           p.IMGW_StationName, p.IMGW_Precip10min_mm, p.IMGW_WindGust_kmh,
                           ROW_NUMBER() OVER (PARTITION BY p.LocationID
                                              ORDER BY p.MeasurementID DESC) AS rn
                    FROM dw.Fact_Pomiary_API p
                    JOIN dw.Dim_Lokalizacja l ON p.LocationID = l.LocationID
                    JOIN dw.Dim_Czas t ON p.TimeKey = t.TimeKey
                    WHERE p.TimeKey >= :min_tk AND l.IsActive = 1
                )
                SELECT LocationID, ObsTime, SourceAPI, Temperature_C, Humidity_Pct, Pressure_hPa,
                       WindSpeed_kmh, WindDirection_deg, WindGusts_kmh, Precipitation_mm,
                       CAPE_Jkg, LiftedIndex, CIN_Jkg, CloudCover_Pct, DewPoint_C, WeatherCode_WMO,
                       WindShear_0_6km_ms, LapseRate_850_500_C, IMGW_StationName,
                       IMGW_Precip10min_mm, IMGW_WindGust_kmh
                FROM ranked WHERE rn = 1
            """)
            for o in conn.execute(sql_obs, {"min_tk": _day_before(int(max_obs_tk))}):
                obs_by_loc[o[0]] = {
                    "obs_time": o[1].isoformat() if o[1] else None,
                    "source": o[2],
                    "temperature": _f(o[3]), "humidity": _f(o[4]), "pressure": _f(o[5]),
                    "wind_speed": _f(o[6]), "wind_direction": _f(o[7]), "wind_gusts": _f(o[8]),
                    "precipitation": _f(o[9]), "cape": _f(o[10]), "lifted_index": _f(o[11]),
                    "cin": _f(o[12]), "cloud_cover": _f(o[13]), "dew_point": _f(o[14]),
                    "weather_code": int(o[15]) if o[15] is not None else None,
                    "wind_shear_0_6km": _f(o[16]), "lapse_rate_850_500": _f(o[17]),
                    "imgw_station": o[18], "imgw_precip_10min": _f(o[19]), "imgw_gust": _f(o[20]),
                }

        if max_pred_tk is not None:
            sql_preds = text("""
                WITH ranked AS (
                    SELECT l.LocationID, l.CityName, l.Voivodeship, l.Latitude, l.Longitude,
                           k.CategoryNameEN, p.ForecastPeriod, p.Probability_Pct, p.AlertLevel,
                           t.FullDateTime AS PredictionDateTime, p.ModelVersion, p.DataSource,
                           ROW_NUMBER() OVER (PARTITION BY l.LocationID, k.CategoryNameEN, p.ForecastPeriod
                                              ORDER BY p.PredictionID DESC) AS rn
                    FROM dw.Fact_Predykcje_Modelu p
                    JOIN dw.Dim_Lokalizacja l ON p.LocationID = l.LocationID
                    JOIN dw.Dim_Kategorie_Zjawisk k ON p.CategoryID = k.CategoryID
                    JOIN dw.Dim_Czas t ON p.TimeKey = t.TimeKey
                    WHERE p.ModelVersion <> 'demo-seq'
                      AND p.TimeKey >= :min_tk
                      AND l.IsActive = 1
                )
                SELECT LocationID, CityName, Voivodeship, Latitude, Longitude,
                       CategoryNameEN, ForecastPeriod, Probability_Pct, AlertLevel,
                       PredictionDateTime, ModelVersion, DataSource
                FROM ranked WHERE rn = 1
            """)
            for r in conn.execute(sql_preds, {"min_tk": _day_before(int(max_pred_tk))}):
                (loc_id, city, voiv, lat, lon, cat_en, fp, prob, alert, pdt, mv, src) = r
                if last_update is None or pdt >= last_update:
                    last_update = pdt
                    model_version = mv or model_version
                # jeden syntetyczny wiersz wystarczy, zeby nie nazwac mapy LIVE
                synthetic = synthetic or src == "SYNTHETIC"
                loc = locations.setdefault(loc_id, {
                    "location_id": loc_id, "city": city, "voivodeship": voiv,
                    "lat": float(lat), "lon": float(lon),
                    "obs": obs_by_loc.get(loc_id),
                    "forecasts": {"+0h": {}, "+1h": {}, "+2h": {}, "+3h": {}},
                })
                loc["forecasts"].setdefault(fp, {})[CAT_KEY.get(cat_en, cat_en)] = {
                    "prob": float(prob), "alert": alert}

    obs_list = [loc["obs"] for loc in locations.values() if loc.get("obs")]
    temps = [o["temperature"] for o in obs_list if o.get("temperature") is not None]
    gusts = [o["wind_gusts"] for o in obs_list if o.get("wind_gusts") is not None]
    precs = [o["precipitation"] for o in obs_list if o.get("precipitation") is not None]
    capes = [o["cape"] for o in obs_list if o.get("cape") is not None]
    shears = [o["wind_shear_0_6km"] for o in obs_list if o.get("wind_shear_0_6km") is not None]
    voivs = sorted({loc["voivodeship"] for loc in locations.values() if loc.get("voivodeship")})

    summary = {
        "min_temp": round(min(temps), 1) if temps else None,
        "max_temp": round(max(temps), 1) if temps else None,
        "max_gust": round(max(gusts), 1) if gusts else None,
        "max_precip": round(max(precs), 1) if precs else None,
        "max_cape": round(max(capes), 0) if capes else None,
        "max_shear": round(max(shears), 1) if shears else None,
        "imgw_matched_count": sum(1 for o in obs_list if o.get("imgw_station")),
        "voivodeships": voivs,
    }

    age_min = _age_minutes(last_update)
    synthetic = synthetic or any(o.get("source") == "Synthetic" for o in obs_list)

    return {
        "last_update": last_update.isoformat() if last_update else None,
        "data_age_minutes": age_min,
        "is_stale": (age_min is None or age_min > FRESH_MAX_AGE_MIN),
        "data_source": "SYNTHETIC" if synthetic else "LIVE",
        "source": "live_db",
        "model_version": model_version,
        "thresholds": _load_thresholds(),
        "summary": summary,
        "locations": list(locations.values()),
    }


@app.get("/api/predictions")
def api_predictions():
    try:
        return JSONResponse(fetch_predictions())
    except Exception:
        return _server_error("Nie udalo sie odczytac predykcji z bazy", locations=[])


@app.post("/api/refresh")
def api_refresh():
    """Bezpieczne reczne odswiezenie cyklu ETL (z blokada wspolbieznosci i cooldownem 60s)."""
    global _last_refresh_ts
    if not _refresh_lock.acquire(blocking=False):
        return JSONResponse({"status": "busy", "message": "Odswiezanie juz trwa"}, status_code=409)
    try:
        now = time.time()
        elapsed = now - _last_refresh_ts
        if elapsed < REFRESH_COOLDOWN_SEC:
            wait_s = int(REFRESH_COOLDOWN_SEC - elapsed) + 1
            return JSONResponse({"status": "cooldown", "retry_after_sec": wait_s,
                                 "message": f"Poczekaj {wait_s}s przed kolejnym odswiezeniem"}, status_code=429)

        from extract import NwpUnavailableError  # noqa: E402
        from run_pipeline import run_cycle  # noqa: E402

        # Cooldown liczony od proby, nie od sukcesu: nieudane cykle tez zuzywaja limit Open-Meteo
        _last_refresh_ts = now
        try:
            res = run_cycle(engine(), package_name="DashboardRefresh")
        except CycleBusyError:
            _last_refresh_ts = 0.0
            return JSONResponse({"status": "busy", "message": "Trwa inny cykl ETL, sprobuj za chwile"},
                                status_code=409)
        except NwpUnavailableError as e:
            log.warning("Cykl ETL przerwany: %s", e)
            return JSONResponse({"status": "error", "error": (
                "Prognoza Open-Meteo jest niedostepna. Mapa pokazuje ostatnie zapisane predykcje.")},
                status_code=503)
        except Exception:
            return _server_error("Cykl ETL nie powiodl sie", status="error")
        _PRECIP_CACHE["ts"] = 0.0
        return JSONResponse({
            "status": "ok",
            "duration_sec": res["duration_sec"],
            "locations": res["extracted"],
            "imgw_stations": res["imgw_stations"],
            "imgw_warnings": res["imgw_warnings"],
            "predictions": res["loaded"],
            "data_source": res["data_source"],
            "nwp_cached": res["nwp_cached"],
        })
    finally:
        _refresh_lock.release()


def _explain_local(vec: dict, horizon: str) -> tuple[str, dict]:
    sys.path.insert(0, str(ROOT / "ml_service"))
    from model import model as ml  # noqa: E402
    import config as mlcfg  # noqa: E402
    if not ml.loaded:
        ml.load(mlcfg.DEFAULT_MODEL)
    return ml.version, ml.explain([vec], horizon=horizon)[0]


@app.get("/api/explain")
def api_explain(location_id: int, horizon: str = "+0h"):
    import httpx
    h_norm = "+" + horizon.strip().lstrip("+") if horizon else "+0h"
    horizon = h_norm if h_norm in HORIZONS else "+0h"

    from inference import FEATURE_COLUMNS  # noqa: E402  (ten sam wektor, ktory ETL wyslal do /predict)
    sql_vec = text(f"""
        SELECT TOP 1 l.CityName, v.GenerationTime, {", ".join("v." + c for c in FEATURE_COLUMNS)}
        FROM dsa.stg_MLInputVectors v
        JOIN dw.Dim_Lokalizacja l ON v.LocationID = l.LocationID
        WHERE v.LocationID = :loc AND v.ForecastPeriod = :hor AND v.IsSent = 1
        ORDER BY v.VectorID DESC
    """)
    sql_obs = text("""
        SELECT TOP 1 l.CityName, t.FullDateTime, p.Temperature_C, p.Humidity_Pct, p.Pressure_hPa,
               p.WindSpeed_kmh, p.WindGusts_kmh, p.Precipitation_mm, p.CAPE_Jkg,
               p.LiftedIndex, p.CIN_Jkg, p.CloudCover_Pct, p.DewPoint_C, p.WindShear_0_6km_ms
        FROM dw.Fact_Pomiary_API p
        JOIN dw.Dim_Lokalizacja l ON p.LocationID = l.LocationID
        JOIN dw.Dim_Czas t ON p.TimeKey = t.TimeKey
        WHERE p.LocationID = :loc
        ORDER BY t.FullDateTime DESC, p.MeasurementID DESC
    """)

    try:
        with engine().begin() as conn:
            vr = conn.execute(sql_vec, {"loc": location_id, "hor": horizon}).fetchone()
            r = None if vr else conn.execute(sql_obs, {"loc": location_id}).fetchone()
    except Exception:
        return _server_error("Nie udalo sie odczytac cech z bazy")

    if vr:
        city, gen_time = vr[0], vr[1]
        vec = {field: _f(v) for field, v in zip(FEATURE_COLUMNS.values(), vr[2:])}
    else:
        if not r:
            return JSONResponse({"error": "Brak pomiaru dla lokalizacji"}, status_code=404)
        city, gen_time = r[0], r[1]
        temp, ws, wg, dew, shear = _f(r[2]), _f(r[5]), _f(r[6]), _f(r[12]), _f(r[13])
        if shear is None and ws is not None and wg is not None:
            shear = max((wg - ws) / 3.6, 0.0)
        vec = {
            "temperature": temp, "humidity": _f(r[3]), "pressure": _f(r[4]), "wind_speed": ws,
            "wind_gusts": wg, "wind_shear": shear, "precipitation": _f(r[7]), "cape": _f(r[8]),
            "lifted_index": _f(r[9]), "cin": _f(r[10]), "cloud_cover": _f(r[11]),
            "dew_point_depression": temp - dew if temp is not None and dew is not None else None,
        }
    vec["location_id"] = location_id

    # month/hour = godzina, z ktorej pochodza cechy, tak samo jak w ETL i w treningu
    if gen_time:
        target = nwp_valid_time(gen_time, int(horizon[1]))
        vec.update(generation_time=gen_time.isoformat(), month=target.month, hour=target.hour)

    try:
        resp = httpx.post(f"{ML_SERVICE_URL}/explain",
                          params={"horizon": horizon}, json={"vectors": [vec]}, timeout=8)
        resp.raise_for_status()
        data = resp.json()
        version, exp = data.get("model_version"), data["explanations"][0]
    except Exception as e:
        log.warning("Mikroserwis ML /explain niedostepny (%s); licze lokalnie", e)
        try:
            version, exp = _explain_local(vec, horizon)
        except Exception:
            return _server_error("Mikroserwis ML niedostepny", 502)
    return JSONResponse({"city": city, "horizon": horizon, "model_version": version, "explanation": exp})


@app.get("/api/imgw_warnings")
def api_imgw_warnings():
    """Ostrzezenia, ktorych waznosc nie minela. `known`=False: nie wiadomo, czy jakies obowiazuja
    (nigdy nie pobrano danych IMGW albo pobranie jest zbyt stare)."""
    sql = text("""
        SELECT ExternalID, EventName, SeverityLevel, Probability_Pct,
               ValidFrom, ValidTo, PublishedAt, Content, Office, TerytList, FetchedAt
        FROM dw.Fact_Ostrzezenia_IMGW
        WHERE ValidTo IS NULL OR ValidTo > :now
        ORDER BY SeverityLevel DESC, ValidTo DESC
    """)
    # FetchedAt/RequestTimestamp to zegar bazy, wiec wiek liczy baza. Znacznik 'IMGW_Warnings'
    # w DSA istnieje takze wtedy, gdy IMGW nie wydalo zadnego ostrzezenia.
    sql_age = text("""
        SELECT DATEDIFF(SECOND, MAX(ts), SYSDATETIME()) FROM (
            SELECT MAX(FetchedAt) AS ts FROM dw.Fact_Ostrzezenia_IMGW
            UNION ALL
            SELECT MAX(RequestTimestamp) FROM dsa.stg_RawApiResponse WHERE SourceAPI = 'IMGW_Warnings'
        ) x
    """)
    try:
        with engine().begin() as conn:
            rows = conn.execute(sql, {"now": now_local()}).fetchall()
            age_sec = conn.execute(sql_age).scalar()
        age_min = round(max(0, age_sec) / 60.0, 1) if age_sec is not None else None
        out = [{
            "id": r[0], "event": r[1], "level": int(r[2]), "probability": r[3],
            "valid_from": r[4].isoformat() if r[4] else None,
            "valid_to": r[5].isoformat() if r[5] else None,
            "published_at": r[6].isoformat() if r[6] else None,
            "content": r[7], "office": r[8],
            "teryt_count": len(json.loads(r[9])) if r[9] else 0,
            "fetched_at": r[10].isoformat() if r[10] else None,
        } for r in rows]
        return JSONResponse({
            "count": len(out), "warnings": out, "fetched_age_minutes": age_min,
            "known": age_min is not None and age_min <= WARNINGS_MAX_AGE_MIN,
        })
    except Exception:
        return _server_error("Nie udalo sie odczytac ostrzezen IMGW", count=0, warnings=[], known=False)


@app.get("/api/history")
def api_history(location_id: int, limit: int = 24):
    lim = max(1, min(int(limit), 96))
    sql = text(f"""
        SELECT TOP ({lim}) t.FullDateTime, p.Temperature_C, p.Humidity_Pct, p.Pressure_hPa,
               p.WindSpeed_kmh, p.WindGusts_kmh, p.Precipitation_mm, p.CAPE_Jkg,
               p.WindShear_0_6km_ms, p.LapseRate_850_500_C
        FROM dw.Fact_Pomiary_API p
        JOIN dw.Dim_Czas t ON p.TimeKey = t.TimeKey
        WHERE p.LocationID = :loc
        ORDER BY t.FullDateTime DESC, p.MeasurementID DESC
    """)
    try:
        with engine().begin() as conn:
            rows = conn.execute(sql, {"loc": location_id}).fetchall()
        items = [{
            "time": r[0].isoformat() if r[0] else None,
            "temperature": _f(r[1]), "humidity": _f(r[2]), "pressure": _f(r[3]),
            "wind_speed": _f(r[4]), "wind_gusts": _f(r[5]), "precipitation": _f(r[6]),
            "cape": _f(r[7]), "wind_shear": _f(r[8]), "lapse_rate": _f(r[9]),
        } for r in reversed(rows)]
        return JSONResponse({"location_id": location_id, "history": items})
    except Exception:
        return _server_error("Nie udalo sie odczytac historii", location_id=location_id, history=[])


_PRECIP_CACHE = {"ts": 0.0, "data": None}


def _precip_grid(step: float = 0.55):
    pts, lat = [], 49.2
    while lat <= 54.75:
        lon = 14.3
        while lon <= 24.05:
            pts.append((round(lat, 3), round(lon, 3)))
            lon += step
        lat += step
    return pts


@app.get("/api/precip_field")
def api_precip_field():
    """Pole opadow z hurtowni (stg_MLInputVectors, wszystkie aktywne lokalizacje x +0..+3h),
    bez dodatkowych zapytan Open-Meteo; fallback HTTP tylko gdy baza jest pusta."""
    try:
        sql = text("""
            WITH latest_gt AS (
                SELECT TOP 1 GenerationTime AS gt FROM dsa.stg_MLInputVectors
                ORDER BY VectorID DESC
            ),
            ranked AS (
                SELECT l.LocationID, l.Latitude, l.Longitude, v.ForecastPeriod,
                       ISNULL(v.Precipitation_mm, 0) AS Precip, v.GenerationTime, v.DataSource,
                       ROW_NUMBER() OVER (PARTITION BY l.LocationID, v.ForecastPeriod
                                          ORDER BY v.VectorID DESC) AS rn
                FROM dsa.stg_MLInputVectors v
                JOIN dw.Dim_Lokalizacja l ON v.LocationID = l.LocationID
                CROSS JOIN latest_gt g
                WHERE l.IsActive = 1 AND v.GenerationTime = g.gt
            )
            SELECT LocationID, Latitude, Longitude, ForecastPeriod, Precip, GenerationTime, DataSource
            FROM ranked WHERE rn = 1
        """)
        by_loc: dict[int, dict] = {}
        gen_time, synthetic = None, False
        with engine().begin() as conn:
            for loc_id, lat, lon, fp, pr, gen_time, src in conn.execute(sql):
                synthetic = synthetic or src == "SYNTHETIC"
                item = by_loc.setdefault(int(loc_id), {
                    "lat": float(lat), "lon": float(lon), "p": [0.0, 0.0, 0.0, 0.0]
                })
                idx = {"+0h": 0, "+1h": 1, "+2h": 2, "+3h": 3}.get(fp)
                if idx is not None:
                    item["p"][idx] = float(pr or 0.0)
        if len(by_loc) >= 50:
            cells = list(by_loc.values())
            return JSONResponse({
                "cells": cells,
                "source": (f"{'Dane demo (syntetyczne)' if synthetic else 'Open-Meteo NWP'} "
                           f"(hurtownia DW, {len(cells)} lokalizacji)"),
                "data_source": "SYNTHETIC" if synthetic else "LIVE",
                "data_time": gen_time.isoformat(),
                "is_stale": _age_minutes(gen_time) > FRESH_MAX_AGE_MIN,
            })
    except Exception:
        log.exception("Pole opadow z bazy niedostepne; pytam Open-Meteo bezposrednio")

    import httpx
    now = time.time()
    if _PRECIP_CACHE["data"] and now - _PRECIP_CACHE["ts"] < 900:
        return JSONResponse(_PRECIP_CACHE["data"])

    grid = _precip_grid()
    lats = ",".join(str(a) for a, _ in grid)
    lons = ",".join(str(o) for _, o in grid)
    try:
        r = httpx.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": lats, "longitude": lons,
            "models": CONFIG["open_meteo"].get("models", "best_match"),
            "hourly": "precipitation", "current": "precipitation",
            "past_hours": 1, "forecast_hours": 5, "timezone": "auto",
        }, timeout=25)
        r.raise_for_status()
        data = r.json()
        results = data if isinstance(data, list) else [data]
        times = results[0]["hourly"]["time"]
        now_iso = (results[0].get("current") or {}).get("time")
        ref = datetime.fromisoformat(now_iso) if now_iso else now_local()
        i0 = min(range(len(times)), key=lambda i: abs(datetime.fromisoformat(times[i]) - ref))
        cells = []
        for (la, lo), res in zip(grid, results):
            pr = res["hourly"]["precipitation"]

            def g(k, pr=pr):
                j = i0 + k
                return float(pr[j]) if 0 <= j < len(pr) and pr[j] is not None else 0.0

            cells.append({"lat": la, "lon": lo, "p": [g(0), g(1), g(2), g(3)]})
        out = {"cells": cells, "source": "Open-Meteo (model NWP) — godzinowa prognoza opadów",
               "data_source": "LIVE", "data_time": ref.isoformat(), "is_stale": False}
        _PRECIP_CACHE.update(ts=now, data=out)
        return JSONResponse(out)
    except Exception:
        return _server_error("Prognoza opadow niedostepna", 502, cells=[])


@app.get("/api/verification")
def api_verification():
    out = {}
    if VERIFICATION_PATH.exists():
        out = _read_json(VERIFICATION_PATH)
    if REAL_VERIFICATION_PATH.exists():
        out["real_model"] = _read_json(REAL_VERIFICATION_PATH)
    try:
        from verify_online import get_dw_verification_summary  # noqa: E402
        out["dw_ground_truth"] = get_dw_verification_summary(engine())
    except Exception:
        log.exception("Statystyki ground truth z DW niedostepne")
    if out:
        return JSONResponse(out)
    return JSONResponse({"error": "Brak verification.json - uruchom ml_training/verification.py"},
                        status_code=404)


@app.get("/api/historical_events")
def api_historical_events(category: str = "all", limit: int = 400):
    """Realne zjawiska historyczne z dw.Fact_Zjawiska_Historyczne (IMGW_SYNOP / LIVE_IMGW_OM / ESWD)."""
    lim = max(1, min(int(limit), 1000))
    cat_filter = ""
    params: dict = {}
    if category != "all":
        rev = {v: k for k, v in CAT_KEY.items()}
        cat_en = rev.get(category)
        if cat_en:
            cat_filter = "WHERE k.CategoryNameEN = :cen"
            params["cen"] = cat_en

    sql = text(f"""
        SELECT TOP ({lim}) l.Latitude, l.Longitude, l.CityName, l.Voivodeship,
               k.CategoryNameEN, k.CategoryName, h.EventDate, h.EventTime,
               h.SourceDatabase, h.Description
        FROM dw.Fact_Zjawiska_Historyczne h
        JOIN dw.Dim_Lokalizacja l ON h.LocationID = l.LocationID
        JOIN dw.Dim_Kategorie_Zjawisk k ON h.CategoryID = k.CategoryID
        {cat_filter}
        ORDER BY h.EventDate DESC, h.EventTime DESC, h.HistoricalEventID DESC
    """)
    sql_total = text(f"""
        SELECT COUNT(*) FROM dw.Fact_Zjawiska_Historyczne h
        JOIN dw.Dim_Lokalizacja l ON h.LocationID = l.LocationID
        JOIN dw.Dim_Kategorie_Zjawisk k ON h.CategoryID = k.CategoryID
        {cat_filter}
    """)
    try:
        with engine().begin() as conn:
            rows = conn.execute(sql, params).fetchall()
            total = int(conn.execute(sql_total, params).scalar() or 0)
        events = [{
            "lat": float(r[0]), "lon": float(r[1]), "city": r[2], "voivodeship": r[3],
            "category": CAT_KEY.get(r[4], r[4]), "category_pl": r[5],
            "date": r[6].isoformat() if r[6] else None,
            "time": r[7].strftime("%H:%M") if r[7] else None,
            "source": r[8], "description": r[9],
        } for r in rows]
        return JSONResponse({"count": len(events), "total": total, "events": events})
    except Exception:
        return _server_error("Nie udalo sie odczytac zjawisk historycznych", count=0, total=None, events=[])


@app.get("/api/models")
def api_models():
    import httpx
    try:
        r = httpx.get(f"{ML_SERVICE_URL}/model/list", timeout=5.0)
        r.raise_for_status()
        return JSONResponse(r.json())
    except Exception:
        return _server_error("Mikroserwis ML niedostepny", 502, active_version=None, available=[])


@app.post("/api/models/switch")
def api_models_switch(version: str):
    import httpx
    try:
        r = httpx.post(f"{ML_SERVICE_URL}/model/switch", params={"version": version}, timeout=10.0)
        if 400 <= r.status_code < 500:
            return JSONResponse({"error": f"Model {version} jest niedostepny"}, status_code=r.status_code)
        r.raise_for_status()
        return JSONResponse(r.json())
    except Exception:
        return _server_error("Nie udalo sie przelaczyc modelu", 502)


@app.get("/health")
def health():
    return JSONResponse({"status": "ok"})


@app.get("/ready")
def ready():
    """200 tylko wtedy, gdy system moze dawac prognozy: baza, lokalizacje, zaladowany model
    i swieze predykcje z danych rzeczywistych. W przeciwnym razie 503 z lista przyczyn."""
    import httpx
    reasons: list[str] = []
    db_ok, active_locs, age_min, source = False, 0, None, None
    try:
        with engine().begin() as conn:
            active_locs = int(conn.execute(text(
                "SELECT COUNT(*) FROM dw.Dim_Lokalizacja WHERE IsActive=1"
            )).scalar() or 0)
            last = conn.execute(text("""
                SELECT TOP 1 t.FullDateTime, p.DataSource
                FROM dw.Fact_Predykcje_Modelu p
                JOIN dw.Dim_Czas t ON p.TimeKey = t.TimeKey
                WHERE p.ModelVersion <> 'demo-seq'
                ORDER BY p.PredictionID DESC
            """)).fetchone()
        db_ok = True
        if last:
            age_min, source = _age_minutes(last[0]), last[1]
    except Exception:
        log.exception("/ready: baza niedostepna")

    ml_ok, ml_version = False, None
    try:
        r = httpx.get(f"{ML_SERVICE_URL}/health", timeout=2.5)
        if r.status_code == 200:
            ml_ok = bool(r.json().get("model_loaded"))
            ml_version = r.json().get("model_version")
    except Exception as e:
        log.warning("/ready: mikroserwis ML niedostepny (%s)", e)

    fresh = age_min is not None and age_min <= FRESH_MAX_AGE_MIN
    if not db_ok:
        reasons.append("baza danych niedostepna")
    else:
        if active_locs == 0:
            reasons.append("brak aktywnych lokalizacji")
        if age_min is None:
            reasons.append("brak predykcji w hurtowni")
        elif not fresh:
            reasons.append(f"ostatnie predykcje sprzed {age_min} min (limit {FRESH_MAX_AGE_MIN:.0f})")
        elif source == "SYNTHETIC":
            reasons.append("ostatnie predykcje pochodza z danych syntetycznych (demo)")
    if not ml_ok:
        reasons.append("model ML niezaladowany lub mikroserwis niedostepny")

    return JSONResponse({
        "status": "not_ready" if reasons else "ready",
        "reasons": reasons,
        "db_ok": db_ok,
        "active_locations": active_locs,
        "etl_healthy": fresh and source == "LIVE",
        "data_age_minutes": age_min,
        "data_source": source,
        "ml_ok": ml_ok,
        "ml_version": ml_version,
    }, status_code=503 if reasons else 200)


@app.get("/")
def index():
    return FileResponse(HERE / "index.html")


(HERE / "data").mkdir(exist_ok=True)
app.mount("/data", StaticFiles(directory=HERE / "data"), name="data")


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8050)
