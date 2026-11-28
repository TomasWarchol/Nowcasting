"""Testy integralnosci bazy danych (DSA + DW)."""
import pytest
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError


def test_core_tables_exist(engine):
    expected = {"Dim_Lokalizacja", "Dim_Kategorie_Zjawisk", "Dim_Czas",
                "Fact_Pomiary_API", "Fact_Zjawiska_Historyczne", "Fact_Predykcje_Modelu",
                "ETL_AuditLog"}
    with engine.begin() as conn:
        rows = conn.execute(text(
            "SELECT name FROM sys.tables WHERE schema_id = SCHEMA_ID('dw')")).fetchall()
    assert expected.issubset({r[0] for r in rows})


def test_reference_data_seeded(engine):
    with engine.begin() as conn:
        cats = conn.execute(text("SELECT COUNT(*) FROM dw.Dim_Kategorie_Zjawisk")).scalar()
        locs = conn.execute(text("SELECT COUNT(*) FROM dw.Dim_Lokalizacja WHERE IsActive=1")).scalar()
    assert cats == 5
    assert locs >= 200   # gesta siatka miast i punktow nad cala Polska


def test_alert_level_function(engine):
    with engine.begin() as conn:
        burza_red = conn.execute(text("SELECT dw.fn_AlertLevel(3, 85.0)")).scalar()
        burza_yellow = conn.execute(text("SELECT dw.fn_AlertLevel(3, 45.0)")).scalar()
        tornado_orange = conn.execute(text("SELECT dw.fn_AlertLevel(5, 35.0)")).scalar()
        green = conn.execute(text("SELECT dw.fn_AlertLevel(1, 5.0)")).scalar()
    assert (burza_red, burza_yellow, tornado_orange, green) == ("RED", "YELLOW", "ORANGE", "GREEN")


def test_fk_constraint_enforced(engine):
    """Wstawienie predykcji z nieistniejacym LocationID musi naruszyc FK."""
    with engine.connect() as conn:
        trans = conn.begin()
        tk = conn.execute(text("SELECT MIN(TimeKey) FROM dw.Dim_Czas")).scalar()
        with pytest.raises(SQLAlchemyError):
            conn.execute(text("""
                INSERT INTO dw.Fact_Predykcje_Modelu
                    (LocationID, CategoryID, TimeKey, ForecastPeriod, Probability_Pct, ModelVersion)
                VALUES (999999, 3, :tk, '+0h', 50.0, 'test')
            """), {"tk": tk})
        trans.rollback()


def test_check_probability_range(engine):
    """Probability_Pct > 100 musi naruszyc CHECK."""
    with engine.connect() as conn:
        trans = conn.begin()
        tk = conn.execute(text("SELECT MIN(TimeKey) FROM dw.Dim_Czas")).scalar()
        with pytest.raises(SQLAlchemyError):
            conn.execute(text("""
                INSERT INTO dw.Fact_Predykcje_Modelu
                    (LocationID, CategoryID, TimeKey, ForecastPeriod, Probability_Pct, ModelVersion)
                VALUES (1, 3, :tk, '+0h', 150.0, 'test')
            """), {"tk": tk})
        trans.rollback()


def test_check_forecast_period(engine):
    """Niedozwolony ForecastPeriod musi naruszyc CHECK (+0h..+3h dozwolone)."""
    with engine.connect() as conn:
        trans = conn.begin()
        tk = conn.execute(text("SELECT MIN(TimeKey) FROM dw.Dim_Czas")).scalar()
        with pytest.raises(SQLAlchemyError):
            conn.execute(text("""
                INSERT INTO dw.Fact_Predykcje_Modelu
                    (LocationID, CategoryID, TimeKey, ForecastPeriod, Probability_Pct, ModelVersion)
                VALUES (1, 3, :tk, '+9h', 50.0, 'test')
            """), {"tk": tk})
        trans.rollback()


def test_views_exist(engine):
    with engine.begin() as conn:
        rows = conn.execute(text(
            "SELECT name FROM sys.views WHERE schema_id = SCHEMA_ID('dw')")).fetchall()
    names = {r[0] for r in rows}
    assert {"vw_CurrentPredictions", "vw_ModelAccuracy"}.issubset(names)
