# DOKUMENTACJA OPROGRAMOWANIA

## Nowcasting — System Ostrzeżeń przed Gwałtowną Pogodą

| Pole | Wartość |
|---|---|
| **Wersja dokumentu** | 1.0 |
| **Wersja aplikacji** | 1.0.0 |
| **Data opracowania** | 08.12.2026 |
| **Autor** |  Tomasz Warchoł, Damian Zabagło  |
| **Status** | Wersja do zaliczenia projektu |

---

## 1. Informacje ogólne

### 1.1. Cel aplikacji
**Nowcasting** jest systemem informatycznym klasy Data Warehouse + Machine Learning + Web GIS przeznaczonym do bieżącego monitorowania warunków atmosferycznych oraz krótkoterminowego prognozowania (nowcastingu) gwałtownych zjawisk pogodowych na obszarze Polski z wyprzedzeniem do 3 godzin (`+0h`, `+1h`, `+2h`, `+3h`).

System automatyzuje pełny przepływ danych: cyklicznie pobiera pomiary i prognozy numeryczne z zewnętrznych interfejsów pogodowych (Open-Meteo oraz IMGW-PIB), przetwarza je w potoku ETL, wyznacza skalibrowane prawdopodobieństwa wystąpienia 5 kategorii groźnych zjawisk za pomocą wieloetykietowego modelu uczenia maszynowego (XGBoost), zapisuje wyniki w hurtowni danych Microsoft SQL Server oraz prezentuje je w interaktywnym dashboardzie mapowym wraz z wyjaśnialnością decyzji modelu (SHAP) i modułem powiadomień.

### 1.2. Przeznaczenie
Aplikacja może być wykorzystywana przez:
- operatorów centrów zarządzania kryzysowego i służb monitorowania zagrożeń,
- pasjonatów meteorologii i analityków danych pogodowych,
- zespoły techniczne potrzebujące referencyjnej architektury hurtowni danych (DSA + schemat gwiazdy DW) połączonej z mikroserwisem ML oraz warstwą wizualizacji przestrzennej.

### 1.3. Zakres funkcjonalny
Aplikacja umożliwia:
- cykliczne (domyślnie co 15 minut) oraz ręczne pobieranie danych pogodowych dla **238 lokalizacji** (miast i punktów gęstej siatki geograficznej w granicach Polski) z **Open-Meteo (`best_match`)** oraz sieci stacji telemetrycznych i ostrzeżeń **IMGW-PIB**;
- fuzję danych modelowych (w tym poziomów izobarycznych `850 hPa` i `500 hPa`) z najbliższymi stacjami naziemnymi IMGW w promieniu 30 km;
- wieloetykietową predykcję prawdopodobieństwa (`0–100%`) oraz poziomu alertu (`GREEN`, `YELLOW`, `ORANGE`, `RED`) dla **5 kategorii zjawisk**:
  1. *Intensywny deszcz* (`heavy_rain`),
  2. *Grad* (`hail`),
  3. *Burza* (`thunderstorm`),
  4. *Huragan / Porywisty wiatr* (`hurricane_wind`),
  5. *Tornado / Trąba powietrzna* (`tornado`),
  w **4 horyzontach czasowych** (`+0h`, `+1h`, `+2h`, `+3h`);
- składowanie surowych i analitycznych danych w dwuwarstwowej hurtowni danych SQL Server (`dsa` + `dw`) z audytem cykli ETL i automatyczną retencją obszaru staging;
- wizualizację zagrożeń na interaktywnej mapie Polski (Leaflet) z filtrowaniem po województwach, wyszukiwaniem miast, warstwą pola opadów NWP, radarem opadów RainViewer oraz potwierdzonymi zjawiskami historycznymi;
- przegląd aktualnych obserwacji, 24-cyklowego trendu temperatury i porywów wiatru oraz oficjalnych ostrzeżeń IMGW-PIB;
- analizę wyjaśnialności predykcji (**SHAP**) wskazującą parametry fizyczne najbardziej wpływające na ryzyko zjawiska w wybranej lokalizacji;
- przełączanie aktywnej wersji modelu ML w locie (`v1` — model bazowy, `v2_real` — model trenowany na danych rzeczywistych IMGW + Open-Meteo 2024) oraz podgląd metryk walidacji meteorologicznej (`CSI`, `POD`, `FAR`, `BSS`);
- automatyczną weryfikację online (zapis potwierdzonych zjawisk do hurtowni) oraz wysyłkę/logowanie powiadomień o alertach `ORANGE`/`RED` z histerezą czasową (JSONL, Webhook HTTP, Telegram).

### 1.4. Ograniczenia
- Obszar analizy jest ograniczony do terytorium Polski (238 predefiniowanych punktów: 212 miast i 26 punktów siatki w `dw.Dim_Lokalizacja`, zakres szerokości geograficznej `49.08°–54.80° N` i długości `14.18°–24.08° E`).
- Jakość prognoz w czasie rzeczywistym zależy od dostępności i aktualności zewnętrznych serwisów API (Open-Meteo — darmowy limit 10 000 zapytań/dobę; IMGW-PIB; RainViewer). Jedno pobranie całej siatki to ok. 405 wywołań według wagi Open-Meteo, dlatego prognoza jest pobierana co ok. 65 minut, a cykle pomiędzy pobraniami korzystają z zapisanych odpowiedzi. W razie awarii Open-Meteo używana jest prognoza zapisana nie dawniej niż 3 godziny wcześniej; gdy jej nie ma, cykl kończy się statusem `Failed`, a mapa oznacza dane jako nieaktualne. Dane syntetyczne powstają wyłącznie po jawnym użyciu `--synthetic` / `--demo-storm`.
- Model `v1` jest modelem bazowym wytrenowanym na danych syntetycznych opartych o zależności fizyczne: jego metryki mierzą odtworzenie reguł generatora, a nie trafność dla prawdziwej pogody (dashboard oznacza to przy każdym wyniku). Natomiast model `v2_real` wymaga jednorazowego pobrania historycznych danych IMGW/Open-Meteo (artefakty `.pkl` i surowe pliki danych nie są przechowywane w repozytorium Git). W zbiorze IMGW 2024 nie odnotowano przypadków tornad (`Pos=0`), przez co skuteczność klasyfikacji kategorii `tornado` w wariancie `v2_real` wymaga uzupełnienia raportami ESWD.
- W wersji 1.0 aplikacja nie posiada systemu kont użytkowników, autoryzacji ról ani wbudowanego eksportu raportów do PDF/CSV z poziomu interfejsu webowego.

---

## 2. Wymagania funkcjonalne

