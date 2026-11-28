"""
verify_online.py
================
Etap 4: weryfikacja operacyjna na zywo — wykrywa potwierdzone zjawiska z realnych
pomiarow IMGW + Open-Meteo (dw.Fact_Pomiary_API) i idempotentnie zapisuje je do
dw.Fact_Zjawiska_Historyczne, a takze raportuje statystyki ground truth.
"""

from __future__ import annotations
from datetime import datetime, timedelta

from sqlalchemy import text

from db import get_engine, ensure_time_key, round_to_15min


def _detect_live_events(row: dict) -> list[int]:
    """Zwraca liste CategoryID wykrytych w biezacym pomiarze (IMGW + WMO)."""
    cats: list[int] = []
    imgw_p10 = row.get("imgw_precip_10min")
    precip = row.get("precipitation")
    wmo = row.get("weather_code")
    imgw_gust = row.get("imgw_gust")
    gusts = row.get("wind_gusts")

    if (imgw_p10 is not None and float(imgw_p10) >= 5.0) or (precip is not None and float(precip) >= 15.0):
        cats.append(1)  # heavy_rain
    if wmo in (96, 99):
        cats.append(2)  # hail
    if wmo in (95, 96, 99):
        cats.append(3)  # thunderstorm
    if (imgw_gust is not None and float(imgw_gust) >= 70.0) or (gusts is not None and float(gusts) >= 75.0):
        cats.append(4)  # hurricane_wind
    return cats


def verify_online(engine, lookback_hours: int = 3) -> int:
    """Skanuje ostatnie pomiary w DW i zapisuje potwierdzone zjawiska do Fact_Zjawiska_Historyczne."""
    cutoff = datetime.now() - timedelta(hours=lookback_hours)
    tk_cache: dict = {}
    inserted = 0

    with engine.begin() as conn:
        rows = conn.execute(text("""
            SELECT p.LocationID, t.FullDateTime, p.Precipitation_mm, p.WeatherCode_WMO,
                   p.WindGusts_kmh, p.IMGW_Precip10min_mm, p.IMGW_WindGust_kmh, p.IMGW_StationName
            FROM dw.Fact_Pomiary_API p
            JOIN dw.Dim_Czas t ON p.TimeKey = t.TimeKey
            WHERE t.FullDateTime >= :cutoff AND p.SourceAPI = 'OpenMeteo+IMGW'
        """), {"cutoff": cutoff}).fetchall()

        for r in rows:
            loc_id, dt = int(r[0]), r[1]
            cats = _detect_live_events({
                "precipitation": r[2], "weather_code": r[3], "wind_gusts": r[4],
                "imgw_precip_10min": r[5], "imgw_gust": r[6],
            })
            if not cats:
                continue
            k = round_to_15min(dt)
            if k not in tk_cache:
                tk_cache[k] = ensure_time_key(conn, dt)
            tk = tk_cache[k]

            for cat_id in cats:
                exists = conn.execute(text("""
                    SELECT 1 FROM dw.Fact_Zjawiska_Historyczne
                    WHERE LocationID=:loc AND CategoryID=:cat AND TimeKey=:tk AND SourceDatabase='LIVE_IMGW_OM'
                """), {"loc": loc_id, "cat": cat_id, "tk": tk}).fetchone()
                if exists:
                    continue
                conn.execute(text("""
                    INSERT INTO dw.Fact_Zjawiska_Historyczne
                        (LocationID, CategoryID, TimeKey, EventDate, EventTime, SourceDatabase, Description)
                    VALUES (:loc, :cat, :tk, :ed, :et, 'LIVE_IMGW_OM', :desc)
                """), {
                    "loc": loc_id, "cat": cat_id, "tk": tk,
                    "ed": dt.date(), "et": dt.time().replace(microsecond=0),
                    "desc": f"Weryfikacja live ({r[7] or 'OpenMeteo'}) WMO={r[3]} poryw={r[6] or r[4]}km/h",
                })
                inserted += 1

    print(f"  [verify_online] potwierdzone zjawiska live zapisane do DW: {inserted}")
    return inserted


def get_dw_verification_summary(engine) -> dict:
    """Statystyki zdarzen ground truth w dw.Fact_Zjawiska_Historyczne oraz dw.vw_ModelAccuracy."""
    with engine.begin() as conn:
        by_source = conn.execute(text("""
            SELECT SourceDatabase, COUNT(*) FROM dw.Fact_Zjawiska_Historyczne
            GROUP BY SourceDatabase
        """)).fetchall()
        by_cat = conn.execute(text("""
            SELECT k.CategoryName, COUNT(*) FROM dw.Fact_Zjawiska_Historyczne h
            JOIN dw.Dim_Kategorie_Zjawisk k ON h.CategoryID = k.CategoryID
            GROUP BY k.CategoryName
        """)).fetchall()
        acc_pairs = conn.execute(text(
            "SELECT COUNT(*) FROM dw.vw_ModelAccuracy WHERE ActualOccurrence = 1"
        )).scalar() or 0
    return {
        "total_events": sum(int(r[1]) for r in by_source),
        "by_source": {r[0]: int(r[1]) for r in by_source},
        "by_category": {r[0]: int(r[1]) for r in by_cat},
        "matched_predictions_1h": int(acc_pairs),
    }


if __name__ == "__main__":
    eng = get_engine()
    verify_online(eng)
    print(get_dw_verification_summary(eng))
