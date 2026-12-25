"""
train_real_model.py
===================
Trening modelu v2_real na prawdziwych danych historycznych (IMGW terminowe/synop +
Open-Meteo Historical Forecast best_match) z podzialem chronologicznym.

Jeden komplet klasyfikatorow dla wszystkich horyzontow: ETL podaje dla horyzontu +h prognoze
NWP na chwile t0+h, wiec zadanie jest zawsze to samo: X_nwp(t) -> y(t). Osobny trening per
horyzont wymagalby archiwum prognoz z zapisanym wyprzedzeniem, ktorego to API nie udostepnia.
Metryki sa zatem wspolne i dla +1h..+3h stanowia gorne ograniczenie (nie zawieraja narastania
bledu NWP z wyprzedzeniem).

Os czasu to UTC (tak podaje IMGW); cechy month/hour sa w czasie lokalnym, jak w ETL.

Podzial: trening | walidacja (tylko dobor proponowanych progow) | test. Model koncowy uczy sie
na treningu i walidacji, a test sluzy wylacznie do raportu. Progi alertow w config/ NIE sa zmieniane.

Zapisuje (nie nadpisuje model_v1.pkl ani verification.json):
  - model_v2_real.pkl (katalog: NOWCASTING_MODELS_DIR lub ml_service/models)
  - ml_training/real_metrics.json, real_verification.json, real_evaluation_report.md
"""

from __future__ import annotations
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.dummy import DummyClassifier
from sklearn.metrics import brier_score_loss, f1_score, precision_score, recall_score, roc_auc_score
from xgboost import XGBClassifier

from data_preparation import CATEGORIES, FEATURE_NAMES, HORIZONS, LABEL_NAMES, MODELS_DIR
from train_model import macro_mean, save_artifact
from verification import DECISION, scores as verif_scores

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ml_service"))
from feature_engineering import FEATURE_DEFAULTS  # noqa: E402  (te same zamienniki brakow co w serwisie)

REAL_DIR = Path(__file__).resolve().parent / "real_data"
LABELS_CSV = REAL_DIR / "imgw_synop_labels.csv"
FEATURES_CSV = REAL_DIR / "openmeteo_history.csv"
OUT_MODEL = MODELS_DIR / "model_v2_real.pkl"
OUT_METRICS = Path(__file__).resolve().parent / "real_metrics.json"
OUT_VERIF = Path(__file__).resolve().parent / "real_verification.json"
OUT_REPORT = Path(__file__).resolve().parent / "real_evaluation_report.md"

MIN_EVENTS_FOR_THRESHOLD = 20    # ponizej tylu zdarzen w walidacji prog bylby przypadkowy


