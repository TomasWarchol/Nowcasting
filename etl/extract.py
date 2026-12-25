"""
extract.py
==========
Ekstrakcja danych z API pogodowych do dsa.stg_RawApiResponse / dw.Fact_Ostrzezenia_IMGW.

- Open-Meteo (`models=best_match`): zapytania batchowe z oknem godzinowym dluzszym niz jeden
  cykl. Pelne odpowiedzi zostaja w dsa.stg_RawApiResponse i sluza kolejnym cyklom (takze innym
  procesom) jako cache, dopoki nie minie minimalny odstep wynikajacy z limitu API.
  Awaria API = cache nie starszy niz `cache_max_age_minutes` albo NwpUnavailableError;
  dane syntetyczne powstaja wylacznie na jawne --synthetic / --demo-storm.
- IMGW `/api/data/meteo`: ~788 stacji telemetrycznych (aktualizacja co 10 min, z lat/lon).
- IMGW `/api/data/warningsmeteo`: oficjalne aktywne ostrzezenia meteorologiczne.
- Masowy zapis surowych rekordow (`executemany`).
"""

from __future__ import annotations
import json
import math
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import numpy as np
from sqlalchemy import text

from db import CONFIG, LOCAL_TZ

GRID_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "grid_config.json"

FORECAST_STEPS = 3               # horyzonty +1h..+3h
DAILY_LIMIT_SHARE = 0.9          # czesc dobowego limitu Open-Meteo, ktora wolno zuzyc
# Bez tych zmiennych prognoza jest bezuzyteczna (pozostale moga byc puste)
REQUIRED_HOURLY = ("temperature_2m", "relative_humidity_2m", "pressure_msl", "wind_speed_10m")


class NwpUnavailableError(RuntimeError):
    """Brak uzytecznej prognozy Open-Meteo: API nie odpowiada, a cache jest za stary lub niepelny."""


@dataclass
class NwpBatch:
    """Prognoza dla jednego cyklu: kompletna siatka, okno [t0-1h .. t0+3h]."""
    t0: datetime          # chwila cyklu (UTC, ze strefa)
    data_source: str      # 'LIVE' | 'SYNTHETIC'
    cached: bool          # True = w tym cyklu nie pobrano nic z API
    items: list[dict]     # {response_id, location_id, lat, lon, window}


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


def _http_error_text(r: httpx.Response) -> str:
    """Kod HTTP + powod z JSON-a Open-Meteo (np. przekroczony limit dobowy)."""
    try:
        body = r.json()
        reason = body.get("reason") or body.get("message")   # Open-Meteo / IMGW
    except Exception:
        reason = None
    return f"HTTP {r.status_code}" + (f": {reason}" if reason else "")


def _get_with_retry(url: str, params: dict | None = None, timeout: float = 25.0,
                    max_retries: int | None = None):
    """Pobiera JSON przez HTTP GET z ponawianiem i wykladniczym backoffem.
    Bledy 4xx inne niz 429 sa trwale (zle zapytanie), wiec nie sa ponawiane."""
    retries = max(1, max_retries if max_retries is not None
                  else int(CONFIG["open_meteo"].get("max_retries", 3)))
    for attempt in range(retries):
        try:
            r = httpx.get(url, params=params, timeout=timeout)
            if r.is_error:
                raise httpx.HTTPStatusError(_http_error_text(r), request=r.request, response=r)
            return r.json()
        except Exception as e:
            permanent = (isinstance(e, httpx.HTTPStatusError)
                         and e.response.status_code < 500 and e.response.status_code != 429)
            if permanent or attempt == retries - 1:
                raise
            time.sleep(0.8 * (2 ** attempt))


