"""
inference.py
============
Krok inferencji ML: odczyt wektorow z stg_MLInputVectors (per lokalizacja x horyzont)
-> POST /predict (FastAPI, paczkami) -> masowy zapis prawdopodobienstw do stg_MLPredictions.
"""

from __future__ import annotations
import sys
from datetime import datetime
from pathlib import Path

import httpx
from sqlalchemy import text, bindparam

from db import get_engine, CONFIG

CATEGORY_BY_NAME = {
    "heavy_rain": 1, "hail": 2, "thunderstorm": 3, "hurricane_wind": 4, "tornado": 5,
}


def _load_vectors(conn):
    rows = conn.execute(text("""
        SELECT VectorID, LocationID, GenerationTime, Temperature_C, Humidity_Pct, Pressure_hPa,
               PressureTrend_hPa, WindSpeed_kmh, WindGusts_kmh, WindShear, Precipitation_mm,
               CAPE_Jkg, LiftedIndex, CIN_Jkg, CloudCover_Pct, DewPointDepression,
               HumidityTrend, TemperatureTrend, ForecastPeriod
        FROM dsa.stg_MLInputVectors WHERE IsSent = 0
    """)).fetchall()
    vectors, meta = [], []
    for r in rows:
        fp = r[18] or "+0h"
        meta.append({"vector_id": int(r[0]), "location_id": r[1], "gen_time": r[2], "forecast_period": fp})
        vectors.append({
            "location_id": r[1],
            "forecast_period": fp,
            "generation_time": r[2].isoformat() if isinstance(r[2], datetime) else str(r[2]),
            "temperature": float(r[3] or 0), "humidity": float(r[4] or 0),
            "pressure": float(r[5] or 1013), "pressure_trend": float(r[6] or 0),
            "wind_speed": float(r[7] or 0), "wind_gusts": float(r[8] or 0),
            "wind_shear": float(r[9] or 0), "precipitation": float(r[10] or 0),
            "cape": float(r[11] or 0), "lifted_index": float(r[12] or 0),
            "cin": float(r[13] or 0), "cloud_cover": float(r[14] or 0),
            "dew_point_depression": float(r[15] or 0),
            "humidity_trend": float(r[16] or 0), "temperature_trend": float(r[17] or 0),
        })
    return vectors, meta


def _predict_via_api(vectors):
    url = CONFIG["ml_service"]["predict_url"]
    all_preds = []
    version = None
    for i in range(0, len(vectors), 600):
        r = httpx.post(url, json={"vectors": vectors[i:i + 600]}, timeout=60)
        r.raise_for_status()
        body = r.json()
        version = body["model_version"]
        all_preds.extend(body["predictions"])
    return version, all_preds


def _predict_local(vectors):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ml_service"))
    from model import model as ml
    import config as mlcfg
    if not ml.loaded:
        ml.load(mlcfg.DEFAULT_MODEL)
    return ml.version, ml.predict(vectors)


def run_inference(engine, use_api: bool = True) -> int:
    with engine.begin() as conn:
        vectors, meta = _load_vectors(conn)
        if not vectors:
            print("  [inference] brak wektorow do predykcji")
            return 0

        try:
            version, preds = _predict_via_api(vectors) if use_api else _predict_local(vectors)
            src = "API" if use_api else "lokalnie"
        except Exception as e:
            print(f"  [inference] serwer niedostepny ({e}); fallback lokalny")
            version, preds = _predict_local(vectors)
            src = "lokalnie"

        meta_by_key = {(m["location_id"], m["forecast_period"]): m for m in meta}
        pred_rows: list[dict] = []
        for p in preds:
            m = meta_by_key.get((p["location_id"], p["forecast_period"]))
            if not m:
                continue
            for c in p["categories"]:
                pred_rows.append({
                    "v": m["vector_id"], "loc": p["location_id"], "pt": m["gen_time"],
                    "fp": p["forecast_period"], "cat": c["category_id"],
                    "prob": c["probability_pct"], "mv": version,
                })

        if pred_rows:
            sql_ins = text("""
                INSERT INTO dsa.stg_MLPredictions
                    (VectorID, LocationID, PredictionTime, ForecastPeriod, CategoryID,
                     Probability_Pct, ModelVersion)
                VALUES (:v,:loc,:pt,:fp,:cat,:prob,:mv)
            """)
            for i in range(0, len(pred_rows), 2000):
                conn.execute(sql_ins, pred_rows[i:i + 2000])

        vec_ids = [m["vector_id"] for m in meta]
        sql_sent = text("UPDATE dsa.stg_MLInputVectors SET IsSent = 1 WHERE VectorID IN :ids").bindparams(
            bindparam("ids", expanding=True))
        for i in range(0, len(vec_ids), 500):
            conn.execute(sql_sent, {"ids": vec_ids[i:i + 500]})

    print(f"  [inference] model {version} ({src}): zapisano {len(pred_rows)} predykcji")
    return len(pred_rows)


if __name__ == "__main__":
    run_inference(get_engine())
