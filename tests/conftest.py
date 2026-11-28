"""
conftest.py — wspolne fixture dla testow integracyjnych.
Dodaje katalogi modulow do sciezki i udostepnia silnik bazy (LocalDB).
Testy wymagajace bazy sa pomijane, gdy polaczenie jest niedostepne.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for sub in ("etl", "ml_service", "ml_training"):
    sys.path.insert(0, str(ROOT / sub))


@pytest.fixture(scope="session")
def engine():
    try:
        from db import get_engine
        eng = get_engine()
        with eng.begin() as conn:
            from sqlalchemy import text
            conn.execute(text("SELECT 1"))
        return eng
    except Exception as e:
        pytest.skip(f"Baza niedostepna: {e}")


@pytest.fixture(scope="session")
def model_artifact():
    import joblib
    from config import DEFAULT_MODEL
    if not DEFAULT_MODEL.exists():
        pytest.skip("Brak model_v1.pkl - uruchom ml_training/train_model.py")
    return joblib.load(DEFAULT_MODEL)
