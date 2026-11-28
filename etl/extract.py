"""
extract.py
==========
Ekstrakcja danych z API pogodowych do dsa.stg_RawApiResponse / dw.Fact_Ostrzezenia_IMGW.

- Open-Meteo (`models=best_match`): zapytania batchowe (po 100 lokalizacji na request)
  z `current` + `hourly` (w tym poziomy 850/500 hPa i okno t-1h..t+3h).
- IMGW `/api/data/meteo`: ~788 stacji telemetrycznych (aktualizacja co 10 min, z lat/lon).
- IMGW `/api/data/warningsmeteo`: oficjalne aktywne ostrzezenia meteorologiczne.
- Masowy zapis surowych rekordow (`executemany`).
"""

from __future__ import annotations
import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import numpy as np
from sqlalchemy import text

from db import get_engine, CONFIG

GRID_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "grid_config.json"


def _batch_size() -> int:
    try:
        return max(10, min(int(json.loads(GRID_CONFIG_PATH.read_text(encoding="utf-8")).get("batch_size", 100)), 120))
    except Exception:
        return 100


def _grid(conn):
    rows = conn.execute(text(
        "SELECT LocationID, Latitude, Longitude FROM dw.Dim_Lokalizacja WHERE IsActive=1 ORDER BY LocationID"
    )).fetchall()
    return [(r[0], float(r[1]), float(r[2])) for r in rows]


def _get_with_retry(url: str, params: dict | None = None, timeout: float = 25.0,
                    max_retries: int | None = None):
    """Pobiera JSON przez HTTP GET z ponawianiem i wykladniczym backoffem."""
    retries = max_retries if max_retries is not None else int(CONFIG["open_meteo"].get("max_retries", 3))
    last_err = None
    for attempt in range(max(1, retries)):
        try:
            r = httpx.get(url, params=params, timeout=timeout)
            if r.status_code in (429, 500, 502, 503, 504):
                raise httpx.HTTPStatusError(f"HTTP {r.status_code}", request=r.request, response=r)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            last_err = e
            if attempt < retries - 1:
                time.sleep(0.8 * (2 ** attempt))
    raise last_err


def _slice_hourly(hourly: dict, ref_dt: datetime) -> tuple[dict, dict]:
    """Wycina z tablic `hourly` okno [t0-1h .. t0+3h] oraz buduje `current` z kroku t0."""
    times = hourly.get("time") or []
    if not times:
        return {}, {}
    i0 = min(range(len(times)), key=lambda i: abs(datetime.fromisoformat(times[i]) - ref_dt))
    start = max(0, i0 - 1)
    end = min(len(times), i0 + 4)
    cur = {k: vals[i0] for k, vals in hourly.items()
           if isinstance(vals, list) and i0 < len(vals)}
    cur["time"] = ref_dt.isoformat(timespec="minutes")
    sliced = {k: vals[start:end] for k, vals in hourly.items() if isinstance(vals, list)}
    return cur, sliced


