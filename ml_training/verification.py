"""
verification.py
================
Walidacja meteorologiczna modelu — metryki używane operacyjnie w nowcastingu
(inne niż czysto ML-owe ROC-AUC): CSI, POD, FAR oraz Brier Skill Score (BSS).

Liczone na zbiorze testowym (ten sam podział co trening). Wynik -> verification.json,
konsumowany przez panel walidacji w dashboardzie.

Definicje (tablica kontyngencji przy progu decyzyjnym):
  a=hits, b=false alarms, c=misses
  POD = a/(a+c)            # Probability of Detection (trafialność)
  FAR = b/(a+b)            # False Alarm Ratio (odsetek fałszywych alarmów)
  CSI = a/(a+b+c)          # Critical Success Index
  BSS = 1 - BS/BS_clim     # Brier Skill Score względem klimatologii (>0 = lepiej niż baza)
Metryka nieokreślona (mianownik 0, np. brak zdarzeń w teście) = None / null w JSON,
czyli "brak danych" - a nie 0.0 ani 1.0.
"""

from __future__ import annotations
import json
from pathlib import Path

import numpy as np
import joblib

from data_preparation import build_dataset, make_splits, CATEGORIES, DATASET_VERSION, MODELS_DIR

MODEL_PATH = MODELS_DIR / "model_v1.pkl"
THRESHOLDS_PATH = Path(__file__).resolve().parent.parent / "config" / "alert_thresholds.json"
OUT = Path(__file__).resolve().parent / "verification.json"


def _decision_thresholds() -> dict[int, float]:
    """Progi decyzyjne (ułamek) = próg "żółty" alertu z config/alert_thresholds.json."""
    cats = json.loads(THRESHOLDS_PATH.read_text(encoding="utf-8"))["category_thresholds"]
    return {cid: cats[str(cid)]["yellow"] / 100.0 for cid in CATEGORIES}


DECISION = _decision_thresholds()


def load_v1():
    """Wczytuje model v1 i sprawdza, czy uczono go na bieżącej wersji danych syntetycznych
    (inaczej zbiór testowy nie odpowiadałby podziałowi z treningu)."""
    art = joblib.load(MODEL_PATH)
    if art.get("dataset_version") != DATASET_VERSION:
        raise SystemExit(f"{MODEL_PATH} pochodzi z innej wersji danych; uruchom najpierw train_model.py")
    return art


def scores(y, proba, thr):
    pred = (proba >= thr).astype(int)
    a = int(((pred == 1) & (y == 1)).sum())
    b = int(((pred == 1) & (y == 0)).sum())
    c = int(((pred == 0) & (y == 1)).sum())
    base = float(y.mean())
    events = a + c
    pod = round(a / events, 3) if events else None
    far = round(b / (a + b), 3) if (a + b) else None
    csi = round(a / (a + b + c), 3) if events else None
    bs = float(np.mean((proba - y) ** 2))
    bss = round(1 - bs / (base * (1 - base)), 3) if 0 < base < 1 else None
    return {"POD": pod, "FAR": far, "CSI": csi, "BSS": bss, "base_rate": round(base, 4),
            "hits": a, "false_alarms": b, "misses": c}


def main():
    art = load_v1()
    X, y_by_h = build_dataset()
    _, _, idx_te = make_splits(X, y_by_h["+0h"], seed=42)
    X_te = X.loc[idx_te]

    out = {"model_version": art["version"], "horizons": {}}
    for h in art["horizons"]:
        Y = y_by_h[h]
        per = {}
        for cat_id, clf in zip(sorted(CATEGORIES), art["models"][h]):
            name = CATEGORIES[cat_id]
            y_te = Y[name].loc[idx_te].to_numpy()
            proba = clf.predict_proba(X_te)[:, 1]
            per[name] = scores(y_te, proba, DECISION[cat_id])
        out["horizons"][h] = per

    OUT.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Zapisano walidację -> {OUT}")
    for h, per in out["horizons"].items():
        print(f"\n{h}:")
        print(f"  {'kategoria':<16}{'CSI':>7}{'POD':>7}{'FAR':>7}{'BSS':>7}")
        for name, s in per.items():
            print(f"  {name:<16}" + "".join(f"{'-' if s[k] is None else s[k]:>7}" for k in ("CSI", "POD", "FAR", "BSS")))


if __name__ == "__main__":
    main()
