"""Testy budowy wektora cech."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from feature_engineering import build_feature_vector, FEATURE_NAMES


def test_vector_length_and_order():
    vec = build_feature_vector({"location_id": 1})
    assert len(vec) == len(FEATURE_NAMES) == 19


def test_derived_ratios_computed():
    v = {"location_id": 1, "cape": 2000, "cin": -50, "wind_speed": 20, "wind_gusts": 60}
    vec = build_feature_vector(v)
    idx = {n: i for i, n in enumerate(FEATURE_NAMES)}
    # cape_cin_ratio = 2000 / (|-50|+1) ~= 39.2
    assert abs(vec[idx["cape_cin_ratio"]] - 2000 / 51) < 1e-6
    # gust_speed_ratio = 60 / (20+1) ~= 2.857
    assert abs(vec[idx["gust_speed_ratio"]] - 60 / 21) < 1e-6


def test_month_hour_from_generation_time():
    vec = build_feature_vector({"location_id": 1, "generation_time": "2026-07-15T14:30:00"})
    idx = {n: i for i, n in enumerate(FEATURE_NAMES)}
    assert vec[idx["month"]] == 7
    assert vec[idx["hour"]] == 14


def test_explicit_overrides_take_precedence():
    vec = build_feature_vector({"location_id": 1, "month": 3, "hour": 9,
                                "cape_cin_ratio": 1.5})
    idx = {n: i for i, n in enumerate(FEATURE_NAMES)}
    assert vec[idx["month"]] == 3
    assert vec[idx["hour"]] == 9
    assert vec[idx["cape_cin_ratio"]] == 1.5