| ID | Wymaganie | Opis |
|---|---|---|
| **WF-01** | Ekstrakcja danych pogodowych | System cyklicznie (co 15 min) lub na żądanie pobiera dane Open-Meteo (`best_match`, paczki po 60 lokalizacji) oraz dane stacji telemetrycznych i ostrzeżeń IMGW-PIB. |
| **WF-02** | Transformacja i fuzja danych | System waliduje zakresy fizyczne pomiarów, dopasowuje najbliższe stacje IMGW w promieniu 30 km (pomija pomiary starsze niż 60 min) (wzór Haversine) oraz oblicza parametry pochodne (m.in. uskok wiatru 0–6 km, *lapse rate* 850–500 hPa, trendy godzinowe, normalizacja CIN). |
| **WF-03** | Predykcja ML dla 5 zjawisk i 4 horyzontów | Mikroserwis ML przyjmuje 19-cechowe wektory i zwraca skalibrowane prawdopodobieństwa (`0–100%`) oraz poziom alertu (`GREEN`/`YELLOW`/`ORANGE`/`RED`) dla 5 kategorii w horyzontach `+0h`, `+1h`, `+2h`, `+3h`. |
| **WF-04** | Zapis w hurtowni danych i audyt | Potok ETL zapisuje pomiary i predykcje do schematu gwiazdy `dw`, wyznacza `AlertLevel` na podstawie wspólnej konfiguracji progów, rejestruje wynik cyklu w `dw.ETL_AuditLog` oraz czyści dane `dsa` starsze niż 24 h. |
| **WF-05** | Interaktywna mapa zagrożeń | Użytkownik widzi na mapie Polski 238 punktów oznaczonych kolorem i rozmiarem proporcjonalnym do ryzyka oraz może przełączać zjawisko, horyzont czasowy (`+0h..+3h`), filtrować po województwie i wyszukiwać miasta. |
| **WF-06** | Warstwy przestrzenne mapy | Użytkownik może włączać i wyłączać warstwę prognozy opadów NWP (mapa ciepła Leaflet.heat), radar opadów RainViewer oraz warstwę potwierdzonych zjawisk historycznych z hurtowni. |
| **WF-07** | Podgląd obserwacji i historii | Po kliknięciu lokalizacji aplikacja wyświetla bieżące parametry meteorologiczne (w tym dane dopasowanej stacji IMGW) oraz wykres trendu temperatury i porywów wiatru z ostatnich maksymalnie 24 pomiarów. |
| **WF-08** | Oficjalne ostrzeżenia IMGW-PIB | Aplikacja pobiera i prezentuje aktywne ostrzeżenia meteorologiczne IMGW wraz ze stopniem zagrożenia, prawdopodobieństwem, liczbą powiatów i okresem ważności. |
| **WF-09** | Wyjaśnialność decyzji modelu (SHAP) | Dla wybranej lokalizacji, zjawiska i horyzontu aplikacja wyznacza wkład 6 najważniejszych cech (wartości SHAP w skali *log-odds*), wizualizując czynniki zwiększające i zmniejszające ryzyko. |
| **WF-10** | Walidacja modelu i przełączanie wersji | Użytkownik może sprawdzić metryki meteorologiczne (`CSI`, `POD`, `FAR`, `BSS`) dla modeli `v1` i `v2_real`, statystyki *ground truth* z hurtowni oraz przełączyć aktywny model ML w locie z poziomu nagłówka dashboardu. |
| **WF-11** | Ręczne odświeżenie cyklu ETL | Użytkownik może ręcznie uruchomić pełny cykl ETL przyciskiem „Odśwież dane” (z zabezpieczeniem przed współbieżnym uruchomieniem i limitem częstotliwości). |
| **WF-12** | Weryfikacja online i powiadomienia | System automatycznie wykrywa potwierdzone zjawiska w realnych pomiarach (`LIVE_IMGW_OM`) do `dw.Fact_Zjawiska_Historyczne` oraz rejestruje/wysyła alerty `ORANGE`/`RED` z 60-minutową histerezą (JSONL, Webhook lub Telegram). |

---

## 3. Wymagania niefunkcjonalne

- **Zgodność z przeglądarkami:** interfejs webowy działa w aktualnych wersjach przeglądarek Chrome, Edge i Firefox z obsługą HTML5 Canvas i JavaScript ES2020+.
- **Język i ergonomia interfejsu:** interfejs użytkownika, legendy, komunikaty statusu oraz opisy cech są prezentowane w języku polskim; zastosowano ciemny motyw optymalizowany pod czytelność skali kolorów alertów.
- **Świeżość i sygnalizacja stanu danych:** aplikacja automatycznie odświeża widoki (predykcje co 60 s, ostrzeżenia IMGW co 5 min, pole opadów co 15 min) i wyraźnie sygnalizuje stan danych etykietą `LIVE`, `NIEAKTUALNE` (wiek danych > 35 min), `DANE DEMO (syntetyczne)` lub `FALLBACK STATYCZNY`.
- **Wydajność:**
  - inferencja wsadowa dla 1000 wektorów × 5 kategorii w modelu `v1` trwa **~30–50 ms** (bramka jakości w testach: `<= 5000 ms`);
  - zapytania do Open-Meteo wykonywane są wsadowo (domyślnie 60 lokalizacji w jednym żądaniu HTTP), a zapisy do SQL Server wykorzystują masowy tryb `fast_executemany`;
  - ręczne odświeżanie z poziomu dashboardu chronione jest blokadą cyklu w bazie (`sp_getapplock`, wspólną dla schedulera, uruchomień ręcznych i dashboardu; odpowiedź `409`) oraz okresem karencji (cooldown) **60 sekund**;
  - renderowanie mapy Leaflet korzysta z trybu `preferCanvas: true` zapewniającego płynność dla setek punktów.
- **Niezawodność i odporność na błędy:**
  - komunikacja HTTP z zewnętrznymi API realizuje mechanizm ponawiania (domyślnie 3 próby z wykładniczym opóźnieniem dla błędów sieci i `429/5xx`; pozostałe `4xx` nie są ponawiane);
  - w przypadku niedostępności mikroserwisu ML (`:8000`) potok ETL i funkcja `/api/explain` automatycznie przełączają się na inferencję lokalną z pliku modelu;
  - przy niedostępności API Open-Meteo ekstraktor korzysta z zapisanej prognozy (do 3 godzin), a ostrzeżenia i pomiary IMGW odświeżają się niezależnie; frontend obsługuje awaryjny odczyt z pliku statycznego `/data/predictions.json`;
  - środowisko Docker Compose definiuje polityki `restart: unless-stopped` oraz kontrole stanu (`healthcheck`) dla bazy, mikroserwisu ML (`/ready`: załadowany model) i dashboardu.
- **Konfigurowalność i przenośność:** parametry połączeń, URL-e usług oraz kanały powiadomień mogą być nadpisywane zmiennymi środowiskowymi (podejście 12-factor, plik `.env`), a skrypty migracyjne SQL `01..14` są w pełni idempotentne i działają zarówno w Windows LocalDB, jak i w kontenerze SQL Server 2022 na Linuksie.

---

## 4. Architektura aplikacji

### 4.1. Technologie

System został zaimplementowany w oparciu o następujący stos technologiczny:

| Warstwa | Technologie i biblioteki |
|---|---|
| **Frontend (Dashboard)** | HTML5, CSS3, JavaScript (SPA), **Leaflet 1.9.4** (Canvas), **Leaflet.heat 0.2.0**, OpenStreetMap, RainViewer API |
| **Backend prezentacji** | **Python 3.11+**, **FastAPI**, **Uvicorn**, **httpx**, **SQLAlchemy 2.0**, **pyodbc 5.1** |
| **Mikroserwis ML** | **FastAPI**, **Pydantic v2**, **XGBoost 2.0+**, **scikit-learn 1.4+**, **NumPy**, **joblib** |
| **Trening i walidacja ML** | **Python**, **pandas**, **NumPy**, **SciPy**, **XGBoost**, **scikit-learn** (`CalibratedClassifierCV`) |
| **Warstwa ETL** | **Python** (własny orkiestrator `run_pipeline.py`), **httpx**, **SQLAlchemy**, **pyodbc** |
| **Hurtownia danych** | **Microsoft SQL Server 2022** (Docker) lub **SQL Server LocalDB** (Windows), T-SQL, typ przestrzenny `GEOGRAPHY`, ODBC Driver 17/18 |
| **Konteneryzacja i uruchomienie** | **Docker**, **Docker Compose** (5 serwisów), launcher `start.py` (VS 2022 / VS Code `F5`) |
| **Testy automatyczne** | **pytest 8.0+**, FastAPI `TestClient` |

### 4.2. Schemat działania

```mermaid
flowchart TB
    subgraph SRC["1. Źródła danych zewnętrznych"]
        OM["Open-Meteo API<br/>(best_match: 17 zmiennych, 850/500 hPa)"]
        IMGW_M["IMGW-PIB /api/data/meteo<br/>(~787 stacji telemetrycznych)"]
        IMGW_W["IMGW-PIB /api/data/warningsmeteo<br/>(oficjalne ostrzeżenia)"]
        RV["RainViewer API<br/>(kafelki radarowe)"]
    end

    subgraph ETL["2. Potok ETL (etl/run_pipeline.py — co 15 min)"]
        EXT["Extract<br/>(extract.py)"]
        TRF["Transform & Fuzja<br/>(transform.py)"]
        INF["ML Inference<br/>(inference.py)"]
        LD["Load DW<br/>(load.py)"]
        POST["Verify Online & Notifier<br/>(verify_online.py, notifier.py)"]
        CLN["Cleanup DSA<br/>(cleanup.py)"]
        EXT --> TRF --> INF --> LD --> POST --> CLN
    end

    subgraph ML["3. Mikroserwis ML (ml_service :8000)"]
        API_ML["FastAPI<br/>/predict, /explain, /model/*"]
        MOD["XGBoost Multi-Label<br/>(model_v1.pkl / model_v2_real.pkl)"]
        API_ML <--> MOD
    end

    subgraph DB["4. Hurtownia danych (Microsoft SQL Server)"]
        DSA["Schemat dsa (Staging)<br/>RawApiResponse → ParsedMeasurements<br/>→ MLInputVectors → MLPredictions"]
        DW["Schemat dw (Schemat gwiazdy)<br/>Dim: Lokalizacja, Kategorie, Czas<br/>Fact: Pomiary, Predykcje, Historyczne, Ostrzeżenia<br/>Audit & NotificationLog"]
    end

    subgraph UI["5. Warstwa prezentacji (dashboard :8050)"]
        SRV["FastAPI server.py<br/>/api/*, /health, /ready"]
        WEB["SPA index.html<br/>Mapa Leaflet + SHAP + Walidacja"]
        SRV <--> WEB
    end

    OM & IMGW_M & IMGW_W --> EXT
    EXT --> DSA
    TRF <--> DSA
    INF <--> API_ML
    INF --> DSA
    LD --> DW
    POST <--> DW
    CLN --> DSA
    DW --> SRV
    API_ML <--> SRV
    RV --> WEB
```

