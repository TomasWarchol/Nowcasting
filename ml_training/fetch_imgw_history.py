"""
fetch_imgw_history.py
=====================
Pobiera archiwa terminowe/synop z danepubliczne.imgw.pl (107 kolumn wg s_t_format.txt),
(czas w UTC) ekstrahuje obiektywne etykiety 5 zjawisk (thunderstorm, heavy_rain, hail, hurricane_wind, tornado)
i zapisuje do ml_training/real_data/imgw_synop_labels.csv.
Opcjonalnie (--load-dw) laduje wykryte zjawiska do dw.Fact_Zjawiska_Historyczne.

Uzycie:
  python ml_training/fetch_imgw_history.py --years 2024 --load-dw
"""

from __future__ import annotations
import argparse
import csv
import io
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pandas as pd
from sqlalchemy import text

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = Path(__file__).resolve().parent / "real_data"
OUT_CSV = OUT_DIR / "imgw_synop_labels.csv"
BASE_URL = "https://danepubliczne.imgw.pl/data/dane_pomiarowo_obserwacyjne/dane_meteorologiczne/terminowe/synop"
METEO_STATIONS_URL = "https://danepubliczne.imgw.pl/api/data/meteo"

IDX = {
    "NSP": 0, "POST": 1, "ROK": 2, "MC": 3, "DZ": 4, "GG": 5,
    "FWR": 25, "PORW": 27, "TEMP": 29, "WLGW": 37, "PPPM": 43,
    "APP": 46, "WO6G": 48, "ROPT": 50, "POGB": 52, "POGU": 53, "PORK": 73,
}


def _f(row: list[str], key: str) -> float | None:
    i = IDX[key]
    if i >= len(row):
        return None
    val = row[i].strip()
    if not val:
        return None
    try:
        return float(val)
    except ValueError:
        return None


def _i(row: list[str], key: str) -> int | None:
    v = _f(row, key)
    return int(v) if v is not None else None


def parse_synop_zip_bytes(content: bytes, station_coords: dict[str, tuple[float, float]] | None = None) -> list[dict]:
    """Parsuje archiwum ZIP jednej stacji IMGW terminowe/synop -> lista rekordow z etykietami."""
    rows_out: list[dict] = []
    coords_map = station_coords or {}
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        for name in zf.namelist():
            if not name.lower().endswith(".csv"):
                continue
            with zf.open(name) as f:
                rd = csv.reader(io.TextIOWrapper(f, encoding="cp1250", errors="replace"))
                for row in rd:
                    if len(row) < 55:
                        continue
                    code = row[IDX["NSP"]].strip()
                    st_name = row[IDX["POST"]].strip()
                    try:
                        dt = datetime(int(row[IDX["ROK"]]), int(row[IDX["MC"]]),
                                      int(row[IDX["DZ"]]), int(row[IDX["GG"]]))
                    except ValueError:
                        continue

                    pogb = _i(row, "POGB")
                    pogu = _i(row, "POGU")
                    ropt = _i(row, "ROPT")
                    wo6g = _f(row, "WO6G") or 0.0
                    porw = _f(row, "PORW") or 0.0
                    pork = _f(row, "PORK") or 0.0
                    max_gust_ms = max(porw, pork)

                    thunderstorm = int((pogb in (17, 29, 91, 92, 93, 94, 95, 96, 97, 98, 99))
                                       or (pogu == 9))
                    hail = int((pogb in (27, 89, 90, 96, 99)) or (ropt in (8, 9) and thunderstorm == 1))
                    heavy_rain = int((pogb in (65, 81, 82)) or (wo6g >= 15.0))
                    hurricane_wind = int(max_gust_ms >= 19.5)   # >= ~70 km/h
                    tornado = int(pogb == 19)

                    lat, lon = coords_map.get(code, (None, None))
                    rows_out.append({
                        "station_code": code,
                        "station_name": st_name,
                        "latitude": lat,
                        "longitude": lon,
                        "time": dt.strftime("%Y-%m-%dT%H:%M"),
                        "temp": _f(row, "TEMP"),
                        "humidity": _f(row, "WLGW"),
                        "pressure": _f(row, "PPPM"),
                        "wind_ms": _f(row, "FWR"),
                        "gust_ms": max_gust_ms,
                        "precip_6h": wo6g,
                        "pogb": pogb,
                        "heavy_rain": heavy_rain,
                        "hail": hail,
                        "thunderstorm": thunderstorm,
                        "hurricane_wind": hurricane_wind,
                        "tornado": tornado,
                    })
    return rows_out


def fetch_station_coords(client: httpx.Client | None = None) -> dict[str, tuple[float, float]]:
    try:
        c = client or httpx.Client(timeout=20.0)
        data = c.get(METEO_STATIONS_URL).json()
        out = {}
        for st in data:
            code = str(st.get("kod_stacji") or "").strip()
            try:
                out[code] = (float(st["lat"]), float(st["lon"]))
            except (KeyError, TypeError, ValueError):
                continue
        return out
    except Exception:
        return {}


