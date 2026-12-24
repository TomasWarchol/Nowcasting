"""
evaluate_model.py
=================
Ewaluacja zapisanego modelu na zbiorze testowym (ten sam podzial co trening).

Raportuje:
  - ROC-AUC, F1, precision, recall per kategoria i horyzont,
  - najlepszy prog wg F1 (probabilistyka jest kalibrowana, wiec optimum != 0.5),
  - jakosc kalibracji (Brier score + krzywa niezawodnosci w 5 koszykach).
Zapisuje raport do ml_training/evaluation_report.md.
"""

from __future__ import annotations
from pathlib import Path

import numpy as np
from sklearn.metrics import (roc_auc_score, f1_score, precision_score,
                             recall_score, brier_score_loss)

from data_preparation import build_dataset, make_splits, CATEGORIES
from verification import load_v1

REPORT_PATH = Path(__file__).resolve().parent / "evaluation_report.md"


def best_threshold(y, proba):
    """Prog maksymalizujacy F1 (siatka 0.05..0.95)."""
    best_t, best_f1 = 0.5, -1.0
    for t in np.linspace(0.05, 0.95, 19):
        f1 = f1_score(y, (proba >= t).astype(int), zero_division=0)
        if f1 > best_f1:
            best_t, best_f1 = t, f1
    return round(float(best_t), 2), round(float(best_f1), 4)


def reliability(y, proba, bins=5):
    """Sredni prog vs. obserwowana czestosc - prosty test kalibracji."""
    edges = np.linspace(0, 1, bins + 1)
    rows = []
    for i in range(bins):
        m = (proba >= edges[i]) & (proba < edges[i + 1] if i < bins - 1 else proba <= 1.0)
        if m.sum() > 0:
            rows.append((f"{edges[i]:.1f}-{edges[i+1]:.1f}",
                         round(float(proba[m].mean()), 3),
                         round(float(y[m].mean()), 3),
                         int(m.sum())))
    return rows


def main():
    art = load_v1()
    X, y_by_h = build_dataset()
    _, _, idx_te = make_splits(X, y_by_h["+0h"], seed=42)
    X_te = X.loc[idx_te]

    lines = ["# Raport ewaluacji modelu nowcastingu", "",
             f"Wersja modelu: **{art['version']}**  |  Zbior testowy: **{len(X_te)}** probek", "",
             "_Dane syntetyczne: metryki mierza odtworzenie zalozonych w generatorze zaleznosci, "
             "a nie umiejetnosc prognozowania rzeczywistej pogody (ta: real_evaluation_report.md)._", ""]

    for h in art["horizons"]:
        Y = y_by_h[h]
        lines += [f"## Horyzont {h}", "",
                  "| Kategoria | Czestosc | ROC-AUC | F1@0.5 | P@0.5 | R@0.5 | best_thr | F1@best | Brier |",
                  "|-----------|----------|---------|--------|-------|-------|----------|---------|-------|"]
        aucs = []
        for cat_id, clf in zip(sorted(CATEGORIES), art["models"][h]):
            name = CATEGORIES[cat_id]
            y_te = Y[name].loc[idx_te].to_numpy()
            proba = clf.predict_proba(X_te)[:, 1]
            pred = (proba >= 0.5).astype(int)
            auc = roc_auc_score(y_te, proba)
            aucs.append(auc)
            bt, bf1 = best_threshold(y_te, proba)
            brier = brier_score_loss(y_te, proba)
            lines.append(
                f"| {name} | {y_te.mean():.2%} | {auc:.3f} | {f1_score(y_te,pred,zero_division=0):.3f} | "
                f"{precision_score(y_te,pred,zero_division=0):.3f} | "
                f"{recall_score(y_te,pred,zero_division=0):.3f} | {bt:.2f} | {bf1:.3f} | {brier:.4f} |")
        lines += ["", f"**Macro ROC-AUC ({h}): {np.mean(aucs):.3f}**", ""]

    # Kalibracja - przyklad dla burzy +0h
    clf = art["models"]["+0h"][2]  # CategoryID 3 = thunderstorm
    proba = clf.predict_proba(X_te)[:, 1]
    y_te = y_by_h["+0h"]["thunderstorm"].loc[idx_te].to_numpy()
    lines += ["## Kalibracja (przyklad: Burza, +0h)", "",
              "| Koszyk prawdop. | Sredni prog | Obserwowana czestosc | N |",
              "|-----------------|-------------|----------------------|---|"]
    for b, mp, obs, n in reliability(y_te, proba):
        lines.append(f"| {b} | {mp:.3f} | {obs:.3f} | {n} |")
    lines += ["", "_Bliskie wartosci 'sredni prog' i 'obserwowana czestosc' = dobra kalibracja._", ""]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Raport zapisany: {REPORT_PATH}")
    print("\n".join(lines[:40]))


if __name__ == "__main__":
    main()
