"""
transform.py
============
Transformacja: surowy JSON (Open-Meteo + IMGW meteo) -> stg_ParsedMeasurements -> stg_MLInputVectors.
Wersja zoptymalizowana pod kilkaset punktow siatki (masowe executemany + wstepny parsing IMGW).
"""

from __future__ import annotations
import json
import math
from datetime import datetime, timedelta, timezone

from sqlalchemy import text, bindparam

from db import CONFIG, to_local

HORIZONS = ["+0h", "+1h", "+2h", "+3h"]


def _fnum(d, key):
    v = d.get(key)
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _valid(v, lo, hi):
    return v if (v is not None and lo <= v <= hi) else None


def _normalize_cin(raw_cin) -> float | None:
    """Open-Meteo zwraca CIN jako liczbe >= 0 lub <= 0; model oczekuje skali [-300, 0]."""
    if raw_cin is None:
        return None
    try:
        val = abs(float(raw_cin))
    except (TypeError, ValueError):
        return None
    return round(-min(val, 300.0), 2)


def _calc_wind_shear_0_6km_ms(ws10_kmh, wd10_deg, ws500_kmh, wd500_deg) -> float | None:
    """Wektorowy uskok wiatru 0-6 km (m/s) pomiedzy 10 m a 500 hPa."""
    if None in (ws10_kmh, wd10_deg, ws500_kmh, wd500_deg):
        return None
    ws10 = float(ws10_kmh) / 3.6
    ws500 = float(ws500_kmh) / 3.6
    r10 = math.radians(float(wd10_deg))
    r500 = math.radians(float(wd500_deg))
    u10, v10 = -ws10 * math.sin(r10), -ws10 * math.cos(r10)
    u500, v500 = -ws500 * math.sin(r500), -ws500 * math.cos(r500)
    return round(math.hypot(u500 - u10, v500 - v10), 2)


def _calc_lapse_rate_850_500(t850, t500) -> float | None:
    if t850 is None or t500 is None:
        return None
    return round(float(t850) - float(t500), 2)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


# Pola stacji IMGW uzywane w systemie; kazde ma obok pole `<nazwa>_data` z czasem pomiaru (UTC)
IMGW_FIELDS = ("opad_10min", "wiatr_poryw_10min", "wiatr_predkosc_maksymalna",
               "temperatura_powietrza", "wilgotnosc_wzgledna")


def _drop_stale_values(st: dict, t0: datetime, max_age_min: float) -> dict:
    """Usuwa pomiary starsze niz max_age_min: API zwraca ostatnia znana wartosc takze dla czujnikow,
    ktore milcza od godzin albo miesiecy (stary poryw wygladalby jak biezacy)."""
    ref = t0.astimezone(timezone.utc).replace(tzinfo=None)
    out = dict(st)
    for k in IMGW_FIELDS:
        ts = st.get(f"{k}_data")
        if st.get(k) is None or ts is None:
            continue
        try:
            age = ref - datetime.fromisoformat(str(ts))
        except ValueError:
            age = None
        if age is None or not timedelta(minutes=-15) <= age <= timedelta(minutes=max_age_min):
            out[k] = None
    return out