Przepływ typowego cyklu pracy systemu:
1. **Inicjalizacja:** przy pierwszym uruchomieniu (`start.py` lub kontener `db_init`) wdrażana jest baza `Nowcasting` (skrypty SQL `01..14` + zasilenie 238 punktów Polski), a brakujący model `v1` jest trenowany automatycznie (`ensure_model.py`).
2. **Ekstrakcja:** `extract.py` pobiera paczkami (po 60 lokalizacji) godzinowe prognozy Open-Meteo (12 h naprzód; cykl wycina z nich okno `t-1h .. t+3h`) oraz aktualne pomiary ze stacji IMGW i oficjalne ostrzeżenia IMGW, zapisując surowe odpowiedzi w `dsa.stg_RawApiResponse` i `dw.Fact_Ostrzezenia_IMGW`.
3. **Transformacja:** `transform.py` parsuje JSON, waliduje zakresy fizyczne, dopasowuje najbliższe stacje IMGW w promieniu 30 km (pomija pomiary starsze niż 60 min), oblicza wektorowy uskok wiatru `0–6 km`, *lapse rate* `850–500 hPa`, depresję punktu rosy oraz trendy godzinowe, budując po 4 wektory (`+0h..+3h`) na każdą lokalizację w `dsa.stg_MLInputVectors`.
4. **Inferencja ML:** `inference.py` wysyła nieprzetworzone wektory paczkami (po 600 sztuk) na `POST /predict` mikroserwisu `ml_service` i zapisuje wyniki (`238 × 4 × 5 = 4760` predykcji na cykl) w `dsa.stg_MLPredictions`.
5. **Ładowanie i post-processing:** `load.py` przenosi pomiary do `dw.Fact_Pomiary_API` i predykcje do `dw.Fact_Predykcje_Modelu` (z wyznaczeniem `AlertLevel`). Następnie `verify_online.py` rejestruje potwierdzone zjawiska w `dw.Fact_Zjawiska_Historyczne`, `notifier.py` obsługuje powiadomienia `ORANGE`/`RED` z histerezą, a `cleanup.py` usuwa stare dane ze stagingu (`dsa.sp_CleanupDSA`). Całość jest odnotowywana w `dw.ETL_AuditLog`.
6. **Prezentacja:** użytkownik otwiera dashboard w przeglądarce (`http://127.0.0.1:8050`), który odpytuje REST API (`dashboard/server.py`), wyświetla mapę zagrożeń, obserwacje, ostrzeżenia IMGW, wyjaśnienia SHAP i metryki walidacji.

### 4.3. Moduły aplikacji

| Katalog / Plik | Rola modułu | Kluczowe komponenty |
|---|---|---|
| `database/` | Definicja i wdrożenie hurtowni danych | Skrypty SQL `01_create_schemas.sql` .. `14_data_source.sql`, `deploy_database.py`, `seed_dense_grid.py` (238 lokalizacji) |
| `etl/` | Potok pozyskiwania, przetwarzania i ładowania danych | `run_pipeline.py` (orkiestrator), `db.py`, `extract.py`, `transform.py`, `inference.py`, `load.py`, `verify_online.py`, `notifier.py`, `cleanup.py` |
| `ml_service/` | Mikroserwis inferencji i wyjaśnialności ML (`:8000`) | `main.py` (FastAPI), `model.py` (`NowcastingModel`), `feature_engineering.py` (19 cech), `schemas.py`, `config.py` |
| `ml_training/` | Trening, strojenie i walidacja modeli ML | `data_preparation.py`, `ensure_model.py`, `train_model.py` (`v1`), `train_real_model.py` (`v2_real`), `fetch_imgw_history.py`, `fetch_openmeteo_history.py`, `import_eswd.py`, `verification.py`, `evaluate_model.py`, `hyperparameter_tuning.py` |
| `dashboard/` | Warstwa prezentacji (API + SPA, `:8050`) | `server.py` (FastAPI), `index.html` (Leaflet SPA), `export_data.py` |
| `config/` | Centralna konfiguracja aplikacji | `api_config.json`, `alert_thresholds.json`, `grid_config.json` |
| `docker/` & `docker-compose.yml` | Środowisko kontenerowe 24/7 | `Dockerfile.app`, `Dockerfile.ml`, 5 serwisów (`db`, `db_init`, `ml_service`, `etl_worker`, `dashboard`) |
| `start.py` | Lokalny launcher „1-click” (`F5` w VS / VS Code) | Sekwencyjna weryfikacja i start: DB → Model → ML API → ETL → Dashboard |
| `tests/` & `ml_service/tests/` | Zestaw testów automatycznych (`pytest`) | Testy jednostkowe ETL/cech, integralności bazy, API, bramek jakości ML i E2E |

**Główne endpointy REST API:**
- **Mikroserwis ML (`:8000`):** `GET /health`, `GET /model/info`, `GET /model/list`, `POST /model/reload`, `POST /model/switch?version=...`, `POST /predict`, `POST /explain?horizon=...`.
- **Dashboard (`:8050`):** `GET /` (SPA), `GET /health`, `GET /ready`, `GET /api/predictions`, `POST /api/refresh`, `GET /api/explain`, `GET /api/imgw_warnings`, `GET /api/history`, `GET /api/precip_field`, `GET /api/verification`, `GET /api/historical_events`, `GET /api/models`, `POST /api/models/switch`.

---

## 5. Struktura danych

Dane są przechowywane w relacyjnej bazie danych **Microsoft SQL Server** (`Nowcasting`) podzielonej na dwa schematy: **`dsa`** (obszar przejściowy *Data Staging Area*) oraz **`dw`** (hurtownia danych w **schemacie gwiazdy**).

### 5.1. Diagram ERD warstwy analitycznej (`dw`)

```mermaid
erDiagram
    Dim_Lokalizacja {
        INT LocationID PK
        DECIMAL Latitude
        DECIMAL Longitude
        NVARCHAR GridCellID UK
        NVARCHAR CityName
        NVARCHAR Voivodeship
        GEOGRAPHY GeoPoint
        BIT IsActive
    }

    Dim_Kategorie_Zjawisk {
        INT CategoryID PK
        NVARCHAR CategoryName
        NVARCHAR CategoryNameEN
        DECIMAL ThresholdYellow
        DECIMAL ThresholdOrange
        DECIMAL ThresholdRed
    }

    Dim_Czas {
        BIGINT TimeKey PK
        DATETIME2 FullDateTime
        DATE DateOnly
        INT Year
        INT Month
        INT Hour
        INT Minute
        NVARCHAR Season
        BIT IsWeekend
    }

    Fact_Pomiary_API {
        BIGINT MeasurementID PK
        INT LocationID FK
        BIGINT TimeKey FK
        NVARCHAR SourceAPI
        DECIMAL Temperature_C
        DECIMAL Pressure_hPa
        DECIMAL WindGusts_kmh
        DECIMAL Precipitation_mm
        DECIMAL CAPE_Jkg
        DECIMAL WindShear_0_6km_ms
        DECIMAL LapseRate_850_500_C
        NVARCHAR IMGW_StationName
    }

    Fact_Predykcje_Modelu {
        BIGINT PredictionID PK
        INT LocationID FK
        INT CategoryID FK
        BIGINT TimeKey FK
        NVARCHAR ForecastPeriod
        DECIMAL Probability_Pct
        NVARCHAR AlertLevel
        NVARCHAR ModelVersion
    }

    Fact_Zjawiska_Historyczne {
        BIGINT HistoricalEventID PK
        INT LocationID FK
        INT CategoryID FK
        BIGINT TimeKey FK
        DATE EventDate
        TIME EventTime
        NVARCHAR SourceDatabase
    }

    Alert_NotificationLog {
        BIGINT NotificationID PK
        INT LocationID FK
        INT CategoryID FK
        NVARCHAR ForecastPeriod
        NVARCHAR AlertLevel
        DECIMAL Probability_Pct
        NVARCHAR Channel
        NVARCHAR Status
        DATETIME2 SentAt
    }

    Dim_Lokalizacja ||--o{ Fact_Pomiary_API : "lokalizacja"
    Dim_Czas ||--o{ Fact_Pomiary_API : "czas"
    Dim_Lokalizacja ||--o{ Fact_Predykcje_Modelu : "lokalizacja"
    Dim_Kategorie_Zjawisk ||--o{ Fact_Predykcje_Modelu : "zjawisko"
    Dim_Czas ||--o{ Fact_Predykcje_Modelu : "czas"
    Dim_Lokalizacja ||--o{ Fact_Zjawiska_Historyczne : "lokalizacja"
    Dim_Kategorie_Zjawisk ||--o{ Fact_Zjawiska_Historyczne : "zjawisko"
    Dim_Czas ||--o{ Fact_Zjawiska_Historyczne : "czas"
    Dim_Lokalizacja ||--o{ Alert_NotificationLog : "lokalizacja"
    Dim_Kategorie_Zjawisk ||--o{ Alert_NotificationLog : "zjawisko"
```

