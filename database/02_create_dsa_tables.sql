-- ============================================================
-- 02_create_dsa_tables.sql
-- WARSTWA DSA - Obszar przygotowywania danych (staging)
-- ============================================================

USE Nowcasting;
GO

-- Surowe odpowiedzi z API (bufor)
IF OBJECT_ID('dsa.stg_RawApiResponse', 'U') IS NULL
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
GO

-- Sparsowane pomiary (po transformacji)
IF OBJECT_ID('dsa.stg_ParsedMeasurements', 'U') IS NULL
CREATE TABLE dsa.stg_ParsedMeasurements (
    ParsedID            INT IDENTITY(1,1) PRIMARY KEY,
    ResponseID          INT             NOT NULL,
    LocationID          INT             NULL,  -- przypisane po mapowaniu na siatke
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
GO

-- Wektory wejsciowe dla modelu ML
IF OBJECT_ID('dsa.stg_MLInputVectors', 'U') IS NULL
CREATE TABLE dsa.stg_MLInputVectors (
    VectorID            INT IDENTITY(1,1) PRIMARY KEY,
    LocationID          INT             NOT NULL,
    GenerationTime      DATETIME2(0)    NOT NULL,
    -- Cechy biezace
    Temperature_C       DECIMAL(5,2)    NULL,
    Humidity_Pct        DECIMAL(5,2)    NULL,
    Pressure_hPa        DECIMAL(7,2)    NULL,
    PressureTrend_hPa   DECIMAL(5,2)    NULL,  -- zmiana cisnienia w ciagu ostatniej godziny
    WindSpeed_kmh       DECIMAL(6,2)    NULL,
    WindGusts_kmh       DECIMAL(6,2)    NULL,
    WindShear           DECIMAL(6,2)    NULL,  -- obliczone z roznicy wiatru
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
GO

-- Tymczasowe wyniki predykcji z modelu ML
IF OBJECT_ID('dsa.stg_MLPredictions', 'U') IS NULL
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
GO

PRINT 'Tabele DSA gotowe.';
GO
