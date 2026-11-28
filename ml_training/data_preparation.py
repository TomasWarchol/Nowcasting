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

Generuje etykiety dla dwoch horyzontow:
  - '+0h'  : zjawisko wspolbiezne z biezacymi warunkami (nowcast)
  - '+1h'  : zjawisko z wyprzedzeniem 1h (mniej pewne -> wiecej szumu)
"""

from __future__ import annotations
import numpy as np
import pandas as pd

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


def generate_features(n: int, rng: np.random.Generator) -> pd.DataFrame:
    """Losuje fizycznie wiarygodne cechy atmosferyczne."""
    month = rng.integers(1, 13, n)
    hour = rng.integers(0, 24, n)

    # Sezonowy i dobowy potencjal konwekcyjny (lato + popoludnie => wieksza niestabilnosc)
    summer = np.exp(-((month - 7.0) ** 2) / 8.0)          # szczyt w lipcu
    afternoon = np.exp(-((hour - 15.0) ** 2) / 18.0)       # szczyt ~15:00
    convective_season = 0.5 * summer + 0.5 * afternoon

    temperature = 12 + 16 * summer + 6 * afternoon + rng.normal(0, 4, n)
    humidity = np.clip(rng.normal(70, 18, n), 10, 100)
    pressure = rng.normal(1013, 9, n)
    pressure_trend = rng.normal(0, 2.5, n)

    wind_speed = np.abs(rng.gamma(2.0, 7.0, n))            # km/h, prawostronny ogon
    gust_factor = 1.3 + np.abs(rng.normal(0.3, 0.25, n))
    wind_gusts = wind_speed * gust_factor
    wind_shear = np.abs(rng.gamma(2.0, 6.0, n)) + 8 * convective_season

    # CAPE: silny ogon, rosnie z sezonem konwekcyjnym i wilgotnoscia
    cape = np.clip(
        rng.gamma(1.5, 350.0, n) * (0.4 + 1.6 * convective_season) * (humidity / 70.0),
        0, 5000,
    )
    # Lifted Index skorelowany ujemnie z CAPE (wysokie CAPE -> bardziej ujemny LI)
    lifted_index = np.clip(6 - cape / 400.0 + rng.normal(0, 1.5, n), -12, 12)
    cin = -np.clip(rng.gamma(2.0, 25.0, n), 0, 300)        # CIN ujemne
    cloud_cover = np.clip(rng.normal(55, 30, n) + 20 * convective_season, 0, 100)

    dew_point_depression = np.clip((100 - humidity) * 0.18 + rng.normal(0, 1.5, n), 0, 25)
    precipitation = np.clip(
        rng.gamma(0.6, 1.2, n) * (cloud_cover / 100.0) * (0.5 + cape / 2000.0),
        0, 80,
    )

    humidity_trend = rng.normal(0, 4, n)
    temperature_trend = rng.normal(0, 2.5, n)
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


def _label_logits(X: pd.DataFrame) -> dict[str, np.ndarray]:
    """Meteorologicznie sensowne logity (przed sigmoidem) dla kazdej kategorii."""
    z = lambda s: (s - s.mean()) / (s.std() + 1e-9)  # standaryzacja pomocnicza

    cape = X["cape"].to_numpy()
    li = X["lifted_index"].to_numpy()
    cin = X["cin"].to_numpy()
    hum = X["humidity"].to_numpy()
    cc = X["cloud_cover"].to_numpy()
    precip = X["precipitation"].to_numpy()
    gusts = X["wind_gusts"].to_numpy()
    gsr = X["gust_speed_ratio"].to_numpy()
    shear = X["wind_shear"].to_numpy()
    ddep = X["dew_point_depression"].to_numpy()

    # UWAGA: stale (intercepty) sa NISKIE, a wspolczynniki UMIARKOWANE - celowo,
    # aby zjawiska byly rzadkie, a prawdopodobienstwa realistyczne (nie nasycone).
    # Odpowiada to skali operacyjnej (SPC/ESTOFEX): nawet silne warunki daja
    # kilkanascie-kilkadziesiat %, a nie ~100% w punkcie.
    # Burza: wysokie CAPE, ujemny LI, slabe CIN (blisko 0), duza wilgotnosc i zachmurzenie
    thunder = (-4.4
               + 1.05 * z(cape) - 0.8 * z(li) + 0.45 * z(cin)
               + 0.4 * z(hum) + 0.28 * z(cc))
    # Intensywny deszcz: opady, wilgotnosc, zachmurzenie, wsparcie konwekcji
    # (mniejsza waga opadow - ich rozklad jest silnie skosny i nasycal predykcje)
    rain = (-4.0
            + 0.5 * z(precip) + 0.5 * z(hum) + 0.42 * z(cc) + 0.4 * z(cape) - 0.28 * z(ddep))
    # Grad: wysokie CAPE i mocno ujemny LI, powiazane z burza (rzadsze)
    hail = (-5.6
            + 0.95 * z(cape) - 0.85 * z(li) + 0.35 * z(thunder))
    # Huragan/porywisty wiatr: silne porywy i wysoki stosunek poryw/wiatr
    wind = (-4.9
            + 1.0 * z(gusts) + 0.5 * z(gsr) + 0.25 * z(thunder))
    # Tornado: koniunkcja wysokiego CAPE, duzego shearu i mocno ujemnego LI (bardzo rzadkie)
    tornado = (-7.7
               + 0.5 * z(cape) + 0.55 * z(shear) - 0.5 * z(li) + 0.35 * z(thunder))

    return {
        "thunderstorm": thunder,
        "heavy_rain": rain,
        "hail": hail,
        "hurricane_wind": wind,
        "tornado": tornado,
    }


def _sample_labels(logits: dict[str, np.ndarray], rng: np.random.Generator,
                   noise: float) -> pd.DataFrame:
    out = {}
    for name in LABEL_NAMES:
        p = _sigmoid(logits[name] + rng.normal(0, noise, len(logits[name])))
        out[name] = (rng.random(len(p)) < p).astype(int)
    return pd.DataFrame(out)


# Parametry horyzontow: (skala logitow, szum). Im dalszy horyzont, tym slabszy
# sygnal i wiekszy szum -> malejaca umiejetnosc prognozy z czasem wyprzedzenia.
HORIZON_PARAMS = {
    "+0h": (1.00, 1.0),
    "+1h": (0.85, 1.4),
    "+2h": (0.70, 1.8),
    "+3h": (0.55, 2.2),
}
HORIZONS = list(HORIZON_PARAMS)


def build_dataset(n: int = 40000, seed: int = 42, horizons=HORIZONS):
    """Zwraca (X, y_by_h): cechy oraz slownik etykiet per horyzont."""
    rng = np.random.default_rng(seed)
    X = generate_features(n, rng)
    logits = _label_logits(X)

    y_by_h = {}
    for h in horizons:
        scale, noise = HORIZON_PARAMS[h]
        lg = {k: scale * v for k, v in logits.items()}
        y_by_h[h] = _sample_labels(lg, rng, noise)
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