def extract_openmeteo(engine, synthetic: bool = False, demo_storm: bool = False) -> int:
    om = CONFIG["open_meteo"]
    bsize = _batch_size()

    with engine.begin() as conn:
        grid = _grid(conn)

    raw_rows: list[dict] = []
    used_synth = synthetic
    if not used_synth:
        try:
            all_results = []
            for start in range(0, len(grid), bsize):
                chunk = grid[start:start + bsize]
                params = {
                    "latitude": ",".join(str(la) for _, la, _ in chunk),
                    "longitude": ",".join(str(lo) for _, _, lo in chunk),
                    "models": om.get("models", "best_match"),
                    "hourly": ",".join(om["hourly_params"]),
                    "past_hours": 1,
                    "forecast_hours": int(om.get("forecast_hours", 5)),
                    "timezone": om["timezone"],
                }
                data = _get_with_retry(om["forecast_url"], params=params, timeout=30.0)
                batch_res = data if isinstance(data, list) else [data]
                if len(batch_res) != len(chunk):
                    raise RuntimeError(f"Niezgodna liczba wynikow Open-Meteo: {len(batch_res)} != {len(chunk)}")
                all_results.extend(batch_res)
                if start + bsize < len(grid):
                    time.sleep(0.5)

            ref_now = datetime.now(ZoneInfo(om.get("timezone", "Europe/Warsaw"))).replace(tzinfo=None)
            for (_, lat, lon), res in zip(grid, all_results):
                hourly_full = res.get("hourly", {})
                cur, hr = _slice_hourly(hourly_full, ref_now)
                raw_rows.append({
                    "s": "OpenMeteo", "la": lat, "lo": lon,
                    "j": json.dumps({"current": cur, "hourly": hr}, ensure_ascii=False),
                })
        except Exception as e:
            print(f"  [extract] Open-Meteo niedostepne ({e}); przelaczam na tryb syntetyczny")
            used_synth = True
            raw_rows.clear()

    if used_synth:
        n_storm = min(18, len(grid))
        for i, (_, lat, lon) in enumerate(grid):
            strength = (1.0 - 0.75 * i / max(1, n_storm - 1)) if (demo_storm and i < n_storm) else None
            payload = _synthetic_bundle(strength)
            raw_rows.append({
                "s": "OpenMeteo", "la": lat, "lo": lon,
                "j": json.dumps(payload, ensure_ascii=False),
            })

    with engine.begin() as conn:
        sql_ins = text("""
            INSERT INTO dsa.stg_RawApiResponse (SourceAPI, Latitude, Longitude, RawJSON)
            VALUES (:s, :la, :lo, :j)
        """)
        for i in range(0, len(raw_rows), 100):
            conn.execute(sql_ins, raw_rows[i:i + 100])

    n = len(raw_rows)
    print(f"  [extract] Open-Meteo: zapisano {n} surowych rekordow "
          f"({'syntetyczne' if used_synth else f'API best_match, paczki po {bsize}'})")
    return n


def _synthetic_current(strength: float | None = None) -> dict:
    rng = np.random.default_rng()
    if strength is None:
        return {"time": datetime.now().isoformat(timespec="minutes"),
                "temperature_2m": round(float(rng.uniform(14, 26)), 1),
                "relative_humidity_2m": round(float(rng.uniform(40, 75)), 0),
                "pressure_msl": round(float(rng.uniform(1012, 1024)), 1),
                "wind_speed_10m": round(float(rng.uniform(5, 18)), 1),
                "wind_direction_10m": round(float(rng.uniform(0, 360)), 0),
                "wind_gusts_10m": round(float(rng.uniform(10, 30)), 1),
                "precipitation": round(float(rng.uniform(0, 1)), 1),
                "cape": round(float(rng.uniform(0, 600)), 0),
                "lifted_index": round(float(rng.uniform(0, 8)), 1),
                "convective_inhibition": round(float(rng.uniform(40, 150)), 0),
                "cloud_cover": round(float(rng.uniform(0, 60)), 0),
                "dew_point_2m": round(float(rng.uniform(6, 14)), 1),
                "weather_code": 1}

    s = max(0.0, min(1.0, strength))

    def mix(a, b):
        return a + (b - a) * s + float(rng.normal(0, abs(b - a) * 0.04))

    return {"time": datetime.now().isoformat(timespec="minutes"),
            "temperature_2m": round(mix(24, 28), 1),
            "relative_humidity_2m": round(mix(64, 86), 0),
            "pressure_msl": round(mix(1013, 1005), 1),
            "wind_speed_10m": round(mix(18, 28), 1),
            "wind_direction_10m": 210.0,
            "wind_gusts_10m": round(mix(38, 62), 1),
            "precipitation": round(mix(1.0, 7.0), 1),
            "cape": round(mix(900, 2100), 0),
            "lifted_index": round(mix(-0.5, -4.5), 1),
            "convective_inhibition": round(mix(70, 25), 0),
            "cloud_cover": round(mix(62, 90), 0),
            "dew_point_2m": round(mix(15, 20), 1),
            "weather_code": 95}


def _synthetic_bundle(strength: float | None = None) -> dict:
    cur = _synthetic_current(strength)
    base_dt = datetime.fromisoformat(cur["time"]).replace(minute=0, second=0, microsecond=0)
    offsets = [-1, 0, 1, 2, 3]
    times = [(base_dt + timedelta(hours=k)).strftime("%Y-%m-%dT%H:%M") for k in offsets]
    decay = {-1: 0.92, 0: 1.0, 1: 0.90, 2: 0.78, 3: 0.65}

    hourly = {"time": times}
    for k, v in cur.items():
        if k == "time":
            continue
        if k in ("cape", "precipitation", "wind_gusts_10m") and strength is not None:
            hourly[k] = [round(float(v) * decay[off], 2) for off in offsets]
        else:
            hourly[k] = [v for _ in offsets]

    ws500 = 65.0 if strength is not None else 32.0
    t850 = 15.0 if strength is not None else 8.0
    t500 = -13.0 if strength is not None else -16.0
    hourly["wind_speed_500hPa"] = [ws500] * len(offsets)
    hourly["wind_direction_500hPa"] = [250.0] * len(offsets)
    hourly["wind_speed_850hPa"] = [ws500 * 0.6] * len(offsets)
    hourly["wind_direction_850hPa"] = [230.0] * len(offsets)
    hourly["temperature_850hPa"] = [t850] * len(offsets)
    hourly["temperature_500hPa"] = [t500] * len(offsets)
    return {"current": cur, "hourly": hourly}