def _prepare_imgw_index(imgw_stations: list[dict], t0: datetime | None = None,
                        max_age_min: float = 60.0) -> list[tuple[float, float, dict]]:
    out = []
    for st in imgw_stations or []:
        try:
            lat, lon = float(st["lat"]), float(st["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        out.append((lat, lon, _drop_stale_values(st, t0, max_age_min) if t0 else st))
    return out


def _match_imgw_meteo(lat: float, lon: float, imgw_stations: list,
                      max_km: float = 30.0) -> dict | None:
    """Dopasowuje najblizsze stacje IMGW w promieniu max_km.
    Przyjmuje zarowno surowa liste dictow (testy) jak i wstepnie sparsowany indeks."""
    if not imgw_stations:
        return None
    if isinstance(imgw_stations[0], dict):
        indexed = _prepare_imgw_index(imgw_stations)
    else:
        indexed = imgw_stations

    # Szybkie filtrowanie prostokatem ~0.35 deg przed Haversine
    dlat_lim = max_km / 111.0 + 0.05
    dlon_lim = max_km / 65.0 + 0.05
    nearby = []
    for sla, slo, st in indexed:
        if abs(sla - lat) > dlat_lim or abs(slo - lon) > dlon_lim:
            continue
        dist = _haversine_km(lat, lon, sla, slo)
        if dist <= max_km:
            nearby.append((dist, st))
    if not nearby:
        return None
    nearby.sort(key=lambda x: x[0])

    def pick(keys):
        for dist, st in nearby:
            for k in keys:
                val = _fnum(st, k)
                if val is not None:
                    return val, st.get("nazwa_stacji"), round(dist, 1)
        return None, None, None

    precip10, p_name, p_dist = pick(("opad_10min",))
    gust_ms, g_name, g_dist = pick(("wiatr_poryw_10min", "wiatr_predkosc_maksymalna"))
    temp, t_name, t_dist = pick(("temperatura_powietrza",))
    hum, _, _ = pick(("wilgotnosc_wzgledna",))

    if all(v is None for v in (precip10, gust_ms, temp, hum)):
        return None

    station_name = t_name or g_name or p_name or nearby[0][1].get("nazwa_stacji")
    dist_km = t_dist or g_dist or p_dist or round(nearby[0][0], 1)
    return {
        "station_name": station_name,
        "distance_km": dist_km,
        "opad_10min": precip10,
        "wiatr_poryw_kmh": round(gust_ms * 3.6, 2) if gust_ms is not None else None,
        "temperatura": temp,
        "wilgotnosc": hum,
    }


def _build_vectors(loc_id: int, gen_time: datetime, steps: list[dict], obs: dict) -> list[dict]:
    """Wektory +0h..+3h. `steps` = kroki [t0-1h, t0, .., t0+3h]; `obs` nadpisuje krok t0 obserwacjami.
    Braki zostaja NULL (0 byloby pomiarem, a nie brakiem) - neutralna wartosc dobiera serwis ML."""
    vectors = []
    for h, fp in enumerate(HORIZONS):
        prev, src = steps[h], {**steps[h + 1], **(obs if h == 0 else {})}
        temp = _valid(_fnum(src, "temperature_2m"), -50, 60)
        hum = _valid(_fnum(src, "relative_humidity_2m"), 0, 100)
        pres = _valid(_fnum(src, "pressure_msl"), 850, 1100)
        ws = _valid(_fnum(src, "wind_speed_10m"), 0, 300)
        wg = _valid(_fnum(src, "wind_gusts_10m"), 0, 400)
        cape = _valid(_fnum(src, "cape"), 0, 8000)
        cin = _normalize_cin(_fnum(src, "convective_inhibition"))
        dew = _fnum(src, "dew_point_2m")
        shear = _calc_wind_shear_0_6km_ms(
            ws, _fnum(src, "wind_direction_10m"),
            _fnum(src, "wind_speed_500hPa"), _fnum(src, "wind_direction_500hPa"))
        if shear is None and ws is not None and wg is not None:
            shear = max((wg - ws) / 3.6, 0.0)

        def trend(value, key):
            before = _fnum(prev, key)
            return round(value - before, 2) if value is not None and before is not None else 0.0

        vectors.append({
            "loc": loc_id, "gt": gen_time, "fp": fp,
            "temp": temp, "hum": hum, "pres": pres,
            "ptrend": trend(pres, "pressure_msl"), "ws": ws, "wg": wg, "shear": shear,
            "pr": _valid(_fnum(src, "precipitation"), 0, 500),
            "cape": cape, "li": _valid(_fnum(src, "lifted_index"), -20, 20), "cin": cin,
            "cc": _valid(_fnum(src, "cloud_cover"), 0, 100),
            "ddep": temp - dew if temp is not None and dew is not None else None,
            "htrend": trend(hum, "relative_humidity_2m"), "ttrend": trend(temp, "temperature_2m"),
            "ratio": cape / (abs(cin or 0.0) + 1.0) if cape is not None else None,
        })
    return vectors


def _discard_unfinished(conn) -> None:
    """Staging po przerwanym cyklu jest porzucany: inaczej jego wektory i pomiary dolaczylyby
    do biezacego cyklu. Bezpieczne, bo cykl trzyma blokade (db.cycle_lock)."""
    conn.execute(text("DELETE FROM dsa.stg_MLPredictions WHERE IsLoaded = 0"))
    conn.execute(text("""
        DELETE v FROM dsa.stg_MLInputVectors v
        WHERE v.IsSent = 0
          AND NOT EXISTS (SELECT 1 FROM dsa.stg_MLPredictions p WHERE p.VectorID = v.VectorID)
    """))
    conn.execute(text("DELETE FROM dsa.stg_ParsedMeasurements"))


def _take_imgw_batch(conn, t0: datetime) -> list:
    """Najnowszy nieprzetworzony batch stacji IMGW (starsze tylko oznaczamy jako przetworzone)."""
    row = conn.execute(text("""
        SELECT TOP 1 RawJSON FROM dsa.stg_RawApiResponse
        WHERE IsProcessed = 0 AND SourceAPI = 'IMGW_Meteo_Batch'
        ORDER BY ResponseID DESC
    """)).fetchone()
    if not row:
        return []
    conn.execute(text("""
        UPDATE dsa.stg_RawApiResponse SET IsProcessed = 1, ProcessedTimestamp = SYSDATETIME()
        WHERE IsProcessed = 0 AND SourceAPI = 'IMGW_Meteo_Batch'
    """))
    return _prepare_imgw_index(json.loads(row[0]), t0,
                               float(CONFIG["imgw"].get("max_observation_age_minutes", 60)))


def transform(engine, batch) -> tuple[int, int]:
    """Przetwarza prognoze jednego cyklu (extract.NwpBatch) i biezace obserwacje IMGW."""
    gen_time = to_local(batch.t0).replace(microsecond=0)
    with engine.begin() as conn:
        _discard_unfinished(conn)
        imgw_index = _take_imgw_batch(conn, batch.t0) if batch.data_source == "LIVE" else []

        parsed_rows: list[dict] = []
        vector_rows: list[dict] = []

        for item in batch.items:
            steps = [{k: v[i] for k, v in item["window"].items()} for i in range(len(HORIZONS) + 1)]
            cur = steps[1]
            imgw = _match_imgw_meteo(item["lat"], item["lon"], imgw_index, max_km=30.0)

            wg = _valid(_fnum(cur, "wind_gusts_10m"), 0, 400)
            pr = _valid(_fnum(cur, "precipitation"), 0, 500)
            if imgw:
                if imgw["wiatr_poryw_kmh"] is not None:
                    wg = _valid(max(wg or 0.0, imgw["wiatr_poryw_kmh"]), 0, 400)
                if imgw["opad_10min"] is not None and imgw["opad_10min"] > 0:
                    pr = _valid(max(pr or 0.0, round(imgw["opad_10min"] * 6.0, 2)), 0, 500)

            vectors = _build_vectors(item["location_id"], gen_time, steps,
                                     {"wind_gusts_10m": wg, "precipitation": pr})
            now = vectors[0]
            parsed_rows.append({
                "r": item["response_id"], "loc": item["location_id"], "mt": gen_time,
                "temp": now["temp"], "hum": now["hum"], "pres": now["pres"],
                "ws": now["ws"], "wd": _valid(_fnum(cur, "wind_direction_10m"), 0, 360),
                "wg": now["wg"], "pr": now["pr"], "cape": now["cape"], "li": now["li"],
                "cin": now["cin"], "cc": now["cc"],
                "dp": _fnum(cur, "dew_point_2m"), "wc": cur.get("weather_code"),
                "sh": _calc_wind_shear_0_6km_ms(
                    now["ws"], _fnum(cur, "wind_direction_10m"),
                    _fnum(cur, "wind_speed_500hPa"), _fnum(cur, "wind_direction_500hPa")),
                "lr": _calc_lapse_rate_850_500(
                    _fnum(cur, "temperature_850hPa"), _fnum(cur, "temperature_500hPa")),
                "ist": imgw["station_name"] if imgw else None,
                "ipr": imgw["opad_10min"] if imgw else None,
                "ig": imgw["wiatr_poryw_kmh"] if imgw else None,
            })
            vector_rows.extend({**v, "ds": batch.data_source} for v in vectors)

        if parsed_rows:
            sql_parsed = text("""
                INSERT INTO dsa.stg_ParsedMeasurements
                    (ResponseID, LocationID, MeasurementTime, Temperature_C, Humidity_Pct,
                     Pressure_hPa, WindSpeed_kmh, WindDirection_deg, WindGusts_kmh,
                     Precipitation_mm, CAPE_Jkg, LiftedIndex, CIN_Jkg, CloudCover_Pct,
                     DewPoint_C, WeatherCode_WMO, WindShear_0_6km_ms, LapseRate_850_500_C,
                     IMGW_StationName, IMGW_Precip10min_mm, IMGW_WindGust_kmh)
                VALUES (:r,:loc,:mt,:temp,:hum,:pres,:ws,:wd,:wg,:pr,:cape,:li,:cin,:cc,:dp,:wc,
                        :sh,:lr,:ist,:ipr,:ig)
            """)
            for i in range(0, len(parsed_rows), 1000):
                conn.execute(sql_parsed, parsed_rows[i:i + 1000])

        if vector_rows:
            sql_vec = text("""
                INSERT INTO dsa.stg_MLInputVectors
                    (LocationID, GenerationTime, ForecastPeriod, Temperature_C, Humidity_Pct,
                     Pressure_hPa, PressureTrend_hPa, WindSpeed_kmh, WindGusts_kmh, WindShear,
                     Precipitation_mm, CAPE_Jkg, LiftedIndex, CIN_Jkg, CloudCover_Pct,
                     DewPointDepression, HumidityTrend, TemperatureTrend, CAPE_CIN_Ratio,
                     DataSource)
                VALUES (:loc,:gt,:fp,:temp,:hum,:pres,:ptrend,:ws,:wg,:shear,:pr,
                        :cape,:li,:cin,:cc,:ddep,:htrend,:ttrend,:ratio,:ds)
            """)
            for i in range(0, len(vector_rows), 1000):
                conn.execute(sql_vec, vector_rows[i:i + 1000])

        processed_ids = [item["response_id"] for item in batch.items]
        if processed_ids:
            sql_upd = text("""
                UPDATE dsa.stg_RawApiResponse
                SET IsProcessed = 1, ProcessedTimestamp = SYSDATETIME()
                WHERE IsProcessed = 0 AND ResponseID IN :ids
            """).bindparams(bindparam("ids", expanding=True))
            for i in range(0, len(processed_ids), 500):
                conn.execute(sql_upd, {"ids": processed_ids[i:i + 500]})

    print(f"  [transform] sparsowano {len(parsed_rows)} pomiarow + {len(vector_rows)} wektorow ML (per horyzont)")
    return len(parsed_rows), len(vector_rows)
