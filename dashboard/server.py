"""
server.py
=========
Lekki serwer warstwy prezentacji (FastAPI) dla mapy nowcastingu (~350-400 lokalizacji).

Endpointy:
  - GET  /api/predictions      (predykcje + obserwacje + summary ekstremow + progi)
  - POST /api/refresh          (bezpieczne odswiezenie cyklu ETL z cooldownem 60s)
  - GET  /api/explain          (SHAP z pelnym wektorem cech dla wybranego horyzontu)
  - GET  /api/imgw_warnings    (oficjalne aktywne ostrzezenia IMGW-PIB)
  - GET  /api/history          (historia ostatnich 24 pomiarow dla lokalizacji)
  - GET  /api/precip_field     (pole opadow NWP Open-Meteo per horyzont)
  - GET  /api/verification     (metryki walidacji CSI/POD/FAR/BSS)
"""

from __future__ import annotations
import json
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "etl"))
from db import get_engine, CONFIG, audit_start, audit_finish  # noqa: E402

HERE = Path(__file__).resolve().parent
app = FastAPI(title="Nowcasting Dashboard")
_engine = None
_refresh_lock = threading.Lock()
_last_refresh_ts = 0.0
REFRESH_COOLDOWN_SEC = 60.0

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
        "thunderstorm": {"yellow": 30, "orange": 60, "red": 80},
        "hurricane_wind": {"yellow": 30, "orange": 60, "red": 80},
        "tornado": {"yellow": 10, "orange": 30, "red": 50},
    }


def _f(v):
    return float(v) if v is not None else None


