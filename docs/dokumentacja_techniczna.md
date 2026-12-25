# 🌩️ Dokumentacja Techniczna: System Nowcasting
## Hurtownia Danych i System Predykcyjny dla Gwałtownych Zjawisk Pogodowych

> **Dokument archiwalny — pierwotny projekt systemu.** Zakładał ETL w SSIS i prezentację w Power BI; powstał ETL w Pythonie (`etl/`) i mapa Leaflet (`dashboard/`), a liczby i struktura katalogów poniżej nie odpowiadają kodowi. Stan faktyczny opisuje [DOKUMENTACJA_OPROGRAMOWANIA.md](DOKUMENTACJA_OPROGRAMOWANIA.md).

---

## 1. Podsumowanie Projektu

### 1.1 Cel
Zaprojektowanie i wdrożenie kompletnego systemu informatycznego obejmującego:
- **Hurtownię danych** gromadzącą dane atmosferyczne w czasie rzeczywistym
- **Model predykcyjny ML** wykonujący wieloetykietową klasyfikację gwałtownych zjawisk pogodowych
- **Warstwę prezentacji** z interaktywną mapą ostrzeżeń

### 1.2 Zakres Funkcjonalny
| Funkcja | Opis |
|---------|------|
| Gromadzenie danych | Automatyczne pobieranie danych z API pogodowych co 15 minut |
| Predykcja T+0 | Prawdopodobieństwo zjawiska w czasie bieżącym |
| Predykcja T+1h | Prawdopodobieństwo zjawiska z wyprzedzeniem 1 godziny |
| Kategorie zjawisk | Intensywny deszcz, grad, burza, huragan/porywisty wiatr, tornado |
| Wizualizacja | Interaktywna mapa heatmap z filtrami i skalą kolorystyczną |

### 1.3 Kategorie Zjawisk Pogodowych

| ID | Nazwa | Progi ostrzegawcze |
|----|-------|---------------------|
| 1 | Intensywny deszcz | > 20 mm/h (żółty), > 40 mm/h (pomarańczowy), > 70 mm/h (czerwony) |
| 2 | Grad | Prawdopodobieństwo > 30% (żółty), > 60% (pomarańczowy), > 80% (czerwony) |
| 3 | Burza | CAPE > 1000 J/kg (żółty), > 2500 J/kg (pomarańczowy), > 4000 J/kg (czerwony) |
| 4 | Huragan/Porywisty wiatr | > 75 km/h (żółty), > 100 km/h (pomarańczowy), > 130 km/h (czerwony) |
| 5 | Tornado/Trąba powietrzna | Prawdopodobieństwo > 10% (żółty), > 30% (pomarańczowy), > 50% (czerwony) |

---

## 2. Architektura Systemu

### 2.1 Diagram Architektury Wysokopoziomowej

```mermaid
flowchart TB
    subgraph SOURCES["🌐 Źródła Danych (OLTP)"]
        API1["Open-Meteo API<br/>Dane atmosferyczne + CAPE"]
        API2["IMGW-PIB API<br/>Stacje synoptyczne PL"]
        HIST["European Severe Weather DB<br/>Dane historyczne"]
    end

    subgraph ETL["⚙️ Warstwa ETL (SSIS)"]
        EXT["Ekstrakcja<br/>Script Task C#<br/>co 15 min"]
        TRANS["Transformacja<br/>Standaryzacja + Walidacja<br/>+ Mapowanie na siatkę"]
        ML["Inferencja ML<br/>Python/FastAPI<br/>Multi-label Classification"]
        LOAD["Ładowanie<br/>do DW"]
    end

    subgraph DATABASE["🗄️ Microsoft SQL Server"]
        DSA["DSA<br/>Staging Area<br/>In-Memory OLTP"]
        DW["DW - Hurtownia Danych"]
        DIM1["Dim_Lokalizacja"]
        DIM2["Dim_Kategorie_Zjawisk"]
        DIM3["Dim_Czas"]
        FACT1["Fact_Pomiary_API"]
        FACT2["Fact_Zjawiska_Historyczne"]
        FACT3["Fact_Predykcje_Modelu"]
    end

    subgraph PRESENTATION["📊 Warstwa Prezentacji"]
        PBI["Power BI Dashboard"]
        MAP["Interaktywna Mapa<br/>Heatmap + Filtry"]
        REPORT["Raporty analityczne<br/>Skuteczność modelu"]
    end

    API1 --> EXT
    API2 --> EXT
    HIST --> LOAD
    EXT --> TRANS
    TRANS --> DSA
    DSA --> ML
    ML --> LOAD
    LOAD --> DW
    DW --> DIM1 & DIM2 & DIM3
    DW --> FACT1 & FACT2 & FACT3
    FACT3 --> PBI
    PBI --> MAP & REPORT
```

### 2.2 Architektura Bazodanowa — Warstwy

```mermaid
flowchart LR
    subgraph OLTP["OLTP — Źródła"]
        direction TB
        S1["API pogodowe"]
        S2["Bazy historyczne"]
    end

    subgraph DSA_LAYER["DSA — Staging Area"]
        direction TB
        D1["stg_RawApiResponse"]
        D2["stg_ParsedMeasurements"]
        D3["stg_MLInputVectors"]
        D4["stg_MLPredictions"]
    end

    subgraph DW_LAYER["DW — Hurtownia Danych"]
        direction TB
        W1["Wymiary<br/>(Dim tables)"]
        W2["Fakty<br/>(Fact tables)"]
    end

    OLTP --> |"ETL Extract"| DSA_LAYER --> |"ETL Transform & Load"| DW_LAYER
```

---

## 3. Środowisko Technologiczne

### 3.1 Wymagane Oprogramowanie

| Komponent | Technologia | Wersja | Licencja |
|-----------|------------|--------|----------|
| Baza danych | Microsoft SQL Server | 2022 Developer Edition | Darmowa (dev) |
| IDE bazy danych | SQL Server Management Studio (SSMS) | 20.x | Darmowa |
| ETL | SQL Server Integration Services (SSIS) | 2022 | Część SQL Server |
| IDE ETL | Visual Studio Community 2022 + SSIS Extension | 2022 | Darmowa |
| Model ML | Python 3.11+ | 3.11+ | Open Source |
| ML Serving | FastAPI + Uvicorn | latest | Open Source |
| Wizualizacja | Power BI Desktop | latest | Darmowa |
| Kontrola wersji | Git | latest | Open Source |

### 3.2 Biblioteki Python (Model ML)

```
# requirements.txt
pandas==2.2.*
numpy==1.26.*
scikit-learn==1.5.*
xgboost==2.1.*
imbalanced-learn==0.12.*
fastapi==0.115.*
uvicorn==0.32.*
httpx==0.27.*
sqlalchemy==2.0.*
pyodbc==5.1.*
joblib==1.4.*
pydantic==2.9.*
```

### 3.3 Źródła Danych — API

#### 3.3.1 Open-Meteo API (Główne źródło)

> [!IMPORTANT]
> Open-Meteo to **darmowe, open-source** API bez klucza, z danymi gridowymi, CAPE i indeksami niestabilności — idealne dla nowcastingu.

| Parametr | Wartość |
|----------|---------|
| URL bazowy | `https://api.open-meteo.com/v1/forecast` |
| Odświeżanie | Co 15 minut (modele ICON/GFS) |
| Format | JSON |
| Limity | 10 000 zapytań/dzień (darmowy tier) |
| Pokrycie | Globalnie, w tym Polska/Europa |
| Rozdzielczość | ~1 km (ICON-D2 dla Europy Środkowej) |

