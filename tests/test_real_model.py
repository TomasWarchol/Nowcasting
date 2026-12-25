"""Zgodnosc potoku treningowego v2_real z tym, co w produkcji licza ETL i serwis ML."""
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
for d in ("etl", "ml_service", "ml_training"):
    sys.path.insert(0, str(ROOT / d))

import train_real_model as trm  # noqa: E402
from data_preparation import FEATURE_NAMES  # noqa: E402
from db import to_local  # noqa: E402
from feature_engineering import build_feature_vector  # noqa: E402
from inference import FEATURE_COLUMNS  # noqa: E402
from transform import _build_vectors  # noqa: E402

ETL_KEYS = {"Temperature_C": "temp", "Humidity_Pct": "hum", "Pressure_hPa": "pres", "PressureTrend_hPa": "ptrend",
            "WindSpeed_kmh": "ws", "WindGusts_kmh": "wg", "WindShear": "shear", "Precipitation_mm": "pr",
            "CAPE_Jkg": "cape", "LiftedIndex": "li", "CIN_Jkg": "cin", "CloudCover_Pct": "cc",
            "DewPointDepression": "ddep", "HumidityTrend": "htrend", "TemperatureTrend": "ttrend"}


def _raw(n=5, start="2024-07-10T20:00"):
    t0 = datetime.fromisoformat(start)
    rng = np.random.default_rng(1)
    return pd.DataFrame({
        "station_code": "1", "time_utc": [(t0 + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(n)],
        "temperature_2m": rng.uniform(10, 25, n), "relative_humidity_2m": rng.uniform(40, 95, n),
        "dew_point_2m": rng.uniform(2, 9, n), "pressure_msl": rng.uniform(1000, 1020, n),
        "wind_speed_10m": rng.uniform(2, 30, n), "wind_direction_10m": rng.uniform(0, 360, n),
        "wind_gusts_10m": rng.uniform(30, 60, n), "precipitation": rng.uniform(0, 3, n),
        "cape": [0.0, -60.0, 900.0, 1500.0, 20.0], "lifted_index": [31.0, 4.0, -3.0, -5.0, 25.0],
        "convective_inhibition": [0.0, 1000.0, 40.0, -681.0, 5.0], "cloud_cover": rng.uniform(0, 100, n),
        "wind_speed_500hPa": rng.uniform(20, 120, n), "wind_direction_500hPa": rng.uniform(0, 360, n),
        "temperature_850hPa": 8.0, "temperature_500hPa": -16.0,
    })


def _serving_features(raw: pd.DataFrame) -> list[list[float]]:
    """Te same dane przez ETL (_build_vectors) i serwis ML (build_feature_vector)."""
    steps = raw.replace({np.nan: None}).to_dict("records")
    t0 = datetime.fromisoformat(raw["time_utc"][1] + "+00:00")
    vectors = _build_vectors(1, to_local(t0), steps, {})
    out = []
    for h, v in enumerate(vectors):
        valid = to_local(t0 + timedelta(hours=h))
        out.append(build_feature_vector({**{field: v[ETL_KEYS[col]] for col, field in FEATURE_COLUMNS.items()},
                                         "month": valid.month, "hour": valid.hour}))
    return out


@pytest.mark.parametrize("missing", [[], ["wind_gusts_10m", "lifted_index", "dew_point_2m"],
                                     ["wind_speed_500hPa", "cape", "cloud_cover", "convective_inhibition"]])
def test_training_features_match_serving(missing):
    raw = _raw()
    raw[missing] = np.nan
    trained = trm.build_features(raw)[FEATURE_NAMES].to_numpy(dtype=float)[1:]   # wiersz 0 = krok t0-1h
    np.testing.assert_allclose(trained, _serving_features(raw), atol=0.011)      # ETL zaokragla do 0.01


def test_local_hour_and_month_from_utc():
    f = trm.build_features(_raw(start="2024-07-31T20:00"))
    assert f["hour"].tolist() == [22, 23, 0, 1, 2]        # latem UTC+2
    assert f["month"].tolist() == [7, 7, 8, 8, 8]


def test_trend_not_computed_across_gap():
    raw = _raw().drop(index=2).reset_index(drop=True)
    assert trm.build_features(raw)["temperature_trend"].iloc[2] == 0.0


def test_old_shifted_history_is_rejected(tmp_path, monkeypatch):
    pd.DataFrame({"station_code": ["1"], "time": ["2024-01-01T00:00"]}).to_csv(tmp_path / "f.csv", index=False)
    pd.DataFrame({"station_code": ["1"], "time": ["2024-01-01T00:00"]}).to_csv(tmp_path / "l.csv", index=False)
    monkeypatch.setattr(trm, "FEATURES_CSV", tmp_path / "f.csv")
    monkeypatch.setattr(trm, "LABELS_CSV", tmp_path / "l.csv")
    with pytest.raises(RuntimeError, match="fetch_openmeteo_history"):
        trm.prepare_joined_frame()


def test_threshold_proposal_needs_events():
    proba = np.linspace(0, 1, 200)
    assert trm.propose_threshold((proba > 0.99).astype(int), proba) is None
    thr = trm.propose_threshold((proba > 0.4).astype(int), proba)
    assert thr == pytest.approx(0.4, abs=0.011)


def test_undefined_metrics_are_null_not_perfect():
    y, p = np.zeros(50, dtype=int), np.zeros(50)
    assert trm._metrics(y, p, y)["roc_auc"] is None
    assert trm.verif_scores(y, p, 0.1)["BSS"] is None
