"""
run_pipeline.py
===============
Master orchestrator ETL (odpowiednik MasterPackage.dtsx z SSIS).
Pelny cykl: Extract (Open-Meteo + IMGW) -> Transform -> ML Inference -> Load -> (Cleanup).
Caly cykl objety jest audytem w dw.ETL_AuditLog.

Uzycie:
  python run_pipeline.py                 # pojedynczy cykl na realnych danych
  python run_pipeline.py --loop          # tryb ciagly (domyslnie co 900s = 15 min)
  python run_pipeline.py --local         # bez serwera ML (inferencja lokalna z modelu)
  python run_pipeline.py --synthetic     # dane syntetyczne (offline, oznaczone SYNTHETIC)
  python run_pipeline.py --demo-storm    # wymus warunki burzowe w kilku miastach (demo)
  python run_pipeline.py --no-cleanup    # pomin czyszczenie DSA
"""

from __future__ import annotations
import argparse
import time
import traceback
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from db import (CycleBusyError, audit_abandoned, audit_finish, audit_start, cycle_lock,
                get_engine, now_local, time_key)
from extract import extract_openmeteo, extract_imgw_meteo, extract_imgw_warnings
from transform import transform
from inference import run_inference
from load import load_dw
from cleanup import cleanup
from verify_online import verify_online
from notifier import dispatch_alerts


def run_cycle(engine, *, synthetic: bool = False, demo_storm: bool = False, use_api: bool = True,
              do_cleanup: bool = True, package_name: str = "MasterPackage") -> dict:
    """Jeden pelny cykl ETL: wspolny dla schedulera, uruchomienia recznego i /api/refresh.
    Rzuca CycleBusyError, gdy inny proces wykonuje cykl; kazdy inny blad jest najpierw
    zapisywany w audycie jako 'Failed'."""
    t_start = time.perf_counter()
    is_synthetic = synthetic or demo_storm
    with cycle_lock(engine):
        with engine.begin() as conn:
            audit_abandoned(conn)
            audit_id = audit_start(conn, package_name)
        print(f"== Cykl ETL (AuditID={audit_id}) ==")

        done: dict = {"extracted": None, "transformed": None, "predictions": None, "loaded": None}
        try:
            # IMGW najpierw: ostrzezenia odswiezaja sie takze wtedy, gdy Open-Meteo nie dziala
            stations = warnings = 0
            if not is_synthetic:
                stations = extract_imgw_meteo(engine)
                warnings = extract_imgw_warnings(engine)
            batch = extract_openmeteo(engine, synthetic=synthetic, demo_storm=demo_storm,
                                      t0=datetime.now(timezone.utc))
            done["extracted"] = len(batch.items)
            done["transformed"], _ = transform(engine, batch)
            done["predictions"] = run_inference(engine, use_api=use_api)
            done["loaded"] = load_dw(engine)
            if not is_synthetic:
                for step in (verify_online, dispatch_alerts):
                    try:
                        step(engine)
                    except Exception as ex:
                        print(f"  [post-load] uwaga w {step.__name__}: {type(ex).__name__}: {ex}")
            if do_cleanup:
                cleanup(engine)
            with engine.begin() as conn:
                audit_finish(conn, audit_id, "Success", **done)
        except Exception as e:
            with engine.begin() as conn:
                audit_finish(conn, audit_id, "Failed", error=f"{type(e).__name__}: {e}"[:2000], **done)
            raise

    return {
        "audit_id": audit_id, **done,
        "imgw_stations": stations, "imgw_warnings": warnings,
        "data_source": batch.data_source, "nwp_cached": batch.cached,
        "duration_sec": round(time.perf_counter() - t_start, 2),
    }


