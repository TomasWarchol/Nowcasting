"""
Test end-to-end: pelny cykl ETL w trybie syntetycznym na zywej bazie.
Zmiany sa wycofywane (fixture tx_engine), wiec demo nie zostaje w bazie uzytkownika.
"""
from sqlalchemy import text


def test_full_cycle_synthetic(tx_engine, model_artifact):
    from run_pipeline import run_cycle

    count = "SELECT COUNT(*) FROM dw.Fact_Predykcje_Modelu"
    with tx_engine.begin() as conn:
        before = conn.execute(text(count)).scalar()
        events = conn.execute(text("SELECT COUNT(*) FROM dw.Fact_Zjawiska_Historyczne")).scalar()

    res = run_cycle(tx_engine, demo_storm=True, use_api=False, package_name="Test")

    assert res["data_source"] == "SYNTHETIC" and res["nwp_cached"] is False
    assert res["extracted"] >= 200
    assert res["predictions"] == res["extracted"] * 5 * 4  # 5 kategorii x 4 horyzonty (+0h..+3h)
    assert res["loaded"] == res["predictions"]

    with tx_engine.begin() as conn:
        assert conn.execute(text(count)).scalar() - before == res["loaded"]
        # widok zwraca tylko swieze predykcje (ostatnie 2h)
        visible = conn.execute(text(
            "SELECT COUNT(*) FROM dw.vw_CurrentPredictions WHERE DataSource = 'SYNTHETIC'")).scalar()
        assert visible >= res["loaded"]
        # Demo musi dawac aktywne ostrzezenia. RED (>=80%) jest celowo rzadki (skala SPC/ESTOFEX).
        active = conn.execute(text("""
            SELECT COUNT(*) FROM dw.Fact_Predykcje_Modelu
            WHERE AlertLevel IN ('YELLOW', 'ORANGE', 'RED') AND ForecastPeriod = '+0h'
              AND DataSource = 'SYNTHETIC'
        """)).scalar()
        assert active > 0
        # ...ale nie moze trafic do ground truth
        assert conn.execute(text("SELECT COUNT(*) FROM dw.Fact_Zjawiska_Historyczne")).scalar() == events
        status = conn.execute(text("SELECT Status FROM dw.ETL_AuditLog WHERE AuditID = :id"),
                              {"id": res["audit_id"]}).scalar()
        assert status == "Success"
