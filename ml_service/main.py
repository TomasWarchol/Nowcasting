"""
main.py
=======
Mikroserwis ML (FastAPI) serwujacy predykcje nowcastingu.

Endpointy:
  POST /predict       - predykcja dla wektora/wektorow
  GET  /health        - health check
  GET  /model/info    - metadane i metryki aktualnego modelu
  POST /model/reload  - przeladowanie modelu po retreningu

Uruchomienie:
  uvicorn main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException

import config
from model import model
from schemas import (PredictRequest, PredictResponse, HealthResponse,
                     ModelInfoResponse)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ladowanie modelu przy starcie (jesli plik istnieje)
    if config.DEFAULT_MODEL.exists():
        model.load(config.DEFAULT_MODEL)
    yield


app = FastAPI(title="Nowcasting ML Service", version="1.0", lifespan=lifespan)


@app.get("/health", response_model=HealthResponse)
def health():
    return HealthResponse(status="ok", model_loaded=model.loaded, model_version=model.version)


@app.get("/model/info", response_model=ModelInfoResponse)
def model_info():
    if not model.loaded:
        raise HTTPException(status_code=503, detail="Model nie zaladowany")
    return ModelInfoResponse(**model.info())


@app.post("/model/reload", response_model=HealthResponse)
def model_reload():
    if not config.DEFAULT_MODEL.exists():
        raise HTTPException(status_code=404, detail="Plik modelu nie istnieje")
    model.load(config.DEFAULT_MODEL)
    return HealthResponse(status="reloaded", model_loaded=True, model_version=model.version)


@app.get("/model/list")
def model_list():
    """Lista dostepnych artefaktow modeli w ml_service/models/."""
    files = sorted(config.MODELS_DIR.glob("model_*.pkl"))
    versions = [f.stem.removeprefix("model_") for f in files]
    return {"active_version": model.version, "available": versions}


@app.post("/model/switch", response_model=HealthResponse)
def model_switch(version: str):
    """Przelacza aktywny model w locie (np. version='v2_real' lub 'v1')."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", version):
        raise HTTPException(status_code=400, detail="Nieprawidlowa nazwa wersji")
    target = config.MODELS_DIR / f"model_{version}.pkl"
    if not target.exists():
        raise HTTPException(status_code=404, detail=f"Model {version} nie istnieje")
    model.load(target)
    return HealthResponse(status="switched", model_loaded=True, model_version=model.version)


@app.post("/predict", response_model=PredictResponse)
def predict(req: PredictRequest):
    if not model.loaded:
        raise HTTPException(status_code=503, detail="Model nie zaladowany")
    if not req.vectors:
        raise HTTPException(status_code=400, detail="Brak wektorow wejsciowych")
    vectors = [v.model_dump() for v in req.vectors]
    preds = model.predict(vectors)
    return PredictResponse(model_version=model.version, predictions=preds)


@app.post("/explain")
def explain(req: PredictRequest, horizon: str = "+0h"):
    """Wyjasnialnosc SHAP: wklad poszczegolnych cech w predykcje (per kategoria)."""
    if not model.loaded:
        raise HTTPException(status_code=503, detail="Model nie zaladowany")
    if not req.vectors:
        raise HTTPException(status_code=400, detail="Brak wektorow wejsciowych")
    vectors = [v.model_dump() for v in req.vectors]
    return {"model_version": model.version, "explanations": model.explain(vectors, horizon=horizon)}
