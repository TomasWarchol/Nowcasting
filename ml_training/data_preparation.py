"""
data_preparation.py
====================
Przygotowanie danych treningowych dla modelu nowcastingu.

W srodowisku produkcyjnym etykiety (Y) pochodza z ESWD (raporty o zjawiskach),
a cechy (X) z ERA5 / Open-Meteo Historical w tych samych punktach siatki i czasie.
ESWD wymaga rejestracji i User Agreement, dlatego na potrzeby DEMO generujemy
fizycznie wiarygodny zbior syntetyczny: cechy losowane z rozkladow zblizonych do
realnych, a etykiety wyprowadzane z meteorologicznie sensownych zaleznosci
(np. wysokie CAPE + niski Lifted Index + niski CIN => wieksze prawdopodobienstwo burzy).

Generuje etykiety dla czterech horyzontow (+0h, +1h, +2h, +3h). Im dalszy horyzont, tym
slabszy zwiazek etykiety z cechami i wiekszy szum, ale czestosc bazowa zjawiska jest stala:
wyprzedzenie prognozy zmniejsza jej umiejetnosc, a nie czyni zjawisk czestszymi.

Jednostki cech sa takie jak w etl/transform.py: wiatr i porywy km/h, wind_shear m/s (0-6 km),
CIN w skali [-300, 0] J/kg, trendy jako zmiana w ciagu 1 h, dew_point_depression = T - Td.
"""

from __future__ import annotations
import os
from pathlib import Path

import numpy as np
import pandas as pd

# Katalog artefaktow modeli; ta sama zmienna co w ml_service/config.py
MODELS_DIR = Path(os.getenv("NOWCASTING_MODELS_DIR", "").strip()
                  or Path(__file__).resolve().parent.parent / "ml_service" / "models")

# Wersja generatora danych syntetycznych (zapisywana w artefakcie modelu v1)
DATASET_VERSION = 2

# --- 19 cech wejsciowych (zgodnie z sekcja 6.3 dokumentacji) ---
FEATURE_NAMES = [
    "temperature", "humidity", "pressure", "pressure_trend",
    "wind_speed", "wind_gusts", "wind_shear", "precipitation",
    "cape", "lifted_index", "cin", "cloud_cover", "dew_point_depression",
    "humidity_trend", "temperature_trend", "cape_cin_ratio",
    "gust_speed_ratio", "month", "hour",
]

# --- 5 kategorii zjawisk (CategoryID -> nazwa angielska) ---
CATEGORIES = {
    1: "heavy_rain",
    2: "hail",
    3: "thunderstorm",
    4: "hurricane_wind",
    5: "tornado",
}
LABEL_NAMES = list(CATEGORIES.values())


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-x))


def _dew_point(temp: np.ndarray, rh: np.ndarray) -> np.ndarray:
    """Punkt rosy [C] ze wzoru Magnusa."""
    g = np.log(rh / 100.0) + 17.62 * temp / (243.12 + temp)
    return 243.12 * g / (17.62 - g)