def fetch_predictions() -> dict:
    """Najnowsze predykcje i obserwacje (indeksowane po TimeKey) + summary ekstremow."""
    locations: dict[int, dict] = {}
    obs_by_loc: dict[int, dict] = {}
    last_update = None
    model_version = None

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
                                              ORDER BY p.TimeKey DESC, p.MeasurementID DESC) AS rn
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
            for o in conn.execute(sql_obs, {"min_tk": int(max_obs_tk) - 10000}):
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
                           t.FullDateTime AS PredictionDateTime, p.ModelVersion,
                           ROW_NUMBER() OVER (PARTITION BY l.LocationID, k.CategoryNameEN, p.ForecastPeriod
                                              ORDER BY p.TimeKey DESC, p.PredictionID DESC) AS rn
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
                       PredictionDateTime, ModelVersion
                FROM ranked WHERE rn = 1
            """)
            for r in conn.execute(sql_preds, {"min_tk": int(max_pred_tk) - 10000}):
                (loc_id, city, voiv, lat, lon, cat_en, fp, prob, alert, pdt, mv) = r
                last_update = max(last_update, pdt) if last_update else pdt
                model_version = mv or model_version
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

    age_min = None
    if last_update:
        age_min = round(max(0.0, (datetime.now() - last_update).total_seconds() / 60.0), 1)

    return {
        "last_update": last_update.isoformat() if last_update else None,
        "data_age_minutes": age_min,
        "is_stale": (age_min is None or age_min > 30.0),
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
    except Exception as e:
        return JSONResponse({"error": str(e), "locations": []}, status_code=500)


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

        from extract import extract_openmeteo, extract_imgw_meteo, extract_imgw_warnings  # noqa: E402
        from transform import transform  # noqa: E402
        from inference import run_inference  # noqa: E402
        from load import load_dw  # noqa: E402
        from cleanup import cleanup  # noqa: E402

        eng = engine()
        t0 = time.perf_counter()
        with eng.begin() as conn:
            audit_id = audit_start(conn, "DashboardRefresh")
        try:
            extracted = extract_openmeteo(eng, synthetic=False, demo_storm=False)
            imgw_cnt = extract_imgw_meteo(eng)
            warn_cnt = extract_imgw_warnings(eng)
            transformed, _ = transform(eng)
            predictions = run_inference(eng, use_api=True)
            loaded = load_dw(eng)
            cleanup(eng)
            with eng.begin() as conn:
                audit_finish(conn, audit_id, "Success", extracted=extracted,
                             transformed=transformed, loaded=loaded, predictions=predictions)
            _last_refresh_ts = time.time()
            _PRECIP_CACHE["ts"] = 0.0
            return JSONResponse({
                "status": "ok",
                "duration_sec": round(time.perf_counter() - t0, 2),
                "locations": extracted,
                "imgw_stations": imgw_cnt,
                "imgw_warnings": warn_cnt,
                "predictions": loaded,
            })
        except Exception as e:
            with eng.begin() as conn:
                audit_finish(conn, audit_id, "Failed", error=str(e))
            return JSONResponse({"status": "error", "error": str(e)}, status_code=500)
    finally:
        _refresh_lock.release()


def _explain_local(vec: dict, horizon: str) -> dict:
    sys.path.insert(0, str(ROOT / "ml_service"))
    from model import model as ml  # noqa: E402
    import config as mlcfg  # noqa: E402
    if not ml.loaded:
        ml.load(mlcfg.DEFAULT_MODEL)
    return ml.explain([vec], horizon=horizon)[0]


@app.get("/api/explain")
def api_explain(location_id: int, horizon: str = "+0h"):
    import httpx
    h_norm = "+" + horizon.strip().lstrip("+") if horizon else "+0h"
    horizon = h_norm if h_norm in ("+0h", "+1h", "+2h", "+3h") else "+0h"

    sql_vec = text("""
        SELECT TOP 1 l.CityName, v.GenerationTime, v.Temperature_C, v.Humidity_Pct, v.Pressure_hPa,
               v.PressureTrend_hPa, v.WindSpeed_kmh, v.WindGusts_kmh, v.WindShear, v.Precipitation_mm,
               v.CAPE_Jkg, v.LiftedIndex, v.CIN_Jkg, v.CloudCover_Pct, v.DewPointDepression,
               v.HumidityTrend, v.TemperatureTrend
        FROM dsa.stg_MLInputVectors v
        JOIN dw.Dim_Lokalizacja l ON v.LocationID = l.LocationID
        WHERE v.LocationID = :loc AND v.ForecastPeriod = :hor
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

    with engine().begin() as conn:
        vr = conn.execute(sql_vec, {"loc": location_id, "hor": horizon}).fetchone()
        if vr:
            city = vr[0]
            vec = {
                "location_id": location_id,
                "generation_time": vr[1].isoformat() if vr[1] else None,
                "temperature": float(vr[2] or 0), "humidity": float(vr[3] or 0),
                "pressure": float(vr[4] or 1013), "pressure_trend": float(vr[5] or 0),
                "wind_speed": float(vr[6] or 0), "wind_gusts": float(vr[7] or 0),
                "wind_shear": float(vr[8] or 0), "precipitation": float(vr[9] or 0),
                "cape": float(vr[10] or 0), "lifted_index": float(vr[11] or 0),
                "cin": float(vr[12] or 0), "cloud_cover": float(vr[13] or 0),
                "dew_point_depression": float(vr[14] or 0),
                "humidity_trend": float(vr[15] or 0), "temperature_trend": float(vr[16] or 0),
            }
        else:
            r = conn.execute(sql_obs, {"loc": location_id}).fetchone()
            if not r:
                return JSONResponse({"error": "Brak pomiaru dla lokalizacji"}, status_code=404)
            city = r[0]
            temp, dew = r[2], r[12]
            ws, wg = float(r[5] or 0), float(r[6] or 0)
            shear = float(r[13]) if r[13] is not None else max((wg - ws) / 3.6, 0.0)
            vec = {
                "location_id": location_id,
                "generation_time": r[1].isoformat() if r[1] else None,
                "temperature": float(temp or 0), "humidity": float(r[3] or 0),
                "pressure": float(r[4] or 1013), "wind_speed": ws,
                "wind_gusts": wg, "wind_shear": shear, "precipitation": float(r[7] or 0),
                "cape": float(r[8] or 0), "lifted_index": float(r[9] or 0),
                "cin": float(r[10] or 0), "cloud_cover": float(r[11] or 0),
                "dew_point_depression": float((temp - dew) if (temp is not None and dew is not None) else 0),
            }

    try:
        resp = httpx.post(f"{ML_SERVICE_URL}/explain",
                          params={"horizon": horizon}, json={"vectors": [vec]}, timeout=8)
        resp.raise_for_status()
        data = resp.json()
        return JSONResponse({"city": city, "horizon": horizon, "explanation": data["explanations"][0]})
    except Exception:
        try:
            exp = _explain_local(vec, horizon)
            return JSONResponse({"city": city, "horizon": horizon, "explanation": exp})
        except Exception as e:
            return JSONResponse({"error": f"Mikroserwis ML niedostepny: {e}"}, status_code=502)


