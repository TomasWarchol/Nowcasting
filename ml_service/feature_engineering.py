"""
feature_engineering.py
======================
Budowa pelnego 19-elementowego wektora cech z danych wejsciowych zapytania.
Cechy pochodne (cape_cin_ratio, gust_speed_ratio) sa liczone tutaj; brakujace
cechy czasowe (month, hour) uzupelniane sa z generation_time (+ horyzont) lub
czasu biezacego, zawsze w czasie lokalnym Europe/Warsaw.

Braki pomiarow (None/NaN) wypelnia FEATURE_DEFAULTS. Z tej samej tabeli korzysta
ml_training/train_real_model.py, wiec trening i serwowanie maja jedna konwencje.

Kolejnosc cech MUSI byc zgodna z FEATURE_NAMES uzytym przy treningu.
"""

from __future__ import annotations
import math
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

LOCAL_TZ = ZoneInfo("Europe/Warsaw")

# Identyczna kolejnosc jak w ml_training/data_preparation.FEATURE_NAMES
FEATURE_NAMES = [
    "temperature", "humidity", "pressure", "pressure_trend",
    "wind_speed", "wind_gusts", "wind_shear", "precipitation",
    "cape", "lifted_index", "cin", "cloud_cover", "dew_point_depression",
    "humidity_trend", "temperature_trend", "cape_cin_ratio",
    "gust_speed_ratio", "month", "hour",
]

# Neutralne wartosci dla brakow danych (brak danych nie moze wygladac jak sygnal:
# np. lifted_index=0 oznacza juz chwiejnosc, a dew_point_depression=0 - nasycenie).
# wind_gusts i wind_shear maja reguly zalezne od innych cech (nizej).
FEATURE_DEFAULTS = {
    "temperature": 10.0, "humidity": 70.0, "pressure": 1013.0, "pressure_trend": 0.0,
    "wind_speed": 0.0, "precipitation": 0.0, "cape": 0.0, "lifted_index": 4.0,
    "cin": 0.0, "cloud_cover": 50.0, "dew_point_depression": 5.0,
    "humidity_trend": 0.0, "temperature_trend": 0.0,
}


def _value(v: dict, name: str, default: float) -> float:
    x = v.get(name)
    return default if x is None or math.isnan(float(x)) else float(x)


def _local_time(v: dict) -> datetime:
    """Czas lokalny chwili, ktorej dotycza cechy: generation_time (t0) + forecast_period."""
    gt = v.get("generation_time")
    dt = datetime.fromisoformat(gt) if gt else datetime.now(LOCAL_TZ)
    m = re.fullmatch(r"\+(\d+)h", v.get("forecast_period") or "")
    # t0 bez strefy jest czasem lokalnym; godziny dodajemy przez UTC (zmiana czasu)
    dt = dt.replace(tzinfo=LOCAL_TZ) if dt.tzinfo is None else dt
    return (dt.astimezone(ZoneInfo("UTC")) + timedelta(hours=int(m[1]) if m else 0)).astimezone(LOCAL_TZ)


def build_feature_vector(v: dict) -> list[float]:
    """Z dict-a pol zapytania tworzy uporzadkowana liste 19 cech."""
    base = {name: _value(v, name, d) for name, d in FEATURE_DEFAULTS.items()}
    wind_speed, cape, cin = base["wind_speed"], base["cape"], base["cin"]
    wind_gusts = _value(v, "wind_gusts", wind_speed)
    wind_shear = _value(v, "wind_shear", max((wind_gusts - wind_speed) / 3.6, 0.0))

    # Cechy pochodne (jesli nie podano jawnie)
    cape_cin_ratio = v.get("cape_cin_ratio")
    if cape_cin_ratio is None:
        cape_cin_ratio = cape / (abs(cin) + 1.0)
    gust_speed_ratio = v.get("gust_speed_ratio")
    if gust_speed_ratio is None:
        gust_speed_ratio = wind_gusts / (wind_speed + 1.0)

    # Cechy czasowe
    month = v.get("month")
    hour = v.get("hour")
    if month is None or hour is None:
        dt = _local_time(v)
        month = month if month is not None else dt.month
        hour = hour if hour is not None else dt.hour

    values = {
        **base,
        "wind_gusts": wind_gusts,
        "wind_shear": wind_shear,
        "cape_cin_ratio": cape_cin_ratio,
        "gust_speed_ratio": gust_speed_ratio,
        "month": month,
        "hour": hour,
    }
    return [float(values[name]) for name in FEATURE_NAMES]
