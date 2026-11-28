"""
start.py
========
Glowny punkt startowy dla Visual Studio 2022 i VS Code (klawisz F5).
Automatycznie sprawdza/inicjalizuje:
  1. Baze danych SQL Server (LocalDB lub z .env) + 280 lokalizacji,
  2. Model ML (jesli brak model_v1.pkl po swiezym `git clone` -> trenuje automatycznie),
  3. Mikroserwis ML (FastAPI :8000),
  4. Realny cykl ETL (Open-Meteo + IMGW) lub tryb cykliczny (--loop),
  5. Dashboard mapy (FastAPI :8050) + otwarcie przegladarki.

Zatrzymanie w Visual Studio / Ctrl+C czysto zamyka wszystkie procesy potomne.
"""

from __future__ import annotations
import argparse
import os
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "etl"))


def _open_browser(url: str) -> None:
    """Niezawodnie otwiera domyslna przegladarke na Windows i innych OS."""
    try:
        if os.name == "nt" and hasattr(os, "startfile"):
            os.startfile(url)
            return
    except Exception:
        pass
    webbrowser.open(url)


def _wait_http(url: str, timeout: float = 40.0) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.6)
    return False


def _ensure_database() -> None:
    print("[1/5] Sprawdzanie bazy danych...", flush=True)
    from sqlalchemy import text
    from db import get_engine

    try:
        with get_engine().connect() as conn:
            cnt = int(conn.execute(text(
                "SELECT COUNT(*) FROM dw.Dim_Lokalizacja WHERE IsActive=1"
            )).scalar() or 0)
            if cnt >= 200:
                print(f"  Baza gotowa ({cnt} aktywnych lokalizacji).", flush=True)
                return
    except Exception:
        pass

    print("  Inicjalizacja bazy danych i zasilanie 280 lokalizacji...", flush=True)
    subprocess.run([sys.executable, str(ROOT / "database" / "deploy_database.py")], check=True)


def _ensure_model() -> None:
    ver = os.getenv("NOWCASTING_MODEL_VERSION", "v1").strip() or "v1"
    model_path = ROOT / "ml_service" / "models" / f"model_{ver}.pkl"
    verif_path = ROOT / "ml_training" / "verification.json"

    print(f"[2/5] Sprawdzanie modelu ML ({model_path.name})...", flush=True)
    if not model_path.exists():
        print("  Brak artefaktu modelu po swiezym klonie — trenuje model bazowy v1...", flush=True)
        subprocess.run([sys.executable, "train_model.py"], cwd=str(ROOT / "ml_training"), check=True)
    if not verif_path.exists():
        subprocess.run([sys.executable, "verification.py"], cwd=str(ROOT / "ml_training"), check=True)
    print("  Model ML gotowy.", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="Launcher Nowcasting dla Visual Studio / VS Code")
    ap.add_argument("--loop", action="store_true", help="uruchom cykliczny ETL w tle co --interval s")
    ap.add_argument("--interval", type=int, default=900, help="interwal ETL w sekundach (domyslnie 900)")
    ap.add_argument("--skip-etl", action="store_true", help="pomin cykl ETL przy starcie")
    ap.add_argument("--no-browser", action="store_true", help="nie otwieraj automatycznie przegladarki")
    args = ap.parse_args()

    print("=" * 60)
    print("  NOWCASTING — System Ostrzezen Pogodowych (Polska)")
    print("=" * 60)

    if sys.version_info >= (3, 15):
        print(f"\n[UWAGA] Uzywasz Pythona {sys.version.split()[0]} (wersja testowa/alpha).")
        print("Debugger Visual Studio 2022 nie obsluguje jeszcze Pythona 3.15.")
        print("W Visual Studio -> Solution Explorer -> Python Environments wybierz Python 3.13 (64-bit).\n")

    for mod in ("fastapi", "uvicorn", "sqlalchemy", "pyodbc", "xgboost", "httpx"):
        try:
            __import__(mod)
        except ImportError:
            print(f"\n[BLAD] Brak biblioteki '{mod}' w biezacym srodowisku ({sys.executable}).")
            print("Zainstaluj zaleznosci: pip install -r requirements.txt")
            print("Lub w Visual Studio wybierz Python 3.13 w Python Environments.\n")
            return 1

    _ensure_database()
    _ensure_model()

    procs: list[subprocess.Popen] = []
    try:
        print("[3/5] Uruchamianie mikroserwisu ML (http://127.0.0.1:8000)...", flush=True)
        ml_proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8000"],
            cwd=str(ROOT / "ml_service"),
        )
        procs.append(ml_proc)
        if not _wait_http("http://127.0.0.1:8000/health", timeout=40.0):
            raise RuntimeError("Mikroserwis ML nie odpowiedzial na /health")
        print("  Mikroserwis ML dziala.", flush=True)

        if not args.skip_etl:
            print("[4/5] Wykonywanie cyklu ETL (Open-Meteo + IMGW)...", flush=True)
            subprocess.run([sys.executable, "run_pipeline.py"], cwd=str(ROOT / "etl"), check=True)
            if args.loop:
                print(f"  Uruchamianie cyklicznego ETL w tle co {args.interval}s...", flush=True)
                etl_proc = subprocess.Popen(
                    [sys.executable, "run_pipeline.py", "--loop", "--interval", str(args.interval)],
                    cwd=str(ROOT / "etl"),
                )
                procs.append(etl_proc)
        else:
            print("[4/5] Pominieto cykl ETL (--skip-etl).", flush=True)

        print("[5/5] Uruchamianie dashboardu (http://127.0.0.1:8050)...", flush=True)
        dash_proc = subprocess.Popen(
            [sys.executable, "server.py"],
            cwd=str(ROOT / "dashboard"),
        )
        procs.append(dash_proc)
        if not _wait_http("http://127.0.0.1:8050/health", timeout=30.0):
            raise RuntimeError("Dashboard nie odpowiedzial na /health")

        url = "http://127.0.0.1:8050"
        print(f"\nGOTOWE! Mapa: {url}  |  API ML: http://127.0.0.1:8000/docs")
        print("Nacisnij Ctrl+C (lub Stop w Visual Studio), aby zakonczyc.\n", flush=True)
        if not args.no_browser:
            _open_browser(url)

        dash_proc.wait()
        return dash_proc.returncode or 0
    except KeyboardInterrupt:
        print("\nZatrzymywanie uslug Nowcasting...", flush=True)
        return 0
    finally:
        for p in reversed(procs):
            if p.poll() is None:
                p.terminate()
        for p in reversed(procs):
            try:
                p.wait(timeout=5)
            except Exception:
                p.kill()


if __name__ == "__main__":
    sys.exit(main())
