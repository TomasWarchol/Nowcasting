"""
notifier.py
===========
Etap 4: modul powiadomien z histereza (cooldown_minutes) dla alertow ORANGE/RED.
Zapisuje zdarzenia do dw.Alert_NotificationLog oraz etl/alerts_log.jsonl, a jesli
skonfigurowano webhook_url lub Telegram w config/api_config.json - wysyla HTTP POST.
Uwzglednia tylko biezace predykcje z realnych danych (DataSource='LIVE').
"""

from __future__ import annotations
import json
import logging
from datetime import timedelta
from pathlib import Path

import httpx
from sqlalchemy import text

from db import CONFIG, now_local, time_key

LOG_PATH = Path(__file__).resolve().parent / "alerts_log.jsonl"
MAX_SEND_FAILURES = 3   # po tylu bledach z rzedu nie probujemy dalej w tym cyklu

# httpx loguje na INFO pelny URL, a adres Telegrama zawiera token bota
logging.getLogger("httpx").setLevel(logging.WARNING)


def _pending_alerts(conn, levels: tuple, cooldown_min: int, channel: str) -> list:
    """Biezace alerty +0h bez udanego powiadomienia w okresie cooldown (czas liczy SQL Server).
    Nieudana wysylka nie uruchamia cooldownu, wiec jest ponawiana w nastepnym cyklu.
    Sam wpis do logu ('logged') liczy sie tylko bez kanalu HTTP: proces bez skonfigurowanego
    kanalu nie moze wyciszyc tego, ktory naprawde wysyla."""
    return conn.execute(text("""
        WITH latest AS (
            SELECT LocationID, CategoryID, ForecastPeriod, Probability_Pct, AlertLevel,
                   ROW_NUMBER() OVER (PARTITION BY LocationID, CategoryID
                                      ORDER BY PredictionID DESC) AS rn
            FROM dw.Fact_Predykcje_Modelu
            WHERE TimeKey >= :min_tk AND ForecastPeriod = '+0h'
              AND DataSource = 'LIVE' AND ModelVersion <> 'demo-seq'
        )
        SELECT p.LocationID, l.CityName, p.CategoryID, k.CategoryName,
               p.ForecastPeriod, p.Probability_Pct, p.AlertLevel
        FROM latest p
        JOIN dw.Dim_Lokalizacja l ON p.LocationID = l.LocationID
        JOIN dw.Dim_Kategorie_Zjawisk k ON p.CategoryID = k.CategoryID
        WHERE p.rn = 1 AND l.IsActive = 1 AND p.AlertLevel IN (:lvl1, :lvl2)
          AND NOT EXISTS (
              SELECT 1 FROM dw.Alert_NotificationLog n
              WHERE n.LocationID = p.LocationID AND n.CategoryID = p.CategoryID
                AND n.AlertLevel = p.AlertLevel
                AND (n.Status = 'sent' OR (n.Status = 'logged' AND :channel = 'jsonl'))
                AND n.SentAt >= DATEADD(MINUTE, -CAST(:cooldown AS INT), SYSDATETIME()))
        ORDER BY p.Probability_Pct DESC
    """), {"min_tk": time_key(now_local() - timedelta(hours=1)),
           "lvl1": levels[0], "lvl2": levels[-1], "cooldown": cooldown_min,
           "channel": channel}).fetchall()


def _channel(ncfg: dict) -> tuple[str, str]:
    """(kanal, url); kanal 'jsonl' oznacza tylko zapis do logu."""
    webhook = (ncfg.get("webhook_url") or "").strip()
    token = (ncfg.get("telegram_bot_token") or "").strip()
    if webhook:
        return "webhook", webhook
    if token and (ncfg.get("telegram_chat_id") or "").strip():
        return "telegram", f"https://api.telegram.org/bot{token}/sendMessage"
    return "jsonl", ""


def _post(url: str, payload: dict) -> str | None:
    """Wysyla powiadomienie. Zwraca opis bledu bez URL (URL zawiera token) albo None."""
    try:
        r = httpx.post(url, json=payload, timeout=5.0)
        return None if r.is_success else f"HTTP {r.status_code}"
    except Exception as e:
        return type(e).__name__


def dispatch_alerts(engine) -> int:
    """Zwraca liczbe powiadomien wyslanych (albo zapisanych, gdy brak kanalu HTTP)."""
    ncfg = CONFIG.get("notifications", {})
    if not ncfg.get("enabled", True):
        return 0

    cooldown = int(ncfg.get("cooldown_minutes", 60))
    min_level = str(ncfg.get("min_level", "ORANGE")).upper()
    levels = ("RED",) if min_level == "RED" else ("ORANGE", "RED")
    channel, url = _channel(ncfg)

    with engine.begin() as conn:
        rows = _pending_alerts(conn, levels, cooldown, channel)

    # Wysylka HTTP poza transakcja; wynik kazdej zapisujemy od razu, zeby po bledzie nie dublowac
    sent = failed = failures_in_row = 0
    for r in rows:
        loc_id, city, cat_id, cat_name, fp, prob, level = (
            int(r[0]), r[1], int(r[2]), r[3], r[4], float(r[5]), r[6]
        )
        msg = f"[{level}] {city}: {cat_name} ({prob:.1f}%, {fp})"
        status = "logged"
        if channel != "jsonl":
            payload = ({"text": msg, "city": city, "category": cat_name,
                        "probability_pct": prob, "level": level} if channel == "webhook"
                       else {"chat_id": ncfg["telegram_chat_id"].strip(), "text": msg})
            error = _post(url, payload)
            status = f"{channel}_error" if error else "sent"
            failures_in_row = failures_in_row + 1 if error else 0
            failed += bool(error)
            if error:
                print(f"  [notifier] blad wysylki ({channel}): {error}")

        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO dw.Alert_NotificationLog
                    (LocationID, CategoryID, ForecastPeriod, AlertLevel, Probability_Pct, Channel, Status, Message)
                VALUES (:loc, :cat, :fp, :al, :pr, :ch, :st, :msg)
            """), {"loc": loc_id, "cat": cat_id, "fp": fp, "al": level,
                   "pr": prob, "ch": channel, "st": status, "msg": msg[:500]})
        _append_log({"ts": now_local().isoformat(timespec="seconds"), "level": level, "city": city,
                     "category": cat_name, "prob": prob, "channel": channel, "status": status})
        sent += status in ("sent", "logged")
        if failures_in_row >= MAX_SEND_FAILURES:
            print(f"  [notifier] kanal {channel} nie dziala; pozostale alerty w nastepnym cyklu")
            break

    print(f"  [notifier] wyslano/zalogowano {sent} nowych powiadomien, bledy: {failed} (cooldown {cooldown}m)")
    return sent


def _append_log(entry: dict) -> None:
    try:
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as e:
        print(f"  [notifier] nie zapisano {LOG_PATH.name}: {e}")
