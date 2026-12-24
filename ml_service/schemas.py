"""Pydantic schematy zapytan/odpowiedzi mikroserwisu ML."""
from __future__ import annotations
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field, field_validator


class InputVector(BaseModel):
    location_id: int = Field(..., description="Identyfikator lokalizacji (Dim_Lokalizacja)")
    vector_id: Optional[int] = Field(None, description="Identyfikator wektora; przepisywany 1:1 do odpowiedzi")
    # Brak pomiaru wysylaj jako null (nie jako 0): wartosc neutralna wstawia
    # feature_engineering.FEATURE_DEFAULTS, ta sama tabela co w treningu.
    temperature: Optional[float] = None
    humidity: Optional[float] = None
    pressure: Optional[float] = None
    pressure_trend: Optional[float] = None
    wind_speed: Optional[float] = None
    wind_gusts: Optional[float] = None
    wind_shear: Optional[float] = Field(None, description="Uskok wiatru 0-6 km [m/s]")
    precipitation: Optional[float] = None
    cape: Optional[float] = None
    lifted_index: Optional[float] = None
    cin: Optional[float] = Field(None, description="CIN w skali [-300, 0] J/kg")
    cloud_cover: Optional[float] = None
    dew_point_depression: Optional[float] = None
    humidity_trend: Optional[float] = None
    temperature_trend: Optional[float] = None
    # Opcjonalne: jesli brak, liczone/uzupelniane w feature_engineering
    cape_cin_ratio: Optional[float] = None
    gust_speed_ratio: Optional[float] = None
    # Czas lokalny (Europe/Warsaw) chwili, ktorej dotycza cechy (t0+h)
    month: Optional[int] = Field(None, ge=1, le=12)
    hour: Optional[int] = Field(None, ge=0, le=23)
    generation_time: Optional[str] = Field(None, description="ISO datetime t0; zrodlo month/hour, gdy nie podano ich jawnie")
    forecast_period: Optional[str] = Field(None, description="Opcjonalnie '+0h'..'+3h'; jesli podano, zwraca predykcje tylko dla tego horyzontu")

    @field_validator("generation_time")
    @classmethod
    def _iso_datetime(cls, v):
        if v:
            datetime.fromisoformat(v)   # ValueError -> 422 zamiast 500
        return v


class PredictRequest(BaseModel):
    vectors: list[InputVector]


class CategoryPrediction(BaseModel):
    category_id: int
    category: str
    probability_pct: float
    alert_level: str


class HorizonPrediction(BaseModel):
    location_id: int
    vector_id: Optional[int] = None
    forecast_period: str          # '+0h' .. '+3h'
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
