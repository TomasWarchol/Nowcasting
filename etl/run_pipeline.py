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
  python run_pipeline.py --synthetic     # dane zastepcze (offline)
  python run_pipeline.py --demo-storm    # wymus warunki burzowe w kilku miastach (demo)
  python run_pipeline.py --no-cleanup    # pomin czyszczenie DSA
"""

from __future__ import annotations
import argparse
import time
import traceback
from datetime import datetime

from sqlalchemy import text

from db import get_engine, audit_start, audit_finish
from extract import extract_openmeteo, extract_imgw_meteo, extract_imgw_warnings
from transform import transform
from inference import run_inference
from load import load_dw
from cleanup import cleanup
from verify_online import verify_online
from notifier import dispatch_alerts


def run_once(args):
    engine = get_engine(args.server)
    t0 = time.perf_counter()
    with engine.begin() as conn:
        audit_id = audit_start(conn, "MasterPackage")
    print(f"== Cykl ETL (AuditID={audit_id}) ==")

    try:
        use_synth = args.synthetic or args.demo_storm
        extracted = extract_openmeteo(engine, synthetic=use_synth, demo_storm=args.demo_storm)
        if not use_synth:
            extract_imgw_meteo(engine)
            extract_imgw_warnings(engine)

        transformed, _ = transform(engine)
        predictions = run_inference(engine, use_api=not args.local)
        loaded = load_dw(engine)
        if not use_synth:
            try:
                verify_online(engine)
                dispatch_alerts(engine)
            except Exception as ex:
                print(f"  [post-load] uwaga w verify_online/notifier: {ex}")
        if not args.no_cleanup:
            cleanup(engine)

        with engine.begin() as conn:
            audit_finish(conn, audit_id, "Success", extracted=extracted,
                         transformed=transformed, loaded=loaded, predictions=predictions)
        dt = time.perf_counter() - t0
        print(f"== Cykl zakonczony OK w {dt:.1f}s "
              f"(ekstrakcja={extracted}, predykcje={predictions}, zaladowano={loaded}) ==")

        with engine.begin() as conn:
            alerts = conn.execute(text("""
                WITH latest AS (
                    SELECT LocationID, CategoryID, ForecastPeriod, Probability_Pct, AlertLevel,
                           ROW_NUMBER() OVER (PARTITION BY LocationID, CategoryID, ForecastPeriod
                                              ORDER BY TimeKey DESC, PredictionID DESC) AS rn
                    FROM dw.Fact_Predykcje_Modelu
                    WHERE ModelVersion <> 'demo-seq'
                )
                SELECT TOP 8 l.CityName, k.CategoryName, p.ForecastPeriod, p.Probability_Pct, p.AlertLevel
                FROM latest p
                JOIN dw.Dim_Lokalizacja l ON p.LocationID=l.LocationID
                JOIN dw.Dim_Kategorie_Zjawisk k ON p.CategoryID=k.CategoryID
                WHERE p.rn = 1 AND p.AlertLevel IN ('YELLOW','ORANGE','RED') AND p.ForecastPeriod='+0h'
                ORDER BY p.Probability_Pct DESC
            """)).fetchall()
        if alerts:
            print("\n  Najwyzsze aktywne ostrzezenia (+0h):")
            for a in alerts:
                print(f"    {a[0]:<14} {a[1]:<22} {float(a[3]):5.1f}%  {a[4]}")
        else:
            print("\n  Brak aktywnych ostrzezen (spokojna pogoda).")

    except Exception as e:
        with engine.begin() as conn:
            audit_finish(conn, audit_id, "Failed", error=str(e))
        print("== Cykl ZAKONCZONY BLEDEM ==")
        traceback.print_exc()
        if not args.loop:
            raise


def _wait_db(server: str | None, timeout_sec: int = 60) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout_sec:
        try:
            with get_engine(server).connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except Exception:
            time.sleep(2.0)
    raise RuntimeError(f"Baza danych niedostepna po {timeout_sec}s")


def run(args):
    if args.wait_db:
        _wait_db(args.server, 60)

    if not args.loop:
        return run_once(args)

    interval = max(60, int(args.interval))
    print(f"== Tryb ciagly ETL (interwal {interval}s; Ctrl+C aby zatrzymac) ==", flush=True)
    try:
        while True:
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            print(f"[{ts}] Start cyklu ETL...", flush=True)
            run_once(args)
            print(f"  [scheduler] Nastepny cykl za {interval}s...\n", flush=True)
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\n== Scheduler ETL zatrzymany przez uzytkownika ==")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default=None, help="np. (localdb)\\Nowcasting")
    ap.add_argument("--local", action="store_true", help="inferencja lokalna zamiast FastAPI")
    ap.add_argument("--synthetic", action="store_true", help="dane zastepcze offline")
    ap.add_argument("--demo-storm", action="store_true", help="wymus warunki burzowe (demo)")
    ap.add_argument("--no-cleanup", action="store_true")
    ap.add_argument("--wait-db", action="store_true", help="czekaj do 60s na gotowosc SQL Servera")
    ap.add_argument("--loop", action="store_true", help="uruchamiaj cyklicznie co --interval sekund")
    ap.add_argument("--interval", type=int, default=900, help="interwal miedzy cyklami w sekundach (domyslnie 900)")
    run(ap.parse_args())
