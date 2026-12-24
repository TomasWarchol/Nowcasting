"""
hyperparameter_tuning.py
========================
Lekkie strojenie hiperparametrow XGBoost (RandomizedSearchCV) na reprezentatywnej
etykiecie 'thunderstorm' (+0h). W pelnym projekcie tuning wykonuje sie per etykieta,
opcjonalnie z optymalizacja bayesowska. Tu - szybka wersja demonstracyjna.

Wynik (best_params.json) ma charakter informacyjny: train_model.py go NIE wczytuje.
Po sprawdzeniu, ze poprawia metryki wszystkich kategorii, mozna go recznie przeniesc
do funkcji _xgb() w train_model.py.
"""

from __future__ import annotations
import json
from pathlib import Path

from scipy.stats import randint, uniform
from sklearn.model_selection import RandomizedSearchCV
from xgboost import XGBClassifier

from data_preparation import build_dataset, make_splits

OUT = Path(__file__).resolve().parent / "best_params.json"


def main(n_iter: int = 20):
    X, y_by_h = build_dataset()
    idx_tr, _, _ = make_splits(X, y_by_h["+0h"], seed=42)
    X_tr = X.loc[idx_tr]
    y_tr = y_by_h["+0h"]["thunderstorm"].loc[idx_tr]

    spw = (len(y_tr) - y_tr.sum()) / max(int(y_tr.sum()), 1)
    base = XGBClassifier(tree_method="hist", eval_metric="logloss",
                         scale_pos_weight=spw, n_jobs=-1, random_state=42)

    space = {
        "n_estimators": randint(150, 450),
        "max_depth": randint(3, 8),
        "learning_rate": uniform(0.03, 0.17),
        "subsample": uniform(0.7, 0.3),
        "colsample_bytree": uniform(0.7, 0.3),
        "min_child_weight": randint(1, 6),
        "reg_lambda": uniform(0.5, 3.0),
    }

    search = RandomizedSearchCV(
        base, space, n_iter=n_iter, scoring="roc_auc",
        cv=3, n_jobs=1, random_state=42, verbose=1)   # rownolegle liczy sam XGBoost (watki)
    print(f"Strojenie ({n_iter} iteracji, 3-fold CV) na etykiecie 'thunderstorm'...")
    search.fit(X_tr, y_tr)

    print(f"\nNajlepszy ROC-AUC (CV): {search.best_score_:.4f}")
    print("Najlepsze parametry:")
    for k, v in search.best_params_.items():
        print(f"  {k}: {v}")

    OUT.write_text(json.dumps({
        "best_cv_roc_auc": round(float(search.best_score_), 4),
        "best_params": {k: (float(v) if isinstance(v, float) else int(v))
                        for k, v in search.best_params_.items()},
    }, indent=2), encoding="utf-8")
    print(f"\nZapisano: {OUT}")


if __name__ == "__main__":
    main()
