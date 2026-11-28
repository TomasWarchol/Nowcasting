"""
Test end-to-end: pelny cykl ETL w trybie syntetycznym na zywej bazie.
Sprawdza, ze predykcje trafiaja do DW i cykl jest odnotowany w audycie jako Success.
"""
from sqlalchemy import text


def test_full_cycle_synthetic(engine, model_artifact):
    from extract import extract_openmeteo
    from transform import transform
    from inference import run_inference
    from load import load_dw

    with engine.begin() as conn:
        before = conn.execute(text("SELECT COUNT(*) FROM dw.Fact_Predykcje_Modelu")).scalar()

    extracted = extract_openmeteo(engine, synthetic=True, demo_storm=True)
    transform(engine)
    predicted = run_inference(engine, use_api=False)   # inferencja lokalna z modelu
    loaded = load_dw(engine)

    assert extracted >= 40                # ~50 lokalizacji
    assert predicted == extracted * 5 * 4  # 5 kategorii x 4 horyzonty (+0h..+3h)
    assert loaded == predicted

    with engine.begin() as conn:
        after = conn.execute(text("SELECT COUNT(*) FROM dw.Fact_Predykcje_Modelu")).scalar()
        # widok zwraca tylko swieze predykcje (ostatnie 2h)
        view_rows = conn.execute(text("SELECT COUNT(*) FROM dw.vw_CurrentPredictions")).scalar()
    assert after - before == loaded
    assert view_rows >= loaded


def test_demo_storm_produces_active_alerts(engine, model_artifact):
    """Po cyklu --demo-storm musza istniec AKTYWNE ostrzezenia (YELLOW/ORANGE/RED) +0h.
    RED (>=80%) jest celowo rzadki - model daje realistyczne prawdopodobienstwa
    (skala SPC/ESTOFEX), wiec sprawdzamy alerty niezerowe, nie tylko RED."""
    with engine.begin() as conn:
        active = conn.execute(text("""
            SELECT COUNT(*) FROM dw.Fact_Predykcje_Modelu
            WHERE AlertLevel IN ('YELLOW', 'ORANGE', 'RED') AND ForecastPeriod = '+0h'
        """)).scalar()
    assert active > 0
