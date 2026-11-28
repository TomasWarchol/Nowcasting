"""
transform.py
============
Transformacja: surowy JSON (Open-Meteo + IMGW meteo) -> stg_ParsedMeasurements -> stg_MLInputVectors.
Wersja zoptymalizowana pod kilkaset punktow siatki (masowe executemany + wstepny parsing IMGW).
"""

from __future__ import annotations
import json
import math
from datetime import datetime

from sqlalchemy import text, bindparam

from db import get_engine

HORIZONS = ["+0h", "+1h", "+2h", "+3h"]


def _fnum(d, key):
    v = d.get(key)
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _nearest_location(locs, lat, lon):
    best, bd = None, 1e18
    for loc_id, la, lo in locs:
        d = (la - lat) ** 2 + (lo - lon) ** 2
        if d < bd:
            best, bd = loc_id, d
    return best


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


def _prepare_imgw_index(imgw_stations: list[dict]) -> list[tuple[float, float, dict]]:
    out = []
    for st in imgw_stations or []:
        try:
            out.append((float(st["lat"]), float(st["lon"]), st))
        except (KeyError, TypeError, ValueError):
            continue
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


def _hourly_at(hourly: dict, idx: int) -> dict:
    return {k: vals[idx] for k, vals in hourly.items()
            if isinstance(vals, list) and 0 <= idx < len(vals)}


def _find_i0(hourly: dict, ref_dt: datetime) -> int | None:
    times = hourly.get("time") or []
    if not times:
        return None
    return min(range(len(times)), key=lambda i: abs(datetime.fromisoformat(times[i]) - ref_dt))