def extract_imgw_meteo(engine) -> int:
    """Ekstrakcja ~788 stacji telemetrycznych IMGW (co 10 min, ze wspolrzednymi lat/lon)."""
    url = CONFIG["imgw"]["meteo_url"]
    try:
        stations = _get_with_retry(url, timeout=25.0)
        if not isinstance(stations, list):
            print("  [extract] IMGW meteo: nieoczekiwany format odpowiedzi; pomijam")
            return 0
    except Exception as e:
        print(f"  [extract] IMGW meteo niedostepne ({e}); pomijam")
        return 0

    valid = []
    for st in stations:
        try:
            lat = float(st.get("lat"))
            lon = float(st.get("lon"))
            if 48.5 <= lat <= 55.5 and 13.5 <= lon <= 24.8:
                valid.append(st)
        except (TypeError, ValueError):
            continue

    if valid:
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO dsa.stg_RawApiResponse (SourceAPI, Latitude, Longitude, RawJSON)
                VALUES ('IMGW_Meteo_Batch', 52.0, 19.0, :j)
            """), {"j": json.dumps(valid, ensure_ascii=False)})
    print(f"  [extract] IMGW meteo: zapisano batch {len(valid)} stacji")
    return len(valid)


def _parse_imgw_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(str(s).strip(), fmt)
        except ValueError:
            continue
    return None


def extract_imgw_warnings(engine) -> int:
    """Pobiera aktywne oficjalne ostrzezenia meteorologiczne IMGW do dw.Fact_Ostrzezenia_IMGW."""
    url = CONFIG["imgw"]["warnings_url"]
    try:
        data = _get_with_retry(url, timeout=20.0)
    except Exception as e:
        print(f"  [extract] IMGW warnings niedostepne ({e}); pomijam")
        return 0

    items = data if isinstance(data, list) else []
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM dw.Fact_Ostrzezenia_IMGW"))
        n = 0
        for w in items:
            if not isinstance(w, dict):
                continue
            try:
                sev = int(w.get("stopien") or 0)
            except (TypeError, ValueError):
                sev = 0
            try:
                prob = int(w["prawdopodobienstwo"]) if w.get("prawdopodobienstwo") is not None else None
            except (TypeError, ValueError):
                prob = None
            teryt = w.get("teryt")
            teryt_json = json.dumps(teryt, ensure_ascii=False) if teryt is not None else None
            conn.execute(text("""
                INSERT INTO dw.Fact_Ostrzezenia_IMGW
                    (ExternalID, EventName, SeverityLevel, Probability_Pct, ValidFrom, ValidTo,
                     PublishedAt, Content, Office, TerytList)
                VALUES (:eid, :ev, :sev, :pr, :vf, :vt, :pub, :cnt, :off, :ter)
            """), {
                "eid": str(w.get("id") or "")[:64],
                "ev": str(w.get("nazwa_zdarzenia") or "Ostrzezenie")[:150],
                "sev": sev, "pr": prob,
                "vf": _parse_imgw_dt(w.get("obowiazuje_od")),
                "vt": _parse_imgw_dt(w.get("obowiazuje_do")),
                "pub": _parse_imgw_dt(w.get("opublikowano")),
                "cnt": str(w.get("tresc") or "")[:1000],
                "off": str(w.get("biuro") or "")[:150],
                "ter": teryt_json,
            })
            n += 1
    print(f"  [extract] IMGW ostrzezenia: aktywnych {n}")
    return n


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--demo-storm", action="store_true")
    a = ap.parse_args()
    eng = get_engine()
    extract_openmeteo(eng, synthetic=a.synthetic, demo_storm=a.demo_storm)
    if not (a.synthetic or a.demo_storm):
        extract_imgw_meteo(eng)
        extract_imgw_warnings(eng)