**Dostępne parametry atmosferyczne:**

| Parametr API | Opis | Jednostka |
|-------------|------|-----------|
| `temperature_2m` | Temperatura na wys. 2m | °C |
| `relative_humidity_2m` | Wilgotność względna | % |
| `pressure_msl` | Ciśnienie na poz. morza | hPa |
| `wind_speed_10m` | Prędkość wiatru 10m | km/h |
| `wind_direction_10m` | Kierunek wiatru | ° |
| `wind_gusts_10m` | Porywy wiatru | km/h |
| `precipitation` | Opady | mm |
| `rain` | Deszcz | mm |
| `cape` | CAPE — Convective Available Potential Energy | J/kg |
| `lifted_index` | Lifted Index — indeks niestabilności | - |
| `convective_inhibition` | CIN — Convective Inhibition | J/kg |
| `cloud_cover` | Zachmurzenie | % |
| `visibility` | Widzialność | m |
| `dew_point_2m` | Temperatura punktu rosy | °C |
| `weather_code` | Kod pogodowy WMO | int |

**Przykładowe zapytanie API:**
```
https://api.open-meteo.com/v1/forecast?
  latitude=52.23&longitude=21.01
  &hourly=temperature_2m,relative_humidity_2m,pressure_msl,
          wind_speed_10m,wind_gusts_10m,precipitation,cape,
          lifted_index,convective_inhibition,cloud_cover
  &current=temperature_2m,wind_speed_10m,wind_gusts_10m,
           precipitation,cape,weather_code
  &timezone=Europe/Warsaw
  &forecast_days=1
```

#### 3.3.2 IMGW-PIB API (Źródło uzupełniające — stacje PL)

| Parametr | Wartość |
|----------|---------|
| URL bazowy | `https://danepubliczne.imgw.pl/api/data/synop` |
| Format | JSON / CSV / XML |
| Limity | Brak oficjalnych |
| Pokrycie | ~70 stacji synoptycznych w Polsce |
| Licencja | Darmowe do użytku prywatnego/edukacyjnego |

**Endpointy:**
- Wszystkie stacje: `GET /api/data/synop`
- Po ID stacji: `GET /api/data/synop/id/{station_id}`
- Po nazwie: `GET /api/data/synop/station/{nazwa}`
- Ostrzeżenia meteo: `GET /api/data/warningsmeteo`

#### 3.3.3 ESWD — European Severe Weather Database (Dane historyczne — etykiety Y)

| Parametr | Wartość |
|----------|--------|
| URL | `https://eswd.eu` |
| Zawartość | Raporty o tornado, gradzie, porywach wiatru, intensywnych opadach |
| Pokrycie | Europa (w tym Polska) |
| Użycie | **Etykiety (ground truth)** dla modelu ML — gdzie i kiedy wystąpiło zjawisko |
| Format | CSV / Excel (eksport) |
| Jakość danych | Używać QC1+ (potwierdzone raporty) |
| Dostęp | Wymaga rejestracji i User Agreement |

> [!TIP]
> Polscy Łowcy Burz i Skywarn Poland aktywnie raportują zjawiska do ESWD — Polska ma relatywnie dobre pokrycie raportami.

#### 3.3.4 ERA5 Reanalysis (Copernicus/ECMWF) — Dane treningowe (cechy X)

| Parametr | Wartość |
|----------|--------|
| URL | `https://cds.climate.copernicus.eu` |
| Zawartość | Kompletny stan atmosfery (CAPE, shear, wilgotność, ciśnienie itd.) |
| Pokrycie | Globalnie, od 1940 do teraz |
| Rozdzielczość | 0.25° (~28 km), godzinowa |
| Użycie | **Cechy wejściowe (X)** do trenowania modelu — warunki atmosferyczne towarzyszące zjawkom z ESWD |
| Format | NetCDF / GRIB2 |
| Licencja | Darmowe, rejestracja na Copernicus CDS |

> [!NOTE]
> **Strategia budowy danych treningowych:**
> 1. **Etykiety (Y):** Raporty z ESWD dopasowane do komórek siatki + okien czasowych
> 2. **Cechy (X):** Parametry ERA5 w tych samych punktach siatki i czasie
> 3. **Próbki negatywne:** Kombinacje czas+lokalizacja bez raportowanych zjawisk
> 4. **Nierównowaga klas:** Zjawiska gwałtowne są rzadkie — użyć SMOTE, `scale_pos_weight`, lub focal loss
> 5. **Architektura modelu:** `ClassifierChain` dla zależności między zjawiskami (np. burza często koreluje z gradem)
> 6. **Interpretowalność:** SHAP (SHapley Additive exPlanations) do wyjaśniania wpływu zmiennych na predykcje

#### 3.3.5 Open-Meteo Historical API (Alternatywa dla ERA5)

| Parametr | Wartość |
|----------|--------|
| URL | `https://archive-api.open-meteo.com/v1/archive` |
| Użycie | Historyczne dane pogodowe jako alternatywa dla ERA5 (prostszy dostęp REST) |
| Licencja | Darmowe |

---

## 4. Model Bazy Danych — Definicje Tabel (DDL)

### 4.1 Warstwa DSA (Staging Area)