def nwp_window(payload: dict, t0: datetime) -> dict | None:
    """Z pelnej odpowiedzi Open-Meteo wycina dla kazdej zmiennej [t0-1h, t0, t0+1h, t0+2h, t0+3h].
    Zwraca None, gdy odpowiedz nie pokrywa t0..t0+3h. Czasy w odpowiedzi maja STALY offset
    `utc_offset_seconds` (bez zmiany czasu wewnatrz okna), dlatego t0 przeliczamy do tego offsetu."""
    hourly, offset = payload.get("hourly"), payload.get("utc_offset_seconds")
    if not isinstance(hourly, dict) or offset is None or not hourly.get("time"):
        return None
    ref = t0.astimezone(timezone.utc).replace(tzinfo=None) + timedelta(seconds=int(offset))
    times = [datetime.fromisoformat(t) for t in hourly["time"]]
    i0 = min(range(len(times)), key=lambda i: abs(times[i] - ref))
    if abs(times[i0] - ref) > timedelta(minutes=30) or i0 + FORECAST_STEPS >= len(times):
        return None
    window = {k: ([v[i0 - 1] if i0 > 0 else None] + v[i0:i0 + FORECAST_STEPS + 1])
              for k, v in hourly.items()
              if k != "time" and isinstance(v, list) and len(v) == len(times)}
    if any(x is None for k in REQUIRED_HOURLY for x in window.get(k, [None, None])[1:]):
        return None
    return window


def fetch_interval_minutes(n_locations: int) -> float:
    """Minimalny odstep miedzy pobraniami tej samej lokalizacji.
    Waga zapytania w Open-Meteo = max(1, liczba_zmiennych/10) * liczba_lokalizacji."""
    om = CONFIG["open_meteo"]
    weight = max(1.0, len(om["hourly_params"]) / 10.0) * max(1, n_locations)
    minimum = float(om.get("min_fetch_interval_minutes", 60))
    limit = float(om.get("free_daily_limit") or 0)
    if limit <= 0:      # 0 = brak limitu (plan komercyjny)
        return minimum
    return max(minimum, 24 * 60 * weight / (DAILY_LIMIT_SHARE * limit))


def _cache_max_age_minutes(interval: float) -> float:
    """Limit wieku cache'u; nie krotszy niz odstep pobran, bo inaczej cykle pomiedzy
    pobraniami nie mialyby zadnej prognozy."""
    return max(float(CONFIG["open_meteo"].get("cache_max_age_minutes", 180)), interval)


def _forecast_hours(max_age_min: float) -> int:
    """Okno prognozy: co najmniej t0+3h dla najstarszego dopuszczalnego cache'u."""
    needed = math.ceil(max_age_min / 60.0) + FORECAST_STEPS + 2
    return max(int(CONFIG["open_meteo"].get("forecast_hours", 12)), needed)


def _coord_key(lat, lon) -> tuple[float, float]:
    return round(float(lat), 5), round(float(lon), 5)


def _load_cached_nwp(conn, t0: datetime, max_age_min: float) -> dict:
    """Najnowsza realna odpowiedz dla kazdych wspolrzednych: {(lat, lon): (id, wiek_min, okno)}.
    Wiek liczy SQL Server (RequestTimestamp = SYSDATETIME()). Wiersze sprzed wprowadzenia
    cache'u nie maja utc_offset_seconds, wiec nwp_window je odrzuca."""
    rows = conn.execute(text("""
        WITH newest AS (
            SELECT ResponseID, DATEDIFF(SECOND, RequestTimestamp, SYSDATETIME()) / 60.0 AS AgeMin,
                   ROW_NUMBER() OVER (PARTITION BY Latitude, Longitude ORDER BY ResponseID DESC) AS rn
            FROM dsa.stg_RawApiResponse
            WHERE SourceAPI = 'OpenMeteo'
              AND RequestTimestamp >= DATEADD(MINUTE, -CAST(:age AS INT), SYSDATETIME())
        )
        SELECT r.ResponseID, r.Latitude, r.Longitude, n.AgeMin, r.RawJSON
        FROM newest n JOIN dsa.stg_RawApiResponse r ON r.ResponseID = n.ResponseID
        WHERE n.rn = 1
    """), {"age": int(max_age_min)}).fetchall()
    out = {}
    for rid, lat, lon, age, raw in rows:
        window = nwp_window(json.loads(raw), t0)
        if window is not None:
            out[_coord_key(lat, lon)] = (int(rid), float(age), window)
    return out


