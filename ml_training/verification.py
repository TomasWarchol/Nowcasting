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
"""

from __future__ import annotations
import json
from pathlib import Path

import numpy as np
import joblib

from data_preparation import build_dataset, make_splits, CATEGORIES

MODEL_PATH = Path(__file__).resolve().parent.parent / "ml_service" / "models" / "model_v1.pkl"
OUT = Path(__file__).resolve().parent / "verification.json"
# Progi decyzyjne (% -> ułamek) zgodne z progiem "żółtym" alertu
DECISION = {1: 0.30, 2: 0.30, 3: 0.30, 4: 0.30, 5: 0.10}


def scores(y, proba, thr):
    pred = (proba >= thr).astype(int)
    a = int(((pred == 1) & (y == 1)).sum())
    b = int(((pred == 1) & (y == 0)).sum())
    c = int(((pred == 0) & (y == 1)).sum())
    pod = a / (a + c) if (a + c) else 0.0
    far = b / (a + b) if (a + b) else 0.0
    csi = a / (a + b + c) if (a + b + c) else 0.0
    base = float(y.mean())
    bs = float(np.mean((proba - y) ** 2))
    bs_clim = base * (1 - base) if 0 < base < 1 else 1e-9
    bss = 1 - bs / bs_clim if bs_clim else 0.0
    return {"POD": round(pod, 3), "FAR": round(far, 3), "CSI": round(csi, 3),
            "BSS": round(bss, 3), "base_rate": round(base, 4),
            "hits": a, "false_alarms": b, "misses": c}


def main():
    art = joblib.load(MODEL_PATH)
    X, y_by_h = build_dataset(n=40000, seed=42)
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
        print(f"  {'kategoria':<16}{'CSI':>6}{'POD':>6}{'FAR':>6}{'BSS':>6}")
        for name, s in per.items():
            print(f"  {name:<16}{s['CSI']:>6}{s['POD']:>6}{s['FAR']:>6}{s['BSS']:>6}")


if __name__ == "__main__":
    main()
