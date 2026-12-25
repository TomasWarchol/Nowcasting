# ============================================================
# run_demo.ps1 — uruchomienie calego systemu jednym poleceniem (prezentacja)
#
# 1) wdraza/aktualizuje schemat bazy (LocalDB) i siatke lokalizacji,
# 2) trenuje model jesli brak,
# 3) startuje mikroserwis ML (FastAPI :8000),
# 4) wykonuje cykl ETL na danych rzeczywistych (Open-Meteo + IMGW),
# 5) startuje mape (:8050) i otwiera przegladarke.
#
# Uzycie:  .\run_demo.ps1
# Cykliczny ETL co 15 min:  .\run_demo.ps1 -Loop
# Zatrzymanie uslug:  .\run_demo.ps1 -Stop
# Burze demo (dane syntetyczne, na mapie etykieta DANE DEMO):  python etl\run_pipeline.py --demo-storm
# ============================================================
param(
    [string]$Server = "(localdb)\Nowcasting",
    [switch]$Stop,
    [switch]$Loop
)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot

# `python` nie rzuca wyjatku przy bledzie, a $ErrorActionPreference go nie obejmuje
function Assert-Python([string]$What) { if ($LASTEXITCODE -ne 0) { throw "$What - blad (kod $LASTEXITCODE)" } }

# Tylko procesy tego projektu (pelna sciezka w wierszu polecenia), nie kazdy uvicorn na komputerze
function Stop-Services {
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.CommandLine -and $_.CommandLine.Contains("$root\") -and
                       $_.CommandLine -match 'main:app|server\.py|run_pipeline\.py' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force; Write-Host "Zatrzymano PID $($_.ProcessId)" }
}

if ($Stop) { Stop-Services; Write-Host "Uslugi zatrzymane."; return }

# Zajety port = dzialajaca instancja (takze ze starszej wersji); odpowiadalaby swoim kodem i modelem
foreach ($port in 8000, 8050) {
    $busy = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($busy) {
        throw "Port $port zajmuje proces PID $($busy.OwningProcess). Uruchom .\run_demo.ps1 -Stop, a jesli to nie pomoze (usluga ze starszej wersji): Stop-Process -Id $($busy.OwningProcess)"
    }
}

$env:NOWCASTING_DB_SERVER = $Server   # uzywane przez deployer, ETL i dashboard

# --- 1. Baza danych (skrypty idempotentne: istniejaca baza dostaje nowe migracje) ---
Write-Host "[1/5] Wdrazanie / aktualizacja bazy danych..." -ForegroundColor Cyan
python "$root\database\deploy_database.py"; Assert-Python "Wdrazanie bazy"

# --- 2. Model ML ---
Write-Host "[2/5] Sprawdzanie modelu ML..." -ForegroundColor Cyan
python "$root\ml_training\ensure_model.py"; Assert-Python "Przygotowanie modelu"
$version = if ($env:NOWCASTING_MODEL_VERSION) { $env:NOWCASTING_MODEL_VERSION.Trim() } else { "v1" }
$modelsDir = if ($env:NOWCASTING_MODELS_DIR) { $env:NOWCASTING_MODELS_DIR } else { "$root\ml_service\models" }
if (-not (Test-Path "$modelsDir\model_$version.pkl")) {
    throw "NOWCASTING_MODEL_VERSION=$version, ale brak pliku $modelsDir\model_$version.pkl"
}
if (-not (Test-Path "$root\ml_training\verification.json")) {
    Write-Host "  Liczenie metryk walidacji (CSI/POD/FAR/BSS)..." -ForegroundColor Yellow
    Push-Location "$root\ml_training"; python verification.py; Pop-Location
}

# --- 3. Mikroserwis ML ---
Write-Host "[3/5] Start mikroserwisu ML (:8000)..." -ForegroundColor Cyan
Start-Process python -ArgumentList "-m","uvicorn","main:app","--app-dir","`"$root\ml_service`"","--host","127.0.0.1","--port","8000" `
    -WorkingDirectory "$root\ml_service" -WindowStyle Hidden
$ready = $false
foreach ($i in 1..40) {
    try { if ((Invoke-RestMethod http://127.0.0.1:8000/ready -TimeoutSec 2).model_loaded) { $ready=$true; break } } catch {}
    Start-Sleep -Milliseconds 700
}
if (-not $ready) { throw "Mikroserwis ML nie wystartowal lub nie zaladowal modelu" }
Write-Host "  Model zaladowany." -ForegroundColor Green

# --- 4. Cykl ETL (prawdziwe dane z Open-Meteo + IMGW) ---
if ($Loop) {
    Write-Host "[4/5] Cykliczny ETL w tle (co 15 min; pierwszy cykl od razu)..." -ForegroundColor Cyan
    Start-Process python -ArgumentList "`"$root\etl\run_pipeline.py`"","--loop","--interval","900" `
        -WorkingDirectory "$root\etl" -WindowStyle Hidden
} else {
    Write-Host "[4/5] Cykl ETL (realne dane Open-Meteo + IMGW, inferencja przez FastAPI)..." -ForegroundColor Cyan
    python "$root\etl\run_pipeline.py"
    if ($LASTEXITCODE -ne 0) {
        Write-Host "  UWAGA: cykl ETL nie powiodl sie; mapa pokaze ostatnie zapisane dane jako NIEAKTUALNE." -ForegroundColor Yellow
    }
}

# --- 5. Mapa ---
Write-Host "[5/5] Start mapy (:8050)..." -ForegroundColor Cyan
Start-Process python -ArgumentList "`"$root\dashboard\server.py`"" -WorkingDirectory "$root\dashboard" -WindowStyle Hidden
Start-Sleep -Seconds 2
Start-Process "http://127.0.0.1:8050"

Write-Host "`nGOTOWE. Mapa: http://127.0.0.1:8050  |  API: http://127.0.0.1:8000/docs" -ForegroundColor Green
Write-Host "Zatrzymanie uslug:  .\run_demo.ps1 -Stop" -ForegroundColor Green