```sql
-- ============================================================
-- WARSTWA DSA — Obszar przygotowywania danych
-- ============================================================

CREATE SCHEMA dsa;
GO

-- Surowe odpowiedzi z API (bufor)
CREATE TABLE dsa.stg_RawApiResponse (
    ResponseID          INT IDENTITY(1,1) PRIMARY KEY,
    SourceAPI           NVARCHAR(50)    NOT NULL,  -- 'OpenMeteo' / 'IMGW'
    RequestTimestamp    DATETIME2(3)    NOT NULL DEFAULT SYSDATETIME(),
    Latitude            DECIMAL(8,5)    NOT NULL,
    Longitude           DECIMAL(8,5)    NOT NULL,
    RawJSON             NVARCHAR(MAX)   NOT NULL,
    IsProcessed         BIT             NOT NULL DEFAULT 0,
    ProcessedTimestamp  DATETIME2(3)    NULL
);

-- Indeks na nieprzetworzone rekordy
CREATE NONCLUSTERED INDEX IX_stg_RawApi_IsProcessed
    ON dsa.stg_RawApiResponse (IsProcessed)
    INCLUDE (ResponseID, SourceAPI)
    WHERE IsProcessed = 0;

-- Sparsowane pomiary (po transformacji)
CREATE TABLE dsa.stg_ParsedMeasurements (
    ParsedID            INT IDENTITY(1,1) PRIMARY KEY,
    ResponseID          INT             NOT NULL,
    LocationID          INT             NULL,  -- przypisane po mapowaniu na siatkę
    MeasurementTime     DATETIME2(0)    NOT NULL,
    Temperature_C       DECIMAL(5,2)    NULL,
    Humidity_Pct        DECIMAL(5,2)    NULL,
    Pressure_hPa        DECIMAL(7,2)    NULL,
    WindSpeed_kmh       DECIMAL(6,2)    NULL,
    WindDirection_deg   DECIMAL(5,2)    NULL,
    WindGusts_kmh       DECIMAL(6,2)    NULL,
    Precipitation_mm    DECIMAL(6,2)    NULL,
    CAPE_Jkg            DECIMAL(8,2)    NULL,
    LiftedIndex         DECIMAL(5,2)    NULL,
    CIN_Jkg             DECIMAL(8,2)    NULL,
    CloudCover_Pct      DECIMAL(5,2)    NULL,
    DewPoint_C          DECIMAL(5,2)    NULL,
    Visibility_m        DECIMAL(8,1)    NULL,
    WeatherCode_WMO     INT             NULL,
    CONSTRAINT FK_Parsed_RawAPI
        FOREIGN KEY (ResponseID) REFERENCES dsa.stg_RawApiResponse(ResponseID)
);

-- Wektory wejściowe dla modelu ML
CREATE TABLE dsa.stg_MLInputVectors (
    VectorID            INT IDENTITY(1,1) PRIMARY KEY,
    LocationID          INT             NOT NULL,
    GenerationTime      DATETIME2(0)    NOT NULL,
    -- Cechy bieżące
    Temperature_C       DECIMAL(5,2)    NULL,
    Humidity_Pct        DECIMAL(5,2)    NULL,
    Pressure_hPa        DECIMAL(7,2)    NULL,
    PressureTrend_hPa   DECIMAL(5,2)    NULL,  -- zmiana ciśnienia w ciągu ostatniej godziny
    WindSpeed_kmh       DECIMAL(6,2)    NULL,
    WindGusts_kmh       DECIMAL(6,2)    NULL,
    WindShear            DECIMAL(6,2)   NULL,  -- obliczone z różnicy wiatru
    Precipitation_mm    DECIMAL(6,2)    NULL,
    CAPE_Jkg            DECIMAL(8,2)    NULL,
    LiftedIndex         DECIMAL(5,2)    NULL,
    CIN_Jkg             DECIMAL(8,2)    NULL,
    CloudCover_Pct      DECIMAL(5,2)    NULL,
    DewPointDepression  DECIMAL(5,2)    NULL,  -- temperatura - punkt rosy
    -- Cechy pochodne (feature engineering)
    HumidityTrend       DECIMAL(5,2)    NULL,
    TemperatureTrend    DECIMAL(5,2)    NULL,
    CAPE_CIN_Ratio      DECIMAL(8,2)    NULL,
    IsSent              BIT             NOT NULL DEFAULT 0
);

-- Tymczasowe wyniki predykcji z modelu ML
CREATE TABLE dsa.stg_MLPredictions (
    PredictionStgID     INT IDENTITY(1,1) PRIMARY KEY,
    VectorID            INT             NOT NULL,
    LocationID          INT             NOT NULL,
    PredictionTime      DATETIME2(0)    NOT NULL,
    ForecastPeriod      NVARCHAR(10)    NOT NULL,  -- '+0h' lub '+1h'
    CategoryID          INT             NOT NULL,
    Probability_Pct     DECIMAL(5,2)    NOT NULL,
    IsLoaded            BIT             NOT NULL DEFAULT 0,
    CONSTRAINT FK_PredStg_Vector
        FOREIGN KEY (VectorID) REFERENCES dsa.stg_MLInputVectors(VectorID)
);
```

### 4.2 Warstwa DW — Wymiary (Dimensions)

```sql
-- ============================================================
-- WARSTWA DW — Hurtownia danych
-- ============================================================

CREATE SCHEMA dw;
GO

-- Wymiar: Lokalizacja (siatka geograficzna)
CREATE TABLE dw.Dim_Lokalizacja (
    LocationID          INT IDENTITY(1,1) PRIMARY KEY,
    Latitude            DECIMAL(8,5)    NOT NULL,
    Longitude           DECIMAL(8,5)    NOT NULL,
    GridCellID          NVARCHAR(20)    NOT NULL,  -- np. 'PL_52.23_21.01'
    RegionName          NVARCHAR(100)   NULL,
    CityName            NVARCHAR(100)   NULL,
    Voivodeship         NVARCHAR(50)    NULL,       -- województwo
    Country             NVARCHAR(50)    NOT NULL DEFAULT 'Polska',
    GeoPoint            GEOGRAPHY       NULL,       -- typ przestrzenny SQL Server
    IsActive            BIT             NOT NULL DEFAULT 1,
    CreatedDate         DATETIME2(0)    NOT NULL DEFAULT SYSDATETIME(),

    CONSTRAINT UQ_GridCell UNIQUE (GridCellID)
);

-- Indeks przestrzenny
CREATE SPATIAL INDEX SIX_Lokalizacja_GeoPoint
    ON dw.Dim_Lokalizacja(GeoPoint)
    USING GEOGRAPHY_AUTO_GRID;

-- Wymiar: Kategorie Zjawisk Pogodowych
CREATE TABLE dw.Dim_Kategorie_Zjawisk (
    CategoryID          INT             PRIMARY KEY,
    CategoryName        NVARCHAR(50)    NOT NULL,
    CategoryNameEN      NVARCHAR(50)    NOT NULL,
    Description         NVARCHAR(200)   NULL,
    ThresholdYellow     DECIMAL(8,2)    NULL,  -- próg żółty
    ThresholdOrange     DECIMAL(8,2)    NULL,  -- próg pomarańczowy
    ThresholdRed        DECIMAL(8,2)    NULL,  -- próg czerwony
    ThresholdUnit       NVARCHAR(20)    NULL,  -- jednostka progu
    SortOrder           INT             NOT NULL DEFAULT 0,
    IsActive            BIT             NOT NULL DEFAULT 1
);

-- Dane referencyjne
INSERT INTO dw.Dim_Kategorie_Zjawisk
    (CategoryID, CategoryName, CategoryNameEN, ThresholdYellow, ThresholdOrange, ThresholdRed, ThresholdUnit, SortOrder)
VALUES
    (1, N'Intensywny deszcz',       'Heavy Rain',       30, 60, 80, '%', 1),
    (2, N'Grad',                     'Hail',             30, 60, 80, '%', 2),
    (3, N'Burza',                    'Thunderstorm',     30, 60, 80, '%', 3),
    (4, N'Huragan/Porywisty wiatr',  'Hurricane Wind',   30, 60, 80, '%', 4),
    (5, N'Tornado/Trąba powietrzna', 'Tornado',          10, 30, 50, '%', 5);

-- Wymiar: Czas
CREATE TABLE dw.Dim_Czas (
    TimeKey             INT             PRIMARY KEY,  -- YYYYMMDDHHMM
    FullDateTime        DATETIME2(0)    NOT NULL,
    DateOnly            DATE            NOT NULL,
    TimeOnly            TIME(0)         NOT NULL,
    Year                INT             NOT NULL,
    Month               INT             NOT NULL,
    Day                 INT             NOT NULL,
    Hour                INT             NOT NULL,
    Minute              INT             NOT NULL,
    Quarter             INT             NOT NULL,
    DayOfWeek           INT             NOT NULL,
    DayOfWeekName       NVARCHAR(20)    NOT NULL,
    MonthName           NVARCHAR(20)    NOT NULL,
    IsWeekend           BIT             NOT NULL,
    Season              NVARCHAR(10)    NOT NULL  -- 'Wiosna','Lato','Jesień','Zima'
);
```

### 4.3 Warstwa DW — Fakty (Facts)

