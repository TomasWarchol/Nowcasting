"""Pydantic schematy zapytan/odpowiedzi mikroserwisu ML."""
from __future__ import annotations
from typing import Optional
from pydantic import BaseModel, Field


class InputVector(BaseModel):
    location_id: int = Field(..., description="Identyfikator lokalizacji (Dim_Lokalizacja)")
    temperature: float = 0.0
    humidity: float = 0.0
    pressure: float = 1013.0
    pressure_trend: float = 0.0
    wind_speed: float = 0.0
    wind_gusts: float = 0.0
    wind_shear: float = 0.0
    precipitation: float = 0.0
    cape: float = 0.0
    lifted_index: float = 0.0
    cin: float = 0.0
    cloud_cover: float = 0.0
    dew_point_depression: float = 0.0
    humidity_trend: float = 0.0
    temperature_trend: float = 0.0
    # Opcjonalne: jesli brak, liczone/uzupelniane w feature_engineering
    cape_cin_ratio: Optional[float] = None
    gust_speed_ratio: Optional[float] = None
    month: Optional[int] = None
    hour: Optional[int] = None
    generation_time: Optional[str] = Field(None, description="ISO datetime; zrodlo month/hour")
    forecast_period: Optional[str] = Field(None, description="Opcjonalnie '+0h'..'+3h'; jesli podano, zwraca predykcje tylko dla tego horyzontu")


class PredictRequest(BaseModel):
    vectors: list[InputVector]


class CategoryPrediction(BaseModel):
    category_id: int
    category: str
    probability_pct: float
    alert_level: str


class HorizonPrediction(BaseModel):
    location_id: int
    forecast_period: str          # '+0h' | '+1h'
    categories: list[CategoryPrediction]


class PredictResponse(BaseModel):
    model_version: str
    predictions: list[HorizonPrediction]


class HealthResponse(BaseModel):
    status: str
    model_loaded: bool
    model_version: Optional[str] = None


class ModelInfoResponse(BaseModel):
    version: str
    feature_names: list[str]
    categories: dict[int, str]
    horizons: list[str]
    metrics: dict
