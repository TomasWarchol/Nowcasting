"""
ensure_model.py
===============
Idempotentnie zapewnia bazowy model v1: trenuje go tylko wtedy, gdy w katalogu modeli
(NOWCASTING_MODELS_DIR lub ml_service/models) nie ma dzialajacego model_v1.pkl.
Nie zmienia zatwierdzonych w repo metrics.json ani raportow.

Uzycie:
  python ml_training/ensure_model.py
"""

from __future__ import annotations

import joblib

import train_model
from data_preparation import DATASET_VERSION, FEATURE_NAMES


def _usable(path) -> bool:
    try:
        art = joblib.load(path)
        if art["feature_names"] != FEATURE_NAMES:
            raise ValueError("inna lista cech")
        for clfs in art["models"].values():
            for clf in clfs:
                clf.predict_proba([[0.0] * len(FEATURE_NAMES)])
    except Exception as e:
        print(f"  Plik {path} jest uszkodzony lub niezgodny ({e}) - trenuje ponownie.", flush=True)
        return False
    if art.get("dataset_version") != DATASET_VERSION:
        print("  UWAGA: model_v1.pkl powstal ze starszej wersji danych syntetycznych; "
              "odswiez go: python ml_training/train_model.py", flush=True)
    return True


def main() -> int:
    path = train_model.model_path()
    if path.exists() and _usable(path):
        print(f"Model v1 gotowy: {path}", flush=True)
        return 0
    train_model.main(write_metrics=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
