"""
import_eswd.py
==============
Importer eksportu CSV z European Severe Weather Database (ESWD, eswd.eu)
do ml_training/real_data/eswd_events.csv oraz opcjonalnie do dw.Fact_Zjawiska_Historyczne.

Uzycie:
  python ml_training/import_eswd.py --csv sciezka/do/eswd_export.csv [--load-dw]
"""

from __future__ import annotations
import argparse
import csv
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from sqlalchemy import text

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = Path(__file__).resolve().parent / "real_data"
OUT_CSV = OUT_DIR / "eswd_events.csv"

ESWD_TO_CATEGORY = {
    "HAIL": 2,
    "TORNADO": 5,
    "GUST": 4,
    "WIND": 4,
    "SEVERE_WIND": 4,
    "PRECIP": 1,
    "HEAVY_RAIN": 1,
    "RAIN": 1,
    "LIGHTNING": 3,
    "FUNNEL": 5,
}
VALID_QC = {"QC0+", "QC1", "QC2"}


def parse_eswd_csv(csv_path: Path) -> pd.DataFrame:
    rows = []
    with csv_path.open("r", encoding="utf-8-sig", errors="replace") as f:
        sample = f.read(2048)
        f.seek(0)
        delim = ";" if sample.count(";") > sample.count(",") else ","
        reader = csv.DictReader(f, delimiter=delim)
        for r in reader:
            norm = {k.strip().upper(): (v.strip() if isinstance(v, str) else v) for k, v in r.items() if k}
            qc = (norm.get("QC_LEVEL") or norm.get("QC") or "QC1").upper()
            if qc not in VALID_QC:
                continue
            ev_raw = (norm.get("EVENT_TYPE") or norm.get("PHENOMENON") or norm.get("TYPE") or "").upper()
            cat_id = None
            for k, cid in ESWD_TO_CATEGORY.items():
                if k in ev_raw:
                    cat_id = cid
                    break
            if cat_id is None:
                continue
            try:
                lat = float(norm.get("LATITUDE") or norm.get("LAT"))
                lon = float(norm.get("LONGITUDE") or norm.get("LON"))
            except (TypeError, ValueError):
                continue
            ts_str = norm.get("TIME_EVENT") or norm.get("DATE_TIME") or norm.get("DATE") or ""
            dt = None
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
                try:
                    dt = datetime.strptime(ts_str[:19], fmt)
                    break
                except ValueError:
                    continue
            if dt is None:
                continue
            rows.append({
                "event_time": dt.isoformat(),
                "latitude": lat,
                "longitude": lon,
                "category_id": cat_id,
                "qc_level": qc,
                "source_id": (norm.get("ID") or norm.get("REPORT_ID") or "")[:50],
                "info": (norm.get("PLACE") or norm.get("INFO") or "")[:300],
            })
    return pd.DataFrame(rows).drop_duplicates(subset=["event_time", "latitude", "longitude", "category_id"])


def load_into_dw(df: pd.DataFrame) -> int:
    sys.path.insert(0, str(ROOT / "etl"))
    from db import get_engine, ensure_time_key, to_local  # noqa: E402

    eng = get_engine()
    loaded = 0
    with eng.begin() as conn:
        locs = [(r[0], float(r[1]), float(r[2])) for r in conn.execute(text(
            "SELECT LocationID, Latitude, Longitude FROM dw.Dim_Lokalizacja WHERE IsActive=1"
        )).fetchall()]
        for _, row in df.iterrows():
            # ESWD podaje czas w UTC, a czas w hurtowni to lokalny Europe/Warsaw
            dt = to_local(datetime.fromisoformat(row["event_time"]).replace(tzinfo=timezone.utc))
            loc_id = min(locs, key=lambda l: (l[1] - row["latitude"]) ** 2 + (l[2] - row["longitude"]) ** 2)[0]
            tk = ensure_time_key(conn, dt)
            params = {
                "loc": loc_id, "cat": int(row["category_id"]), "tk": tk,
                "ed": dt.date(), "et": dt.time().replace(microsecond=0),
                "rid": row["source_id"], "desc": row["info"],
            }
            # Ponowny import zastepuje zdarzenie o tym samym numerze raportu (takze zapisane dawniej
            # w UTC); bez numeru porownujemy miejsce, kategorie i czas
            same = ("SourceReportID = :rid" if row["source_id"]
                    else "LocationID = :loc AND EventDate = :ed AND EventTime = :et")
            conn.execute(text(f"""
                DELETE FROM dw.Fact_Zjawiska_Historyczne
                WHERE SourceDatabase = 'ESWD' AND CategoryID = :cat AND {same}
            """), params)
            conn.execute(text("""
                INSERT INTO dw.Fact_Zjawiska_Historyczne
                    (LocationID, CategoryID, TimeKey, EventDate, EventTime, SourceDatabase, SourceReportID, Description)
                VALUES (:loc, :cat, :tk, :ed, :et, 'ESWD', :rid, :desc)
            """), params)
            loaded += 1
    return loaded


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True, type=Path, help="Sciezka do pliku CSV z ESWD")
    ap.add_argument("--load-dw", action="store_true", help="Zaladuj zdarzenia do dw.Fact_Zjawiska_Historyczne")
    a = ap.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    df = parse_eswd_csv(a.csv)
    df.to_csv(OUT_CSV, index=False, encoding="utf-8")
    print(f"Zapisano {len(df)} zdarzen ESWD -> {OUT_CSV}")
    if a.load_dw and not df.empty:
        n = load_into_dw(df)
        print(f"Zaladowano {n} zdarzen do dw.Fact_Zjawiska_Historyczne")


if __name__ == "__main__":
    main()