def transform(engine) -> tuple[int, int]:
    with engine.begin() as conn:
        locs = [(r[0], float(r[1]), float(r[2])) for r in conn.execute(text(
            "SELECT LocationID, Latitude, Longitude FROM dw.Dim_Lokalizacja WHERE IsActive=1")).fetchall()]

        imgw_rows = conn.execute(text("""
            SELECT ResponseID, RawJSON FROM dsa.stg_RawApiResponse
            WHERE IsProcessed = 0 AND SourceAPI = 'IMGW_Meteo_Batch'
            ORDER BY ResponseID DESC
        """)).fetchall()
        imgw_index = _prepare_imgw_index(json.loads(imgw_rows[0][1])) if imgw_rows else []
        if imgw_rows:
            ir_ids = [int(r[0]) for r in imgw_rows]
            conn.execute(
                text("UPDATE dsa.stg_RawApiResponse SET IsProcessed = 1, ProcessedTimestamp = SYSDATETIME() WHERE ResponseID IN :ids")
                .bindparams(bindparam("ids", expanding=True)),
                {"ids": ir_ids})

        raws = conn.execute(text("""
            SELECT ResponseID, Latitude, Longitude, RawJSON
            FROM dsa.stg_RawApiResponse
            WHERE IsProcessed = 0 AND SourceAPI = 'OpenMeteo'
        """)).fetchall()

        prev = {r[0]: (r[1], r[2], r[3]) for r in conn.execute(text("""
            WITH r AS (
                SELECT LocationID, Pressure_hPa, Temperature_C, Humidity_Pct,
                       ROW_NUMBER() OVER (PARTITION BY LocationID ORDER BY TimeKey DESC) rn
                FROM dw.Fact_Pomiary_API)
            SELECT LocationID, Pressure_hPa, Temperature_C, Humidity_Pct FROM r WHERE rn = 1
        """)).fetchall()}

        parsed_rows: list[dict] = []
        vector_rows: list[dict] = []
        processed_ids: list[int] = []

        for resp_id, lat, lon, raw in raws:
            bundle = json.loads(raw)
            cur = bundle.get("current", {})
            hourly = bundle.get("hourly") or {}
            loc_id = _nearest_location(locs, float(lat), float(lon))
            mtime_str = cur.get("time")
            mtime = datetime.fromisoformat(mtime_str) if mtime_str else datetime.now()
            i0 = _find_i0(hourly, mtime)
            hr0 = _hourly_at(hourly, i0) if i0 is not None else {}

            imgw = _match_imgw_meteo(float(lat), float(lon), imgw_index, max_km=30.0)

            temp_om = _valid(_fnum(cur, "temperature_2m"), -50, 60)
            hum_om = _valid(_fnum(cur, "relative_humidity_2m"), 0, 100)
            ws_om = _valid(_fnum(cur, "wind_speed_10m"), 0, 300)
            wg_om = _valid(_fnum(cur, "wind_gusts_10m"), 0, 400)
            pr_om = _valid(_fnum(cur, "precipitation"), 0, 500)

            temp, hum, wg, pr = temp_om, hum_om, wg_om, pr_om
            if imgw:
                if imgw["wiatr_poryw_kmh"] is not None:
                    wg = max(wg_om or 0.0, imgw["wiatr_poryw_kmh"])
                if imgw["opad_10min"] is not None and imgw["opad_10min"] > 0:
                    pr = max(pr_om or 0.0, round(imgw["opad_10min"] * 6.0, 2))
                if temp is None and imgw["temperatura"] is not None:
                    temp = _valid(imgw["temperatura"], -50, 60)
                if hum is None and imgw["wilgotnosc"] is not None:
                    hum = _valid(imgw["wilgotnosc"], 0, 100)

            dew = _fnum(cur, "dew_point_2m")
            ddep = (temp - dew) if (temp is not None and dew is not None) else None
            cin_norm = _normalize_cin(_fnum(cur, "convective_inhibition"))
            wd10 = _valid(_fnum(cur, "wind_direction_10m"), 0, 360)
            shear06 = _calc_wind_shear_0_6km_ms(
                ws_om, wd10, _fnum(hr0, "wind_speed_500hPa"), _fnum(hr0, "wind_direction_500hPa"))
            lapse = _calc_lapse_rate_850_500(_fnum(hr0, "temperature_850hPa"), _fnum(hr0, "temperature_500hPa"))

            parsed_rows.append({
                "r": resp_id, "loc": loc_id, "mt": mtime,
                "temp": temp, "hum": hum,
                "pres": _valid(_fnum(cur, "pressure_msl"), 850, 1100),
                "ws": ws_om, "wd": wd10, "wg": wg, "pr": pr,
                "cape": _valid(_fnum(cur, "cape"), 0, 8000),
                "li": _valid(_fnum(cur, "lifted_index"), -20, 20),
                "cin": cin_norm,
                "cc": _valid(_fnum(cur, "cloud_cover"), 0, 100),
                "dp": dew, "wc": cur.get("weather_code"),
                "sh": shear06, "lr": lapse,
                "ist": imgw["station_name"] if imgw else None,
                "ipr": imgw["opad_10min"] if imgw else None,
                "ig": imgw["wiatr_poryw_kmh"] if imgw else None,
            })

            p_prev = prev.get(loc_id)
            for h_idx, fp in enumerate(HORIZONS):
                if h_idx == 0:
                    src = cur
                    hr_prev = _hourly_at(hourly, i0 - 1) if (i0 is not None and i0 > 0) else {}
                    t_h, h_h, wg_h, pr_h = temp, hum, wg, pr
                    ddep_h, cin_h, shear_h = ddep, cin_norm, shear06
                else:
                    ti = (i0 + h_idx) if i0 is not None else None
                    src = _hourly_at(hourly, ti) if ti is not None else cur
                    if not src:
                        src = cur
                    hr_prev = _hourly_at(hourly, ti - 1) if (ti is not None and ti > 0) else {}
                    t_h = _valid(_fnum(src, "temperature_2m"), -50, 60)
                    h_h = _valid(_fnum(src, "relative_humidity_2m"), 0, 100)
                    wg_h = _valid(_fnum(src, "wind_gusts_10m"), 0, 400)
                    pr_h = _valid(_fnum(src, "precipitation"), 0, 500)
                    dew_h = _fnum(src, "dew_point_2m")
                    ddep_h = (t_h - dew_h) if (t_h is not None and dew_h is not None) else ddep
                    cin_h = _normalize_cin(_fnum(src, "convective_inhibition"))
                    if cin_h is None:
                        cin_h = cin_norm
                    shear_h = _calc_wind_shear_0_6km_ms(
                        _fnum(src, "wind_speed_10m"), _fnum(src, "wind_direction_10m"),
                        _fnum(src, "wind_speed_500hPa"), _fnum(src, "wind_direction_500hPa"),
                    )

                ws_h = _fnum(src, "wind_speed_10m") or 0.0
                wg_val = wg_h if wg_h is not None else (_fnum(src, "wind_gusts_10m") or 0.0)
                cape_h = _fnum(src, "cape") or 0.0
                cin_val = cin_h if cin_h is not None else 0.0
                pres_h = _fnum(src, "pressure_msl")

                if hr_prev:
                    pp, tp, hp = _fnum(hr_prev, "pressure_msl"), _fnum(hr_prev, "temperature_2m"), _fnum(hr_prev, "relative_humidity_2m")
                    pres_trend = (pres_h - pp) if (pres_h is not None and pp is not None) else 0.0
                    temp_trend = (t_h - tp) if (t_h is not None and tp is not None) else 0.0
                    hum_trend = (h_h - hp) if (h_h is not None and hp is not None) else 0.0
                elif p_prev and h_idx == 0:
                    pres_trend = (float(pres_h) - float(p_prev[0])) if (p_prev[0] is not None and pres_h is not None) else 0.0
                    temp_trend = (float(t_h) - float(p_prev[1])) if (p_prev[1] is not None and t_h is not None) else 0.0
                    hum_trend = (float(h_h) - float(p_prev[2])) if (p_prev[2] is not None and h_h is not None) else 0.0
                else:
                    pres_trend = temp_trend = hum_trend = 0.0

                wind_shear = shear_h if shear_h is not None else max((wg_val - ws_h) / 3.6, 0.0)
                vector_rows.append({
                    "loc": loc_id, "gt": mtime, "fp": fp,
                    "temp": t_h, "hum": h_h, "pres": pres_h,
                    "ptrend": round(pres_trend, 2), "ws": ws_h, "wg": wg_val, "shear": wind_shear,
                    "pr": pr_h, "cape": cape_h, "li": _fnum(src, "lifted_index"), "cin": cin_val,
                    "cc": _fnum(src, "cloud_cover"), "ddep": ddep_h,
                    "htrend": round(hum_trend, 2), "ttrend": round(temp_trend, 2),
                    "ratio": cape_h / (abs(cin_val) + 1.0),
                })

            processed_ids.append(int(resp_id))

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
                     DewPointDepression, HumidityTrend, TemperatureTrend, CAPE_CIN_Ratio)
                VALUES (:loc,:gt,:fp,:temp,:hum,:pres,:ptrend,:ws,:wg,:shear,:pr,
                        :cape,:li,:cin,:cc,:ddep,:htrend,:ttrend,:ratio)
            """)
            for i in range(0, len(vector_rows), 1000):
                conn.execute(sql_vec, vector_rows[i:i + 1000])

        if processed_ids:
            sql_upd = text("""
                UPDATE dsa.stg_RawApiResponse
                SET IsProcessed = 1, ProcessedTimestamp = SYSDATETIME()
                WHERE ResponseID IN :ids
            """).bindparams(bindparam("ids", expanding=True))
            for i in range(0, len(processed_ids), 500):
                conn.execute(sql_upd, {"ids": processed_ids[i:i + 500]})

    print(f"  [transform] sparsowano {len(parsed_rows)} pomiarow + {len(vector_rows)} wektorow ML (per horyzont)")
    return len(parsed_rows), len(vector_rows)


if __name__ == "__main__":
    transform(get_engine())
