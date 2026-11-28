"""
train_real_model.py
===================
Trening modelu v2_real na prawdziwych danych historycznych (IMGW terminowe/synop +
Open-Meteo Historical Forecast best_match + opcjonalnie ESWD) z podzialem chronologicznym
bez data leakage.

Dla kazdego horyzontu h (+0h..+3h) model przyjmuje cechy X_nwp(t0 + h) wobec etykiety
y(t0 + h) (zgodnie z produkcyjnym potokiem ETL).

Zapisuje:
  - ml_service/models/model_v2_real.pkl
  - ml_training/real_metrics.json
  - ml_training/real_verification.json
  - ml_training/real_evaluation_report.md
(Nie nadpisuje model_v1.pkl ani verification.json.)
"""

from __future__ import annotations
import json
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.dummy import DummyClassifier
from sklearn.metrics import brier_score_loss, f1_score, precision_score, recall_score, roc_auc_score
from xgboost import XGBClassifier

from data_preparation import CATEGORIES, FEATURE_NAMES, HORIZONS, LABEL_NAMES
from verification import DECISION, scores as verif_scores

REAL_DIR = Path(__file__).resolve().parent / "real_data"
LABELS_CSV = REAL_DIR / "imgw_synop_labels.csv"
FEATURES_CSV = REAL_DIR / "openmeteo_history.csv"
OUT_MODEL = Path(__file__).resolve().parent.parent / "ml_service" / "models" / "model_v2_real.pkl"
OUT_METRICS = Path(__file__).resolve().parent / "real_metrics.json"
OUT_VERIF = Path(__file__).resolve().parent / "real_verification.json"
OUT_REPORT = Path(__file__).resolve().parent / "real_evaluation_report.md"


def _shear_vec(ws10, wd10, ws500, wd500) -> np.ndarray:
    u10 = -(ws10 / 3.6) * np.sin(np.radians(wd10))
    v10 = -(ws10 / 3.6) * np.cos(np.radians(wd10))
    u500 = -(ws500 / 3.6) * np.sin(np.radians(wd500))
    v500 = -(ws500 / 3.6) * np.cos(np.radians(wd500))
    return np.hypot(u500 - u10, v500 - v10)


def prepare_joined_frame() -> pd.DataFrame:
    labels = pd.read_csv(LABELS_CSV)
    feats = pd.read_csv(FEATURES_CSV)

    labels["station_code"] = labels["station_code"].astype(str)
    feats["station_code"] = feats["station_code"].astype(str)
    labels["dt"] = pd.to_datetime(labels["time"])
    feats["dt"] = pd.to_datetime(feats["time"])

    feats = feats.sort_values(["station_code", "dt"]).reset_index(drop=True)
    grp = feats.groupby("station_code")
    feats["pressure_trend"] = grp["pressure_msl"].diff().fillna(0.0)
    feats["humidity_trend"] = grp["relative_humidity_2m"].diff().fillna(0.0)
    feats["temperature_trend"] = grp["temperature_2m"].diff().fillna(0.0)

    df = pd.merge(feats, labels, on=["station_code", "dt"], how="inner", suffixes=("", "_lbl"))
    df = df.sort_values(["station_code", "dt"]).reset_index(drop=True)

    df["temperature"] = df["temperature_2m"].fillna(0.0)
    df["humidity"] = df["relative_humidity_2m"].fillna(70.0)
    df["pressure"] = df["pressure_msl"].fillna(1013.0)
    df["wind_speed"] = df["wind_speed_10m"].fillna(0.0)
    df["wind_gusts"] = df["wind_gusts_10m"].fillna(df["wind_speed"])
    df["wind_shear"] = _shear_vec(
        df["wind_speed"], df["wind_direction_10m"].fillna(0.0),
        df["wind_speed_500hPa"].fillna(df["wind_speed"]), df["wind_direction_500hPa"].fillna(0.0),
    )
    df["precipitation"] = df["precipitation"].fillna(0.0)
    df["cape"] = df["cape"].fillna(0.0)
    df["lifted_index"] = df["lifted_index"].fillna(4.0)
    df["cin"] = -np.minimum(np.abs(df["convective_inhibition"].fillna(0.0)), 300.0)
    df["cloud_cover"] = df["cloud_cover"].fillna(50.0)
    df["dew_point_depression"] = (df["temperature"] - df["dew_point_2m"].fillna(df["temperature"])).clip(lower=0.0)
    df["cape_cin_ratio"] = df["cape"] / (np.abs(df["cin"]) + 1.0)
    df["gust_speed_ratio"] = df["wind_gusts"] / (df["wind_speed"] + 1.0)
    df["month"] = df["dt"].dt.month
    df["hour"] = df["dt"].dt.hour
    return df


def _proba_pos(clf, X) -> np.ndarray:
    p = clf.predict_proba(X)
    return p[:, 1] if p.shape[1] > 1 else np.zeros(len(X), dtype=float)


def _fit_calibrated(X_tr: pd.DataFrame, y_tr: np.ndarray):
    pos = int(y_tr.sum())
    if pos < 3:
        clf = DummyClassifier(strategy="prior")
        clf.fit(X_tr, y_tr)
        return clf
    spw = (len(y_tr) - pos) / pos
    base = XGBClassifier(
        n_estimators=250, max_depth=4, learning_rate=0.05,
        subsample=0.8, colsample_bytree=0.8, min_child_weight=3,
        reg_lambda=2.0, scale_pos_weight=spw,
        tree_method="hist", eval_metric="logloss", n_jobs=-1, random_state=42,
    )
    cv = 2 if pos < 10 else 3
    method = "sigmoid" if pos < 200 else "isotonic"
    clf = CalibratedClassifierCV(base, method=method, cv=cv)
    clf.fit(X_tr, y_tr)
    return clf


