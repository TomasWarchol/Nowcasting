# ============================================================
# run_demo.ps1 — uruchomienie calego systemu jednym poleceniem (prezentacja)
#
# 1) sprawdza/wdraza baze (LocalDB),
# 2) trenuje model jesli brak,
# 3) startuje mikroserwis ML (FastAPI :8000),
# 4) wykonuje cykl ETL (--demo-storm: powtarzalne burze, inferencja przez API),
# 5) startuje mape (:8050) i otwiera przegladarke.
#
# Uzycie:  .\run_demo.ps1
# Zatrzymanie uslug:  .\run_demo.ps1 -Stop
# ============================================================
param(
    [string]$Server = "(localdb)\Nowcasting",
    [switch]$Stop,
    [switch]$Loop
)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot

function Stop-Services {
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.CommandLine -match 'uvicorn|main:app|server\.py|run_pipeline\.py' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force; Write-Host "Zatrzymano PID $($_.ProcessId)" }
}

if ($Stop) { Stop-Services; Write-Host "Uslugi zatrzymane."; return }

# --- 1. Baza danych ---
Write-Host "[1/5] Sprawdzanie bazy danych..." -ForegroundColor Cyan
$locs = (sqlcmd -S $Server -E -d Nowcasting -h -1 -W -Q "SET NOCOUNT ON; SELECT COUNT(*) FROM dw.Dim_Lokalizacja WHERE IsActive=1" 2>$null)
if (-not ($locs -match '^\d+$') -or [int]$locs -lt 1) {
    Write-Host "  Wdrazanie schematu..." -ForegroundColor Yellow
    & "$root\database\deploy_database.ps1" -Server $Server
    $locs = (sqlcmd -S $Server -E -d Nowcasting -h -1 -W -Q "SET NOCOUNT ON; SELECT COUNT(*) FROM dw.Dim_Lokalizacja WHERE IsActive=1" 2>$null)
}
if ($locs -match '^\d+$' -and [int]$locs -lt 200) {
    Write-Host "  Zasilanie gestej siatki (280 lokalizacji)..." -ForegroundColor Yellow
    python "$root\database\seed_dense_grid.py"
}

# --- 2. Model ML ---
Write-Host "[2/5] Sprawdzanie modelu ML..." -ForegroundColor Cyan
if (-not (Test-Path "$root\ml_service\models\model_v1.pkl")) {
    Write-Host "  Trening modelu (jednorazowo)..." -ForegroundColor Yellow
    Push-Location "$root\ml_training"; python train_model.py; Pop-Location
}
if (-not (Test-Path "$root\ml_training\verification.json")) {
    Write-Host "  Liczenie metryk walidacji (CSI/POD/FAR/BSS)..." -ForegroundColor Yellow
    Push-Location "$root\ml_training"; python verification.py; Pop-Location
}

# --- 3. Mikroserwis ML ---
Write-Host "[3/5] Start mikroserwisu ML (:8000)..." -ForegroundColor Cyan
Start-Process python -ArgumentList "-m","uvicorn","main:app","--host","127.0.0.1","--port","8000" `
    -WorkingDirectory "$root\ml_service" -WindowStyle Hidden
$ready = $false
foreach ($i in 1..25) {
    try { if ((Invoke-RestMethod http://127.0.0.1:8000/health -TimeoutSec 2).status -eq 'ok') { $ready=$true; break } } catch {}
    Start-Sleep -Milliseconds 700
}
if (-not $ready) { throw "Mikroserwis ML nie wystartowal" }
Write-Host "  Model zaladowany." -ForegroundColor Green

# --- 4. Cykl ETL (prawdziwe dane z Open-Meteo + IMGW) ---
Write-Host "[4/5] Cykl ETL (realne dane Open-Meteo + IMGW, inferencja przez FastAPI)..." -ForegroundColor Cyan
Push-Location "$root\etl"; python run_pipeline.py --server $Server; Pop-Location
if ($Loop) {
    Write-Host "  Uruchamianie cyklicznego ETL w tle (co 15 min)..." -ForegroundColor Yellow
    Start-Process python -ArgumentList "run_pipeline.py","--server",$Server,"--loop","--interval","900" `
        -WorkingDirectory "$root\etl" -WindowStyle Hidden
}

# --- 5. Mapa ---
Write-Host "[5/5] Start mapy (:8050)..." -ForegroundColor Cyan
Start-Process python -ArgumentList "server.py" -WorkingDirectory "$root\dashboard" -WindowStyle Hidden
Start-Sleep -Seconds 2
Start-Process "http://127.0.0.1:8050"

Write-Host "`nGOTOWE. Mapa: http://127.0.0.1:8050  |  API: http://127.0.0.1:8000/docs" -ForegroundColor Green
Write-Host "Zatrzymanie uslug:  .\run_demo.ps1 -Stop" -ForegroundColor Green
