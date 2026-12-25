"""
fetch_openmeteo_history.py
==========================
Pobiera historyczne prognozy NWP z Open-Meteo Historical Forecast API
(https://historical-forecast-api.open-meteo.com/v1/forecast, models=best_match)
dla geograficznie zroznicowanych stacji z imgw_synop_labels.csv.

Porcja = jedna stacja x jeden miesiac (wieksze zapytania koncza sie timeoutem). Kazda porcja
trafia do cache'u na dysku, wiec przerwane pobieranie mozna po prostu uruchomic ponownie.
Czas jest w UTC (kolumna `time_utc`), tak jak w archiwum IMGW: z timezone=Europe/Warsaw to API
zwraca jeden staly offset dla calego okresu, co przesuwa cechy wzgledem etykiet o godzine.

Uzycie:
  python ml_training/fetch_openmeteo_history.py --year 2024 --max-stations 10
"""

from __future__ import annotations
import argparse
import calendar
import math
import os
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
MAX_ATTEMPTS = 5


def _haversine(la1: float, lo1: float, la2: float, lo2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(la1), math.radians(la2)
    a = math.sin(math.radians(la2 - la1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lo2 - lo1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def select_diverse_stations(labels: pd.DataFrame, max_stations: int) -> pd.DataFrame:
    """Zachlannie wybiera stacje o najwiekszej roznorodnosci geograficznej (farthest-first)."""
    ev_cols = ["thunderstorm", "heavy_rain", "hail", "hurricane_wind", "tornado"]
    grp = (labels.assign(events=labels[ev_cols].sum(axis=1))
           .dropna(subset=["latitude", "longitude"])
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


def _get_json(client: httpx.Client, params: dict) -> dict:
    """GET z ponawianiem; 4xx inne niz 429 to zle zapytanie, wiec bez ponawiania."""
    for attempt in range(MAX_ATTEMPTS):
        try:
            r = client.get(HIST_URL, params=params)
            r.raise_for_status()
            return r.json()
        except httpx.HTTPError as e:
            permanent = (isinstance(e, httpx.HTTPStatusError)
                         and e.response.status_code < 500 and e.response.status_code != 429)
            if permanent or attempt == MAX_ATTEMPTS - 1:
                raise
            time.sleep(2.0 * (2 ** attempt))
    raise AssertionError("nieosiagalne")


def fetch_station_month(client: httpx.Client, code: str, lat: float, lon: float,
                        year: int, month: int) -> tuple[pd.DataFrame, bool]:
    """Zwraca (dane, czy_z_cache)."""
    cache_file = CACHE_DIR / f"{code}_{year}-{month:02d}_utc.csv"
    if cache_file.exists():
        cached = pd.read_csv(cache_file, dtype={"station_code": str})
        if {"time_utc", *HOURLY_VARS} <= set(cached.columns):
            return cached, True

    data = _get_json(client, {
        "latitude": round(lat, 4), "longitude": round(lon, 4),
        "start_date": f"{year}-{month:02d}-01",
        "end_date": f"{year}-{month:02d}-{calendar.monthrange(year, month)[1]}",
        "models": "best_match", "hourly": ",".join(HOURLY_VARS), "timezone": "GMT",
    })
    df = pd.DataFrame(data["hourly"]).rename(columns={"time": "time_utc"})
    df["station_code"] = code
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = cache_file.with_suffix(".tmp")
    df.to_csv(tmp, index=False)
    os.replace(tmp, cache_file)   # przerwany zapis nie zostawia niepelnej porcji
    return df, False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2024)
    ap.add_argument("--max-stations", type=int, default=10)
    a = ap.parse_args()

    if not LABELS_CSV.exists():
        raise FileNotFoundError(f"Najpierw uruchom fetch_imgw_history.py (brak {LABELS_CSV})")

    labels = pd.read_csv(LABELS_CSV, dtype={"station_code": str})
    stations = select_diverse_stations(labels, a.max_stations)
    print(f"Wybrano {len(stations)} stacji: {', '.join(stations['station_name'].tolist())}")

    frames = []
    with httpx.Client(timeout=60.0) as client:
        for st in stations.itertuples(index=False):
            t0, downloaded = time.perf_counter(), 0
            for month in range(1, 13):
                df, cached = fetch_station_month(
                    client, st.station_code, float(st.latitude), float(st.longitude), a.year, month)
                frames.append(df)
                if not cached:
                    downloaded += 1
                    time.sleep(0.6)
            print(f"  {st.station_name}: pobrano {downloaded}, z cache {12 - downloaded} miesiecy "
                  f"({time.perf_counter() - t0:.1f}s)", flush=True)

    out = pd.concat(frames, ignore_index=True)
    out.to_csv(OUT_FEATURES, index=False)
    print(f"Zapisano cechy historyczne ({len(out)} wierszy) -> {OUT_FEATURES}")


if __name__ == "__main__":
    main()