### 5.2. Zestawienie tabel i obiektów bazy danych

**Warstwa `dsa` (Staging Area — retencja 24 h):**
- `dsa.stg_RawApiResponse` — surowe odpowiedzi JSON z Open-Meteo oraz IMGW (`IsProcessed` filtrowane indeksem).
- `dsa.stg_ParsedMeasurements` — sparsowane i zwalidowane pomiary powiązane z `LocationID`, rozszerzone o `WindShear_0_6km_ms`, `LapseRate_850_500_C`, `IMGW_StationName`, `IMGW_Precip10min_mm`, `IMGW_WindGust_kmh`.
- `dsa.stg_MLInputVectors` — gotowe wektory cech wejściowych modelu z podziałem na `ForecastPeriod` (`+0h..+3h`) i flagą `IsSent`.
- `dsa.stg_MLPredictions` — tymczasowe wyniki predykcji wraz z `ModelVersion` i flagą `IsLoaded`.

**Warstwa `dw` (Data Warehouse):**
- **Wymiary:**
  - `dw.Dim_Lokalizacja` — 238 aktywnych lokalizacji (miasta + punkty siatki w wielokącie granic Polski), unikalny `GridCellID`, typ przestrzenny `GEOGRAPHY` z indeksem `SIX_Lokalizacja_GeoPoint`.
  - `dw.Dim_Kategorie_Zjawisk` — słownik 5 zjawisk pogodowych i ich progów ostrzegawczych.
  - `dw.Dim_Czas` — wymiar czasu o granulacji 15-minutowej z kluczem `TimeKey` w formacie `YYYYMMDDHHMM` (typ `BIGINT`), automatycznie uzupełniany przez `ensure_time_key()`. Czas jest lokalny (Europe/Warsaw) niezależnie od strefy serwera; `DayOfWeek`: 1 = niedziela .. 7 = sobota.
- **Fakty i tabele operacyjne:**
  - `dw.Fact_Pomiary_API` — ziarno: `LocationID × TimeKey`; rzeczywiste parametry atmosferyczne z Open-Meteo i IMGW.
  - `dw.Fact_Predykcje_Modelu` — główna tabela nowcastingu; ziarno: `LocationID × CategoryID × TimeKey × ForecastPeriod`; ograniczenia `CHECK (Probability_Pct BETWEEN 0 AND 100)` oraz `CHECK (ForecastPeriod IN ('+0h', '+1h', '+2h', '+3h'))`. Kolumna `DataSource` (`LIVE` / `SYNTHETIC`) oddziela dane demo: nie trafiają one do *ground truth*, powiadomień ani widoku `vw_ModelAccuracy`.
  - `dw.Fact_Zjawiska_Historyczne` — potwierdzone zjawiska (*ground truth*) z `IMGW_SYNOP`, `LIVE_IMGW_OM` oraz `ESWD` (z indeksem deduplikującym `IX_HistEvent_Dedup`).
  - `dw.Fact_Ostrzezenia_IMGW` — aktualne oficjalne ostrzeżenia meteorologiczne IMGW-PIB (`ExternalID`, `EventName`, `SeverityLevel`, `ValidFrom`, `ValidTo`, `TerytList`).
  - `dw.ETL_AuditLog` — rejestr każdego cyklu ETL (czas startu/zakończenia, status `Running`/`Success`/`Failed`, liczniki rekordów, treść ewentualnego błędu).
  - `dw.Alert_NotificationLog` — historia wysłanych/zalogowanych alertów z indeksem `IX_Notif_Cooldown` obsługującym histerezę.
- **Obiekty programistyczne:** widoki `dw.vw_CurrentPredictions` (ostatnie 2 h) i `dw.vw_ModelAccuracy` (zestawienie prognoz `+1h` z realnymi zjawiskami w oknie 0–120 min), procedury `dw.sp_MonitorETL` i `dsa.sp_CleanupDSA`, funkcja skalarna `dw.fn_AlertLevel`.

### 5.3. Przykładowe rekordy i walidacja danych

Przykładowe wiersze w tabeli `dw.Fact_Predykcje_Modelu` (po połączeniu z wymiarami):

| LocationID | CityName | CategoryName | TimeKey | ForecastPeriod | Probability_Pct | AlertLevel | ModelVersion |
|---:|---|---|---:|---|---:|---|---|
| 1 | Warszawa | Burza | 202607151500 | `+0h` | 74.20 | `ORANGE` | `v1` |
| 1 | Warszawa | Grad | 202607151500 | `+1h` | 41.50 | `YELLOW` | `v1` |
| 2 | Kraków | Intensywny deszcz | 202607151500 | `+0h` | 12.80 | `GREEN` | `v1` |
| 3 | Wrocław | Huragan/Porywisty wiatr | 202607151500 | `+2h` | 83.40 | `RED` | `v2_real` |

**Zasady walidacji i obsługi braków danych:**
- Wartości spoza dopuszczalnych przedziałów fizycznych (np. temperatura poza `[-50, 60] °C`, wilgotność poza `[0, 100]%`) są odrzucane na etapie transformacji i zapisywane jako `NULL`.
- Wartość `CIN` zwracana przez Open-Meteo jest normalizowana do spójnej skali ujemnej `[-300, 0] J/kg`.
- Brakujące wartości w wektorze wejściowym ML są zastępowane bezpiecznymi wartościami domyślnymi (np. ciśnienie `1013.0 hPa`, trendy `0.0`), a brakujące cechy czasowe (`month`, `hour`) wyznaczane są z `generation_time`.
- Integralność referencyjna hurtowni jest egzekwowana na poziomie SQL Server przez klucze obce (`FK`) oraz ograniczenia `CHECK`.

---

## 6. Algorytmy analityczne

### 6.1. Inżynieria cech i obliczenia fizyczne

Każdy wektor wejściowy modelu ML (`ml_service/feature_engineering.py`) składa się dokładnie z **19 cech** w ściśle weryfikowanej kolejności:

1. `temperature` (°C) — temperatura na wysokości 2 m,
2. `humidity` (%) — wilgotność względna 2 m,
3. `pressure` (hPa) — ciśnienie na poziomie morza,
4. `pressure_trend` (hPa/h) — zmiana ciśnienia względem poprzedniej godziny,
5. `wind_speed` (km/h) — prędkość wiatru na 10 m,
6. `wind_gusts` (km/h) — porywy wiatru (uwzględniające fuzję z IMGW),
7. `wind_shear` (m/s) — wektorowy uskok wiatru w warstwie 0–6 km,
8. `precipitation` (mm) — opad atmosferyczny,
9. `cape` (J/kg) — *Convective Available Potential Energy*,
10. `lifted_index` — indeks niestabilności konwekcyjnej,
11. `cin` (J/kg) — *Convective Inhibition* (znormalizowane do `[-300, 0]`),
12. `cloud_cover` (%) — zachmurzenie całkowite,
13. `dew_point_depression` (°C) — różnica $T - T_d$ (temperatura minus punkt rosy),
14. `humidity_trend` (%/h) — zmiana wilgotności względem poprzedniej godziny,
15. `temperature_trend` (°C/h) — zmiana temperatury względem poprzedniej godziny,
16. `cape_cin_ratio` — stosunek $\text{CAPE} / (|\text{CIN}| + 1)$,
17. `gust_speed_ratio` — współczynnik porywistości $\text{wind\_gusts} / (\text{wind\_speed} + 1)$,
18. `month` (1–12) — miesiąc (sezonowość zjawisk),
19. `hour` (0–23) — godzina (cykl dobowy konwekcji).

