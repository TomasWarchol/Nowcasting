"""
model.py
========
Ladowanie artefaktu modelu i inferencja wsadowa.

Artefakt (joblib) zawiera per-horyzont liste kalibrowanych klasyfikatorow
(kolejnosc wg CategoryID 1..5), liste cech, mapowanie kategorii i metryki.
"""

from __future__ import annotations
from pathlib import Path

import numpy as np
import xgboost as xgb
import joblib

from config import DEFAULT_MODEL, alert_level
from feature_engineering import build_feature_vector, FEATURE_NAMES


class UnknownHorizonError(ValueError):
    """Horyzont spoza listy horyzontow modelu (blad klienta -> 422)."""


def _validate(artifact) -> None:
    """Sprawdza artefakt PRZED podmiana dzialajacego modelu."""
    if not isinstance(artifact, dict):
        raise ValueError("Plik nie zawiera artefaktu modelu")
    missing = {"version", "feature_names", "categories", "horizons", "models"} - artifact.keys()
    if missing:
        raise ValueError(f"Artefakt modelu bez pol: {sorted(missing)}")
    if artifact["feature_names"] != FEATURE_NAMES:
        raise ValueError("Niezgodnosc listy cech modelu z feature_engineering.FEATURE_NAMES")
    probe = np.array([build_feature_vector({"month": 1, "hour": 0})], dtype=float)
    for h in artifact["horizons"]:
        clfs = artifact["models"].get(h) or []
        if len(clfs) != len(artifact["categories"]):
            raise ValueError(f"Niekompletny zestaw klasyfikatorow dla horyzontu {h}")
        for clf in clfs:
            clf.predict_proba(probe)   # wykrywa tez niezgodnosc wersji bibliotek


class NowcastingModel:
    def __init__(self):
        self.artifact = None
        self.path: Path | None = None

    @property
    def loaded(self) -> bool:
        return self.artifact is not None

    @property
    def version(self) -> str | None:
        return self.artifact["version"] if self.loaded else None

    def load(self, path: Path | str = DEFAULT_MODEL):
        path = Path(path)
        artifact = joblib.load(path)
        _validate(artifact)
        self.artifact = artifact
        self.path = path
        return self

    def info(self) -> dict:
        a = self.artifact
        return {
            "version": a["version"],
            "feature_names": a["feature_names"],
            "categories": a["categories"],
            "horizons": a["horizons"],
            "metrics": a.get("metrics", {}),
        }

    def predict(self, vectors: list[dict]) -> list[dict]:
        """Zwraca liste predykcji.
        Jesli wektor ma ustawione `forecast_period` (np. '+2h'), liczy predykcje tylko dla
        tego horyzontu na jego dedykowanym wektorze; w przeciwnym razie liczy wszystkie horyzonty."""
        if not self.loaded:
            raise RuntimeError("Model nie zaladowany")

        art = self.artifact   # migawka: /model/switch moze podmienic model w trakcie
        X = np.array([build_feature_vector(v) for v in vectors], dtype=float)
        categories = art["categories"]   # {id: name}
        cat_ids = sorted(categories)
        known_horizons = set(art["horizons"])

        # Grupowanie indeksow wektorow po docelowym horyzoncie (None = wszystkie horyzonty)
        groups: dict[str | None, list[int]] = {}
        for idx, v in enumerate(vectors):
            fp = v.get("forecast_period")
            if fp is not None and fp not in known_horizons:
                raise UnknownHorizonError(f"Nieznany forecast_period: {fp}")
            groups.setdefault(fp, []).append(idx)

        results = []
        for fp, idxs in groups.items():
            target_horizons = art["horizons"] if fp is None else [fp]
            X_sub = X[idxs]
            for h in target_horizons:
                probas = []
                for clf in art["models"][h]:
                    pr = clf.predict_proba(X_sub)
                    probas.append(pr[:, 1] if pr.shape[1] > 1 else np.zeros(len(X_sub), dtype=float))
                for pos, orig_idx in enumerate(idxs):
                    v = vectors[orig_idx]
                    cats = []
                    for j, cat_id in enumerate(cat_ids):
                        p = round(float(probas[j][pos]) * 100.0, 2)
                        cats.append({
                            "category_id": cat_id,
                            "category": categories[cat_id],
                            "probability_pct": p,
                            "alert_level": alert_level(cat_id, p),
                        })
                    results.append({
                        "location_id": v["location_id"],
                        "vector_id": v.get("vector_id"),
                        "forecast_period": h,
                        "categories": cats,
                    })
        return results

    @staticmethod
    def _base_boosters(clf) -> list:
        """Boostery XGBoost wszystkich foldow kalibracji (pusta lista dla DummyClassifier)."""
        ests = [cc.estimator for cc in getattr(clf, "calibrated_classifiers_", None) or []]
        return [e.get_booster() for e in ests if hasattr(e, "get_booster")]

    def explain(self, vectors: list[dict], horizon: str = "+0h", top_k: int = 6) -> list[dict]:
        """Wyjasnialnosc SHAP (natywne pred_contribs XGBoost): wklad cech w predykcje.
        Dodatni wklad zwieksza szanse zjawiska, ujemny zmniejsza.
        Predykcja jest srednia z foldow kalibracji, wiec wklady tez usredniamy po foldach
        (skala log-odds przed kalibracja, nie punkty procentowe)."""
        if not self.loaded:
            raise RuntimeError("Model nie zaladowany")
        if horizon not in self.artifact["models"]:
            raise UnknownHorizonError(f"Nieznany horyzont: {horizon}")
        feats = self.artifact["feature_names"]
        X = np.array([build_feature_vector({**v, "forecast_period": v.get("forecast_period") or horizon})
                      for v in vectors], dtype=float)
        dmat = xgb.DMatrix(X, feature_names=feats)
        categories = self.artifact["categories"]
        cat_ids = sorted(categories)

        contribs = []
        for clf in self.artifact["models"][horizon]:
            boosters = self._base_boosters(clf)
            if boosters:
                contribs.append(np.mean([b.predict(dmat, pred_contribs=True) for b in boosters], axis=0))
            else:
                contribs.append(np.zeros((len(vectors), len(feats) + 1), dtype=float))
        results = []
        for i, v in enumerate(vectors):
            cats = []
            for j, cat_id in enumerate(cat_ids):
                c = contribs[j][i]
                pairs = sorted(zip(feats, c[:-1].tolist()), key=lambda p: -abs(p[1]))[:top_k]
                cats.append({
                    "category_id": cat_id,
                    "category": categories[cat_id],
                    "bias": round(float(c[-1]), 3),
                    "contributions": [
                        {"feature": n, "value": round(float(X[i][feats.index(n)]), 2),
                         "shap": round(float(s), 3)} for n, s in pairs],
                })
            results.append({"location_id": v["location_id"], "vector_id": v.get("vector_id"), "horizon": horizon, "categories": cats})
        return results


# Singleton wspoldzielony przez aplikacje FastAPI
model = NowcastingModel()
