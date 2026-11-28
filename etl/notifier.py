"""
notifier.py
===========
Etap 4: modul powiadomien z histereza (cooldown_minutes) dla alertow ORANGE/RED.
Zapisuje zdarzenia do dw.Alert_NotificationLog oraz etl/alerts_log.jsonl, a jesli
skonfigurowano webhook_url lub Telegram w config/api_config.json - wysyla HTTP POST.
"""

from __future__ import annotations
import json
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from sqlalchemy import text

from db import get_engine, CONFIG

LOG_PATH = Path(__file__).resolve().parent / "alerts_log.jsonl"


def dispatch_alerts(engine) -> int:
    ncfg = CONFIG.get("notifications", {})
    if not ncfg.get("enabled", True):
        return 0

    cooldown = int(ncfg.get("cooldown_minutes", 60))
    min_level = str(ncfg.get("min_level", "ORANGE")).upper()
    levels = ("RED",) if min_level == "RED" else ("ORANGE", "RED")
    cutoff = datetime.now() - timedelta(minutes=cooldown)
    sent = 0

    with engine.begin() as conn:
        rows = conn.execute(text("""
            WITH latest AS (
                SELECT LocationID, CategoryID, ForecastPeriod, Probability_Pct, AlertLevel,
                       ROW_NUMBER() OVER (PARTITION BY LocationID, CategoryID, ForecastPeriod
                                          ORDER BY TimeKey DESC, PredictionID DESC) AS rn
                FROM dw.Fact_Predykcje_Modelu
                WHERE ModelVersion <> 'demo-seq' AND ForecastPeriod = '+0h'
            )
            SELECT p.LocationID, l.CityName, p.CategoryID, k.CategoryName,
                   p.ForecastPeriod, p.Probability_Pct, p.AlertLevel
            FROM latest p
            JOIN dw.Dim_Lokalizacja l ON p.LocationID = l.LocationID
            JOIN dw.Dim_Kategorie_Zjawisk k ON p.CategoryID = k.CategoryID
            WHERE p.rn = 1 AND p.AlertLevel IN ('ORANGE', 'RED')
            ORDER BY p.Probability_Pct DESC
        """)).fetchall()

        for r in rows:
            loc_id, city, cat_id, cat_name, fp, prob, level = (
                int(r[0]), r[1], int(r[2]), r[3], r[4], float(r[5]), r[6]
            )
            if level not in levels:
                continue

            recent = conn.execute(text("""
                SELECT 1 FROM dw.Alert_NotificationLog
                WHERE LocationID=:loc AND CategoryID=:cat AND AlertLevel=:al AND SentAt >= :cut
            """), {"loc": loc_id, "cat": cat_id, "al": level, "cut": cutoff}).fetchone()
            if recent:
                continue

            msg = f"[{level}] {city}: {cat_name} ({prob:.1f}%, {fp})"
            channel = "jsonl"
            status = "logged"

            webhook = (ncfg.get("webhook_url") or "").strip()
            tg_tok = (ncfg.get("telegram_bot_token") or "").strip()
            tg_chat = (ncfg.get("telegram_chat_id") or "").strip()

            if webhook:
                try:
                    httpx.post(webhook, json={"text": msg, "city": city, "category": cat_name,
                                              "probability_pct": prob, "level": level}, timeout=5.0)
                    channel, status = "webhook", "sent"
                except Exception:
                    status = "webhook_error"
            elif tg_tok and tg_chat:
                try:
                    httpx.post(f"https://api.telegram.org/bot{tg_tok}/sendMessage",
                               json={"chat_id": tg_chat, "text": msg}, timeout=5.0)
                    channel, status = "telegram", "sent"
                except Exception:
                    status = "telegram_error"

            conn.execute(text("""
                INSERT INTO dw.Alert_NotificationLog
                    (LocationID, CategoryID, ForecastPeriod, AlertLevel, Probability_Pct, Channel, Status, Message)
                VALUES (:loc, :cat, :fp, :al, :pr, :ch, :st, :msg)
            """), {"loc": loc_id, "cat": cat_id, "fp": fp, "al": level,
                   "pr": prob, "ch": channel, "st": status, "msg": msg[:500]})

            with LOG_PATH.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": datetime.now().isoformat(timespec="seconds"),
                                    "level": level, "city": city, "category": cat_name,
                                    "prob": prob, "channel": channel, "status": status},
                                   ensure_ascii=False) + "\n")
            sent += 1

    print(f"  [notifier] wyslano/zalogowano {sent} nowych powiadomien (cooldown {cooldown}m)")
    return sent


if __name__ == "__main__":
    dispatch_alerts(get_engine())