**Kluczowe wzory fizyczne i przestrzenne (`etl/transform.py`):**
- **Wektorowy uskok wiatru 0–6 km** (między wiatrem przyziemnym 10 m a poziomem 500 hPa, po przeliczeniu km/h na m/s):
  $$u = -v \cdot \sin(\theta), \quad w = -v \cdot \cos(\theta)$$
  $$\text{WindShear}_{0\text{--}6\,\text{km}} = \sqrt{(u_{500} - u_{10})^2 + (w_{500} - w_{10})^2}$$
- **Gradient pionowy temperatury (*lapse rate* 850–500 hPa):**
  $$\Delta T_{850\text{--}500} = T_{850\,\text{hPa}} - T_{500\,\text{hPa}}$$
- **Dopasowanie stacji IMGW (promień 30 km):** odległość wielkiego koła obliczana wzorem **Haversine** po wstępnym filtrowaniu prostokątnym (bounding box). Z najbliższych stacji pobierane są odczyty `opad_10min`, `wiatr_poryw_10min`, `temperatura_powietrza` oraz `wilgotnosc_wzgledna`.

### 6.2. Model predykcyjny XGBoost i kalibracja prawdopodobieństw

- **Architektura:** podejście wieloetykietowe **One-vs-Rest** — oddzielny klasyfikator binarny dla każdej pary `(horyzont, kategoria)`, łącznie **20 klasyfikatorów** w `v1` (`4 horyzonty × 5 kategorii`; `v2_real` używa jednego zestawu 5 klasyfikatorów dla wszystkich horyzontów) zapisanych w jednym artefakcie `.pkl` (`joblib`).
- **Algorytm bazowy:** `XGBClassifier` (`tree_method="hist"`, `eval_metric="logloss"`, `n_estimators=300`, `max_depth=5`, `learning_rate=0.08`, `subsample=0.85`, `colsample_bytree=0.85`, `reg_lambda=1.5`).
- **Obsługa niezbalansowania klas:** automatyczny parametr `scale_pos_weight = liczba_negatywnych / liczba_pozytywnych`.
- **Kalibracja prawdopodobieństw:** każdy klasyfikator jest opakowany w `CalibratedClassifierCV(method="isotonic", cv=3)`, dzięki czemu zwracane wartości w `%` odpowiadają realnym częstościom występowania zjawisk i mogą być bezpośrednio porównywane z progami alertów.
- **Dwa warianty modelu:**
  - **`v1`** (`ml_training/train_model.py`) — 120 000 próbek syntetycznych (podział 84 000 / 18 000 / 18 000) opartych o fizyczne reguły konwekcji; częstość zjawisk jest taka sama w każdym horyzoncie; automatycznie trenowany, gdy brak artefaktu.
  - **`v2_real`** (`ml_training/train_real_model.py`) — 87 655 realnych obserwacji godzinowych z 2024 r. (IMGW `terminowe/synop` + Open-Meteo Historical Forecast) z **podziałem chronologicznym** bez wycieku danych (*train* `< 2024-08-01`: 51 104 próbek, *test* `>= 2024-08-01`: 36 551 próbek). Oś czasu to UTC, a cechy są liczone tak samo jak w ETL (sprawdza to `tests/test_real_model.py`).

### 6.3. Klasyfikacja poziomów alertu i histereza powiadomień

Jedynym źródłem prawdy dla progów alertów jest plik `config/alert_thresholds.json` (spójny z `dw.Dim_Kategorie_Zjawisk` oraz testowany automatycznie).

| Kategoria | `GREEN` (brak) | `YELLOW` (niskie) | `ORANGE` (wysokie) | `RED` (bardzo wysokie) |
|---|---|---|---|---|
| Burza | `< 16%` | `16% – 39.9%` | `40% – 59.9%` | `>= 60%` |
| Intensywny deszcz, Grad, Porywisty wiatr | `< 30%` | `30% – 59.9%` | `60% – 79.9%` | `>= 80%` |
| Tornado / Trąba powietrzna | `< 10%` | `10% – 29.9%` | `30% – 49.9%` | `>= 50%` |

**Skąd te progi.** Oba modele porównano z pomiarami 10 stacji IMGW z całego 2024 r. (87 655 godzin; `v2_real` w walidacji krzyżowej tygodniami, `v1` wprost). Próg jest wspólny dla obu modeli. „Wykryte” i „trafne” dotyczą dokładnej godziny i stacji, więc są surowsze niż ocena „czy tego dnia grzmiało”.

| Zjawisko (zdarzenia) | Próg żółty | `v2_real`: wykryte / trafne alerty | `v1`: wykryte / trafne alerty | Wniosek |
|---|---:|---:|---:|---|
| Burza (797) | 16% | 35% / 32% | 11% / 16% | Najwyższy CSI `v2_real` jest przy 14–16% (0.20; przy dawnym progu 30% było 0.11). Licząc dniami: 65% wykrytych dni burzowych, 48% trafnych alarmów. |
| Porywisty wiatr (2822) | 30% | 89% / 53% | 36% / 81% | Dobry kompromis; 40% dałoby `v2_real` CSI 0.56 zamiast 0.50, ale pogorszyłoby `v1`. |
| Intensywny deszcz (1436) | 30% | 0% / — | 0,1% / — | Alert praktycznie nieosiągalny: najwyższe prawdopodobieństwo `v2_real` to 26%. Próg 6% wykrywałby 42% zdarzeń, lecz 6 na 7 alertów byłoby fałszywych. Problemem jest model, nie próg. |
| Grad (37) | 30% | 0% / 0% | 0% / 0% | Żaden próg nie pomaga; zdarzeń jest za mało, by nauczyć model. |
| Tornado (0) | 10% | — | — | Brak zdarzeń w danych; progu nie da się sprawdzić. |

Próg żółty zmienia mapę i metryki; powiadomienia zaczynają się od poziomu pomarańczowego. Dla burzy pomarańczowy (40%) i czerwony (60%) są niższe niż dla innych zjawisk, bo `v2_real` rzadko daje burzy wyższe prawdopodobieństwo (godziny łącznie na 10 stacjach w ciągu roku):

| Burza | `v2_real`: godziny / trafne | `v1`: godziny / trafne |
|---|---:|---:|
| od 40% (pomarańczowy) | 86 / 62% | 107 / 24% |
| od 60% (czerwony) | 22 / 82% | 20 / 35% |
| od 80% (dawny czerwony) | 3 / 67% | 2 / 0% |

Progi dobrano pod `v2_real`. Przy domyślnym `v1` trafne jest tylko co czwarte powiadomienie o burzy.

Moduł `etl/notifier.py` reaguje na alerty `+0h` o poziomie co najmniej `min_level` (domyślnie `ORANGE` i `RED`). Aby uniknąć wielokrotnego wysyłania tego samego komunikatu w kolejnych 15-minutowych cyklach, sprawdzana jest tabela `dw.Alert_NotificationLog` — ponowne powiadomienie dla tej samej trójki `(LocationID, CategoryID, AlertLevel)` jest blokowane przez `cooldown_minutes = 60` min.

### 6.4. Wyjaśnialność predykcji (SHAP)

Endpoint `POST /explain` wykorzystuje natywną implementację TreeSHAP w bibliotece XGBoost (`booster.predict(dmat, pred_contribs=True)`), zwracając dla każdej kategorii wartość bazową (`bias`) oraz 6 cech o największym bezwzględnym wpływie na wynik modelu w skali *log-odds* (wartość dodatnia zwiększa prawdopodobieństwo zjawiska, ujemna je obniża).

### 6.5. Walidacja meteorologiczna i weryfikacja online

Poza klasycznymi metrykami ML (`ROC-AUC`, `F1`, `Precision`, `Recall`, `Brier Score`) system wylicza operacyjne metryki meteorologiczne (`ml_training/verification.py`) na podstawie tablicy kontyngencji (`a` = trafienia, `b` = fałszywe alarmy, `c` = pominięcia) przy progu równym progowi alertu `YELLOW`:

$$\text{POD} = \frac{a}{a + c}, \qquad \text{FAR} = \frac{b}{a + b}, \qquad \text{CSI} = \frac{a}{a + b + c}, \qquad \text{BSS} = 1 - \frac{\text{BS}}{\text{BS}_{\text{clim}}}$$