def _insert_raw(conn, source: str, rows: list[tuple[float, float, dict]]) -> list[int]:
    """Zapisuje surowe odpowiedzi; zwraca ResponseID w kolejnosci `rows`."""
    first = conn.execute(text("SELECT ISNULL(MAX(ResponseID), 0) FROM dsa.stg_RawApiResponse")).scalar()
    sql_ins = text("""
        INSERT INTO dsa.stg_RawApiResponse (SourceAPI, Latitude, Longitude, RawJSON)
        VALUES (:s, :la, :lo, :j)
    """)
    params = [{"s": source, "la": la, "lo": lo, "j": json.dumps(res, ensure_ascii=False)}
              for la, lo, res in rows]
    for i in range(0, len(params), 100):
        conn.execute(sql_ins, params[i:i + 100])
    ids = {_coord_key(la, lo): int(rid) for rid, la, lo in conn.execute(text("""
        SELECT ResponseID, Latitude, Longitude FROM dsa.stg_RawApiResponse
        WHERE ResponseID > :first AND SourceAPI = :s
    """), {"first": first, "s": source})}
    return [ids[_coord_key(la, lo)] for la, lo, _ in rows]


def _fetch_openmeteo(points: list, forecast_hours: int) -> tuple[list, Exception | None]:
    """Pobiera prognozy paczkami. Zwraca udane wyniki oraz blad, ktory przerwal pobieranie
    (udane paczki i tak zuzyly limit, wiec warto je zapisac)."""
    om = CONFIG["open_meteo"]
    bsize = _batch_size()
    out: list[tuple[float, float, dict]] = []
    try:
        for start in range(0, len(points), bsize):
            chunk = points[start:start + bsize]
            data = _get_with_retry(om["forecast_url"], params={
                "latitude": ",".join(str(la) for _, la, _ in chunk),
                "longitude": ",".join(str(lo) for _, _, lo in chunk),
                "models": om.get("models", "best_match"),
                "hourly": ",".join(om["hourly_params"]),
                "past_hours": 1,
                "forecast_hours": forecast_hours,
                "timezone": om["timezone"],
            }, timeout=30.0)
            results = data if isinstance(data, list) else [data]
            if len(results) != len(chunk) or not all(isinstance(r, dict) and r.get("hourly") for r in results):
                raise RuntimeError(f"nieoczekiwana odpowiedz ({len(results)} wynikow dla {len(chunk)} lokalizacji)")
            out.extend((la, lo, res) for (_, la, lo), res in zip(chunk, results))
            if start + bsize < len(points):
                time.sleep(0.5)
    except Exception as e:
        return out, e
    return out, None


def extract_openmeteo(engine, synthetic: bool = False, demo_storm: bool = False,
                      t0: datetime | None = None) -> NwpBatch:
    """Prognoza NWP dla calej aktywnej siatki. Rzuca NwpUnavailableError zamiast zmyslac dane."""
    t0 = t0 or datetime.now(timezone.utc)
    with engine.begin() as conn:
        grid = _grid(conn)
    if not grid:
        raise RuntimeError("Brak aktywnych lokalizacji w dw.Dim_Lokalizacja (uruchom database/deploy_database.py)")
    if synthetic or demo_storm:
        return _synthetic_batch(engine, grid, demo_storm, t0)

    interval = fetch_interval_minutes(len(grid))
    max_age = _cache_max_age_minutes(interval)
    with engine.begin() as conn:
        cache = _load_cached_nwp(conn, t0, max_age)

    def key(point):
        return _coord_key(point[1], point[2])

    # Do pobrania: lokalizacje bez uzytecznej prognozy (np. nowe w siatce) i te po terminie
    due = [g for g in grid if key(g) not in cache or cache[key(g)][1] >= interval]
    fetched, error = _fetch_openmeteo(due, _forecast_hours(max_age)) if due else ([], None)
    if fetched:
        with engine.begin() as conn:
            ids = _insert_raw(conn, "OpenMeteo", fetched)
        for rid, (la, lo, res) in zip(ids, fetched):
            window = nwp_window(res, t0)
            if window is not None:
                cache[_coord_key(la, lo)] = (rid, 0.0, window)

    have = [g for g in grid if key(g) in cache]
    if len(have) < len(grid):
        raise NwpUnavailableError(
            f"Brak uzytecznej prognozy Open-Meteo dla {len(grid) - len(have)} z {len(grid)} lokalizacji "
            f"(API: {error or 'odpowiedz nie pokrywa t0..t0+3h'}; cache do {max_age:.0f} min)")

    items = [{"response_id": cache[key(g)][0], "location_id": g[0], "lat": g[1], "lon": g[2],
              "window": cache[key(g)][2]} for g in grid]
    oldest = max(cache[key(g)][1] for g in grid)
    if error:
        print(f"  [extract] Open-Meteo niedostepne ({error}); uzywam prognozy z cache'u ({oldest:.0f} min)")
    else:
        print(f"  [extract] Open-Meteo: pobrano {len(fetched)}, z cache'u {len(grid) - len(fetched)} lokalizacji "
              f"(najstarsza prognoza {oldest:.0f} min, odstep pobran {interval:.0f} min)")
    return NwpBatch(t0=t0, data_source="LIVE", cached=not fetched, items=items)