def build_features(raw: pd.DataFrame) -> pd.DataFrame:
    """Surowe dane Open-Meteo (station_code, time_utc, zmienne) -> FEATURE_NAMES.
    Odpowiednik etl/transform.py: _build_vectors + ml_service/feature_engineering.py
    (zgodnosc sprawdza tests/test_real_model.py)."""
    df = raw.assign(dt=pd.to_datetime(raw["time_utc"])).sort_values(["station_code", "dt"]).reset_index(drop=True)
    grp = df.groupby("station_code")
    hourly = grp["dt"].diff() == pd.Timedelta(hours=1)   # trend tylko z sasiedniej godziny

    def trend(col):
        return grp[col].diff().where(hourly)

    ws, wd = df["wind_speed_10m"], np.radians(df["wind_direction_10m"])
    ws5, wd5 = df["wind_speed_500hPa"], np.radians(df["wind_direction_500hPa"])
    shear = np.hypot(ws5 * np.sin(wd5) - ws * np.sin(wd), ws5 * np.cos(wd5) - ws * np.cos(wd)) / 3.6
    local = df["dt"].dt.tz_localize("UTC").dt.tz_convert("Europe/Warsaw")

    out = pd.DataFrame({
        "station_code": df["station_code"], "dt": df["dt"],
        "temperature": df["temperature_2m"], "humidity": df["relative_humidity_2m"],
        "pressure": df["pressure_msl"], "pressure_trend": trend("pressure_msl"),
        "wind_speed": ws, "wind_gusts": df["wind_gusts_10m"], "wind_shear": shear,
        "precipitation": df["precipitation"],
        "cape": df["cape"].where(df["cape"] >= 0), "lifted_index": df["lifted_index"],
        "cin": -df["convective_inhibition"].abs().clip(upper=300.0),
        "cloud_cover": df["cloud_cover"],
        "dew_point_depression": df["temperature_2m"] - df["dew_point_2m"],
        "humidity_trend": trend("relative_humidity_2m"), "temperature_trend": trend("temperature_2m"),
        "month": local.dt.month, "hour": local.dt.hour,
    }).fillna(FEATURE_DEFAULTS)
    out["wind_gusts"] = out["wind_gusts"].fillna(out["wind_speed"])
    out["wind_shear"] = out["wind_shear"].fillna(((out["wind_gusts"] - out["wind_speed"]) / 3.6).clip(lower=0))
    out["cape_cin_ratio"] = out["cape"] / (out["cin"].abs() + 1.0)
    out["gust_speed_ratio"] = out["wind_gusts"] / (out["wind_speed"] + 1.0)
    return out


def prepare_joined_frame() -> pd.DataFrame:
    labels = pd.read_csv(LABELS_CSV, dtype={"station_code": str})
    raw = pd.read_csv(FEATURES_CSV, dtype={"station_code": str})
    if "time_utc" not in raw.columns:
        raise RuntimeError(f"{FEATURES_CSV.name} pochodzi ze starszej wersji (czas przesuniety wzgledem "
                           "etykiet UTC); uruchom ponownie fetch_openmeteo_history.py")
    labels["dt"] = pd.to_datetime(labels["time"])
    df = build_features(raw).merge(labels[["station_code", "dt", *LABEL_NAMES]],
                                   on=["station_code", "dt"], how="inner")
    return df.sort_values(["station_code", "dt"]).reset_index(drop=True)


def _proba_pos(clf, X) -> np.ndarray:
    p = clf.predict_proba(X)
    return p[:, 1] if p.shape[1] > 1 else np.zeros(len(X), dtype=float)


def _fit_calibrated(X_tr: pd.DataFrame, y_tr: np.ndarray):
    pos = int(y_tr.sum())
    if pos < 3:
        clf = DummyClassifier(strategy="prior")
        clf.fit(X_tr, y_tr)
        return clf
    spw = (len(y_tr) - pos) / pos
    base = XGBClassifier(
        n_estimators=250, max_depth=4, learning_rate=0.05,
        subsample=0.8, colsample_bytree=0.8, min_child_weight=3,
        reg_lambda=2.0, scale_pos_weight=spw,
        tree_method="hist", eval_metric="logloss", n_jobs=-1, random_state=42,
    )
    cv = 2 if pos < 10 else 3
    method = "sigmoid" if pos < 200 else "isotonic"
    clf = CalibratedClassifierCV(base, method=method, cv=cv)
    clf.fit(X_tr, y_tr)
    return clf


def propose_threshold(y: np.ndarray, proba: np.ndarray) -> float | None:
    """Prog (ulamek) o najwyzszym CSI na zbiorze walidacyjnym; None przy zbyt malej liczbie zdarzen."""
    if int(y.sum()) < MIN_EVENTS_FOR_THRESHOLD:
        return None
    best, best_csi = None, 0.0
    for thr in np.arange(2, 81) / 100.0:
        csi = verif_scores(y, proba, thr)["CSI"] or 0.0
        if csi > best_csi:
            best, best_csi = float(thr), csi
    return best