```sql
-- Fakt: Pomiary z API (dane rzeczywiste)
CREATE TABLE dw.Fact_Pomiary_API (
    MeasurementID       BIGINT IDENTITY(1,1) PRIMARY KEY,
    LocationID          INT             NOT NULL,
    TimeKey             INT             NOT NULL,
    SourceAPI           NVARCHAR(50)    NOT NULL,
    Temperature_C       DECIMAL(5,2)    NULL,
    Humidity_Pct        DECIMAL(5,2)    NULL,
    Pressure_hPa        DECIMAL(7,2)    NULL,
    WindSpeed_kmh       DECIMAL(6,2)    NULL,
    WindDirection_deg   DECIMAL(5,2)    NULL,
    WindGusts_kmh       DECIMAL(6,2)    NULL,
    Precipitation_mm    DECIMAL(6,2)    NULL,
    CAPE_Jkg            DECIMAL(8,2)    NULL,
    LiftedIndex         DECIMAL(5,2)    NULL,
    CIN_Jkg             DECIMAL(8,2)    NULL,
    CloudCover_Pct      DECIMAL(5,2)    NULL,
    DewPoint_C          DECIMAL(5,2)    NULL,
    WeatherCode_WMO     INT             NULL,
    ETL_LoadTimestamp   DATETIME2(3)    NOT NULL DEFAULT SYSDATETIME(),

    CONSTRAINT FK_Pomiary_Lokalizacja
        FOREIGN KEY (LocationID) REFERENCES dw.Dim_Lokalizacja(LocationID),
    CONSTRAINT FK_Pomiary_Czas
        FOREIGN KEY (TimeKey) REFERENCES dw.Dim_Czas(TimeKey)
);

-- Indeksy optymalizacyjne
CREATE CLUSTERED INDEX CIX_Pomiary_TimeKey
    ON dw.Fact_Pomiary_API (TimeKey, LocationID);

CREATE NONCLUSTERED INDEX IX_Pomiary_Location
    ON dw.Fact_Pomiary_API (LocationID, TimeKey)
    INCLUDE (CAPE_Jkg, WindGusts_kmh, Precipitation_mm);

-- Fakt: Zjawiska historyczne (dane treningowe)
CREATE TABLE dw.Fact_Zjawiska_Historyczne (
    HistoricalEventID   BIGINT IDENTITY(1,1) PRIMARY KEY,
    LocationID          INT             NOT NULL,
    CategoryID          INT             NOT NULL,
    TimeKey             INT             NOT NULL,
    EventDate           DATE            NOT NULL,
    EventTime           TIME(0)         NULL,
    Intensity           DECIMAL(6,2)    NULL,       -- intensywność zjawiska
    IntensityUnit       NVARCHAR(20)    NULL,
    DurationMinutes     INT             NULL,
    SourceDatabase      NVARCHAR(100)   NOT NULL,   -- np. 'ESWD', 'IMGW'
    SourceReportID      NVARCHAR(50)    NULL,
    Description         NVARCHAR(500)   NULL,
    ETL_LoadTimestamp   DATETIME2(3)    NOT NULL DEFAULT SYSDATETIME(),

    CONSTRAINT FK_HistEvent_Lokalizacja
        FOREIGN KEY (LocationID) REFERENCES dw.Dim_Lokalizacja(LocationID),
    CONSTRAINT FK_HistEvent_Kategoria
        FOREIGN KEY (CategoryID) REFERENCES dw.Dim_Kategorie_Zjawisk(CategoryID),
    CONSTRAINT FK_HistEvent_Czas
        FOREIGN KEY (TimeKey) REFERENCES dw.Dim_Czas(TimeKey)
);

CREATE CLUSTERED INDEX CIX_HistEvent_Time
    ON dw.Fact_Zjawiska_Historyczne (TimeKey, CategoryID);

-- Fakt: Predykcje modelu ML (główna tabela nowcastingu)
CREATE TABLE dw.Fact_Predykcje_Modelu (
    PredictionID        BIGINT IDENTITY(1,1) PRIMARY KEY,
    LocationID          INT             NOT NULL,
    CategoryID          INT             NOT NULL,
    TimeKey             INT             NOT NULL,       -- czas wygenerowania prognozy
    ForecastPeriod      NVARCHAR(10)    NOT NULL,       -- '+0h' lub '+1h'
    Probability_Pct     DECIMAL(5,2)    NOT NULL,       -- 0.00 - 100.00
    AlertLevel          NVARCHAR(10)    NULL,           -- 'GREEN','YELLOW','ORANGE','RED'
    ModelVersion        NVARCHAR(20)    NOT NULL,
    ConfidenceScore     DECIMAL(5,2)    NULL,
    ETL_LoadTimestamp   DATETIME2(3)    NOT NULL DEFAULT SYSDATETIME(),

    CONSTRAINT FK_Pred_Lokalizacja
        FOREIGN KEY (LocationID) REFERENCES dw.Dim_Lokalizacja(LocationID),
    CONSTRAINT FK_Pred_Kategoria
        FOREIGN KEY (CategoryID) REFERENCES dw.Dim_Kategorie_Zjawisk(CategoryID),
    CONSTRAINT FK_Pred_Czas
        FOREIGN KEY (TimeKey) REFERENCES dw.Dim_Czas(TimeKey),
    CONSTRAINT CK_Pred_Probability
        CHECK (Probability_Pct BETWEEN 0 AND 100),
    CONSTRAINT CK_Pred_ForecastPeriod
        CHECK (ForecastPeriod IN ('+0h', '+1h'))
);

CREATE CLUSTERED INDEX CIX_Predykcje_Time
    ON dw.Fact_Predykcje_Modelu (TimeKey DESC, LocationID, CategoryID);

CREATE NONCLUSTERED INDEX IX_Predykcje_Alert
    ON dw.Fact_Predykcje_Modelu (AlertLevel, ForecastPeriod)
    INCLUDE (LocationID, CategoryID, Probability_Pct)
    WHERE AlertLevel IN ('YELLOW', 'ORANGE', 'RED');

-- Tabela audytu — śledzenie cykli ETL
CREATE TABLE dw.ETL_AuditLog (
    AuditID             INT IDENTITY(1,1) PRIMARY KEY,
    PackageName         NVARCHAR(100)   NOT NULL,
    ExecutionStart      DATETIME2(3)    NOT NULL,
    ExecutionEnd        DATETIME2(3)    NULL,
    Status              NVARCHAR(20)    NOT NULL,   -- 'Running','Success','Failed'
    RowsExtracted       INT             NULL,
    RowsTransformed     INT             NULL,
    RowsLoaded          INT             NULL,
    PredictionsGenerated INT            NULL,
    ErrorMessage        NVARCHAR(MAX)   NULL
);
```

### 4.4 Diagram ERD

```mermaid
erDiagram
    Dim_Lokalizacja {
        INT LocationID PK
        DECIMAL Latitude
        DECIMAL Longitude
        NVARCHAR GridCellID UK
        NVARCHAR RegionName
        NVARCHAR CityName
        NVARCHAR Voivodeship
        GEOGRAPHY GeoPoint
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
        INT TimeKey PK
        DATETIME2 FullDateTime
        DATE DateOnly
        INT Year
        INT Month
        INT Hour
        NVARCHAR Season
    }

    Fact_Pomiary_API {
        BIGINT MeasurementID PK
        INT LocationID FK
        INT TimeKey FK
        DECIMAL Temperature_C
        DECIMAL Pressure_hPa
        DECIMAL WindSpeed_kmh
        DECIMAL CAPE_Jkg
        DECIMAL LiftedIndex
    }

    Fact_Zjawiska_Historyczne {
        BIGINT HistoricalEventID PK
        INT LocationID FK
        INT CategoryID FK
        INT TimeKey FK
        DECIMAL Intensity
        NVARCHAR SourceDatabase
    }

    Fact_Predykcje_Modelu {
        BIGINT PredictionID PK
        INT LocationID FK
        INT CategoryID FK
        INT TimeKey FK
        NVARCHAR ForecastPeriod
        DECIMAL Probability_Pct
        NVARCHAR AlertLevel
    }

    Dim_Lokalizacja ||--o{ Fact_Pomiary_API : "has"
    Dim_Czas ||--o{ Fact_Pomiary_API : "at"
    Dim_Lokalizacja ||--o{ Fact_Zjawiska_Historyczne : "occurred at"
    Dim_Kategorie_Zjawisk ||--o{ Fact_Zjawiska_Historyczne : "of type"
    Dim_Czas ||--o{ Fact_Zjawiska_Historyczne : "at"
    Dim_Lokalizacja ||--o{ Fact_Predykcje_Modelu : "for"
    Dim_Kategorie_Zjawisk ||--o{ Fact_Predykcje_Modelu : "predicts"
    Dim_Czas ||--o{ Fact_Predykcje_Modelu : "generated at"
```

