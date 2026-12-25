<div align="center">

# 🌩️ Nowcasting — System Ostrzeżeń przed Gwałtowną Pogodą

**Hurtownia danych (SQL Server) + wieloetykietowy model XGBoost + interaktywna mapa Polski (Leaflet)**
do prognozowania gwałtownych zjawisk pogodowych z wyprzedzeniem do 3 godzin.

![python](https://img.shields.io/badge/Python-3.11%2B-blue)
![sqlserver](https://img.shields.io/badge/SQL%20Server-2022%20%2F%20LocalDB-red)
![model](https://img.shields.io/badge/ML-XGBoost%20multi--label-orange)
![docker](https://img.shields.io/badge/Docker-Compose%20Ready-2496ED)

</div>

---

## 📖 O projekcie

System wykrywa i prognozuje **5 kategorii zjawisk** (**burza, intensywny deszcz, grad, porywisty wiatr, tornado**) w **4 horyzontach czasowych** (`+0h`, `+1h`, `+2h`, `+3h`) dla **238 lokalizacji** w granicach Polski (212 miast i 26 punktów siatki).

> **Ważne:** domyślny model `v1` jest uczony na danych **syntetycznych**, więc jego prawdopodobieństwa są poglądowe. Model `v2_real` (dane IMGW 2024) trzeba wytrenować samodzielnie; dobrze szereguje ryzyko (ROC-AUC 0.87–0.98), ale przy obecnych progach wykrywa 26 ze 173 burz i 0 z 579 intensywnych opadów ([raport](ml_training/real_evaluation_report.md)). System nie zastępuje ostrzeżeń IMGW-PIB.

### Źródła danych
- **Dane na żywo:** **Open-Meteo `best_match`** (17 zmiennych w tym poziomy **500/850 hPa**, wektorowy uskok wiatru 0–6 km, lapse rate) + **IMGW-PIB** (~787 stacji telemetrycznych `/api/data/meteo` w promieniu 30 km + oficjalne ostrzeżenia `/api/data/warningsmeteo`) + radar **RainViewer**.
- **Dane historyczne (`v2_real`):** **516 942** obserwacji z 59 stacji IMGW `terminowe/synop` 2024 (**20 165** potwierdzonych zjawisk w hurtowni) + **87 840** godzinowych cech Open-Meteo Historical Forecast + gotowy importer **ESWD**.

---

## 🚀 Uruchomienie (3 proste sposoby)

### 1. Visual Studio 2022 (dwuklik + F5)
1. Zainstaluj zależności raz: `pip install -r requirements.txt` (wymagany SQL Server LocalDB i ODBC Driver 17/18).
2. Otwórz plik **`Nowcasting.sln`** w Visual Studio 2022 (workload *Python development*).
3. Naciśnij **`F5`** — skrypt [`start.py`](start.py) automatycznie wdroży bazę (238 lokalizacji), wytrenuje model `v1` przy pierwszym starcie, uruchomi mikroserwis ML (`:8000`), wykona realny cykl ETL i otworzy mapę na **http://127.0.0.1:8050**.

### 2. Visual Studio Code (F5)
1. Otwórz folder w VS Code (`File → Open Folder…`).
2. Zainstaluj zależności (`Terminal → Run Task → Install requirements`).
3. Naciśnij **`F5`** (profil `Nowcasting: Uruchom caly system (start.py)` lub `--loop` dla cyklu co 15 min).

### 3. Docker Compose (tryb 24/7, bez lokalnego SQL Servera)
```bash
cp .env.example .env      # zmień SA_PASSWORD przed pierwszym uruchomieniem
docker compose up -d --build
```
Przy pierwszym starcie `db_init` wdraża bazę, a `model_init` trenuje model `v1` (ok. minuty). Potem działają: `db` (SQL Server 2022), `ml_service` (`:8000`), `etl_worker` (cykl co 15 min) oraz `dashboard` (`:8050`). Gotowość całości: `http://127.0.0.1:8050/ready`. Porty bazy i serwisu ML są dostępne tylko z tego komputera.

Prognoza Open-Meteo jest pobierana co ok. 65 min (limit darmowego API), a cykle pomiędzy korzystają z zapisanej. Gdy API nie działa dłużej niż 3 h, mapa pokazuje dane jako nieaktualne; dane losowe powstają tylko na żądanie (`python etl/run_pipeline.py --demo-storm`) i mają etykietę **DANE DEMO**.

---

## 🧠 Trening modelu na realnych danych historycznych (opcjonalnie)

Artefakty `.pkl` i surowe dane historyczne nie są przechowywane w repozytorium Git. Aby zbudować model `model_v2_real.pkl` na prawdziwych danych IMGW + Open-Meteo z 2024 r.:
```bash
cd ml_training
python fetch_imgw_history.py --years 2024 --load-dw
python fetch_openmeteo_history.py --year 2024 --max-stations 10
python train_real_model.py
```
Po wytrenowaniu `v2_real` pojawi się automatycznie w selektorze modeli na mapie.

---

## 🧪 Testy

```bash
python -m pytest -v -rs
```
Testy wymagające SQL Servera lub modelu są pomijane, gdy ich brakuje (`-rs` pokaże które), a zmiany w bazie są wycofywane. GitHub Actions (`.github/workflows/tests.yml`) uruchamia komplet na obrazach z Docker Compose; tam pominięty test jest błędem.

---

## 📁 Struktura repozytorium

```
├── Nowcasting.sln / Nowcasting.pyproj   # Rozwiazanie Visual Studio 2022
├── .vscode/                             # Konfiguracja F5 i zadan dla VS Code
├── start.py                             # Jeden punkt startowy (DB -> ML -> ETL -> Mapa)
├── requirements.txt                     # Zbiorcze zaleznosci Pythona
├── config/                              # Konfiguracja API, siatki (238 pkt) i progow alertow
├── database/                            # Skrypty SQL 01..14 + Python deployer + seed 238 pkt
├── etl/                                 # Extract, Transform, Inference, Load, Verify, Notifier
├── ml_service/                          # Mikroserwis FastAPI (/predict, /explain, /model/switch)
├── ml_training/                         # Trening v1 i v2_real + fetchery IMGW/OM/ESWD
├── dashboard/                           # Mapa Leaflet (Canvas) + serwer FastAPI (/health, /ready)
├── docker/ & docker-compose.yml         # Srodowisko produkcyjne 24/7
├── docs/                                # Dokumentacja techniczna, opis bazy i diagram ERD
└── tests/                               # Testy jednostkowe i integracyjne (pytest)
```