@app.get("/api/imgw_warnings")
def api_imgw_warnings():
    sql = text("""
        SELECT ExternalID, EventName, SeverityLevel, Probability_Pct,
               ValidFrom, ValidTo, PublishedAt, Content, Office, TerytList, FetchedAt
        FROM dw.Fact_Ostrzezenia_IMGW
        ORDER BY SeverityLevel DESC, ValidTo DESC
    """)
    try:
        with engine().begin() as conn:
            rows = conn.execute(sql).fetchall()
        out = [{
            "id": r[0], "event": r[1], "level": int(r[2]), "probability": r[3],
            "valid_from": r[4].isoformat() if r[4] else None,
            "valid_to": r[5].isoformat() if r[5] else None,
            "published_at": r[6].isoformat() if r[6] else None,
            "content": r[7], "office": r[8],
            "teryt_count": len(json.loads(r[9])) if r[9] else 0,
            "fetched_at": r[10].isoformat() if r[10] else None,
        } for r in rows]
        return JSONResponse({"count": len(out), "warnings": out})
    except Exception as e:
        return JSONResponse({"count": 0, "warnings": [], "error": str(e)}, status_code=500)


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
    except Exception as e:
        return JSONResponse({"location_id": location_id, "history": [], "error": str(e)}, status_code=500)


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
                SELECT MAX(GenerationTime) AS gt FROM dsa.stg_MLInputVectors
            ),
            ranked AS (
                SELECT l.LocationID, l.Latitude, l.Longitude, v.ForecastPeriod,
                       ISNULL(v.Precipitation_mm, 0) AS Precip,
                       ROW_NUMBER() OVER (PARTITION BY l.LocationID, v.ForecastPeriod
                                          ORDER BY v.VectorID DESC) AS rn
                FROM dsa.stg_MLInputVectors v
                JOIN dw.Dim_Lokalizacja l ON v.LocationID = l.LocationID
                CROSS JOIN latest_gt g
                WHERE l.IsActive = 1 AND v.GenerationTime = g.gt
            )
            SELECT LocationID, Latitude, Longitude, ForecastPeriod, Precip
            FROM ranked WHERE rn = 1
        """)
        by_loc: dict[int, dict] = {}
        with engine().begin() as conn:
            for loc_id, lat, lon, fp, pr in conn.execute(sql):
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
                "source": f"Open-Meteo NWP (hurtownia DW, {len(cells)} lokalizacji)",
            })
    except Exception:
        pass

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
        ref = datetime.fromisoformat(now_iso) if now_iso else datetime.now()
        i0 = min(range(len(times)), key=lambda i: abs(datetime.fromisoformat(times[i]) - ref))
        cells = []
        for (la, lo), res in zip(grid, results):
            pr = res["hourly"]["precipitation"]

            def g(k, pr=pr):
                j = i0 + k
                return float(pr[j]) if 0 <= j < len(pr) and pr[j] is not None else 0.0

            cells.append({"lat": la, "lon": lo, "p": [g(0), g(1), g(2), g(3)]})
        out = {"cells": cells, "source": "Open-Meteo (model NWP) — godzinowa prognoza opadów"}
        _PRECIP_CACHE.update(ts=now, data=out)
        return JSONResponse(out)
    except Exception as e:
        return JSONResponse({"cells": [], "error": str(e)}, status_code=502)


@app.get("/api/verification")
def api_verification():
    out = {}
    if VERIFICATION_PATH.exists():
        out = json.loads(VERIFICATION_PATH.read_text(encoding="utf-8"))
    if REAL_VERIFICATION_PATH.exists():
        out["real_model"] = json.loads(REAL_VERIFICATION_PATH.read_text(encoding="utf-8"))
    try:
        from verify_online import get_dw_verification_summary  # noqa: E402
        out["dw_ground_truth"] = get_dw_verification_summary(engine())
    except Exception:
        pass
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
    try:
        with engine().begin() as conn:
            rows = conn.execute(sql, params).fetchall()
        events = [{
            "lat": float(r[0]), "lon": float(r[1]), "city": r[2], "voivodeship": r[3],
            "category": CAT_KEY.get(r[4], r[4]), "category_pl": r[5],
            "date": r[6].isoformat() if r[6] else None,
            "time": r[7].strftime("%H:%M") if r[7] else None,
            "source": r[8], "description": r[9],
        } for r in rows]
        return JSONResponse({"count": len(events), "events": events})
    except Exception as e:
        return JSONResponse({"count": 0, "events": [], "error": str(e)}, status_code=500)


@app.get("/api/models")
def api_models():
    import httpx
    try:
        r = httpx.get(f"{ML_SERVICE_URL}/model/list", timeout=5.0)
        r.raise_for_status()
        return JSONResponse(r.json())
    except Exception as e:
        return JSONResponse({"active_version": "v1", "available": ["v1"], "error": str(e)})


@app.post("/api/models/switch")
def api_models_switch(version: str):
    import httpx
    try:
        r = httpx.post(f"{ML_SERVICE_URL}/model/switch", params={"version": version}, timeout=10.0)
        r.raise_for_status()
        return JSONResponse(r.json())
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=502)


@app.get("/health")
def health():
    return JSONResponse({"status": "ok"})


@app.get("/ready")
def ready():
    """Sprawdza gotowosc bazy DW, swiezosc ETL oraz status mikroserwisu ML."""
    import httpx
    db_ok, active_locs, age_min, etl_healthy = False, 0, None, False
    ml_ok, ml_version = False, None
    try:
        with engine().begin() as conn:
            active_locs = int(conn.execute(text(
                "SELECT COUNT(*) FROM dw.Dim_Lokalizacja WHERE IsActive=1"
            )).scalar() or 0)
            last_dt = conn.execute(text("""
                SELECT MAX(t.FullDateTime)
                FROM dw.Fact_Predykcje_Modelu p
                JOIN dw.Dim_Czas t ON p.TimeKey = t.TimeKey
                WHERE p.ModelVersion <> 'demo-seq'
            """)).scalar()
            if last_dt is not None:
                age_min = round(max(0.0, (datetime.now() - last_dt).total_seconds() / 60.0), 1)
                etl_healthy = age_min <= 35.0
            db_ok = True
    except Exception as e:
        return JSONResponse({"status": "not_ready", "db_ok": False, "error": str(e)}, status_code=503)

    try:
        r = httpx.get(f"{ML_SERVICE_URL}/health", timeout=2.5)
        if r.status_code == 200:
            body = r.json()
            ml_ok = bool(body.get("model_loaded"))
            ml_version = body.get("model_version")
    except Exception:
        pass

    return JSONResponse({
        "status": "ready" if (db_ok and active_locs > 0) else "degraded",
        "db_ok": db_ok,
        "active_locations": active_locs,
        "etl_healthy": etl_healthy,
        "data_age_minutes": age_min,
        "ml_ok": ml_ok,
        "ml_version": ml_version,
    })


@app.get("/")
def index():
    return FileResponse(HERE / "index.html")


(HERE / "data").mkdir(exist_ok=True)
app.mount("/data", StaticFiles(directory=HERE / "data"), name="data")


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8050)
