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
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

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
LOCAL_TZ = ZoneInfo("Europe/Warsaw")
CYCLE_LOCK_NAME = "Nowcasting_ETL_Cycle"


class CycleBusyError(RuntimeError):
    """Inny cykl ETL (scheduler, dashboard, reczne uruchomienie) jest w toku."""


def to_local(dt_utc: datetime) -> datetime:
    """Czas UTC (ze strefa) -> naiwny czas Europe/Warsaw, czyli konwencja Dim_Czas."""
    return dt_utc.astimezone(LOCAL_TZ).replace(tzinfo=None)


def now_local() -> datetime:
    """Naiwny czas Europe/Warsaw niezaleznie od TZ systemu (kontenery dzialaja w UTC)."""
    return to_local(datetime.now(timezone.utc))


def add_hours_local(dt: datetime, hours: int) -> datetime:
    """dt + h godzin rzeczywistych w naiwnym czasie lokalnym (poprawnie przez zmiane czasu)."""
    return to_local(dt.replace(tzinfo=LOCAL_TZ).astimezone(timezone.utc) + timedelta(hours=hours))


def nwp_valid_time(gen_time: datetime, hours: int) -> datetime:
    """Pelna godzina lokalna, ktorej dotycza cechy horyzontu +hours. Ekstrakcja bierze krok NWP
    NAJBLIZSZY chwili cyklu (extract.nwp_window), wiec cykl o 12:40 uzywa danych z 13:00."""
    hour = gen_time.replace(minute=0, second=0, microsecond=0)
    if gen_time - hour > timedelta(minutes=30):
        hours += 1
    return add_hours_local(hour, hours)


def _odbc_value(value: str) -> str:
    """Wartosc w klamrach: haslo moze zawierac ; = { } bez psucia connection stringa."""
    return "{" + value.replace("}", "}}") + "}"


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
                f"UID={_odbc_value(usr)};PWD={_odbc_value(pwd)};Encrypt=yes;TrustServerCertificate=yes;")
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


_DAY_NAMES = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
_MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July",
                "August", "September", "October", "November", "December")
_SEASONS = {12: "Zima", 1: "Zima", 2: "Zima", 3: "Wiosna", 4: "Wiosna", 5: "Wiosna",
            6: "Lato", 7: "Lato", 8: "Lato", 9: "Jesien", 10: "Jesien", 11: "Jesien"}


def time_dimension_row(dt: datetime) -> dict:
    """Wiersz Dim_Czas. Konwencja jak w 09_generate_dim_czas.sql: DayOfWeek 1=niedziela..7=sobota,
    nazwy angielskie (stale, niezalezne od locale)."""
    dow = dt.isoweekday() % 7 + 1
    return {
        "tk": time_key(dt), "dt": dt, "d": dt.date(), "t": dt.time(),
        "y": dt.year, "mo": dt.month, "day": dt.day, "h": dt.hour, "mi": dt.minute,
        "q": (dt.month - 1) // 3 + 1, "dow": dow,
        "down": _DAY_NAMES[dow - 1], "mn": _MONTH_NAMES[dt.month - 1],
        "we": 1 if dow in (1, 7) else 0, "se": _SEASONS[dt.month],
    }


def ensure_time_key(conn, dt: datetime) -> int:
    """Zwraca TimeKey dla zaokraglonego czasu; wstawia wiersz do Dim_Czas, jesli brak."""
    dt = round_to_15min(dt)
    tk = time_key(dt)
    exists = conn.execute(text("SELECT 1 FROM dw.Dim_Czas WHERE TimeKey=:tk"), {"tk": tk}).fetchone()
    if not exists:
        # UPDLOCK+HOLDLOCK: dwa procesy nie wstawia tego samego klucza (naruszenie PK)
        conn.execute(text("""
            INSERT INTO dw.Dim_Czas
                (TimeKey, FullDateTime, DateOnly, TimeOnly, Year, Month, Day, Hour, Minute,
                 Quarter, DayOfWeek, DayOfWeekName, MonthName, IsWeekend, Season)
            SELECT :tk, :dt, :d, :t, :y, :mo, :day, :h, :mi,
                   :q, :dow, :down, :mn, :we, :se
            WHERE NOT EXISTS (SELECT 1 FROM dw.Dim_Czas WITH (UPDLOCK, HOLDLOCK) WHERE TimeKey = :tk2)
        """), {**time_dimension_row(dt), "tk2": tk})
    return tk


@contextmanager
def cycle_lock(engine):
    """Miedzyprocesowa blokada cyklu ETL (sp_getapplock na osobnym polaczeniu).
    Wlascicielem jest sesja, wiec po padzie procesu SQL Server zwalnia ja sam."""
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        rc = conn.execute(text("""
            SET NOCOUNT ON;
            DECLARE @rc INT;
            EXEC @rc = sp_getapplock @Resource = :res, @LockMode = 'Exclusive',
                                     @LockOwner = 'Session', @LockTimeout = 0;
            SELECT @rc;
        """), {"res": CYCLE_LOCK_NAME}).scalar()
        if rc is None or rc < 0:
            raise CycleBusyError("Inny cykl ETL jest w toku; sprobuj ponownie za chwile")
        try:
            yield
        finally:
            try:
                conn.execute(text("EXEC sp_releaseapplock @Resource = :res, @LockOwner = 'Session'"),
                             {"res": CYCLE_LOCK_NAME})
            except Exception:
                conn.invalidate()   # zerwanie sesji tez zwalnia blokade


def audit_start(conn, package_name: str) -> int:
    row = conn.execute(text("""
        INSERT INTO dw.ETL_AuditLog (PackageName, ExecutionStart, Status)
        OUTPUT INSERTED.AuditID
        VALUES (:p, SYSDATETIME(), 'Running')
    """), {"p": package_name}).fetchone()
    return row[0]


def audit_abandoned(conn) -> None:
    """Zamyka wpisy 'Running' po zabitych procesach. Wywolywac tylko pod cycle_lock:
    skoro blokada jest nasza, zaden inny cykl nie jest w toku."""
    conn.execute(text("""
        UPDATE dw.ETL_AuditLog
        SET Status='Failed', ExecutionEnd=SYSDATETIME(), ErrorMessage='Cykl przerwany (proces zakonczony)'
        WHERE Status='Running'
    """))


def audit_finish(conn, audit_id: int, status: str, *, extracted=None, transformed=None,
                 loaded=None, predictions=None, error=None):
    conn.execute(text("""
        UPDATE dw.ETL_AuditLog
        SET ExecutionEnd=SYSDATETIME(), Status=:s, RowsExtracted=:e,
            RowsTransformed=:t, RowsLoaded=:l, PredictionsGenerated=:p, ErrorMessage=:err
        WHERE AuditID=:id
    """), {"s": status, "e": extracted, "t": transformed, "l": loaded,
           "p": predictions, "err": error, "id": audit_id})
