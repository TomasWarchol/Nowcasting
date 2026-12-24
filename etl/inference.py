"""
inference.py
============
Krok inferencji ML: odczyt wektorow z stg_MLInputVectors (per lokalizacja x horyzont)
-> POST /predict (FastAPI, paczkami) -> masowy zapis prawdopodobienstw do stg_MLPredictions.
"""

from __future__ import annotations
import sys
from pathlib import Path

import httpx
from sqlalchemy import text, bindparam

from db import CONFIG, add_hours_local

# Kolumny stg_MLInputVectors -> pola zapytania /predict
FEATURE_COLUMNS = {
    "Temperature_C": "temperature", "Humidity_Pct": "humidity", "Pressure_hPa": "pressure",
    "PressureTrend_hPa": "pressure_trend", "WindSpeed_kmh": "wind_speed",
    "WindGusts_kmh": "wind_gusts", "WindShear": "wind_shear", "Precipitation_mm": "precipitation",
    "CAPE_Jkg": "cape", "LiftedIndex": "lifted_index", "CIN_Jkg": "cin",
    "CloudCover_Pct": "cloud_cover", "DewPointDepression": "dew_point_depression",
    "HumidityTrend": "humidity_trend", "TemperatureTrend": "temperature_trend",
}


def _load_vectors(conn):
    rows = conn.execute(text(f"""
        SELECT VectorID, LocationID, GenerationTime, ForecastPeriod, DataSource,
               {", ".join(FEATURE_COLUMNS)}
        FROM dsa.stg_MLInputVectors WHERE IsSent = 0
        ORDER BY VectorID
    """)).mappings().fetchall()
    vectors, meta = [], {}
    for r in rows:
        fp, gen_time = r["ForecastPeriod"], r["GenerationTime"]
        # month/hour = czas lokalny chwili, ktorej dotycza cechy (t0+h), tak jak w treningu
        valid_at = add_hours_local(gen_time, int(fp.strip("+h")))
        meta[(int(r["VectorID"]), fp)] = {
            "location_id": r["LocationID"], "gen_time": gen_time, "data_source": r["DataSource"]}
        vectors.append({
            "vector_id": int(r["VectorID"]), "location_id": r["LocationID"],
            "forecast_period": fp, "generation_time": gen_time.isoformat(),
            "month": valid_at.month, "hour": valid_at.hour,
            # NULL -> None: neutralne wartosci dla brakow dobiera serwis ML
            **{field: None if r[col] is None else float(r[col])
               for col, field in FEATURE_COLUMNS.items()},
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
        if version is not None and body["model_version"] != version:
            raise RuntimeError("model przelaczony w trakcie cyklu")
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


def _prediction_rows(meta: dict, version: str, preds: list[dict]) -> list[dict]:
    """Laczy wyniki z wektorami po (vector_id, forecast_period); wymaga kompletu odpowiedzi."""
    rows, seen = [], set()
    for p in preds:
        key = (p.get("vector_id"), p["forecast_period"])
        if key not in meta or key in seen:
            raise RuntimeError(f"Serwis ML zwrocil nieznany albo powtorzony wektor {key}")
        seen.add(key)
        m = meta[key]
        rows.extend({
            "v": key[0], "loc": m["location_id"], "pt": m["gen_time"], "fp": key[1],
            "cat": c["category_id"], "prob": c["probability_pct"], "mv": version,
            "ds": m["data_source"],
        } for c in p["categories"])
    if len(seen) != len(meta):
        raise RuntimeError(f"Serwis ML zwrocil {len(seen)} z {len(meta)} predykcji")
    return rows


def run_inference(engine, use_api: bool = True) -> int:
    with engine.begin() as conn:
        vectors, meta = _load_vectors(conn)
    if not vectors:
        print("  [inference] brak wektorow do predykcji")
        return 0

    # Model liczy poza transakcja, zeby wolny serwis nie trzymal blokad w bazie
    if use_api:
        try:
            version, preds = _predict_via_api(vectors)
            pred_rows, src = _prediction_rows(meta, version, preds), "API"
        except Exception as e:
            print(f"  [inference] serwis ML zawiodl ({e}); fallback lokalny")
            try:
                version, preds = _predict_local(vectors)
            except Exception as local_err:
                raise RuntimeError(f"Inferencja niemozliwa: serwis ML ({e}); lokalnie ({local_err})") from e
            pred_rows, src = _prediction_rows(meta, version, preds), "lokalnie"
    else:
        version, preds = _predict_local(vectors)
        pred_rows, src = _prediction_rows(meta, version, preds), "lokalnie"

    with engine.begin() as conn:
        sql_ins = text("""
            INSERT INTO dsa.stg_MLPredictions
                (VectorID, LocationID, PredictionTime, ForecastPeriod, CategoryID,
                 Probability_Pct, ModelVersion, DataSource)
            VALUES (:v,:loc,:pt,:fp,:cat,:prob,:mv,:ds)
        """)
        for i in range(0, len(pred_rows), 2000):
            conn.execute(sql_ins, pred_rows[i:i + 2000])

        vec_ids = [v["vector_id"] for v in vectors]
        sql_sent = text("UPDATE dsa.stg_MLInputVectors SET IsSent = 1 WHERE VectorID IN :ids").bindparams(
            bindparam("ids", expanding=True))
        for i in range(0, len(vec_ids), 500):
            conn.execute(sql_sent, {"ids": vec_ids[i:i + 500]})

    print(f"  [inference] model {version} ({src}): zapisano {len(pred_rows)} predykcji")
    return len(pred_rows)