**Przykładowe wyniki ewaluacji z repozytorium:**
- **Model `v1` (`ml_training/metrics.json`):** Macro ROC-AUC wynosi **0.871** (`+0h`), **0.798** (`+1h`), **0.722** (`+2h`) oraz **0.630** (`+3h`). Test jest syntetyczny; spadek z horyzontem wynika z założeń generatora.
- **Model `v2_real` (`ml_training/real_evaluation_report.md`, dane 2024):** ROC-AUC = **0.978** dla porywistego wiatru (`CSI=0.527`, `POD=0.786`, `FAR=0.384`, `BSS=0.514`), **0.964** dla burzy (`CSI=0.162`, `POD=0.324`, `FAR=0.754`), **0.962** dla gradu (tylko 11 zdarzeń w teście) oraz **0.872** dla intensywnego deszczu.
  - **Ograniczenie:** wysoki ROC-AUC nie oznacza trafnych alertów. Przy progu 16% model wykrywa 56 ze 173 burz (przy dawnym 30% było to 26), a przy progu 30% żadnego z 579 przypadków intensywnego deszczu i żadnego z 11 gradu. Uzasadnienie progów: sekcja 6.3.
  - Archiwum Open-Meteo nie zawiera wyprzedzenia prognozy, więc dla `+1h..+3h` są to górne ograniczenia skuteczności.

**Weryfikacja online (`etl/verify_online.py`):** po każdym cyklu ETL skanowane są realne pomiary z ostatnich 3 godzin w `dw.Fact_Pomiary_API`. Wykrycie zjawiska następuje według reguł:
- *Intensywny deszcz:* opad IMGW 10-min `>= 5.0 mm` lub opad godzinowy `>= 15.0 mm`;
- *Grad:* kod WMO `96` lub `99`;
- *Burza:* kod WMO `95`, `96` lub `99`;
- *Porywisty wiatr:* poryw IMGW `>= 70 km/h` lub poryw Open-Meteo `>= 75 km/h`.

Potwierdzone zdarzenia zapisywane są idempotentnie do `dw.Fact_Zjawiska_Historyczne` ze źródłem `LIVE_IMGW_OM`.

---

## 7. Interfejs użytkownika

Warstwa prezentacji (`dashboard/index.html`) ma formę aplikacji typu Single Page Application (SPA) o dwukolumnowym układzie (mapa + panel boczny 380 px):

1. **Pasek nagłówka (`header`):**
   - tytuł aplikacji,
   - dynamiczna etykieta stanu danych (`LIVE`, `NIEAKTUALNE`, `FALLBACK STATYCZNY`), czas ostatniego cyklu oraz liczba załadowanych lokalizacji,
   - selektor aktywnego modelu ML (`v1` / `v2_real`) przełączający model w locie,
   - przycisk `Odśwież dane` uruchamiający ręczny cykl ETL.
2. **Interaktywna mapa Polski (Leaflet):**
   - ciemna mapa podkładowa OpenStreetMap z 238 okrągłymi markerami (`L.circleMarker`), których kolor odpowiada poziomowi alertu, a promień rośnie wraz z prawdopodobieństwem;
   - tooltip po najechaniu oraz szczegółowy popup po kliknięciu (prawdopodobieństwa wszystkich 5 kategorii + skrót parametrów atmosferycznych i stacji IMGW);
   - nakładane warstwy: mapa ciepła prognozowanych opadów NWP (zmieniająca się wraz z wybranym horyzontem), radar RainViewer oraz markery potwierdzonych zjawisk historycznych 2024.
3. **Panel filtrów i sterowania (prawa kolumna):**
   - wyszukiwarka miast z autouzupełnianiem (`datalist`) + filtr województw,
   - przyciski wyboru kategorii zjawiska (5) oraz horyzontu czasowego (`Teraz`, `+1h`, `+2h`, `+3h`),
   - przełączniki warstw mapy (opady NWP, radar RainViewer, zjawiska historyczne).
4. **Karty KPI, ekstrema i tabela alertów:**
   - kafelki KPI: liczba aktywnych ostrzeżeń (`!= GREEN`), maksymalne prawdopodobieństwo oraz najbardziej zagrożony region,
   - pasek ekstremów w Polsce (zakres temperatur, maks. poryw, maks. CAPE, liczba punktów z dopasowaną stacją IMGW),
   - dynamiczna legenda progów alertu (zmienia się m.in. po wyborze kategorii *Tornado*),
   - tabela **Top 10 aktywnych ostrzeżeń** posortowana malejąco po prawdopodobieństwie.
5. **Rozwijane sekcje analityczne (`<details>`):**
   - **Warunki bieżące (realne dane):** 6 kart z obserwacjami dla wybranego punktu (temperatura, ciśnienie, wiatr/porywy, opad/wilgotność, CAPE/LI, Shear 0–6 km/Lapse) + informacja o stacji IMGW + wykres liniowy SVG trendu temperatury i porywów z ostatnich 24 cykli;
   - **Oficjalne ostrzeżenia IMGW-PIB:** lista aktywnych ostrzeżeń ze stopniem zagrożenia, terminem ważności i treścią komunikatu;
   - **Dlaczego? (wyjaśnialność SHAP):** poziomy wykres słupkowy wpływu 6 najważniejszych cech (czerwony = zwiększa ryzyko, niebieski = zmniejsza);
   - **Walidacja meteorologiczna modelu:** przełącznik `Model v1` / `Model v2_real`, tabela `CSI / POD / FAR / BSS` oraz licznik realnych zdarzeń w `dw.Fact_Zjawiska_Historyczne`.

**Obsługa błędów w UI:** w przypadku niedostępności usług, przekroczenia cooldownu odświeżania (`429`) lub trwającego już odświeżania (`409`) interfejs wyświetla czytelny komunikat w języku polskim z informacją o przyczynie i zalecanym działaniu (np. czasie oczekiwania lub konieczności uruchomienia serwera/ETL).

---

## 8. Instrukcja użytkownika

### 8.1. Monitorowanie zagrożeń i analiza regionu
1. Uruchom system (patrz rozdział 9) i otwórz w przeglądarce adres `http://127.0.0.1:8050`.
2. Sprawdź w prawym górnym rogu etykietę statusu (`LIVE`) oraz godzinę ostatniego cyklu ETL. W razie potrzeby kliknij **„Odśwież dane”**, aby pobrać najświeższe pomiary.
3. W panelu bocznym wybierz analizowane **zjawisko** (np. *Burza*) oraz **okres prognozy** (`Teraz`, `+1h`, `+2h`, `+3h`).
4. Opcjonalnie zawęź widok do wybranego województwa lub wpisz nazwę miasta w polu **„Szukaj miasta…”** — mapa automatycznie przybliży się do lokalizacji.
5. W sekcji **„Warstwy”** włącz według potrzeb prognozę opadów NWP, aktualny radar opadów RainViewer lub punkty historycznych zjawisk IMGW.
6. Kliknij wybrany punkt na mapie, aby przejrzeć:
   - w oknie popup — pełny rozkład prawdopodobieństw wszystkich 5 zjawisk,
   - w sekcji **„Warunki bieżące”** — szczegółowe parametry atmosferyczne, dopasowaną stację IMGW oraz wykres trendu,
   - w sekcji **„Dlaczego? (SHAP)”** — najważniejsze czynniki fizyczne odpowiedzialne za ocenę ryzyka.
7. Porównaj wyniki modelu z sekcją **„Oficjalne ostrzeżenia IMGW-PIB”** oraz — w razie dostępności `v2_real` — przełącz aktywny model na liście w nagłówku.

### 8.2. Typowe problemy

| Problem | Możliwa przyczyna | Zalecane działanie |
|---|---|---|
| Komunikat „Brak danych (uruchom ETL i serwer)” | Baza nie zawiera jeszcze predykcji lub serwer dashboardu nie działa. | Uruchom `python start.py` albo wykonaj `python etl/run_pipeline.py` i uruchom `dashboard/server.py`. |
| Etykieta `NIEAKTUALNE (>30 min)` | Cykliczny worker ETL nie jest uruchomiony w tle. | Kliknij „Odśwież dane” lub uruchom system z flagą `--loop` (albo przez Docker Compose). |
| Komunikat „Poczekaj Xs przed kolejnym odświeżeniem” (`HTTP 429`) | Zadziałał mechanizm ochrony API (cooldown 60 s). | Odczekaj wskazany czas i spróbuj ponownie. |
| Komunikat „Mikroserwis ML niedostępny” przy SHAP | Usługa `ml_service` nie działa i brak lokalnego pliku `model_v1.pkl`. | Uruchom `uvicorn main:app --port 8000` w katalogu `ml_service/` lub wytrenuj model (`ml_training/train_model.py`). |
| Brak modelu `v2_real` na liście w nagłówku | Artefakt `model_v2_real.pkl` nie został jeszcze wygenerowany. | Uruchom kolejno skrypty pobierania i treningu z katalogu `ml_training/` (patrz sekcja 9.2). |
| Brak wyników po wpisaniu miasta | Aktywny filtr województwa zawęża listę punktów. | Wybierz „Wszystkie woj.” (lub zatwierdź miasto z listy — filtr wyczyści się automatycznie). |