def _print_top_alerts(engine) -> None:
    with engine.begin() as conn:
        alerts = conn.execute(text("""
            WITH latest AS (
                SELECT LocationID, CategoryID, Probability_Pct, AlertLevel,
                       ROW_NUMBER() OVER (PARTITION BY LocationID, CategoryID
                                          ORDER BY TimeKey DESC, PredictionID DESC) AS rn
                FROM dw.Fact_Predykcje_Modelu
                WHERE TimeKey >= :min_tk AND ForecastPeriod = '+0h' AND ModelVersion <> 'demo-seq'
            )
            SELECT TOP 8 l.CityName, k.CategoryName, p.Probability_Pct, p.AlertLevel
            FROM latest p
            JOIN dw.Dim_Lokalizacja l ON p.LocationID=l.LocationID
            JOIN dw.Dim_Kategorie_Zjawisk k ON p.CategoryID=k.CategoryID
            WHERE p.rn = 1 AND p.AlertLevel IN ('YELLOW','ORANGE','RED')
            ORDER BY p.Probability_Pct DESC
        """), {"min_tk": time_key(now_local() - timedelta(hours=1))}).fetchall()
    if alerts:
        print("\n  Najwyzsze aktywne ostrzezenia (+0h):")
        for a in alerts:
            print(f"    {a[0]:<14} {a[1]:<22} {float(a[2]):5.1f}%  {a[3]}")
    else:
        print("\n  Brak aktywnych ostrzezen (spokojna pogoda).")


def run_once(engine, args):
    try:
        res = run_cycle(engine, synthetic=args.synthetic, demo_storm=args.demo_storm,
                        use_api=not args.local, do_cleanup=not args.no_cleanup)
        print(f"== Cykl zakonczony OK w {res['duration_sec']:.1f}s ({res['data_source']}, "
              f"ekstrakcja={res['extracted']}, predykcje={res['predictions']}, "
              f"zaladowano={res['loaded']}) ==")
        _print_top_alerts(engine)
    except Exception as e:
        if not args.loop:
            raise
        if isinstance(e, CycleBusyError):
            print(f"== Pomijam cykl: {e} ==")
        else:
            print("== Cykl ZAKONCZONY BLEDEM ==")
            traceback.print_exc()


def _wait_db(server: str | None, timeout_sec: int = 60) -> None:
    t0 = time.time()
    eng = get_engine(server)
    while time.time() - t0 < timeout_sec:
        try:
            with eng.connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except Exception:
            time.sleep(2.0)
    raise RuntimeError(f"Baza danych niedostepna po {timeout_sec}s")


def run(args):
    if args.wait_db:
        _wait_db(args.server, 60)

    engine = get_engine(args.server)
    if not args.loop:
        return run_once(engine, args)

    interval = max(60, int(args.interval))
    print(f"== Tryb ciagly ETL (interwal {interval}s; Ctrl+C aby zatrzymac) ==", flush=True)
    try:
        while True:
            started = time.monotonic()
            print(f"[{now_local():%Y-%m-%d %H:%M:%S}] Start cyklu ETL...", flush=True)
            run_once(engine, args)
            pause = max(1.0, interval - (time.monotonic() - started))
            print(f"  [scheduler] Nastepny cykl za {pause:.0f}s...\n", flush=True)
            time.sleep(pause)
    except KeyboardInterrupt:
        print("\n== Scheduler ETL zatrzymany przez uzytkownika ==")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default=None, help="np. (localdb)\\Nowcasting")
    ap.add_argument("--local", action="store_true", help="inferencja lokalna zamiast FastAPI")
    ap.add_argument("--synthetic", action="store_true", help="dane syntetyczne offline (oznaczone SYNTHETIC)")
    ap.add_argument("--demo-storm", action="store_true", help="wymus warunki burzowe (demo)")
    ap.add_argument("--no-cleanup", action="store_true")
    ap.add_argument("--wait-db", action="store_true", help="czekaj do 60s na gotowosc SQL Servera")
    ap.add_argument("--loop", action="store_true", help="uruchamiaj cyklicznie co --interval sekund")
    ap.add_argument("--interval", type=int, default=900, help="interwal miedzy cyklami w sekundach (domyslnie 900)")
    run(ap.parse_args())
