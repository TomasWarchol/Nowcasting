"""
fetch_openmeteo_history.py
==========================
Pobiera historyczne prognozy NWP z Open-Meteo Historical Forecast API
(https://historical-forecast-api.open-meteo.com/v1/forecast, models=best_match)
w kwartalnych paczkach po 5 geograficznie zroznicowanych stacji z imgw_synop_labels.csv.
Obsluguje wznawialny cache na dysku oraz retry z backoffem.

Uzycie:
  python ml_training/fetch_openmeteo_history.py --year 2024 --max-stations 10
"""

from __future__ import annotations
import argparse
import math
import time
from pathlib import Path

import httpx
import pandas as pd

REAL_DIR = Path(__file__).resolve().parent / "real_data"
LABELS_CSV = REAL_DIR / "imgw_synop_labels.csv"
CACHE_DIR = REAL_DIR / "om_cache"
OUT_FEATURES = REAL_DIR / "openmeteo_history.csv"

HIST_URL = "https://historical-forecast-api.open-meteo.com/v1/forecast"
HOURLY_VARS = [
    "temperature_2m", "relative_humidity_2m", "dew_point_2m", "pressure_msl",
    "wind_speed_10m", "wind_direction_10m", "wind_gusts_10m", "precipitation",
    "cape", "lifted_index", "convective_inhibition", "cloud_cover",
    "wind_speed_500hPa", "wind_direction_500hPa",
    "temperature_850hPa", "temperature_500hPa",
]


def _haversine(la1: float, lo1: float, la2: float, lo2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(la1), math.radians(la2)
    a = math.sin(math.radians(la2 - la1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lo2 - lo1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def select_diverse_stations(labels: pd.DataFrame, max_stations: int) -> pd.DataFrame:
    """Zachlannie wybiera stacje o najwiekszej roznorodnosci geograficznej (farthest-first)."""
    ev_cols = ["thunderstorm", "heavy_rain", "hail", "hurricane_wind", "tornado"]
    labels["events"] = labels[ev_cols].sum(axis=1)
    grp = (labels.dropna(subset=["latitude", "longitude"])
           .groupby(["station_code", "station_name", "latitude", "longitude"], as_index=False)["events"]
           .sum()
           .sort_values("events", ascending=False)
           .reset_index(drop=True))
    if max_stations <= 0 or len(grp) <= max_stations:
        return grp

    chosen = [0]
    while len(chosen) < max_stations:
        best_idx, best_min_d = -1, -1.0
        for i in range(len(grp)):
            if i in chosen:
                continue
            la, lo = float(grp.loc[i, "latitude"]), float(grp.loc[i, "longitude"])
            min_d = min(_haversine(la, lo, float(grp.loc[c, "latitude"]), float(grp.loc[c, "longitude"]))
                        for c in chosen)
            if min_d > best_min_d:
                best_min_d = min_d
                best_idx = i
        if best_idx < 0:
            break
        chosen.append(best_idx)
    return grp.iloc[chosen].reset_index(drop=True)


def fetch_batch_quarter(client: httpx.Client, batch_df: pd.DataFrame,
                        start_date: str, end_date: str, batch_id: int, q_name: str) -> pd.DataFrame:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE_DIR / f"batch{batch_id}_{q_name}_{len(batch_df)}st.csv"
    if cache_file.exists():
        return pd.read_csv(cache_file)

    lats = ",".join(str(round(float(x), 4)) for x in batch_df["latitude"])
    lons = ",".join(str(round(float(x), 4)) for x in batch_df["longitude"])
    codes = [str(x) for x in batch_df["station_code"]]

    last_err = None
    data = None
    for attempt in range(3):
        try:
            r = client.get(HIST_URL, params={
                "latitude": lats, "longitude": lons,
                "start_date": start_date, "end_date": end_date,
                "models": "best_match",
                "hourly": ",".join(HOURLY_VARS),
                "timezone": "Europe/Warsaw",
            }, timeout=90.0)
            if r.status_code in (429, 500, 502, 503, 504):
                raise httpx.HTTPStatusError(f"HTTP {r.status_code}", request=r.request, response=r)
            r.raise_for_status()
            data = r.json()
            break
        except Exception as e:
            last_err = e
            time.sleep(2.0 * (2 ** attempt))
    if data is None:
        raise last_err

    items = data if isinstance(data, list) else [data]
    frames = []
    for code, item in zip(codes, items):
        df = pd.DataFrame(item.get("hourly", {}))
        df["station_code"] = code
        frames.append(df)
    out = pd.concat(frames, ignore_index=True)
    out.to_csv(cache_file, index=False)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2024)
    ap.add_argument("--max-stations", type=int, default=10)
    ap.add_argument("--batch-size", type=int, default=5)
    a = ap.parse_args()

    if not LABELS_CSV.exists():
        raise FileNotFoundError(f"Najpierw uruchom fetch_imgw_history.py (brak {LABELS_CSV})")

    labels = pd.read_csv(LABELS_CSV)
    stations = select_diverse_stations(labels, a.max_stations)
    print(f"Wybrano {len(stations)} stacji: {', '.join(stations['station_name'].tolist())}")

    quarters = [
        ("Q1", f"{a.year}-01-01", f"{a.year}-03-31"),
        ("Q2", f"{a.year}-04-01", f"{a.year}-06-30"),
        ("Q3", f"{a.year}-07-01", f"{a.year}-09-30"),
        ("Q4", f"{a.year}-10-01", f"{a.year}-12-31"),
    ]

    frames = []
    with httpx.Client(timeout=90.0) as client:
        for b_idx, start in enumerate(range(0, len(stations), a.batch_size), start=1):
            sub = stations.iloc[start:start + a.batch_size]
            for q_name, s_dt, e_dt in quarters:
                t0 = time.perf_counter()
                df = fetch_batch_quarter(client, sub, s_dt, e_dt, b_idx, q_name)
                frames.append(df)
                print(f"  [batch {b_idx} {q_name}] {len(sub)} stacji -> {len(df)} wierszy ({time.perf_counter()-t0:.1f}s)")
                time.sleep(0.6)

    if frames:
        out = pd.concat(frames, ignore_index=True)
        out.to_csv(OUT_FEATURES, index=False)
        print(f"Zapisano cechy historyczne ({len(out)} wierszy) -> {OUT_FEATURES}")


if __name__ == "__main__":
    main()
