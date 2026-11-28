"""Bramka jakosci modelu ML (sekcja 12.2 dokumentacji)."""


def test_artifact_structure(model_artifact):
    a = model_artifact
    assert len(a["feature_names"]) == 19
    assert len(a["categories"]) == 5
    assert {"+0h", "+1h", "+2h", "+3h"}.issubset(set(a["horizons"]))
    for h in a["horizons"]:
        assert len(a["models"][h]) == 5


def test_roc_auc_gate(model_artifact):
    """Bramka jakosci: nowcast (T+0) mocny, T+1h przyzwoity.
    Model jest celowo skalibrowany do realistycznych, RZADKICH zjawisk - skill
    spada z wyprzedzeniem (jak w realnym nowcastingu), wiec progi sa realistyczne."""
    macro = model_artifact["metrics"]["macro"]
    assert macro["+0h"]["roc_auc"] >= 0.80
    assert macro["+1h"]["roc_auc"] >= 0.75


def test_per_category_roc_auc(model_artifact):
    """Kazda kategoria dla nowcastu (T+0) musi miec ROC-AUC >= 0.70."""
    per = model_artifact["metrics"]["per_label"]
    for cat, m in per["+0h"].items():
        assert m["roc_auc"] >= 0.70, f"+0h/{cat} ROC-AUC={m['roc_auc']}"


def test_inference_latency(model_artifact):
    """Czas inferencji (5 kat x 1000) <= 5000 ms (cel <=2000)."""
    assert model_artifact["metrics"]["inference_ms_batch1000_5cat"] <= 5000