def _metrics(y: np.ndarray, proba: np.ndarray, y_tr: np.ndarray) -> dict:
    """None = metryka nieokreslona (brak zdarzen w tescie albo brak alertow)."""
    pred, pos = (proba >= 0.3).astype(int), int(y.sum())
    def r(v):
        return round(float(v), 4)
    return {
        "roc_auc": r(roc_auc_score(y, proba)) if 0 < pos < len(y) else None,
        "f1": r(f1_score(y, pred, zero_division=0)) if pos else None,
        "precision": r(precision_score(y, pred, zero_division=0)) if pred.any() else None,
        "recall": r(recall_score(y, pred, zero_division=0)) if pos else None,
        "brier": r(brier_score_loss(y, proba)) if pos else None,
        "positives_train": int(y_tr.sum()), "positives_test": pos,
    }


def _cell(v) -> str:
    return "—" if v is None else str(v)


def main(val_date: str = "2024-06-01", split_date: str = "2024-08-01"):
    if not LABELS_CSV.exists() or not FEATURES_CSV.exists():
        raise FileNotFoundError("Brak real_data/ (uruchom fetch_imgw_history.py i fetch_openmeteo_history.py)")

    df = prepare_joined_frame()
    n = len(df)
    if n < 500:
        raise RuntimeError(f"Za malo polaczonych wierszy: {n}")

    fit = df[df["dt"] < pd.Timestamp(val_date)]
    val = df[(df["dt"] >= pd.Timestamp(val_date)) & (df["dt"] < pd.Timestamp(split_date))]
    train = df[df["dt"] < pd.Timestamp(split_date)]
    test = df[df["dt"] >= pd.Timestamp(split_date)]

    models, metrics, verif, proposal = [], {}, {}, {}
    rows, thr_rows = [], []
    for cat_id in sorted(CATEGORIES):
        name = CATEGORIES[cat_id]
        y_fit, y_val, y_tr, y_te = (d[name].to_numpy(dtype=int) for d in (fit, val, train, test))

        # Prog dobierany na danych, ktorych model pomocniczy nie widzial; test nie bierze w tym udzialu
        thr = None
        if y_val.sum() >= MIN_EVENTS_FOR_THRESHOLD:
            thr = propose_threshold(y_val, _proba_pos(_fit_calibrated(fit[FEATURE_NAMES], y_fit), val[FEATURE_NAMES]))

        clf = _fit_calibrated(train[FEATURE_NAMES], y_tr)
        models.append(clf)
        proba = _proba_pos(clf, test[FEATURE_NAMES])
        m, v = _metrics(y_te, proba, y_tr), verif_scores(y_te, proba, DECISION[cat_id])
        metrics[name], verif[name] = m, v
        rows.append(f"| {name} | {m['positives_train']} | {m['positives_test']} | " + " | ".join(
            _cell(x) for x in (m["roc_auc"], m["f1"], v["CSI"], v["POD"], v["FAR"], v["BSS"], m["brier"])) + " |")

        cur = round(DECISION[cat_id] * 100)
        p = verif_scores(y_te, proba, thr) if thr is not None else None
        proposal[name] = {
            "current_yellow_pct": cur, "events_validation": int(y_val.sum()),
            "proposed_yellow_pct": round(thr * 100) if thr is not None else None,
            "test_current": v, "test_proposed": p,
        }

        def outcome(s):
            return "— | — | —" if s is None else f"{s['hits']}/{s['hits'] + s['misses']} | {s['false_alarms']} | {_cell(s['CSI'])}"
        thr_rows.append(f"| {name} | {int(y_val.sum())} | {cur}% | {outcome(v)} | "
                        f"{'—' if thr is None else f'{round(thr * 100)}%'} | {outcome(p)} |")
        print(f"  [{cat_id}] {name:<15} AUC={m['roc_auc']} CSI={v['CSI']} POD={v['POD']} FAR={v['FAR']} "
              f"prog {cur}% -> {proposal[name]['proposed_yellow_pct']}", flush=True)

    Xb = test[FEATURE_NAMES].iloc[:1000]
    t0 = time.perf_counter()
    for clf in models:
        _proba_pos(clf, Xb)
    infer_ms = round((time.perf_counter() - t0) * 1000, 1)

    macro = {k: macro_mean(metrics[name][k] for name in LABEL_NAMES) for k in ("roc_auc", "f1", "precision", "recall")}
    note = ("Jeden komplet klasyfikatorow dla wszystkich horyzontow; metryki dla +1h..+3h to gorne "
            "ograniczenie (archiwum NWP nie ma informacji o wyprzedzeniu prognozy).")
    summary = {
        "model_version": "v2_real",
        "source": "IMGW terminowe/synop 2024 + Open-Meteo Historical Forecast (best_match), czas UTC",
        "note": note,
        "n_samples": n,
        "stations": int(df["station_code"].nunique()),
        "split": {"train": len(train), "test": len(test), "cutoff": split_date,
                  "validation_from": val_date, "validation": len(val)},
        "macro": {h: macro for h in HORIZONS},
        "inference_ms_batch_5cat": infer_ms,
        "per_label": {h: metrics for h in HORIZONS},
        "threshold_proposal": proposal,
    }
    report = [
        "# Ewaluacja modelu v2_real (dane rzeczywiste IMGW + Open-Meteo 2024)", "",
        f"Próbki razem: **{n}** ({summary['stations']} stacji)  |  Trening (< {split_date}): **{len(train)}**  |  "
        f"Test (>= {split_date}): **{len(test)}**", "",
        "## Wyniki na zbiorze testowym (wspólne dla +0h..+3h)", "",
        "Model jest jeden dla wszystkich horyzontów: ETL podaje dla +h prognozę NWP na chwilę t0+h. Archiwum "
        "nie zawiera wyprzedzenia prognozy, więc dla +1h..+3h są to **górne ograniczenia** skuteczności.", "",
        "CSI / POD / FAR liczone przy obecnych progach żółtego alertu z `config/alert_thresholds.json`. "
        "„—” = metryka nieokreślona (brak zdarzeń albo brak alertów).", "",
        "| Kategoria | Zdarzenia (trening) | Zdarzenia (test) | ROC-AUC | F1@0.3 | CSI | POD | FAR | BSS | Brier |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|", *rows, "",
        "## Propozycja progów żółtego alertu (niewdrożona)", "",
        f"Próg o najwyższym CSI na walidacji ({val_date} – {split_date}, model uczony tylko na danych wcześniejszych), "
        f"oceniony na teście. Bez propozycji, gdy w walidacji jest mniej niż {MIN_EVENTS_FOR_THRESHOLD} zdarzeń. "
        "Progi w konfiguracji są wspólne dla v1 i v2_real, dlatego skrypt ich nie zmienia.", "",
        "| Kategoria | Zdarzenia (walidacja) | Próg obecny | Wykryte | Fałszywe alarmy | CSI "
        "| Próg proponowany | Wykryte | Fałszywe alarmy | CSI |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|", *thr_rows, "",
    ]

    save_artifact({
        "version": "v2_real",
        "feature_names": FEATURE_NAMES,
        "categories": CATEGORIES,
        "label_names": LABEL_NAMES,
        "horizons": HORIZONS,
        "models": {h: models for h in HORIZONS},
        "metrics": summary,
    }, OUT_MODEL)
    OUT_METRICS.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    OUT_VERIF.write_text(json.dumps({"model_version": "v2_real", "note": note, "horizons": {h: verif for h in HORIZONS}},
                                    indent=2, ensure_ascii=False), encoding="utf-8")
    OUT_REPORT.write_text("\n".join(report), encoding="utf-8")
    print(f"Zapisano model: {OUT_MODEL}")
    print(f"Macro ROC-AUC (test, bez kategorii bez zdarzen) = {macro['roc_auc']}")


if __name__ == "__main__":
    main()
