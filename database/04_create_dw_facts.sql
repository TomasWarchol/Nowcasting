-- ============================================================
-- 04_create_dw_facts.sql
-- WARSTWA DW - Fakty (Facts)
-- ============================================================

USE Nowcasting;
GO

-- Fakt: Pomiary z API (dane rzeczywiste)
IF OBJECT_ID('dw.Fact_Pomiary_API', 'U') IS NULL
CREATE TABLE dw.Fact_Pomiary_API (
    MeasurementID       BIGINT IDENTITY(1,1) PRIMARY KEY NONCLUSTERED,
    LocationID          INT             NOT NULL,
    TimeKey             BIGINT          NOT NULL,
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
GO

-- Fakt: Zjawiska historyczne (dane treningowe / ground truth)
IF OBJECT_ID('dw.Fact_Zjawiska_Historyczne', 'U') IS NULL
CREATE TABLE dw.Fact_Zjawiska_Historyczne (
    HistoricalEventID   BIGINT IDENTITY(1,1) PRIMARY KEY NONCLUSTERED,
    LocationID          INT             NOT NULL,
    CategoryID          INT             NOT NULL,
    TimeKey             BIGINT          NOT NULL,
    EventDate           DATE            NOT NULL,
    EventTime           TIME(0)         NULL,
    Intensity           DECIMAL(6,2)    NULL,       -- intensywnosc zjawiska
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
GO

-- Fakt: Predykcje modelu ML (glowna tabela nowcastingu)
IF OBJECT_ID('dw.Fact_Predykcje_Modelu', 'U') IS NULL
CREATE TABLE dw.Fact_Predykcje_Modelu (
    PredictionID        BIGINT IDENTITY(1,1) PRIMARY KEY NONCLUSTERED,
    LocationID          INT             NOT NULL,
    CategoryID          INT             NOT NULL,
    TimeKey             BIGINT          NOT NULL,       -- czas wygenerowania prognozy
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
GO

PRINT 'Tabele faktow DW gotowe.';
GO
