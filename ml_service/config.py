"""Konfiguracja mikroserwisu ML."""
import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
# NOWCASTING_MODELS_DIR nadpisuje katalog modeli (tak samo w skryptach ml_training/)
MODELS_DIR = Path(os.getenv("NOWCASTING_MODELS_DIR", "").strip() or BASE_DIR / "models")
MODEL_VERSION = os.getenv("NOWCASTING_MODEL_VERSION", "v1").strip() or "v1"
DEFAULT_MODEL = MODELS_DIR / f"model_{MODEL_VERSION}.pkl"
THRESHOLDS_PATH = BASE_DIR.parent / "config" / "alert_thresholds.json"

HOST = "0.0.0.0"
PORT = 8000

_DEFAULT_THRESHOLDS: dict[int, tuple[int, int, int]] = {
    1: (30, 60, 80),   # Intensywny deszcz
    2: (30, 60, 80),   # Grad
    3: (16, 40, 60),   # Burza
    4: (30, 60, 80),   # Huragan/Porywisty wiatr
    5: (10, 30, 50),   # Tornado
}


def load_alert_thresholds() -> dict[int, tuple[int, int, int]]:
    """Wczytuje progi alertow z config/alert_thresholds.json (z fallbackiem)."""
    try:
        raw = json.loads(THRESHOLDS_PATH.read_text(encoding="utf-8"))
        cats = raw.get("category_thresholds", {})
        if cats:
            return {
                int(cid): (int(v["yellow"]), int(v["orange"]), int(v["red"]))
                for cid, v in cats.items()
            }
    except Exception as e:
        print(f"  [ml] nie wczytano progow z {THRESHOLDS_PATH} ({e}); uzywam domyslnych", flush=True)
    return dict(_DEFAULT_THRESHOLDS)


# Progi poziomow alertu (% prawdopodobienstwa) per CategoryID -> (yellow, orange, red)
ALERT_THRESHOLDS = load_alert_thresholds()


def alert_level(category_id: int, probability_pct: float) -> str:
    y, o, r = ALERT_THRESHOLDS.get(category_id, (30, 60, 80))
    if probability_pct >= r:
        return "RED"
    if probability_pct >= o:
        return "ORANGE"
    if probability_pct >= y:
        return "YELLOW"
    return "GREEN"
