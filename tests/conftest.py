"""
conftest.py — wspolne fixture dla testow integracyjnych.
Dodaje katalogi modulow do sciezki i udostepnia silnik bazy (LocalDB).
Testy wymagajace bazy lub modelu sa pomijane, gdy ich brakuje. W CI (NOWCASTING_TEST_STRICT=1)
pominiety test jest bledem, zeby zielony wynik nie oznaczal "nic nie sprawdzono".
"""
import os
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for sub in ("etl", "ml_service", "ml_training"):
    sys.path.insert(0, str(ROOT / sub))


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    report = (yield).get_result()
    if report.skipped and os.getenv("NOWCASTING_TEST_STRICT") == "1":
        report.outcome = "failed"
        report.longrepr = f"Test pominiety w trybie NOWCASTING_TEST_STRICT: {report.longrepr}"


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


class _RollbackEngine:
    """Podstawka silnika: kazde begin() to savepoint w jednej transakcji, ktora test wycofuje."""

    def __init__(self, engine, conn):
        self._engine, self._conn = engine, conn

    @contextmanager
    def begin(self):
        with self._conn.begin_nested():
            yield self._conn

    def connect(self):          # blokada cyklu dziala na osobnym, prawdziwym polaczeniu
        return self._engine.connect()


@pytest.fixture
def tx_engine(engine):
    """Baza uzytkownika bez trwalych zmian: wszystko, co zrobi test, jest na koncu wycofane.
    Jesli w tle dziala cykl ETL, test czeka na niego najwyzej 60 s."""
    from sqlalchemy import text
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            conn.execute(text("SET LOCK_TIMEOUT 60000"))
            yield _RollbackEngine(engine, conn)
        finally:
            trans.rollback()
            conn.invalidate()   # LOCK_TIMEOUT nie moze przejsc na nastepnego uzytkownika puli


@pytest.fixture(scope="session")
def model_artifact():
    import joblib
    from config import DEFAULT_MODEL
    if not DEFAULT_MODEL.exists():
        pytest.skip("Brak model_v1.pkl - uruchom ml_training/train_model.py")
    return joblib.load(DEFAULT_MODEL)