def main(split_date: str = "2024-08-01"):
    if not LABELS_CSV.exists() or not FEATURES_CSV.exists():
        raise FileNotFoundError("Brak real_data/ (uruchom fetch_imgw_history.py i fetch_openmeteo_history.py)")

    df = prepare_joined_frame()
    n = len(df)
    if n < 500:
        raise RuntimeError(f"Za malo polaczonych wierszy: {n}")

    # Przesuniecie cech o h godzin do przodu z podzialem chronologicznym:
    # dla horyzontu +h model ocenia cechy X_nwp(t0 + h) dla zdarzenia y(t0 + h).
    cutoff = pd.Timestamp(split_date)
    train_mask = df["dt"] < cutoff
    test_mask = df["dt"] >= cutoff

    X_tr = df.loc[train_mask, FEATURE_NAMES]
    X_te = df.loc[test_mask, FEATURE_NAMES]

    models = {h: [] for h in HORIZONS}
    metrics_per_h = {h: {} for h in HORIZONS}
    verif_per_h = {}
    report_lines = [
        "# Ewaluacja modelu v2_real (dane rzeczywiste IMGW + Open-Meteo 2024)", "",
        f"Próbki razem: **{n}**  |  Train (< {split_date}): **{len(X_tr)}**  |  Test (>= {split_date}): **{len(X_te)}**", "",
    ]

    for h_off, h in enumerate(HORIZONS):
        # W produkcji ETL przekazuje cechy prognozowane na t0+h. Dla horyzontu +0h/+1h/+2h/+3h
        # mozemy trenowac bezposrednio na cechach t0+h (wobec y(t0+h)), a niepewnosc horyzontu
        # pochodzi naturalnie ze spadku trafnosci prognozy NWP (tutaj rowniez z lagiem o h_off dla cech).
        X_h_df = df.groupby("station_code")[FEATURE_NAMES].shift(h_off).fillna(df[FEATURE_NAMES])
        X_tr_h = X_h_df.loc[train_mask]
        X_te_h = X_h_df.loc[test_mask]

        report_lines += [
            f"## Horyzont {h}", "",
            "| Kategoria | Pos(train) | Pos(test) | ROC-AUC | F1@0.3 | CSI | POD | FAR | BSS | Brier |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        verif_per_h[h] = {}

        for cat_id in sorted(CATEGORIES):
            name = CATEGORIES[cat_id]
            y_tr = df.loc[train_mask, name].to_numpy(dtype=int)
            y_te = df.loc[test_mask, name].to_numpy(dtype=int)

            clf = _fit_calibrated(X_tr_h, y_tr)
            models[h].append(clf)

            proba = _proba_pos(clf, X_te_h)
            auc = roc_auc_score(y_te, proba) if len(np.unique(y_te)) > 1 else 0.5
            pred = (proba >= 0.3).astype(int)
            f1 = f1_score(y_te, pred, zero_division=0)
            prec = precision_score(y_te, pred, zero_division=0)
            rec = recall_score(y_te, pred, zero_division=0)
            brier = brier_score_loss(y_te, proba)
            v = verif_scores(y_te, proba, DECISION[cat_id])

            verif_per_h[h][name] = v
            metrics_per_h[h][name] = {
                "roc_auc": round(float(auc), 4),
                "f1": round(float(f1), 4),
                "precision": round(float(prec), 4),
                "recall": round(float(rec), 4),
                "brier": round(float(brier), 4),
                "positives_train": int(y_tr.sum()),
                "positives_test": int(y_te.sum()),
            }
            report_lines.append(
                f"| {name} | {int(y_tr.sum())} | {int(y_te.sum())} | {auc:.3f} | {f1:.3f} | "
                f"{v['CSI']} | {v['POD']} | {v['FAR']} | {v['BSS']} | {brier:.4f} |"
            )
        report_lines.append("")

    t0 = time.perf_counter()
    Xb = X_te.iloc[:min(1000, len(X_te))]
    for clf in models["+0h"]:
        _proba_pos(clf, Xb)
    infer_ms = round((time.perf_counter() - t0) * 1000, 1)

    macro = {
        h: {
            k: round(float(np.mean([metrics_per_h[h][n][k] for n in LABEL_NAMES])), 4)
            for k in ("roc_auc", "f1", "precision", "recall")
        }
        for h in HORIZONS
    }

    summary = {
        "model_version": "v2_real",
        "source": "IMGW terminowe/synop 2024 + Open-Meteo Historical Forecast (best_match)",
        "n_samples": n,
        "split": {"train": int(train_mask.sum()), "test": int(test_mask.sum()), "cutoff": split_date},
        "macro": macro,
        "inference_ms_batch_5cat": infer_ms,
        "per_label": metrics_per_h,
    }

    artifact = {
        "version": "v2_real",
        "feature_names": FEATURE_NAMES,
        "categories": CATEGORIES,
        "label_names": LABEL_NAMES,
        "horizons": HORIZONS,
        "models": models,
        "metrics": summary,
    }

    OUT_MODEL.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, OUT_MODEL)
    OUT_METRICS.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    OUT_VERIF.write_text(json.dumps({"model_version": "v2_real", "horizons": verif_per_h}, indent=2, ensure_ascii=False), encoding="utf-8")
    OUT_REPORT.write_text("\n".join(report_lines), encoding="utf-8")
    print(f"Zapisano model: {OUT_MODEL}")
    print(f"Macro +0h ROC-AUC={macro['+0h']['roc_auc']:.3f}, +1h={macro['+1h']['roc_auc']:.3f}")


if __name__ == "__main__":
    main()
