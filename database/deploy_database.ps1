# ============================================================
# deploy_database.ps1
# Wdraza wszystkie skrypty bazy danych w odpowiedniej kolejnosci.
# Domyslnie uzywa LocalDB (darmowy, lekki silnik SQL Server).
#
# Uzycie:
#   .\deploy_database.ps1                       # LocalDB (localdb)\Nowcasting (jak w config/api_config.json)
#   .\deploy_database.ps1 -Server "localhost"   # pelny SQL Server
# ============================================================
param(
    [string]$Server = "(localdb)\Nowcasting"
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

# Kolejnosc wykonania (zaleznosci: audyt przed procedurami, 14 przed widokami)
$scripts = @(
    "01_create_schemas.sql",
    "02_create_dsa_tables.sql",
    "03_create_dw_dimensions.sql",
    "04_create_dw_facts.sql",
    "05_create_indexes.sql",
    "10_create_audit_tables.sql",
    "14_data_source.sql",
    "06_create_views.sql",
    "07_create_procedures.sql",
    "08_seed_dimensions.sql",
    "09_generate_dim_czas.sql",
    "11_extend_horizons.sql",
    "12_extend_realtime_schema.sql",
    "13_create_notifications_and_verification.sql"
)

Write-Host "Wdrazanie bazy Nowcasting na serwer: $Server" -ForegroundColor Cyan
foreach ($s in $scripts) {
    $path = Join-Path $here $s
    Write-Host "-> $s" -ForegroundColor Yellow
    sqlcmd -S $Server -E -b -i $path
    if ($LASTEXITCODE -ne 0) { throw "Blad w skrypcie $s (exit $LASTEXITCODE)" }
}
# Gesta siatka lokalizacji (238 punktow), tak jak w deploy_database.py
Write-Host "-> seed_dense_grid.py" -ForegroundColor Yellow
$previous = $env:NOWCASTING_DB_SERVER
try {
    $env:NOWCASTING_DB_SERVER = $Server
    python (Join-Path $here "seed_dense_grid.py")
    if ($LASTEXITCODE -ne 0) { throw "Blad w seed_dense_grid.py (exit $LASTEXITCODE)" }
} finally { $env:NOWCASTING_DB_SERVER = $previous }
Write-Host "Wdrozenie zakonczone pomyslnie." -ForegroundColor Green
