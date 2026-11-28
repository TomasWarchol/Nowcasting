"""
export_data.py
==============
Eksport najnowszych predykcji z DW do statycznego pliku data/predictions.json,
aby mape mozna bylo otworzyc bez uruchomionego serwera (tryb offline/prezentacja).
"""

from __future__ import annotations
import json
from pathlib import Path

from server import fetch_predictions

OUT = Path(__file__).resolve().parent / "data" / "predictions.json"


def main():
    data = fetch_predictions()
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Zapisano {len(data['locations'])} lokalizacji -> {OUT}")


if __name__ == "__main__":
    main()
