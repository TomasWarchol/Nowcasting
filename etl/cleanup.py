"""cleanup.py — czyszczenie staging area (retencja 24h) przez sp_CleanupDSA."""
from __future__ import annotations
from sqlalchemy import text


def cleanup(engine, retention_hours: int = 24):
    with engine.begin() as conn:
        conn.execute(text("EXEC dsa.sp_CleanupDSA :h"), {"h": retention_hours})
    print(f"  [cleanup] staging wyczyszczony (retencja {retention_hours}h)")