---

## 5. Procesy ETL (SSIS)

### 5.1 Architektura Pakietów SSIS

```mermaid
flowchart TD
    subgraph MASTER["📦 Master Package (co 15 min)"]
        direction TB
        A["1. Execute: PKG_Extract_OpenMeteo"]
        B["2. Execute: PKG_Extract_IMGW"]
        C["3. Execute: PKG_Transform_Measurements"]
        D["4. Execute: PKG_ML_Inference"]
        E["5. Execute: PKG_Load_DW"]
        F["6. Execute: PKG_Cleanup_DSA"]

        A --> C
        B --> C
        C --> D
        D --> E
        E --> F
    end

    subgraph TRAINING["📦 Training Package (co tydzień)"]
        direction TB
        T1["1. Execute: PKG_Extract_Historical"]
        T2["2. Execute: PKG_Retrain_Model"]
        T3["3. Execute: PKG_Validate_Model"]
        T1 --> T2 --> T3
    end
```

### 5.2 Szczegóły Pakietów

#### PKG_Extract_OpenMeteo
**Typ:** Script Task (C#)
**Częstotliwość:** Co 15 minut
**Działanie:**
1. Iteracja po zdefiniowanej siatce geograficznej (tabela `Dim_Lokalizacja`)
2. Wywołanie HTTP GET do Open-Meteo API dla każdego punktu siatki
3. Zapis surowego JSON do `dsa.stg_RawApiResponse`
4. Obsługa błędów HTTP (retry 3x z exponential backoff)

```csharp
// Pseudokod Script Task — ekstrakcja Open-Meteo
public void Main()
{
    string baseUrl = "https://api.open-meteo.com/v1/forecast";
    var locations = GetGridLocations(); // z Dim_Lokalizacja

    foreach (var loc in locations)
    {
        string url = $"{baseUrl}?latitude={loc.Lat}&longitude={loc.Lon}" +
            "&current=temperature_2m,relative_humidity_2m,pressure_msl," +
            "wind_speed_10m,wind_gusts_10m,precipitation,cape," +
            "lifted_index,convective_inhibition,cloud_cover,dew_point_2m," +
            "weather_code" +
            "&hourly=temperature_2m,cape,wind_gusts_10m,precipitation" +
            "&forecast_hours=2&timezone=Europe/Warsaw";

        string json = HttpGet(url, maxRetries: 3);

        InsertRawResponse("OpenMeteo", loc.Lat, loc.Lon, json);
    }
    Dts.TaskResult = (int)ScriptResults.Success;
}
```

#### PKG_Extract_IMGW
**Typ:** Script Task (C#)
**Częstotliwość:** Co 15 minut
**Działanie:**
1. Wywołanie `GET https://danepubliczne.imgw.pl/api/data/synop`
2. Parsowanie JSON ze wszystkich stacji synoptycznych
3. Zapis do `dsa.stg_RawApiResponse` z `SourceAPI = 'IMGW'`

#### PKG_Transform_Measurements
**Typ:** Data Flow Task
**Działanie:**
1. Odczyt nieprzetworzone rekordów z `dsa.stg_RawApiResponse`
2. Parsowanie JSON → kolumny w `dsa.stg_ParsedMeasurements`
3. Mapowanie współrzędnych na najbliższy punkt siatki (`LocationID`)
4. Standaryzacja formatów dat do UTC → CET
5. Walidacja zakresów wartości (np. temperatura -50..+60°C)
6. Oznaczenie przetworzonych rekordów (`IsProcessed = 1`)

#### PKG_ML_Inference
**Typ:** Script Task (C# / HTTP call do FastAPI)
**Działanie:**
1. Przygotowanie wektorów wejściowych w `dsa.stg_MLInputVectors`
   - Obliczenie cech pochodnych (trendy, wind shear, CAPE/CIN ratio)
2. Wywołanie HTTP POST do mikroserwisu ML (`http://localhost:8000/predict`)
3. Zapis wyników do `dsa.stg_MLPredictions`

```json
// Przykładowe zapytanie do ML API
POST /predict
{
    "vectors": [
        {
            "location_id": 1,
            "temperature": 28.5,
            "humidity": 78.0,
            "pressure": 1008.3,
            "pressure_trend": -2.1,
            "wind_speed": 25.0,
            "wind_gusts": 55.0,
            "cape": 2800.0,
            "lifted_index": -5.2,
            "cin": -45.0,
            "cloud_cover": 85.0,
            "dew_point_depression": 3.2
        }
    ]
}

// Przykładowa odpowiedź
{
    "predictions": [
        {
            "location_id": 1,
            "forecast_periods": {
                "+0h": {
                    "heavy_rain": 72.5,
                    "hail": 45.2,
                    "thunderstorm": 88.1,
                    "hurricane_wind": 12.3,
                    "tornado": 3.7
                },
                "+1h": {
                    "heavy_rain": 65.0,
                    "hail": 52.8,
                    "thunderstorm": 91.4,
                    "hurricane_wind": 18.5,
                    "tornado": 5.1
                }
            }
        }
    ]
}
```

#### PKG_Load_DW
**Typ:** Data Flow Task
**Działanie:**
1. Załadowanie pomiarów z `dsa.stg_ParsedMeasurements` → `dw.Fact_Pomiary_API`
2. Załadowanie predykcji z `dsa.stg_MLPredictions` → `dw.Fact_Predykcje_Modelu`
3. Automatyczne wyliczenie `AlertLevel` na podstawie progów z `Dim_Kategorie_Zjawisk`
4. Generowanie/aktualizacja klucza czasowego w `dw.Dim_Czas`
5. Zapis do `dw.ETL_AuditLog`

#### PKG_Cleanup_DSA
**Typ:** Execute SQL Task
**Działanie:**
- Usunięcie przetworzonych rekordów starszych niż 24h z tabel DSA
- Archiwizacja logów ETL starszych niż 30 dni

---

## 6. Model Uczenia Maszynowego

### 6.1 Architektura Modelu

```mermaid
flowchart LR
    subgraph INPUT["Dane Wejściowe (Feature Vector)"]
        F1["Temperatura"]
        F2["Ciśnienie + Trend"]
        F3["Wiatr + Porywy"]
        F4["CAPE / CIN / LI"]
        F5["Wilgotność + Trend"]
        F6["Opady bieżące"]
        F7["Zachmurzenie"]
        F8["Punkt rosy - depresja"]
    end

    subgraph MODEL["Model XGBoost Multi-Output"]
        M1["Classifier 1:<br/>Intensywny deszcz"]
        M2["Classifier 2:<br/>Grad"]
        M3["Classifier 3:<br/>Burza"]
        M4["Classifier 4:<br/>Huragan/Wiatr"]
        M5["Classifier 5:<br/>Tornado"]
    end

    subgraph OUTPUT["Prawdopodobieństwa (%)"]
        O1["P(deszcz) = 72.5%"]
        O2["P(grad) = 45.2%"]
        O3["P(burza) = 88.1%"]
        O4["P(wiatr) = 12.3%"]
        O5["P(tornado) = 3.7%"]
    end

    INPUT --> MODEL --> OUTPUT
```

### 6.2 Wybór Algorytmu

> [!NOTE]
> Zastosowano architekturę **Multi-Output XGBoost** z dwoma opcjami wrappera:
> - **OneVsRestClassifier** — 5 niezależnych klasyfikatorów binarnych (prostsze, szybsze)
> - **ClassifierChain** — modeluje zależności między zjawiskami (np. burza → grad + wiatr), rekomendowane
>
> Każdy klasyfikator predykuje prawdopodobieństwo jednej kategorii. Podejście multi-label (nie multiclass!) pozwala na jednoczesne wykrycie wielu zjawisk (np. burza + grad).
>
> **Kalibracja prawdopodobieństw** jest OBOWIĄZKOWA — używamy `CalibratedClassifierCV(method='isotonic')` aby uzyskać wiarygodne wartości procentowe.

**Uzasadnienie wyboru XGBoost:**
| Kryterium | XGBoost | Random Forest | Neural Network |
|-----------|---------|---------------|----------------|
| Dokładność na danych tabelarycznych | ⭐⭐⭐ | ⭐⭐ | ⭐⭐ |
| Szybkość inferencji | ⭐⭐⭐ | ⭐⭐ | ⭐ |
| Interpretowalność | ⭐⭐⭐ | ⭐⭐ | ⭐ |
| Odporność na brak danych | ⭐⭐⭐ | ⭐⭐ | ⭐ |
| Łatwość wdrożenia | ⭐⭐⭐ | ⭐⭐⭐ | ⭐ |
| Wymagania sprzętowe | ⭐⭐⭐ | ⭐⭐ | ⭐ |

### 6.3 Feature Engineering — Cechy Wejściowe

| # | Cecha | Opis | Typ |
|---|-------|------|-----|
| 1 | `temperature` | Temperatura powietrza [°C] | Surowa |
| 2 | `humidity` | Wilgotność względna [%] | Surowa |
| 3 | `pressure` | Ciśnienie atmosferyczne [hPa] | Surowa |
| 4 | `pressure_trend` | Zmiana ciśnienia w ciągu 1h [hPa] | Pochodna |
| 5 | `wind_speed` | Prędkość wiatru [km/h] | Surowa |
| 6 | `wind_gusts` | Porywy wiatru [km/h] | Surowa |
| 7 | `wind_shear` | Różnica wiatru między warstwami | Pochodna |
| 8 | `precipitation` | Opady bieżące [mm] | Surowa |
| 9 | `cape` | CAPE — energia potencjalna konwekcji [J/kg] | Surowa |
| 10 | `lifted_index` | Indeks podnoszenia — niestabilność | Surowa |
| 11 | `cin` | Hamowanie konwekcji [J/kg] | Surowa |
| 12 | `cloud_cover` | Zachmurzenie [%] | Surowa |
| 13 | `dew_point_depression` | Depresja punktu rosy [°C] | Pochodna |
| 14 | `humidity_trend` | Zmiana wilgotności w ciągu 1h | Pochodna |
| 15 | `temperature_trend` | Zmiana temperatury w ciągu 1h | Pochodna |
| 16 | `cape_cin_ratio` | Stosunek CAPE do CIN | Pochodna |
| 17 | `gust_speed_ratio` | Stosunek porywów do średniego wiatru | Pochodna |
| 18 | `month` | Miesiąc roku (sezonowość) | Czasowa |
| 19 | `hour` | Godzina dnia (cykl dobowy) | Czasowa |

### 6.4 Proces Trenowania

```mermaid
flowchart TD
    A["1. Pobranie danych historycznych<br/>ESWD + IMGW + Open-Meteo"] --> B["2. Łączenie danych<br/>Zjawiska ↔ Warunki atmosferyczne"]
    B --> C["3. Feature Engineering<br/>Obliczenie cech pochodnych"]
    C --> D["4. Podział danych<br/>Train 70% / Val 15% / Test 15%<br/>Stratified Split"]
    D --> E["5. Obsługa nierównowagi klas<br/>SMOTE / class_weight"]
    E --> F["6. Trening 5x XGBoost<br/>z Bayesian Hyperparameter Tuning"]
    F --> G["7. Ewaluacja<br/>ROC-AUC, F1, Precision, Recall"]
    G --> H["8. Kalibracja prawdopodobieństw<br/>Platt Scaling / Isotonic Regression"]
    H --> I["9. Serializacja modelu<br/>joblib → model_v{version}.pkl"]
    I --> J["10. Wdrożenie do FastAPI<br/>Restart mikroserwisu"]
```

### 6.5 Wyjaśnialność Modelu (SHAP)

> [!TIP]
> Dla systemu ostrzeżeń pogodowych **wyjaśnialność** jest kluczowa — użytkownicy muszą rozumieć, DLACZEGO model wydał ostrzeżenie.

Do analizy ważności cech i wyjaśniania pojedynczych predykcji stosujemy **SHAP (SHapley Additive exPlanations)**:
- Globalna ważność cech (feature importance) dla każdej kategorii
- Lokalne wyjaśnienia konkretnych predykcji (np. "Wysokie CAPE + niski CIN = 88% prawdopodobieństwo burzy")
- Wizualizacja w Power BI jako dodatkowy panel

### 6.6 Mikroserwis ML (FastAPI)

```python
# Struktura katalogów mikroserwisu
# ml_service/
# ├── main.py              # FastAPI app + endpointy
# ├── model.py             # Logika ładowania i inferencji modelu
# ├── schemas.py           # Pydantic schemas (request/response)
# ├── feature_engineering.py # Obliczanie cech pochodnych
# ├── config.py            # Konfiguracja
# ├── models/              # Serializowane modele .pkl
# │   └── model_v1.pkl
# ├── requirements.txt
# └── tests/
#     └── test_inference.py
```

**Kluczowe endpointy:**

| Endpoint | Metoda | Opis |
|----------|--------|------|
| `/predict` | POST | Predykcja dla wektora/wektorów wejściowych |
| `/health` | GET | Health check mikroserwisu |
| `/model/info` | GET | Informacje o aktualnym modelu (wersja, metryki) |
| `/model/reload` | POST | Przeładowanie modelu po retreningu |

### 6.6 Integracja ML ↔ SQL Server

```mermaid
sequenceDiagram
    participant SSIS as SSIS Package
    participant DSA as DSA (SQL Server)
    participant API as FastAPI (ML)
    participant DW as DW (SQL Server)

    SSIS->>DSA: 1. Zapisz sparsowane pomiary
    SSIS->>DSA: 2. Przygotuj wektory ML (stg_MLInputVectors)
    SSIS->>API: 3. POST /predict (batch wektorów)
    API->>API: 4. Feature scaling + Inferencja XGBoost
    API-->>SSIS: 5. Zwróć prawdopodobieństwa (JSON)
    SSIS->>DSA: 6. Zapisz do stg_MLPredictions
    SSIS->>DW: 7. Załaduj do Fact_Predykcje_Modelu
    SSIS->>DW: 8. Oblicz AlertLevel na podstawie progów
```

---

## 7. Siatka Geograficzna

### 7.1 Definicja Siatki dla Polski

Siatka pokrywająca terytorium Polski z rozdzielczością ~0.25° (ok. 25 km):

| Parametr | Wartość |
|----------|---------|
| Latitude zakres | 49.00° N – 54.85° N |
| Longitude zakres | 14.10° E – 24.15° E |
| Krok siatki | 0.25° |
| Liczba punktów Lat | ~24 |
| Liczba punktów Lon | ~41 |
| **Łączna liczba punktów** | **~984** |

### 7.2 Skrypt generujący siatkę

```sql
-- Generowanie siatki lokalizacji dla Polski
DECLARE @lat DECIMAL(8,5) = 49.00
DECLARE @lon DECIMAL(8,5)
DECLARE @step DECIMAL(8,5) = 0.25

WHILE @lat <= 54.85
BEGIN
    SET @lon = 14.10
    WHILE @lon <= 24.15
    BEGIN
        INSERT INTO dw.Dim_Lokalizacja (Latitude, Longitude, GridCellID, Country, GeoPoint)
        VALUES (
            @lat, @lon,
            'PL_' + CAST(@lat AS NVARCHAR) + '_' + CAST(@lon AS NVARCHAR),
            'Polska',
            geography::Point(@lat, @lon, 4326)
        )
        SET @lon = @lon + @step
    END
    SET @lat = @lat + @step
END
```

---

## 8. Warstwa Prezentacji (Power BI)

### 8.1 Struktura Dashboardu

```mermaid
flowchart TB
    subgraph DASHBOARD["🖥️ Power BI Dashboard — Nowcasting"]
        direction TB
        HEADER["Nagłówek: Tytuł + Ostatnia aktualizacja + Logo"]

        subgraph FILTERS["Filtry (Slicers)"]
            F1["Zjawisko:<br/>☐ Deszcz ☐ Grad ☐ Burza<br/>☐ Wiatr ☐ Tornado"]
            F2["Okres prognozy:<br/>◉ Teraz (T+0)<br/>○ Za 1h (T+1h)"]
            F3["Data/Czas:<br/>Suwak czasowy"]
        end

        subgraph MAIN["Główny Panel"]
            MAP["🗺️ MAPA HEATMAP<br/>Interaktywna mapa Polski<br/>Skala: Zielony → Żółty → Pomarańczowy → Czerwony → Fioletowy<br/>Kliknięcie na region → szczegóły"]
            KPI["📊 KPI Cards<br/>Liczba ostrzeżeń aktywnych<br/>Max prawdopodobieństwo<br/>Najbardziej zagrożony region"]
        end

        subgraph DETAIL["Panel Szczegółów"]
            CHART1["📈 Trend prawdopodobieństwa<br/>Wykres liniowy last 24h"]
            TABLE1["📋 Tabela aktywnych ostrzeżeń<br/>Region | Zjawisko | P(%) | Alert"]
            CHART2["📊 Skuteczność modelu<br/>ROC-AUC / Confusion Matrix"]
        end

        HEADER --> FILTERS --> MAIN --> DETAIL
    end
```

### 8.2 Skala Kolorystyczna Mapy

| Prawdopodobieństwo | Kolor | Kod HEX | Poziom alarmu |
|---------------------|-------|---------|---------------|
| 0% – 10% | 🟢 Zielony | `#2ECC40` | Brak zagrożenia |
| 10% – 30% | 🟡 Żółty | `#FFDC00` | Niskie |
| 30% – 60% | 🟠 Pomarańczowy | `#FF851B` | Umiarkowane |
| 60% – 80% | 🔴 Czerwony | `#FF4136` | Wysokie |
| 80% – 100% | 🟣 Fioletowy | `#B10DC9` | Ekstremalne |

### 8.3 Źródło danych Power BI

Power BI łączy się bezpośrednio z SQL Server (DirectQuery lub Import z auto-refresh co 15 min) wykonując widoki:

```sql
-- Widok: Aktualne predykcje (ostatni cykl ETL)
CREATE VIEW dw.vw_CurrentPredictions AS
SELECT
    p.PredictionID,
    l.Latitude,
    l.Longitude,
    l.GridCellID,
    l.RegionName,
    l.CityName,
    l.Voivodeship,
    k.CategoryName,
    k.CategoryNameEN,
    t.FullDateTime AS PredictionDateTime,
    p.ForecastPeriod,
    p.Probability_Pct,
    p.AlertLevel,
    p.ModelVersion
FROM dw.Fact_Predykcje_Modelu p
JOIN dw.Dim_Lokalizacja l ON p.LocationID = l.LocationID
JOIN dw.Dim_Kategorie_Zjawisk k ON p.CategoryID = k.CategoryID
JOIN dw.Dim_Czas t ON p.TimeKey = t.TimeKey
WHERE t.FullDateTime >= DATEADD(HOUR, -2, SYSDATETIME());

-- Widok: Analiza skuteczności modelu
CREATE VIEW dw.vw_ModelAccuracy AS
SELECT
    pred.LocationID,
    pred.CategoryID,
    k.CategoryName,
    pred_time.FullDateTime AS PredictionTime,
    pred.Probability_Pct AS PredictedProbability,
    CASE WHEN hist.HistoricalEventID IS NOT NULL THEN 1 ELSE 0 END AS ActualOccurrence,
    pred.ForecastPeriod,
    pred.ModelVersion
FROM dw.Fact_Predykcje_Modelu pred
JOIN dw.Dim_Kategorie_Zjawisk k ON pred.CategoryID = k.CategoryID
JOIN dw.Dim_Czas pred_time ON pred.TimeKey = pred_time.TimeKey
LEFT JOIN dw.Fact_Zjawiska_Historyczne hist
    ON pred.LocationID = hist.LocationID
    AND pred.CategoryID = hist.CategoryID
    AND DATEDIFF(MINUTE, pred_time.FullDateTime, hist.EventDate) BETWEEN 0 AND 120
WHERE pred.ForecastPeriod = '+1h';
```

---

## 9. Harmonogram i Automatyzacja

### 9.1 SQL Server Agent Jobs

| Job Name | Częstotliwość | Pakiet SSIS | Opis |
|----------|---------------|-------------|------|
| `JOB_Nowcasting_ETL_Cycle` | Co 15 minut | Master Package | Pełny cykl: ekstrakcja → transformacja → ML → ładowanie |
| `JOB_Nowcasting_Model_Retrain` | Co niedzielę 02:00 | Training Package | Retraining modelu na nowych danych |
| `JOB_Nowcasting_DSA_Cleanup` | Codziennie 03:00 | PKG_Cleanup_DSA | Czyszczenie staging area |
| `JOB_Nowcasting_DimCzas_Generate` | 1 stycznia każdego roku | Skrypt SQL | Generowanie wymiaru czasu na nowy rok |

### 9.2 Monitoring

```sql
-- Procedura monitoringu — ostatnie cykle ETL
CREATE PROCEDURE dw.sp_MonitorETL
AS
BEGIN
    SELECT TOP 20
        AuditID,
        PackageName,
        ExecutionStart,
        ExecutionEnd,
        DATEDIFF(SECOND, ExecutionStart, ExecutionEnd) AS DurationSec,
        Status,
        RowsExtracted,
        RowsLoaded,
        PredictionsGenerated,
        ErrorMessage
    FROM dw.ETL_AuditLog
    ORDER BY ExecutionStart DESC;
END;
```

---

## 10. Bezpieczeństwo i Wydajność

### 10.1 Optymalizacja Wydajności

| Technika | Zastosowanie |
|----------|-------------|
| Indeksy klastrowane | Na kolumnach `TimeKey` w tabelach faktów |
| Indeksy przestrzenne | Na `GeoPoint` w `Dim_Lokalizacja` |
| Indeksy filtrowane | Na aktywnych ostrzeżeniach (`AlertLevel IN ('YELLOW','ORANGE','RED')`) |
| Partycjonowanie | Tabela `Fact_Pomiary_API` partycjonowana po miesiącach |
| In-Memory OLTP | Tabele DSA (staging) dla szybkiego zapisu |
| Kompresja PAGE | Na historycznych tabelach faktów |

### 10.2 Retencja Danych

| Warstwa | Dane | Retencja |
|---------|------|----------|
| DSA | Surowe odpowiedzi API | 24 godziny |
| DSA | Wektory ML / Predykcje stg | 24 godziny |
| DW | Pomiary (Fact_Pomiary_API) | 2 lata |
| DW | Predykcje (Fact_Predykcje_Modelu) | 1 rok |
| DW | Zjawiska historyczne | Bez limitu |

---

## 11. Struktura Katalogów Projektu

```
Projekt_Nowcasting/
├── README.md
├── docs/
│   └── dokumentacja_techniczna.md      # Ten plik
│
├── database/
│   ├── 01_create_schemas.sql           # Tworzenie schematów dsa, dw
│   ├── 02_create_dsa_tables.sql        # Tabele staging
│   ├── 03_create_dw_dimensions.sql     # Wymiary
│   ├── 04_create_dw_facts.sql          # Tabele faktów
│   ├── 05_create_indexes.sql           # Indeksy i optymalizacje
│   ├── 06_create_views.sql             # Widoki dla Power BI
│   ├── 07_create_procedures.sql        # Procedury składowane
│   ├── 08_seed_dimensions.sql          # Dane referencyjne + siatka
│   ├── 09_generate_dim_czas.sql        # Generator wymiaru czasu
│   └── 10_create_audit_tables.sql      # Tabele audytu ETL
│
├── etl/
│   ├── Nowcasting_ETL.sln              # Solution Visual Studio
│   ├── MasterPackage.dtsx              # Główny pakiet SSIS
│   ├── PKG_Extract_OpenMeteo.dtsx
│   ├── PKG_Extract_IMGW.dtsx
│   ├── PKG_Transform_Measurements.dtsx
│   ├── PKG_ML_Inference.dtsx
│   ├── PKG_Load_DW.dtsx
│   ├── PKG_Cleanup_DSA.dtsx
│   └── connections/
│       └── ConnectionManagers.dtsConfig
│
├── ml_service/
│   ├── main.py                         # FastAPI aplikacja
│   ├── model.py                        # Ładowanie i inferencja modelu
│   ├── schemas.py                      # Pydantic modele request/response
│   ├── feature_engineering.py          # Obliczanie cech pochodnych
│   ├── config.py                       # Konfiguracja (porty, ścieżki)
│   ├── requirements.txt                # Zależności Python
│   ├── models/
│   │   └── model_v1.pkl                # Serializowany model
│   └── tests/
│       ├── test_inference.py
│       └── test_features.py
│
├── ml_training/
│   ├── train_model.py                  # Skrypt treningowy
│   ├── evaluate_model.py               # Ewaluacja i metryki
│   ├── data_preparation.py             # Przygotowanie danych treningowych
│   ├── hyperparameter_tuning.py        # Optymalizacja hiperparametrów
│   └── notebooks/
│       └── EDA_weather_data.ipynb      # Eksploracyjna analiza danych
│
├── powerbi/
│   └── Nowcasting_Dashboard.pbix       # Power BI dashboard
│
└── config/
    ├── api_config.json                 # Konfiguracja API (endpointy, limity)
    ├── grid_config.json                # Definicja siatki geograficznej
    └── alert_thresholds.json           # Progi alertów
```

---

## 12. Plan Weryfikacji

### 12.1 Testy Automatyczne

| Obszar | Test | Narzędzie |
|--------|------|-----------|
| Baza danych | Poprawność tworzenia tabel i constraintów | Skrypty SQL |
| Baza danych | Integralność referencyjna (FK) | SQL Server |
| ETL | Poprawność parsowania JSON z API | SSIS Unit Tests |
| ETL | Mapowanie na siatkę (nearest neighbor) | Testy jednostkowe |
| ML | Metryki modelu (ROC-AUC ≥ 0.80) | pytest + scikit-learn |
| ML | Odpowiedź API (status 200, poprawny schema) | pytest + httpx |
| ML | Kalibracja prawdopodobieństw | Calibration curves |
| Integracja | End-to-end: API → ETL → DB → Power BI | Test manualny |

### 12.2 Metryki Sukcesu Modelu ML

| Metryka | Minimum akceptowalne | Cel |
|---------|----------------------|-----|
| ROC-AUC (per kategoria) | ≥ 0.80 | ≥ 0.90 |
| F1-Score (macro avg) | ≥ 0.70 | ≥ 0.80 |
| Precision (per kategoria) | ≥ 0.65 | ≥ 0.80 |
| Recall (per kategoria) | ≥ 0.70 | ≥ 0.85 |
| Czas inferencji (batch 1000) | ≤ 5s | ≤ 2s |

### 12.3 Weryfikacja Manualna

- [ ] Power BI Dashboard wyświetla mapę z kolorowaniem heatmap
- [ ] Filtry zjawisk działają poprawnie (zmiana zjawiska → zmiana mapy)
- [ ] Przełączanie T+0 / T+1h odświeża dane na mapie
- [ ] Dane aktualizują się automatycznie co 15 minut
- [ ] Kliknięcie regionu na mapie wyświetla szczegóły ostrzeżenia
- [ ] Tabela aktywnych ostrzeżeń sortuje po AlertLevel
- [ ] Wykres skuteczności modelu (historyczny) jest czytelny

---

## 13. Open Questions — Pytania do Decyzji

> [!IMPORTANT]
> **Q1:** Czy rozdzielczość siatki 0.25° (~25 km) jest wystarczająca, czy potrzebna jest gęstsza siatka (np. 0.1° ≈ 10 km)? Gęstsza siatka = więcej punktów = więcej zapytań API = wolniejszy cykl ETL.

> [!IMPORTANT]
> **Q2:** Czy Power BI Desktop (darmowy) jest akceptowalny, czy wymagane jest Power BI Service (chmura) do automatycznego odświeżania i udostępniania dashboardu?

> [!WARNING]
> **Q3:** Open-Meteo API ma limit 10 000 zapytań/dzień w darmowym tierze. Przy ~984 punktach siatki i cyklach co 15 minut (96 cykli/dzień) = ~94 464 zapytania/dzień. **To przekracza darmowy limit.** Rozwiązania:
> - A) Zmniejszyć siatkę do ~100 punktów (główne miasta/regiony)
> - B) Zmniejszyć częstotliwość do co 60 minut (~23 616 zapytań) — nadal za dużo
> - C) Grupować zapytania (Open-Meteo wspiera multi-location w jednym zapytaniu)
> - D) Wykupić płatny plan Open-Meteo (~$20/mies.)

> [!NOTE]
> **Q4:** Czy mikroserwis ML (FastAPI) ma działać lokalnie na tej samej maszynie co SQL Server, czy na osobnym serwerze? Wpływa na architekturę deploymentu.

> [!NOTE]
> **Q5:** Czy wystarczy predykcja dla samej Polski, czy system powinien obsługiwać również inne kraje europejskie?
