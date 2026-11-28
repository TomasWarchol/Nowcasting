"""
db.py
=====
Polaczenie z baza Nowcasting (SQL Server LocalDB / SQL Server w Dockerze)
+ helpery wspoldzielone przez kroki ETL (klucz czasowy Dim_Czas, audyt).
Obsluguje nadpisania przez zmienne srodowiskowe (12-factor config).
"""

from __future__ import annotations
import json
import os
import urllib.parse
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, text

CONFIG = json.loads((Path(__file__).resolve().parent.parent / "config" / "api_config.json")
                    .read_text(encoding="utf-8"))

# Nadpisania zmiennymi srodowiskowymi (Docker / produkcja)
_ml_base = (os.getenv("NOWCASTING_ML_URL") or "").strip().rstrip("/")
if _ml_base:
    CONFIG.setdefault("ml_service", {}).update({
        "predict_url": f"{_ml_base}/predict",
        "explain_url": f"{_ml_base}/explain",
        "health_url": f"{_ml_base}/health",
    })

_notif = CONFIG.setdefault("notifications", {})
if os.getenv("NOWCASTING_WEBHOOK_URL"):
    _notif["webhook_url"] = os.getenv("NOWCASTING_WEBHOOK_URL", "").strip()
if os.getenv("NOWCASTING_TELEGRAM_BOT_TOKEN"):
    _notif["telegram_bot_token"] = os.getenv("NOWCASTING_TELEGRAM_BOT_TOKEN", "").strip()
if os.getenv("NOWCASTING_TELEGRAM_CHAT_ID"):
    _notif["telegram_chat_id"] = os.getenv("NOWCASTING_TELEGRAM_CHAT_ID", "").strip()

DB = CONFIG["database"]


def build_odbc_string(server: str | None = None, database: str | None = None,
                      driver: str | None = None, user: str | None = None,
                      password: str | None = None) -> str:
    """Buduje connection string ODBC dla LocalDB (Trusted_Connection) lub SQL Auth (Docker)."""
    srv = server or os.getenv("NOWCASTING_DB_SERVER") or DB["default_server"]
    dbn = database or os.getenv("NOWCASTING_DB_NAME") or DB["database"]
    drv = driver or os.getenv("NOWCASTING_DB_DRIVER") or DB["driver"]
    usr = user if user is not None else os.getenv("NOWCASTING_DB_USER")
    pwd = password if password is not None else os.getenv("NOWCASTING_DB_PASSWORD")

    if usr and pwd:
        return (f"DRIVER={{{drv}}};SERVER={srv};DATABASE={dbn};"
                f"UID={usr};PWD={pwd};Encrypt=yes;TrustServerCertificate=yes;")
    return f"DRIVER={{{drv}}};SERVER={srv};DATABASE={dbn};Trusted_Connection=yes;"


def get_engine(server: str | None = None, database: str | None = None,
               isolation_level: str | None = None):
    odbc = build_odbc_string(server=server, database=database)
    url = "mssql+pyodbc:///?odbc_connect=" + urllib.parse.quote_plus(odbc)
    kwargs = {"fast_executemany": True, "pool_pre_ping": True}
    if isolation_level:
        kwargs["isolation_level"] = isolation_level
    return create_engine(url, **kwargs)


def round_to_15min(dt: datetime) -> datetime:
    return dt.replace(minute=(dt.minute // 15) * 15, second=0, microsecond=0)


def time_key(dt: datetime) -> int:
    return int(dt.strftime("%Y%m%d%H%M"))


def ensure_time_key(conn, dt: datetime) -> int:
    """Zwraca TimeKey dla zaokraglonego czasu; wstawia wiersz do Dim_Czas, jesli brak."""
    dt = round_to_15min(dt)
    tk = time_key(dt)
    exists = conn.execute(text("SELECT 1 FROM dw.Dim_Czas WHERE TimeKey=:tk"), {"tk": tk}).fetchone()
    if not exists:
        seasons = {12: "Zima", 1: "Zima", 2: "Zima", 3: "Wiosna", 4: "Wiosna", 5: "Wiosna",
                   6: "Lato", 7: "Lato", 8: "Lato", 9: "Jesien", 10: "Jesien", 11: "Jesien"}
        conn.execute(text("""
            INSERT INTO dw.Dim_Czas
                (TimeKey, FullDateTime, DateOnly, TimeOnly, Year, Month, Day, Hour, Minute,
                 Quarter, DayOfWeek, DayOfWeekName, MonthName, IsWeekend, Season)
            VALUES (:tk, :dt, :d, :t, :y, :mo, :day, :h, :mi,
                    :q, :dow, :down, :mn, :we, :se)
        """), {
            "tk": tk, "dt": dt, "d": dt.date(), "t": dt.time(),
            "y": dt.year, "mo": dt.month, "day": dt.day, "h": dt.hour, "mi": dt.minute,
            "q": (dt.month - 1) // 3 + 1, "dow": dt.isoweekday(),
            "down": dt.strftime("%A"), "mn": dt.strftime("%B"),
            "we": 1 if dt.isoweekday() >= 6 else 0, "se": seasons[dt.month],
        })
    return tk


def audit_start(conn, package_name: str) -> int:
    row = conn.execute(text("""
        INSERT INTO dw.ETL_AuditLog (PackageName, ExecutionStart, Status)
        OUTPUT INSERTED.AuditID
        VALUES (:p, SYSDATETIME(), 'Running')
    """), {"p": package_name}).fetchone()
    return row[0]


def audit_finish(conn, audit_id: int, status: str, *, extracted=None, transformed=None,
                 loaded=None, predictions=None, error=None):
    conn.execute(text("""
        UPDATE dw.ETL_AuditLog
        SET ExecutionEnd=SYSDATETIME(), Status=:s, RowsExtracted=:e,
            RowsTransformed=:t, RowsLoaded=:l, PredictionsGenerated=:p, ErrorMessage=:err
        WHERE AuditID=:id
    """), {"s": status, "e": extracted, "t": transformed, "l": loaded,
           "p": predictions, "err": error, "id": audit_id})