def generate_features(n: int, rng: np.random.Generator) -> pd.DataFrame:
    """Losuje fizycznie wiarygodne cechy atmosferyczne.

    Rozklady (kwantyle, sezonowosc) sa zblizone do prognoz Open-Meteo dla 10 stacji IMGW
    w 2024 r.: przez wiekszosc czasu CAPE=0, zima CIN=0 i dodatni Lifted Index, brak opadu."""
    month = rng.integers(1, 13, n)
    hour = rng.integers(0, 24, n)

    summer = 0.5 - 0.5 * np.cos(2 * np.pi * (month - 1.0) / 12.0)       # 0 w styczniu, 1 w lipcu
    afternoon = 0.5 + 0.5 * np.cos(2 * np.pi * (hour - 15.0) / 24.0)    # szczyt ~15:00

    temperature = (-1.5 + 18.5 * summer + (1.0 + 5.0 * summer) * (afternoon - 0.3)
                   + rng.normal(0, 4.5, n))
    humidity = np.clip(100 - rng.gamma(1.6, 10.0, n) * (0.8 + summer * (0.3 + 0.8 * afternoon)), 12, 100)
    pressure = rng.normal(1015.5, 9.5, n)
    pressure_trend = rng.normal(0, 0.55, n)                # hPa/h

    wind_speed = rng.gamma(2.4, 5.8, n)                    # km/h, prawostronny ogon
    wind_gusts = wind_speed * (1.4 + rng.gamma(2.0, 0.35, n))
    wind_shear = rng.gamma(2.6, 5.0, n) * (1.25 - 0.35 * summer)        # m/s (0-6 km)

    # Lifted Index: zima wysoki (stabilnie), latem i po poludniu blizej zera
    lifted_index = np.clip(14.5 - 10.5 * summer - 2.0 * summer * afternoon
                           + rng.normal(0, 4.6, n), -12, 30)
    # Duze CAPE pojawia sie tylko przy chwiejnosci (niski LI); poza tym 0 lub kilkadziesiat J/kg
    instability = np.clip(2.5 - lifted_index, 0, None) * summer
    background = np.where(rng.random(n) < 0.10 + 0.25 * summer, rng.gamma(0.9, 28.0, n), 0.0)
    cape = np.clip(90.0 * instability ** 1.3 * rng.lognormal(0, 0.5, n) + background, 0, 5000)
    # Przy malym CAPE Open-Meteo podaje zwykle CIN=0 (zwlaszcza zima) albo wartosc obcinana
    # do -300 (masa stabilna, czesciej w cieplej polowie roku); przy duzym - wartosci posrednie
    cin_stable = np.where(rng.random(n) < 0.15 + 0.35 * summer, -300.0, 0.0)
    cin = np.where(cape > 100, -np.clip(rng.gamma(0.8, 70.0, n), 0, 300), cin_stable)
    # Zachmurzenie w ksztalcie litery U: najczesciej bezchmurnie albo calkowicie
    cloud_cover = 100.0 * rng.beta(0.55, 0.28, n)

    dew_point_depression = np.clip(temperature - _dew_point(temperature, humidity), 0, None)
    # Opad wystepuje w ~20% godzin, glownie przy duzym zachmurzeniu i wilgotnosci
    p_wet = np.clip(0.42 * (cloud_cover / 100.0) * (humidity / 100.0) ** 2 + cape / 8000.0, 0, 0.9)
    precipitation = np.where(rng.random(n) < p_wet,
                             np.clip(0.1 + rng.gamma(0.5, 1.4, n) * (1.0 + cape / 700.0), 0, 80), 0.0)

    humidity_trend = rng.normal(0, 4.5, n)                 # pkt proc./h
    temperature_trend = rng.normal(0, 0.9, n)              # C/h
    cape_cin_ratio = cape / (np.abs(cin) + 1.0)
    gust_speed_ratio = wind_gusts / (wind_speed + 1.0)

    return pd.DataFrame({
        "temperature": temperature,
        "humidity": humidity,
        "pressure": pressure,
        "pressure_trend": pressure_trend,
        "wind_speed": wind_speed,
        "wind_gusts": wind_gusts,
        "wind_shear": wind_shear,
        "precipitation": precipitation,
        "cape": cape,
        "lifted_index": lifted_index,
        "cin": cin,
        "cloud_cover": cloud_cover,
        "dew_point_depression": dew_point_depression,
        "humidity_trend": humidity_trend,
        "temperature_trend": temperature_trend,
        "cape_cin_ratio": cape_cin_ratio,
        "gust_speed_ratio": gust_speed_ratio,
        "month": month,
        "hour": hour,
    })


def _label_signals(X: pd.DataFrame) -> dict[str, np.ndarray]:
    """Zalezna od cech (scentrowana) czesc logitu kazdej kategorii, bez wyrazu wolnego."""
    z = lambda s: (s - s.mean()) / (s.std() + 1e-9)  # standaryzacja pomocnicza

    # Pierwiastek: CAPE i opad sa w wiekszosci zerowe, a ich ogon nasycalby logity
    cape = z(np.sqrt(X["cape"].to_numpy()))
    precip = z(np.sqrt(X["precipitation"].to_numpy()))
    li = z(X["lifted_index"].to_numpy())
    # CIN hamuje konwekcje tylko tam, gdzie jest co hamowac
    cin = z(np.where(X["cape"] > 100, X["cin"], 0.0))
    hum = z(X["humidity"].to_numpy())
    cc = z(X["cloud_cover"].to_numpy())
    gusts = z(X["wind_gusts"].to_numpy())
    gsr = z(X["gust_speed_ratio"].to_numpy())
    shear = z(X["wind_shear"].to_numpy())
    ddep = z(X["dew_point_depression"].to_numpy())

    # Burza: wysokie CAPE, ujemny LI, slabe CIN (blisko 0), duza wilgotnosc i zachmurzenie
    thunder = 1.05 * cape - 0.8 * li + 0.45 * cin + 0.4 * hum + 0.28 * cc
    # Intensywny deszcz: opady, wilgotnosc, zachmurzenie, wsparcie konwekcji
    rain = 0.5 * precip + 0.5 * hum + 0.42 * cc + 0.4 * cape - 0.28 * ddep
    # Grad: wysokie CAPE i mocno ujemny LI, powiazane z burza (rzadszy)
    hail = 0.95 * cape - 0.85 * li + 0.35 * z(thunder)
    # Huragan/porywisty wiatr: silne porywy i wysoki stosunek poryw/wiatr
    wind = 1.0 * gusts + 0.5 * gsr + 0.25 * z(thunder)
    # Tornado: koniunkcja wysokiego CAPE, duzego shearu i mocno ujemnego LI (bardzo rzadkie)
    tornado = 0.5 * cape + 0.55 * shear - 0.5 * li + 0.35 * z(thunder)

    return {
        "thunderstorm": thunder,
        "heavy_rain": rain,
        "hail": hail,
        "hurricane_wind": wind,
        "tornado": tornado,
    }