---

## 9. Instalacja i konfiguracja

### 9.1. Wymagania

**Wariant lokalny (Windows — Visual Studio / VS Code / CLI):**
- System operacyjny: Windows 10/11 (lub Linux z dostępem do SQL Server),
- **Python 3.11 – 3.13** (64-bit; uwaga: `start.py` ostrzega przed testową wersją Python 3.15 dla debuggera VS 2022),
- **Microsoft SQL Server LocalDB** (lub pełny SQL Server 2019/2022) oraz **ODBC Driver 17 lub 18 for SQL Server**,
- dostęp do Internetu (pobieranie danych z Open-Meteo, IMGW-PIB, map OSM i radaru RainViewer),
- nowoczesna przeglądarka internetowa.

**Wariant kontenerowy (Docker Compose — Windows / Linux / macOS):**
- **Docker Engine** oraz **Docker Compose v2**,
- min. 4 GB wolnej pamięci RAM (wymaganie obrazu `mcr.microsoft.com/mssql/server:2022-latest`),
- wolne porty lokalne: `1433` (SQL Server), `8000` (ML API), `8050` (Dashboard).

### 9.2. Instalacja i uruchomienie

#### Sposób 1: Uruchomienie lokalne (najprostsze — `start.py` / VS 2022 / VS Code)
1. Sklonuj repozytorium i przejdź do folderu projektu.
2. Utwórz i aktywuj środowisko wirtualne Python, a następnie zainstaluj zależności:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
3. Uruchom główny skrypt startowy (lub otwórz `Nowcasting.sln` w Visual Studio 2022 / folder w VS Code i naciśnij **`F5`**):
   ```powershell
   python start.py            # pojedynczy cykl ETL + uruchomienie usług i mapy
   python start.py --loop     # dodatkowo cykliczny ETL w tle co 15 min (900 s)
   ```
   Skrypt automatycznie wdroży bazę `Nowcasting` z 238 lokalizacjami, w razie potrzeby wytrenuje `model_v1.pkl`, uruchomi mikroserwis ML (`:8000`), wykona cykl ETL i otworzy mapę na `http://127.0.0.1:8050`.

#### Sposób 2: Środowisko kontenerowe 24/7 (Docker Compose — bez lokalnego SQL Servera)
1. Skopiuj przykładowy plik konfiguracyjny i dostosuj zmienne (hasło `SA_PASSWORD` — zmień przykładowe **przed** pierwszym uruchomieniem, interwał ETL, opcjonalny Webhook/Telegram):
   ```bash
   cp .env.example .env
   ```
2. Zbuduj i uruchom wszystkie 6 kontenerów (`db`, jednorazowe `db_init` i `model_init`, `ml_service`, `etl_worker`, `dashboard`):
   ```bash
   docker compose up -d --build
   ```
3. Zweryfikuj stan gotowości pod adresem `http://127.0.0.1:8050/ready` oraz otwórz dashboard na `http://127.0.0.1:8050` (dokumentacja Swagger API ML: `http://127.0.0.1:8000/docs`).

#### Aktualizacja istniejącej instalacji
- `start.py`, `run_demo.ps1` i kontener `db_init` przy każdym starcie wdrażają brakujące migracje (w tym `14_data_source.sql`); dane nie są usuwane.
- Dane zapisane przed migracją `14` dostają `DataSource='LIVE'`, bo nie da się już odróżnić dawnych cykli demo ani awaryjnych. Jeśli używano `--demo-storm` / `--synthetic`, zdarzenia dopisane z takich cykli do *ground truth* można przejrzeć i usunąć ręcznie:
  ```sql
  SELECT EventDate, COUNT(*) FROM dw.Fact_Zjawiska_Historyczne
  WHERE SourceDatabase = 'LIVE_IMGW_OM' GROUP BY EventDate ORDER BY EventDate;
  -- DELETE FROM dw.Fact_Zjawiska_Historyczne WHERE SourceDatabase = 'LIVE_IMGW_OM' AND EventDate = '<dzien demo>';
  ```
- Model `v1` wytrenowany wcześniej nadal działa; aby użyć poprawionego zbioru danych, uruchom `python ml_training/train_model.py`. Model `v2_real` wymaga ponownego `fetch_openmeteo_history.py` (czas UTC) i `train_real_model.py`, a zdarzenia historyczne ponownego `fetch_imgw_history.py --years 2024 --load-dw` oraz `import_eswd.py --load-dw` (wcześniej zapisywane w UTC zamiast w czasie lokalnym; ponowny import je zastępuje).

#### Opcjonalny trening modelu `v2_real` (rzeczywiste dane historyczne 2024)
```powershell
cd ml_training
python fetch_imgw_history.py --years 2024 --load-dw
python fetch_openmeteo_history.py --year 2024 --max-stations 10
python train_real_model.py
```
Po zakończeniu plik `ml_service/models/model_v2_real.pkl` pojawi się automatycznie na liście wyboru modeli w dashboardzie.

#### Konfiguracja (`config/` i `.env`)
- `config/api_config.json` — adresy API Open-Meteo/IMGW, parametry 17 zmiennych godzinowych, ustawienia bazy LocalDB, adres ML Service oraz konfiguracja powiadomień.
- `config/grid_config.json` — definicja siatki (238 punktów, `batch_size: 60`).
- `config/alert_thresholds.json` — progi alertów (`YELLOW`/`ORANGE`/`RED`) dla 5 kategorii.
- Zmienne środowiskowe (`NOWCASTING_DB_*`, `NOWCASTING_ML_URL`, `NOWCASTING_MODEL_VERSION`, `NOWCASTING_ETL_INTERVAL`, `NOWCASTING_WEBHOOK_URL`, `NOWCASTING_TELEGRAM_BOT_TOKEN`, `NOWCASTING_TELEGRAM_CHAT_ID`) mają pierwszeństwo nad plikami JSON.

---

## 10. Bezpieczeństwo

- **Ochrona przed SQL Injection:** wszystkie zapytania SQL w `etl/` oraz `dashboard/server.py` korzystają z zapytań parametryzowanych SQLAlchemy (`text(...)` z wiązaniem parametrów `:param`), a wartości limitów są jawnie konwertowane i przycinane do bezpiecznych zakresów (`1..96` lub `1..1000`).
- **Walidacja danych wejściowych:**
  - kontrakty API mikroserwisu ML są walidowane schematami **Pydantic** (`ml_service/schemas.py`);
  - przełączanie nazwy wersji modelu (`POST /model/switch`) weryfikowane jest wyrażeniem regularnym `^[A-Za-z0-9_.-]+$`, co uniemożliwia ataki typu *Path Traversal*;
  - baza danych wymusza poprawność danych ograniczeniami `CHECK` (zakres `0–100%`, dozwolone horyzonty `+0h..+3h`) i kluczami obcymi (`FK`).
- **Zarządzanie poświadczeniami:** dane uwierzytelniające (hasło `SA_PASSWORD`, tokeny Telegram, adresy Webhook) przekazywane są przez zmienne środowiskowe / plik `.env` (wykluczony z Git w `.gitignore`) i nie są zapisywane w kodzie źródłowym ani w logach.
- **Ochrona zasobów (Rate Limiting / współbieżność):** ręczne wywołanie pełnego cyklu ETL (`POST /api/refresh`) chronione jest blokadą cyklu w bazie (`sp_getapplock`, odpowiedź `409 Conflict`) oraz 60-sekundowym okresem karencji (`429 Too Many Requests`).
- **Bezpieczeństwo połączeń i zalecenia produkcyjne:**
  - dashboard nie ma logowania; żądania `POST` z obcych stron WWW są odrzucane (`403`), a zmienna `NOWCASTING_DASHBOARD_BIND=127.0.0.1` ogranicza mapę do jednego komputera;
  - połączenia ODBC w trybie SQL Authentication używają szyfrowania (`Encrypt=yes`);
  - w wdrożeniu produkcyjnym należy udostępniać wyłącznie dashboard za serwerem reverse proxy z **HTTPS (TLS)**, odizolować porty `1433` (SQL Server) i `8000` (ML API) w wewnętrznej sieci Docker oraz zmienić domyślne hasło z `.env.example`.