def _synthetic_batch(engine, grid: list, demo_storm: bool, t0: datetime) -> NwpBatch:
    n_storm = min(18, len(grid))
    rows = []
    for i, (_, lat, lon) in enumerate(grid):
        strength = (1.0 - 0.75 * i / max(1, n_storm - 1)) if (demo_storm and i < n_storm) else None
        rows.append((lat, lon, _synthetic_bundle(t0, strength)))
    with engine.begin() as conn:
        ids = _insert_raw(conn, "Synthetic", rows)
    print(f"  [extract] dane SYNTETYCZNE: zapisano {len(rows)} rekordow (tryb demo, nie Open-Meteo)")
    return NwpBatch(t0=t0, data_source="SYNTHETIC", cached=False, items=[
        {"response_id": rid, "location_id": g[0], "lat": g[1], "lon": g[2], "window": nwp_window(res, t0)}
        for rid, g, (_, _, res) in zip(ids, grid, rows)])


def _synthetic_current(strength: float | None = None) -> dict:
    rng = np.random.default_rng()
    if strength is None:
        return {"temperature_2m": round(float(rng.uniform(14, 26)), 1),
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

    return {"temperature_2m": round(mix(24, 28), 1),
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


def _synthetic_bundle(t0: datetime, strength: float | None = None) -> dict:
    """Pakiet w formacie odpowiedzi Open-Meteo; krok 0 to pelna godzina najblizsza t0."""
    cur = _synthetic_current(strength)
    local = t0.astimezone(LOCAL_TZ)
    base_dt = (local.replace(tzinfo=None) + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
    offsets = [-1, 0, 1, 2, 3]
    times = [(base_dt + timedelta(hours=k)).strftime("%Y-%m-%dT%H:%M") for k in offsets]
    decay = {-1: 0.92, 0: 1.0, 1: 0.90, 2: 0.78, 3: 0.65}

    hourly = {"time": times}
    for k, v in cur.items():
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
    return {"utc_offset_seconds": int(local.utcoffset().total_seconds()), "hourly": hourly}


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
        except (AttributeError, TypeError, ValueError):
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

    # Pusta lista = brak ostrzezen; cokolwiek innego nie moze skasowac dotychczasowych
    items = [w for w in data if isinstance(w, dict)] if isinstance(data, list) else []
    if not isinstance(data, list) or (data and not any("nazwa_zdarzenia" in w for w in items)):
        print("  [extract] IMGW ostrzezenia: nieoczekiwany format odpowiedzi; zostaja dotychczasowe")
        return 0

    with engine.begin() as conn:
        conn.execute(text("DELETE FROM dw.Fact_Ostrzezenia_IMGW"))
        # Slad udanego pobrania (takze przy pustej liscie) - dashboard czyta stad swiezosc
        conn.execute(text("""
            INSERT INTO dsa.stg_RawApiResponse
                (SourceAPI, Latitude, Longitude, RawJSON, IsProcessed, ProcessedTimestamp)
            VALUES ('IMGW_Warnings', 52.0, 19.0, :j, 1, SYSDATETIME())
        """), {"j": json.dumps(data, ensure_ascii=False)})
        n = 0
        for w in items:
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
