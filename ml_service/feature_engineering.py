"""
feature_engineering.py
======================
Budowa pelnego 19-elementowego wektora cech z danych wejsciowych zapytania.
Cechy pochodne (cape_cin_ratio, gust_speed_ratio) sa liczone tutaj; brakujace
cechy czasowe (month, hour) uzupelniane sa z generation_time lub czasu biezacego.

Kolejnosc cech MUSI byc zgodna z FEATURE_NAMES uzytym przy treningu.
"""

from __future__ import annotations
from datetime import datetime

# Identyczna kolejnosc jak w ml_training/data_preparation.FEATURE_NAMES
FEATURE_NAMES = [
    "temperature", "humidity", "pressure", "pressure_trend",
    "wind_speed", "wind_gusts", "wind_shear", "precipitation",
    "cape", "lifted_index", "cin", "cloud_cover", "dew_point_depression",
    "humidity_trend", "temperature_trend", "cape_cin_ratio",
    "gust_speed_ratio", "month", "hour",
]


def build_feature_vector(v: dict) -> list[float]:
    """Z dict-a pol zapytania tworzy uporzadkowana liste 19 cech."""
    wind_speed = float(v.get("wind_speed", 0.0) or 0.0)
    wind_gusts = float(v.get("wind_gusts", 0.0) or 0.0)
    cape = float(v.get("cape", 0.0) or 0.0)
    cin = float(v.get("cin", 0.0) or 0.0)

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
        gt = v.get("generation_time")
        dt = datetime.fromisoformat(gt) if gt else datetime.now()
        month = month if month is not None else dt.month
        hour = hour if hour is not None else dt.hour

    values = {
        "temperature": v.get("temperature", 0.0),
        "humidity": v.get("humidity", 0.0),
        "pressure": v.get("pressure", 1013.0),
        "pressure_trend": v.get("pressure_trend", 0.0),
        "wind_speed": wind_speed,
        "wind_gusts": wind_gusts,
        "wind_shear": v.get("wind_shear", 0.0),
        "precipitation": v.get("precipitation", 0.0),
        "cape": cape,
        "lifted_index": v.get("lifted_index", 0.0),
        "cin": cin,
        "cloud_cover": v.get("cloud_cover", 0.0),
        "dew_point_depression": v.get("dew_point_depression", 0.0),
        "humidity_trend": v.get("humidity_trend", 0.0),
        "temperature_trend": v.get("temperature_trend", 0.0),
        "cape_cin_ratio": cape_cin_ratio,
        "gust_speed_ratio": gust_speed_ratio,
        "month": month,
        "hour": hour,
    }
    return [float(values[name]) for name in FEATURE_NAMES]