# Czestosc bazowa zjawisk w zbiorze syntetycznym, jednakowa dla kazdego horyzontu.
# Rzad wielkosci z obserwacji IMGW 2024 (deszcz 1.3%, burza 1.0%, wiatr 6%, grad 0.06%,
# tornado 0% godzin); burza, a zwlaszcza grad i tornado sa zawyzone, zeby zbior testowy
# zawieral przypadki kazdej kategorii.
BASE_RATES = {
    "heavy_rain": 0.02,
    "hail": 0.01,
    "thunderstorm": 0.02,
    "hurricane_wind": 0.04,
    "tornado": 0.003,
}


def _solve_intercept(logit: np.ndarray, target: float) -> float:
    """Wyraz wolny b, dla ktorego srednie sigmoid(b + logit) = target (bisekcja)."""
    lo, hi = -60.0, 60.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if _sigmoid(mid + logit).mean() < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


# Parametry horyzontow: (skala sygnalu, szum). Im dalszy horyzont, tym slabszy
# sygnal i wiekszy szum -> malejaca umiejetnosc prognozy z czasem wyprzedzenia.
# Skalowana jest tylko czesc zalezna od cech; wyraz wolny jest dobierany PO dodaniu
# szumu, bo zarowno skalowanie, jak i szum przed sigmoidem podnosza czestosc
# rzadkich zjawisk (wczesniej tornado: 0.4% w +0h, 7.4% w +3h).
HORIZON_PARAMS = {
    "+0h": (1.00, 1.0),
    "+1h": (0.85, 1.4),
    "+2h": (0.70, 1.8),
    "+3h": (0.55, 2.2),
}
HORIZONS = list(HORIZON_PARAMS)


def _sample_labels(signals: dict[str, np.ndarray], rng: np.random.Generator,
                   scale: float, noise: float) -> pd.DataFrame:
    out = {}
    for name in LABEL_NAMES:
        logit = scale * signals[name] + rng.normal(0, noise, len(signals[name]))
        p = _sigmoid(_solve_intercept(logit, BASE_RATES[name]) + logit)
        out[name] = (rng.random(len(p)) < p).astype(int)
    return pd.DataFrame(out)


# Zjawiska sa rzadkie (tornado 0.3%), wiec zbior musi byc duzy, by w kazdej czesci
# podzialu bylo dosc zdarzen do treningu, kalibracji i oceny.
N_SAMPLES = 120_000


def build_dataset(n: int = N_SAMPLES, seed: int = 42, horizons=HORIZONS):
    """Zwraca (X, y_by_h): cechy oraz slownik etykiet per horyzont."""
    rng = np.random.default_rng(seed)
    X = generate_features(n, rng)
    signals = _label_signals(X)
    y_by_h = {h: _sample_labels(signals, rng, *HORIZON_PARAMS[h]) for h in horizons}
    return X, y_by_h


def make_splits(X, y_ref, seed: int = 42):
    """Deterministyczny podzial 70/15/15 ze stratyfikacja po etykiecie 'thunderstorm'.
    y_ref = DataFrame etykiet (zwykle horyzont +0h). Zwraca (idx_train, idx_val, idx_test)."""
    from sklearn.model_selection import train_test_split
    strat = y_ref["thunderstorm"]
    idx_tr, idx_tmp = train_test_split(
        X.index, test_size=0.30, random_state=seed, stratify=strat)
    idx_val, idx_te = train_test_split(
        idx_tmp, test_size=0.50, random_state=seed, stratify=strat.loc[idx_tmp])
    return idx_tr, idx_val, idx_te


if __name__ == "__main__":
    X, y_by_h = build_dataset()
    print(f"Wygenerowano {len(X)} probek, {X.shape[1]} cech, horyzonty: {list(y_by_h)}")
    for h, y in y_by_h.items():
        print(f"\nCzestosc zjawisk ({h}) [%]:")
        print((y.mean() * 100).round(2).to_string())
