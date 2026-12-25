"""Testy integralnosci bazy danych (DSA + DW)."""
import sys
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

DB_DIR = Path(__file__).resolve().parent.parent / "database"
sys.path.insert(0, str(DB_DIR))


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


def test_database_thresholds_match_config(engine):
    import json
    from pathlib import Path
    path = Path(__file__).resolve().parent.parent / "config" / "alert_thresholds.json"
    cats = json.loads(path.read_text(encoding="utf-8"))["category_thresholds"]
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT CategoryID, ThresholdYellow, ThresholdOrange, ThresholdRed "
                                 "FROM dw.Dim_Kategorie_Zjawisk")).fetchall()
    assert {r[0]: tuple(map(int, r[1:])) for r in rows} == {
        int(c): (v["yellow"], v["orange"], v["red"]) for c, v in cats.items()}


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


def test_data_source_columns(engine):
    with engine.begin() as conn:
        for table in ("dsa.stg_MLInputVectors", "dsa.stg_MLPredictions", "dw.Fact_Predykcje_Modelu"):
            assert conn.execute(text("SELECT COL_LENGTH(:t, 'DataSource')"), {"t": table}).scalar(), table


def test_dim_czas_matches_python_convention(engine):
    """Skrypt 09 i ensure_time_key musza dawac identyczne atrybuty, a zakres obejmowac nastepny rok."""
    from db import now_local, time_dimension_row
    with engine.begin() as conn:
        rows = conn.execute(text("""
            SELECT FullDateTime, TimeKey, Quarter, DayOfWeek, DayOfWeekName, MonthName, IsWeekend, Season
            FROM dw.Dim_Czas WHERE Hour = 6 AND Minute = 45""")).fetchall()
        last = conn.execute(text("SELECT MAX(Year) FROM dw.Dim_Czas")).scalar()
    for r in rows:
        e = time_dimension_row(r[0])
        assert tuple(r[1:]) == (e["tk"], e["q"], e["dow"], e["down"], e["mn"], bool(e["we"]), e["se"])
    assert last > now_local().year


def test_dim_czas_script_ignores_session_settings(engine):
    """Ponowne wdrozenie w sesji z innym DATEFIRST i jezykiem naprawia odchylenia i nie wprowadza nowych."""
    from deploy_database import split_go_batches
    batches = split_go_batches((DB_DIR / "09_generate_dim_czas.sql").read_text(encoding="utf-8"))
    pick = "SELECT DayOfWeek, DayOfWeekName, IsWeekend FROM dw.Dim_Czas WHERE TimeKey = 202607050000"
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            conn.exec_driver_sql("SET DATEFIRST 1; SET LANGUAGE Polish;")
            conn.exec_driver_sql("DELETE FROM dw.Dim_Czas WHERE TimeKey = 202607050000 AND NOT EXISTS "
                                 "(SELECT 1 FROM dw.Fact_Pomiary_API WHERE TimeKey = 202607050000)")
            conn.exec_driver_sql("UPDATE dw.Dim_Czas SET DayOfWeek = 6, IsWeekend = 1, DayOfWeekName = 'sobota' "
                                 "WHERE TimeKey = 202607060000")
            for b in batches:
                conn.exec_driver_sql(b)
            assert tuple(conn.exec_driver_sql(pick).fetchone()) == (1, "Sunday", True)
            assert tuple(conn.exec_driver_sql(pick.replace("0705", "0706")).fetchone()) == (2, "Monday", False)
        finally:
            trans.rollback()
            conn.invalidate()
