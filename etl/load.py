"""
load.py
=======
Ladowanie z DSA do hurtowni DW (masowe executemany + cache TimeKey):
  - stg_ParsedMeasurements -> Fact_Pomiary_API
  - stg_MLPredictions      -> Fact_Predykcje_Modelu (z wyliczeniem AlertLevel)
Progi alertow wczytywane z config/alert_thresholds.json (jedno zrodlo prawdy).
"""

from __future__ import annotations
import json
from pathlib import Path

from sqlalchemy import text, bindparam

from db import ensure_time_key, round_to_15min

DEFAULT_MODEL_VERSION = "v1"
_THRESHOLDS_PATH = Path(__file__).resolve().parent.parent / "config" / "alert_thresholds.json"
_DEFAULT_THRESH: dict[int, tuple[int, int, int]] = {
    1: (30, 60, 80), 2: (30, 60, 80), 3: (30, 60, 80),
    4: (30, 60, 80), 5: (10, 30, 50),
}


def _load_thresholds() -> dict[int, tuple[int, int, int]]:
    try:
        raw = json.loads(_THRESHOLDS_PATH.read_text(encoding="utf-8"))
        cats = raw.get("category_thresholds", {})
        if cats:
            return {
                int(cid): (int(v["yellow"]), int(v["orange"]), int(v["red"]))
                for cid, v in cats.items()
            }
    except Exception:
        pass
    return dict(_DEFAULT_THRESH)


THRESH = _load_thresholds()


def _alert(cat_id, prob):
    y, o, r = THRESH.get(cat_id, (30, 60, 80))
    return "RED" if prob >= r else "ORANGE" if prob >= o else "YELLOW" if prob >= y else "GREEN"


def load_dw(engine) -> int:
    tk_cache: dict = {}

    def get_tk(conn, dt) -> int:
        key = round_to_15min(dt)
        if key not in tk_cache:
            tk_cache[key] = ensure_time_key(conn, dt)
        return tk_cache[key]

    with engine.begin() as conn:
        # --- Pomiary -> Fact_Pomiary_API ---
        meas = conn.execute(text("""
            SELECT m.ParsedID, m.LocationID, m.MeasurementTime, m.Temperature_C, m.Humidity_Pct, m.Pressure_hPa,
                   m.WindSpeed_kmh, m.WindDirection_deg, m.WindGusts_kmh, m.Precipitation_mm, m.CAPE_Jkg,
                   m.LiftedIndex, m.CIN_Jkg, m.CloudCover_Pct, m.DewPoint_C, m.WeatherCode_WMO,
                   m.WindShear_0_6km_ms, m.LapseRate_850_500_C, m.IMGW_StationName,
                   m.IMGW_Precip10min_mm, m.IMGW_WindGust_kmh,
                   CASE WHEN r.SourceAPI = 'Synthetic' THEN 'Synthetic' ELSE 'OpenMeteo+IMGW' END
            FROM dsa.stg_ParsedMeasurements m
            JOIN dsa.stg_RawApiResponse r ON r.ResponseID = m.ResponseID
            WHERE m.LocationID IS NOT NULL
        """)).fetchall()

        meas_rows = [{
            "loc": r[1], "tk": get_tk(conn, r[2]), "t": r[3], "h": r[4], "p": r[5], "ws": r[6],
            "wd": r[7], "wg": r[8], "pr": r[9], "cape": r[10], "li": r[11],
            "cin": r[12], "cc": r[13], "dp": r[14], "wc": r[15],
            "sh": r[16], "lr": r[17], "ist": r[18], "ipr": r[19], "ig": r[20], "src": r[21],
        } for r in meas]

        if meas_rows:
            sql_meas = text("""
                INSERT INTO dw.Fact_Pomiary_API
                    (LocationID, TimeKey, SourceAPI, Temperature_C, Humidity_Pct, Pressure_hPa,
                     WindSpeed_kmh, WindDirection_deg, WindGusts_kmh, Precipitation_mm, CAPE_Jkg,
                     LiftedIndex, CIN_Jkg, CloudCover_Pct, DewPoint_C, WeatherCode_WMO,
                     WindShear_0_6km_ms, LapseRate_850_500_C, IMGW_StationName,
                     IMGW_Precip10min_mm, IMGW_WindGust_kmh)
                VALUES (:loc,:tk,:src,:t,:h,:p,:ws,:wd,:wg,:pr,:cape,:li,:cin,:cc,:dp,:wc,
                        :sh,:lr,:ist,:ipr,:ig)
            """)
            for i in range(0, len(meas_rows), 1000):
                conn.execute(sql_meas, meas_rows[i:i + 1000])

            parsed_ids = [int(r[0]) for r in meas]
            sql_del = text("DELETE FROM dsa.stg_ParsedMeasurements WHERE ParsedID IN :ids").bindparams(
                bindparam("ids", expanding=True))
            for i in range(0, len(parsed_ids), 500):
                conn.execute(sql_del, {"ids": parsed_ids[i:i + 500]})

        # --- Predykcje -> Fact_Predykcje_Modelu ---
        preds = conn.execute(text("""
            SELECT PredictionStgID, LocationID, PredictionTime, ForecastPeriod,
                   CategoryID, Probability_Pct, ModelVersion, DataSource
            FROM dsa.stg_MLPredictions WHERE IsLoaded = 0
        """)).fetchall()

        pred_rows = []
        stg_ids = []
        for r in preds:
            prob = float(r[5])
            pred_rows.append({
                "loc": r[1], "cat": r[4], "tk": get_tk(conn, r[2]), "fp": r[3],
                "prob": prob, "al": _alert(r[4], prob), "mv": r[6] or DEFAULT_MODEL_VERSION, "ds": r[7],
            })
            stg_ids.append(int(r[0]))

        if pred_rows:
            sql_pred = text("""
                INSERT INTO dw.Fact_Predykcje_Modelu
                    (LocationID, CategoryID, TimeKey, ForecastPeriod, Probability_Pct, AlertLevel,
                     ModelVersion, DataSource)
                VALUES (:loc,:cat,:tk,:fp,:prob,:al,:mv,:ds)
            """)
            for i in range(0, len(pred_rows), 2000):
                conn.execute(sql_pred, pred_rows[i:i + 2000])

            sql_upd = text("UPDATE dsa.stg_MLPredictions SET IsLoaded=1 WHERE PredictionStgID IN :ids").bindparams(
                bindparam("ids", expanding=True))
            for i in range(0, len(stg_ids), 500):
                conn.execute(sql_upd, {"ids": stg_ids[i:i + 500]})

    print(f"  [load] zaladowano {len(meas_rows)} pomiarow + {len(pred_rows)} predykcji do DW")
    return len(pred_rows)
