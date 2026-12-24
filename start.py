"""
start.py
========
Glowny punkt startowy dla Visual Studio 2022 i VS Code (klawisz F5).
Automatycznie sprawdza/inicjalizuje:
  1. Schemat bazy SQL Server i siatke lokalizacji. Domyslnie LocalDB `(localdb)\\Nowcasting`;
     inny serwer przez zmienne srodowiskowe NOWCASTING_DB_SERVER / _USER / _PASSWORD / _DRIVER
     (plik .env czyta tylko Docker Compose, ten skrypt nie),
  2. Model ML (jesli brak model_v1.pkl po swiezym `git clone` -> trenuje automatycznie),
  3. Mikroserwis ML (FastAPI :8000),
  4. Realny cykl ETL (Open-Meteo + IMGW) lub tryb cykliczny (--loop),
  5. Dashboard mapy (FastAPI :8050) + otwarcie przegladarki.

Zatrzymanie w Visual Studio / Ctrl+C czysto zamyka wszystkie procesy potomne.
"""

from __future__ import annotations
import argparse
import os
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "ml_service"))


def _open_browser(url: str) -> None:
    """Niezawodnie otwiera domyslna przegladarke na Windows i innych OS."""
    try:
        if os.name == "nt" and hasattr(os, "startfile"):
            os.startfile(url)
            return
    except Exception:
        pass
    webbrowser.open(url)


def _require_free_port(port: int) -> None:
    """Zajety port = dzialajaca stara instancja; bez tego /health odpowiedzialby jej kodem i modelem."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", port)) == 0:
            raise RuntimeError(f"Port {port} jest zajety - zamknij poprzednia instancje Nowcasting "
                               "(albo `docker compose down`) i uruchom ponownie")


def _wait_http(url: str, timeout: float = 40.0, proc: subprocess.Popen | None = None) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if proc is not None and proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(url, timeout=2.0) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.6)
    return False


def _ensure_database() -> None:
    # Zawsze: skrypty sa idempotentne (kilka sekund), a istniejaca baza dostaje nowe migracje
    print("[1/5] Wdrazanie / aktualizacja schematu bazy danych...", flush=True)
    try:
        subprocess.run([sys.executable, str(ROOT / "database" / "deploy_database.py")], check=True)
    except subprocess.CalledProcessError:
        raise RuntimeError(
            "Nie udalo sie przygotowac bazy (szczegoly wyzej). Dla LocalDB utworz instancje: "
            "sqllocaldb create Nowcasting -s ; dla innego serwera ustaw NOWCASTING_DB_SERVER.") from None


def _ensure_model() -> None:
    from config import DEFAULT_MODEL   # ml_service/config.py: NOWCASTING_MODEL_VERSION, NOWCASTING_MODELS_DIR
    verif_path = ROOT / "ml_training" / "verification.json"

    print(f"[2/5] Sprawdzanie modelu ML ({DEFAULT_MODEL.name})...", flush=True)
    subprocess.run([sys.executable, str(ROOT / "ml_training" / "ensure_model.py")], check=True)
    if not DEFAULT_MODEL.exists():
        raise RuntimeError(
            f"NOWCASTING_MODEL_VERSION wskazuje na {DEFAULT_MODEL.name}, ale nie ma pliku {DEFAULT_MODEL}. "
            "Wytrenuj ten model (ml_training/train_real_model.py) albo usun zmienna, aby uzyc v1.")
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

    procs: list[subprocess.Popen] = []
    try:
        _require_free_port(8000)
        _require_free_port(8050)
        _ensure_database()
        _ensure_model()

        print("[3/5] Uruchamianie mikroserwisu ML (http://127.0.0.1:8000)...", flush=True)
        ml_proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8000"],
            cwd=str(ROOT / "ml_service"),
        )
        procs.append(ml_proc)
        if not _wait_http("http://127.0.0.1:8000/ready", timeout=40.0, proc=ml_proc):
            raise RuntimeError("Mikroserwis ML nie zaladowal modelu (/ready); szczegoly w logu wyzej")
        print("  Mikroserwis ML dziala.", flush=True)

        if args.skip_etl:
            print("[4/5] Pominieto cykl ETL (--skip-etl).", flush=True)
        elif args.loop:
            # Pierwszy cykl wykonuje sam proces cykliczny (osobny cykl przed nim bylby zdublowany)
            print(f"[4/5] Uruchamianie cyklicznego ETL w tle co {args.interval}s...", flush=True)
            procs.append(subprocess.Popen(
                [sys.executable, "run_pipeline.py", "--loop", "--interval", str(args.interval)],
                cwd=str(ROOT / "etl"),
            ))
        else:
            print("[4/5] Wykonywanie cyklu ETL (Open-Meteo + IMGW)...", flush=True)
            if subprocess.run([sys.executable, "run_pipeline.py"], cwd=str(ROOT / "etl")).returncode != 0:
                print("  [UWAGA] Cykl ETL nie powiodl sie (szczegoly wyzej). Mapa pokaze ostatnie "
                      "zapisane dane jako NIEAKTUALNE.", flush=True)

        print("[5/5] Uruchamianie dashboardu (http://127.0.0.1:8050)...", flush=True)
        dash_proc = subprocess.Popen(
            [sys.executable, "server.py"],
            cwd=str(ROOT / "dashboard"),
        )
        procs.append(dash_proc)
        if not _wait_http("http://127.0.0.1:8050/health", timeout=30.0, proc=dash_proc):
            raise RuntimeError("Dashboard nie odpowiedzial na /health")
        if args.loop and not args.skip_etl:
            print("  Czekam na pierwszy cykl ETL (do 2 min)...", flush=True)
            _wait_http("http://127.0.0.1:8050/ready", timeout=120.0, proc=dash_proc)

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
    except (RuntimeError, subprocess.CalledProcessError) as e:
        print(f"\n[BLAD] {e}", flush=True)
        return 1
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
