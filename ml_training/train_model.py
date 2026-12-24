"""
train_model.py
==============
Trening modelu nowcastingu: 5 kategorii x 4 horyzonty (+0h..+3h).

Architektura: per-etykieta kalibrowany XGBoost (podejscie multi-label / OneVsRest).
- Nierownowaga klas: scale_pos_weight (alternatywa: SMOTE z imbalanced-learn).
- Kalibracja prawdopodobienstw: CalibratedClassifierCV(method='isotonic') -> wiarygodne %.
  (ClassifierChain modeluje zaleznosci miedzy zjawiskami, ale kalibracja per-etykieta
   jest prostsza i wystarczajaca dla demo.)

Artefakt model_v1.pkl (katalog: NOWCASTING_MODELS_DIR lub ml_service/models) zawiera
komplet modeli, liste cech, mapowanie kategorii i metryki.
"""

from __future__ import annotations
import json
import os
import time
from pathlib import Path

import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.metrics import roc_auc_score, f1_score, precision_score, recall_score
from xgboost import XGBClassifier
import joblib

from data_preparation import (build_dataset, make_splits, HORIZONS,
                              FEATURE_NAMES, CATEGORIES, LABEL_NAMES,
                              MODELS_DIR, DATASET_VERSION)

MODEL_VERSION = "v1"
METRICS_PATH = Path(__file__).resolve().parent / "metrics.json"


def model_path() -> Path:
    return MODELS_DIR / f"model_{MODEL_VERSION}.pkl"


def save_artifact(artifact: dict, path: Path) -> None:
    """Zapis atomowy: serwis nigdy nie zobaczy czesciowo zapisanego pliku."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        joblib.dump(artifact, tmp)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def macro_mean(values) -> float | None:
    """Srednia po kategoriach z pominieciem None (brak zdarzen w tescie = brak metryki)."""
    vals = [v for v in values if v is not None]
    return round(float(np.mean(vals)), 4) if vals else None


def _xgb(scale_pos_weight: float) -> XGBClassifier:
    return XGBClassifier(
        n_estimators=300,
        max_depth=5,
        learning_rate=0.08,
        subsample=0.85,
        colsample_bytree=0.85,
        min_child_weight=2,
        reg_lambda=1.5,
        scale_pos_weight=scale_pos_weight,
        tree_method="hist",
        eval_metric="logloss",
        n_jobs=-1,
        random_state=42,
    )


def train_label(X_tr, y_tr) -> CalibratedClassifierCV:
    """Trenuje pojedynczy kalibrowany klasyfikator binarny dla jednej etykiety."""
    pos = max(int(y_tr.sum()), 1)
    neg = len(y_tr) - pos
    spw = neg / pos  # wyrownanie nierownowagi klas
    base = _xgb(spw)
    # cv=3: trening krzyzowy + kalibracja izotoniczna na pozostalej czesci
    clf = CalibratedClassifierCV(base, method="isotonic", cv=3)
    clf.fit(X_tr, y_tr)
    return clf


def evaluate(clf, X_te, y_te, thr: float = 0.5) -> dict:
    """Metryki binarne; None (null w JSON) = metryka nieokreslona, bo w tescie nie bylo zdarzen."""
    proba = clf.predict_proba(X_te)[:, 1]
    pred = (proba >= thr).astype(int)
    pos = int(y_te.sum())
    r = lambda v: round(float(v), 4)
    return {
        "roc_auc": r(roc_auc_score(y_te, proba)) if 0 < pos < len(y_te) else None,
        "f1": r(f1_score(y_te, pred, zero_division=0)) if pos else None,
        "precision": r(precision_score(y_te, pred, zero_division=0)) if pred.any() else None,
        "recall": r(recall_score(y_te, pred, zero_division=0)) if pos else None,
        "positives_test": pos,
    }


def main(write_metrics: bool = True):
    print("== Trening modelu nowcastingu ==")
    X, y_by_h = build_dataset()

    # Podzial 70/15/15 (stratyfikacja po najbardziej informatywnej etykiecie: burza)
    idx_tr, idx_val, idx_te = make_splits(X, y_by_h["+0h"], seed=42)
    X_tr, X_val, X_te = X.loc[idx_tr], X.loc[idx_val], X.loc[idx_te]
    print(f"Podzial: train={len(X_tr)}  val={len(X_val)}  test={len(X_te)}")

    models = {h: [] for h in HORIZONS}          # lista wg kolejnosci CategoryID 1..5
    metrics = {h: {} for h in HORIZONS}

    for h in HORIZONS:
        Y = y_by_h[h]
        print(f"\n--- Horyzont {h} ---")
        for cat_id in sorted(CATEGORIES):
            name = CATEGORIES[cat_id]
            y_tr = Y[name].loc[X_tr.index]
            y_te = Y[name].loc[X_te.index]
            t0 = time.perf_counter()
            clf = train_label(X_tr, y_tr)
            m = evaluate(clf, X_te, y_te)
            dt = time.perf_counter() - t0
            models[h].append(clf)
            metrics[h][name] = m
            print(f"  [{cat_id}] {name:<15} ROC-AUC={m['roc_auc']} F1={m['f1']} "
                  f"P={m['precision']} R={m['recall']} ({dt:.1f}s)", flush=True)

    # Pomiar czasu inferencji (batch 1000)
    Xb = X_te.iloc[:1000]
    t0 = time.perf_counter()
    for clf in models["+0h"]:
        clf.predict_proba(Xb)
    infer_ms = (time.perf_counter() - t0) * 1000

    # Srednie metryki (macro) per horyzont
    def macro(h, key):
        return macro_mean(metrics[h][n][key] for n in LABEL_NAMES)

    summary = {
        "model_version": MODEL_VERSION,
        "n_samples": len(X),
        "split": {"train": len(X_tr), "val": len(X_val), "test": len(X_te)},
        "macro": {
            h: {k: macro(h, k) for k in ["roc_auc", "f1", "precision", "recall"]}
            for h in HORIZONS
        },
        "inference_ms_batch1000_5cat": round(infer_ms, 1),
        "per_label": metrics,
    }

    artifact = {
        "version": MODEL_VERSION,
        "dataset_version": DATASET_VERSION,
        "feature_names": FEATURE_NAMES,
        "categories": CATEGORIES,
        "label_names": LABEL_NAMES,
        "horizons": HORIZONS,
        "models": models,
        "metrics": summary,
    }

    out_path = model_path()
    save_artifact(artifact, out_path)
    print(f"\nModel zapisany: {out_path}")
    if write_metrics:
        METRICS_PATH.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Metryki: {METRICS_PATH}")
    print("\nMacro (test):")
    for h in HORIZONS:
        s = summary["macro"][h]
        print(f"  {h}: ROC-AUC={s['roc_auc']} F1={s['f1']} P={s['precision']} R={s['recall']}")
    print(f"Czas inferencji (5 kat x 1000): {summary['inference_ms_batch1000_5cat']:.0f} ms")


if __name__ == "__main__":
    main()