def load_events_to_dw(df: pd.DataFrame) -> int:
    sys.path.insert(0, str(ROOT / "etl"))
    from db import get_engine, ensure_time_key, round_to_15min, to_local  # noqa: E402

    cat_cols = {1: "heavy_rain", 2: "hail", 3: "thunderstorm", 4: "hurricane_wind", 5: "tornado"}
    events = df[(df["heavy_rain"] == 1) | (df["hail"] == 1) | (df["thunderstorm"] == 1)
                | (df["hurricane_wind"] == 1) | (df["tornado"] == 1)]
    if events.empty:
        return 0

    eng = get_engine()
    tk_cache: dict = {}

    def get_tk(conn, dt: datetime) -> int:
        k = round_to_15min(dt)
        if k not in tk_cache:
            tk_cache[k] = ensure_time_key(conn, dt)
        return tk_cache[k]

    with eng.begin() as conn:
        years = sorted({int(str(t)[:4]) for t in events["time"]})
        for yr in years:
            # Granice roku w UTC (jak w archiwum), a nie w czasie lokalnym: SourceReportID = <stacja>_<czas UTC>
            conn.execute(text(
                "DELETE FROM dw.Fact_Zjawiska_Historyczne WHERE SourceDatabase = 'IMGW_SYNOP' "
                "AND SourceReportID LIKE '%[_]' + CAST(:yr AS VARCHAR(4)) + '-%'"
            ), {"yr": yr})

        locs = [(r[0], float(r[1]), float(r[2])) for r in conn.execute(text(
            "SELECT LocationID, Latitude, Longitude FROM dw.Dim_Lokalizacja WHERE IsActive=1"
        )).fetchall()]

        loc_cache: dict[str, int] = {}
        rows_to_insert: list[dict] = []
        for row in events.itertuples(index=False):
            if pd.isna(row.latitude) or pd.isna(row.longitude):
                continue
            sc = str(row.station_code)
            if sc not in loc_cache:
                loc_cache[sc] = min(
                    locs, key=lambda l: (l[1] - row.latitude) ** 2 + (l[2] - row.longitude) ** 2
                )[0]
            loc_id = loc_cache[sc]
            # Archiwum IMGW jest w UTC, a czas w hurtowni to lokalny Europe/Warsaw
            dt = to_local(datetime.fromisoformat(row.time).replace(tzinfo=timezone.utc))
            tk = get_tk(conn, dt)
            pogb_str = int(row.pogb) if not pd.isna(row.pogb) else None
            desc = f"Stacja {row.station_name}, POGB={pogb_str}, poryw={row.gust_ms}m/s, opad6h={row.precip_6h}mm"[:500]
            for cid, col in cat_cols.items():
                if getattr(row, col) == 1:
                    rows_to_insert.append({
                        "loc": loc_id, "cat": cid, "tk": tk,
                        "ed": dt.date(), "et": dt.time(),
                        "rid": f"{sc}_{row.time}"[:50],
                        "desc": desc,
                    })

        if rows_to_insert:
            sql_ins = text("""
                INSERT INTO dw.Fact_Zjawiska_Historyczne
                    (LocationID, CategoryID, TimeKey, EventDate, EventTime, SourceDatabase, SourceReportID, Description)
                VALUES (:loc, :cat, :tk, :ed, :et, 'IMGW_SYNOP', :rid, :desc)
            """)
            for i in range(0, len(rows_to_insert), 1000):
                conn.execute(sql_ins, rows_to_insert[i:i + 1000])

    return len(rows_to_insert)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", nargs="+", type=int, default=[2024])
    ap.add_argument("--max-stations", type=int, default=0, help="0 = wszystkie stacje")
    ap.add_argument("--load-dw", action="store_true")
    a = ap.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    all_rows: list[dict] = []

    with httpx.Client(timeout=25.0) as client:
        coords = fetch_station_coords(client)
        for yr in a.years:
            idx_url = f"{BASE_URL}/{yr}/"
            r = client.get(idx_url)
            r.raise_for_status()
            zips = re.findall(r'href="([^"]+\.zip)"', r.text)
            if a.max_stations > 0:
                zips = zips[:a.max_stations]
            for i, zname in enumerate(zips, start=1):
                try:
                    zr = client.get(f"{idx_url}{zname}")
                    zr.raise_for_status()
                    parsed = parse_synop_zip_bytes(zr.content, coords)
                    all_rows.extend(parsed)
                except Exception as e:
                    print(f"  [{yr} {i}/{len(zips)}] {zname} BLAD: {e}")
            print(f"  [IMGW {yr}] przetworzono {len(zips)} stacji, razem wierszy={len(all_rows)}")

    df = pd.DataFrame(all_rows)
    df.to_csv(OUT_CSV, index=False, encoding="utf-8")
    print(f"Zapisano {len(df)} obserwacji IMGW -> {OUT_CSV}")
    if not df.empty:
        for c in ("thunderstorm", "heavy_rain", "hail", "hurricane_wind", "tornado"):
            print(f"  {c:<15}: {int(df[c].sum())} zdarzen")
    if a.load_dw and not df.empty:
        n = load_events_to_dw(df)
        print(f"Zaladowano {n} zdarzen do dw.Fact_Zjawiska_Historyczne")


if __name__ == "__main__":
    main()