- **Higiena i audyt danych:** przejściowe dane w schemacie `dsa` są automatycznie usuwane po 24 godzinach (`dsa.sp_CleanupDSA`), a każde uruchomienie potoku ETL (oraz ewentualne wyjątki) jest rejestrowane w `dw.ETL_AuditLog`.

---

## 11. Testy

Repozytorium zawiera zautomatyzowany zestaw testów jednostkowych, bazodanowych, API, metryk ML oraz end-to-end w katalogach `tests/` i `ml_service/tests/`, uruchamiany poleceniem:

```powershell
python -m pytest -v -rs   # -rs pokazuje testy pominiete z powodu braku bazy lub modelu
```

| ID | Plik testowy | Scenariusz | Oczekiwany rezultat |
|---|---|---|---|
| **T-01** | `tests/test_etl_units.py` | Zaokrąglanie czasu do 15 min i generowanie `TimeKey` | Czas `14:37:52` daje `14:30:00` i klucz `202607151430`. |
| **T-02** | `tests/test_etl_units.py` | Obliczenie wektorowego uskoku wiatru 0–6 km, *lapse rate* i normalizacji CIN | Ortogonalne wiatry 10 m/s i 20 m/s dają `≈ 22.36 m/s`; `CIN` zostaje sprowadzone do przedziału `[-300, 0]`. |
| **T-03** | `tests/test_etl_units.py` | Dopasowanie stacji IMGW w promieniu 30 km oraz filtracja granic Polski | Wybierane są wyłącznie stacje w promieniu ≤ 30 km; miasta w Polsce zwracają `True`, a punkty poza granicami `False`. |
| **T-04** | `tests/test_etl_units.py` | Spójność progów alertów między ETL (`load.py`) i mikroserwisem ML (`config.py`) | Słowniki progów dla kategorii 1–5 są identyczne. |
| **T-05** | `tests/test_etl_units.py` | Reguły detekcji zjawisk live (`verify_online.py`) oraz parser archiwum IMGW | Zdarzenia o przekroczonych progach opadu/porywów/WMO są poprawnie klasyfikowane do odpowiednich `CategoryID`. |
| **T-06** | `ml_service/tests/test_features.py` | Budowa 19-elementowego wektora cech i cech pochodnych | Wektor ma długość 19, poprawne wartości `cape_cin_ratio` i `gust_speed_ratio` oraz poprawne `month`/`hour`. |
| **T-07** | `ml_service/tests/test_inference.py` | Test endpointów ML (`/health`, `/model/info`, `/predict`, `/explain`, `/model/list`) | `/predict` zwraca 4 horyzonty × 5 kategorii w zakresie `0–100%`; pusta lista wektorów zwraca `400`; `/explain` wykazuje `cape` wśród kluczowych cech burzy. |
| **T-08** | `tests/test_ml_metrics.py` | Bramka jakości i wydajności artefaktu modelu | Artefakt zawiera 19 cech, 5 kategorii, 4 horyzonty; Macro ROC-AUC `>= 0.80` (`+0h`) i `>= 0.75` (`+1h`); czas inferencji 1000×5 `<= 5000 ms`. |
| **T-09** | `tests/test_database.py` | Integralność struktury bazy i danych słownikowych | Istnieją wszystkie tabele `dw`, widoki `vw_CurrentPredictions` i `vw_ModelAccuracy`, 5 kategorii oraz `>= 200` aktywnych lokalizacji. |
| **T-10** | `tests/test_database.py` | Egzekwowanie `FK`, `CHECK` oraz funkcji `dw.fn_AlertLevel` | Niepoprawny `LocationID`, `Probability_Pct > 100` lub horyzont `+9h` zgłaszają błąd SQL; `fn_AlertLevel` zwraca poprawne poziomy alertu. |
| **T-11** | `tests/test_dashboard_api.py` | Test dostępności endpointów warstwy prezentacji (`/health`, `/ready`) | `/health` zwraca `200 ok`; `/ready` zwraca `200` tylko przy działającej bazie, załadowanym modelu i świeżych predykcjach z danych rzeczywistych, a w przeciwnym razie `503` z listą przyczyn. |
| **T-12** | `tests/test_end_to_end.py` | Pełny cykl ETL End-to-End w trybie `--demo-storm` | Wszystkie wygenerowane predykcje (`N × 5 × 4`) trafiają do `dw.Fact_Predykcje_Modelu`, są widoczne w `dw.vw_CurrentPredictions` i generują aktywne alerty `+0h`. |
| **T-13** | `tests/test_etl_cycle.py` | Cache prognozy, awaria API, demo a następnie realny cykl, przerwana inferencja, blokada cyklu, ostrzeżenia IMGW | Brak zmyślonych i zdublowanych danych; dane demo nie trafiają do *ground truth* ani powiadomień. |
| **T-14** | `tests/test_real_model.py` | Zgodność cech treningu `v2_real` z ETL i serwisem ML, czas UTC | Te same dane dają te same 19 cech w treningu i w produkcji. |

---

## 12. Utrzymanie i historia zmian

### 12.1. Utrzymanie
Osoba odpowiedzialna za utrzymanie systemu realizuje następujące czynności operacyjne:
- **Monitoring dostępności i świeżości:** okresowe odpytywanie endpointów `GET /ready` (dashboard) i `GET /health` (ML Service) oraz kontrola ostatnich uruchomień ETL przez procedurę `EXEC dw.sp_MonitorETL;`.
- **Zarządzanie przestrzenią dyskową:** weryfikacja działania procedury `dsa.sp_CleanupDSA` (domyślna retencja 24 h) oraz okresowa archiwizacja historycznych wpisów w `dw.ETL_AuditLog` i `dw.Alert_NotificationLog`.
- **Retrening i aktualizacja modeli ML:** okresowe doszkalanie modelu `v2_real` na nowych danych IMGW/Open-Meteo/ESWD, walidacja metryk (`verification.py`, `pytest tests/test_ml_metrics.py`) oraz bezprzestojowe przełączenie wersji przez `POST /model/switch` lub `POST /model/reload`.
- **Aktualizacja zależności i konfiguracji:** kontrola zmian w strukturze zewnętrznych API (Open-Meteo, IMGW-PIB) oraz aktualizacje bezpieczeństwa pakietów Pythona i obrazu SQL Server.

### 12.2. Historia wersji

| Wersja | Data | Zmiany |
|---|---|---|
| **0.1.0** | 2026 | Projekt koncepcyjny hurtowni danych (DSA + schemat gwiazdy DW), skrypty bazowe SQL `01..10`, siatka 50 miast, bazowy model ML `v1` (`+0h`, `+1h`). |
| **0.5.0** | 2026 | Rozszerzenie horyzontów do `+0h..+3h` (migracja `11`), zagęszczenie siatki Polski do 280 punktów, fuzja danych z ~787 stacjami IMGW i parametrami `500/850 hPa` (migracja `12`), interaktywny dashboard Leaflet z SHAP i warstwą opadów NWP. |
| **1.0.0** | 08.12.2026 | Pełna wersja systemu: weryfikacja online i powiadomienia z histerezą (migracja `13`), potok treningowy `v2_real` na danych IMGW + Open-Meteo 2024, przełączanie modeli w locie, środowisko Docker Compose, launcher `start.py` oraz kompletny zestaw testów `pytest`. |
| **1.1.0** | 25.12.2026 | Audyt i poprawki: koniec losowych danych przy awarii API (cache prognozy), oznaczanie danych demo (migracja `14`), blokada równoległych cykli, czas lokalny niezależny od strefy kontenera, `/ready` zależne od modelu, automatyczny trening w Dockerze, `v2_real` na osi UTC, CI. Progi burzy 30/60/80% → 16/40/60%. |

### 12.3. Planowane rozszerzenia
- Zasilenie zbioru treningowego potwierdzonymi raportami **ESWD** (szczególnie dla rzadkich zjawisk typu grad i tornado) oraz wdrożenie automatycznego harmonogramu okresowego retreningu modelu.
- Dodanie modułu **uwierzytelniania użytkowników** i panelu personalizowanych subskrypcji alertów dla wybranych powiatów/miast (e-mail, SMS, push, Telegram).
- Eksport raportów analitycznych i podsumowań zdarzeń pogodowych do formatów **CSV i PDF** bezpośrednio z poziomu dashboardu.
- Integracja danych satelitarnych/wyładowań atmosferycznych oraz wykorzystanie przestrzennych modeli głębokiego uczenia (np. ConvLSTM / U-Net na obrazach radarowych) dla jeszcze precyzyjniejszego nowcastingu opadów.
