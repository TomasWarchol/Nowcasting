"""
deploy_database.py
==================
Cross-platformowy (Linux / Docker / Windows) idempotentny deployer bazy Nowcasting.
Czeka na dostepnosc SQL Server, tworzy baze jesli brak, wykonuje kolejno skrypty
01..14 (dzielac po liniach `GO`) i zasila gesta siatke lokalizacji przez seed_dense_grid.
"""

from __future__ import annotations
import re
import sys
import time
from pathlib import Path

from sqlalchemy import text

ROOT = Path(__file__).resolve().parent.parent
DB_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "etl"))
from db import get_engine  # noqa: E402

SCRIPTS = [
    "01_create_schemas.sql",
    "02_create_dsa_tables.sql",
    "03_create_dw_dimensions.sql",
    "04_create_dw_facts.sql",
    "05_create_indexes.sql",
    "10_create_audit_tables.sql",
    "14_data_source.sql",
    "06_create_views.sql",
    "07_create_procedures.sql",
    "08_seed_dimensions.sql",
    "09_generate_dim_czas.sql",
    "11_extend_horizons.sql",
    "12_extend_realtime_schema.sql",
    "13_create_notifications_and_verification.sql",
]


def split_go_batches(sql_text: str) -> list[str]:
    """Dzieli skrypt T-SQL po liniach zawierajacych wylacznie `GO` (ignoruje puste batche)."""
    parts = re.split(r"(?im)^\s*GO\s*;?\s*$", sql_text)
    return [p.strip() for p in parts if p and p.strip()]


def wait_for_sql_server(timeout_sec: int = 90) -> None:
    """Czeka na gotowosc serwera SQL (baza master)."""
    t0 = time.time()
    last_err = None
    while time.time() - t0 < timeout_sec:
        try:
            eng = get_engine(database="master")
            with eng.connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except Exception as e:
            last_err = e
            time.sleep(2.0)
    raise RuntimeError(f"SQL Server nie odpowiedzial w ciagu {timeout_sec}s: {last_err}")


def main() -> None:
    print("== Wdrazanie bazy Nowcasting (Python deployer) ==")
    wait_for_sql_server(90)

    # Utworz baze Nowcasting jesli nie istnieje (wymaga autocommit)
    master_eng = get_engine(database="master", isolation_level="AUTOCOMMIT")
    with master_eng.connect() as conn:
        conn.execute(text("IF DB_ID('Nowcasting') IS NULL CREATE DATABASE Nowcasting;"))

    eng = get_engine(isolation_level="AUTOCOMMIT")
    for name in SCRIPTS:
        path = DB_DIR / name
        sql_text = path.read_text(encoding="utf-8")
        batches = split_go_batches(sql_text)
        print(f"  -> {name} ({len(batches)} batche)")
        with eng.connect() as conn:
            for b in batches:
                conn.exec_driver_sql(b)

    sys.path.insert(0, str(DB_DIR))
    import seed_dense_grid  # noqa: E402
    seed_dense_grid.main()
    print("== Baza Nowcasting gotowa ==")


if __name__ == "__main__":
    main()
