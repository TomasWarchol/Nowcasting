-- ============================================================
-- 12_extend_realtime_schema.sql
-- Rozszerzenie schematu DSA i DW o parametry fizyczne 500/850 hPa,
-- obserwacje IMGW 10-min, horyzonty wektorow ML oraz ostrzezenia IMGW.
-- Skrypt idempotentny.
-- ============================================================

USE Nowcasting;
GO

SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

-- ---- 1. DSA: stg_ParsedMeasurements ----
IF COL_LENGTH('dsa.stg_ParsedMeasurements', 'WindShear_0_6km_ms') IS NULL
    ALTER TABLE dsa.stg_ParsedMeasurements ADD WindShear_0_6km_ms DECIMAL(6,2) NULL;
IF COL_LENGTH('dsa.stg_ParsedMeasurements', 'LapseRate_850_500_C') IS NULL
    ALTER TABLE dsa.stg_ParsedMeasurements ADD LapseRate_850_500_C DECIMAL(5,2) NULL;
IF COL_LENGTH('dsa.stg_ParsedMeasurements', 'IMGW_StationName') IS NULL
    ALTER TABLE dsa.stg_ParsedMeasurements ADD IMGW_StationName NVARCHAR(100) NULL;
IF COL_LENGTH('dsa.stg_ParsedMeasurements', 'IMGW_Precip10min_mm') IS NULL
    ALTER TABLE dsa.stg_ParsedMeasurements ADD IMGW_Precip10min_mm DECIMAL(6,2) NULL;
IF COL_LENGTH('dsa.stg_ParsedMeasurements', 'IMGW_WindGust_kmh') IS NULL
    ALTER TABLE dsa.stg_ParsedMeasurements ADD IMGW_WindGust_kmh DECIMAL(6,2) NULL;
GO

-- ---- 2. DSA: stg_MLInputVectors ----
IF COL_LENGTH('dsa.stg_MLInputVectors', 'ForecastPeriod') IS NULL
    ALTER TABLE dsa.stg_MLInputVectors
        ADD ForecastPeriod NVARCHAR(10) NOT NULL
            CONSTRAINT DF_stg_MLInput_FP DEFAULT '+0h';
GO

-- ---- 3. DSA: stg_MLPredictions ----
IF COL_LENGTH('dsa.stg_MLPredictions', 'ModelVersion') IS NULL
    ALTER TABLE dsa.stg_MLPredictions ADD ModelVersion NVARCHAR(20) NULL;
GO

-- ---- 4. DW: Fact_Pomiary_API ----
IF COL_LENGTH('dw.Fact_Pomiary_API', 'WindShear_0_6km_ms') IS NULL
    ALTER TABLE dw.Fact_Pomiary_API ADD WindShear_0_6km_ms DECIMAL(6,2) NULL;
IF COL_LENGTH('dw.Fact_Pomiary_API', 'LapseRate_850_500_C') IS NULL
    ALTER TABLE dw.Fact_Pomiary_API ADD LapseRate_850_500_C DECIMAL(5,2) NULL;
IF COL_LENGTH('dw.Fact_Pomiary_API', 'IMGW_StationName') IS NULL
    ALTER TABLE dw.Fact_Pomiary_API ADD IMGW_StationName NVARCHAR(100) NULL;
IF COL_LENGTH('dw.Fact_Pomiary_API', 'IMGW_Precip10min_mm') IS NULL
    ALTER TABLE dw.Fact_Pomiary_API ADD IMGW_Precip10min_mm DECIMAL(6,2) NULL;
IF COL_LENGTH('dw.Fact_Pomiary_API', 'IMGW_WindGust_kmh') IS NULL
    ALTER TABLE dw.Fact_Pomiary_API ADD IMGW_WindGust_kmh DECIMAL(6,2) NULL;
GO

-- ---- 5. DW: Fact_Ostrzezenia_IMGW ----
IF OBJECT_ID('dw.Fact_Ostrzezenia_IMGW', 'U') IS NULL
CREATE TABLE dw.Fact_Ostrzezenia_IMGW (
    WarningID       BIGINT IDENTITY(1,1) PRIMARY KEY,
    ExternalID      NVARCHAR(64)    NOT NULL,
    EventName       NVARCHAR(150)   NOT NULL,
    SeverityLevel   INT             NOT NULL,
    Probability_Pct INT             NULL,
    ValidFrom       DATETIME2(0)    NULL,
    ValidTo         DATETIME2(0)    NULL,
    PublishedAt     DATETIME2(0)    NULL,
    Content         NVARCHAR(1000)  NULL,
    Office          NVARCHAR(150)   NULL,
    TerytList       NVARCHAR(MAX)   NULL,
    FetchedAt       DATETIME2(3)    NOT NULL DEFAULT SYSDATETIME()
);
GO

PRINT 'Migracja 12_extend_realtime_schema zakonczona.';
GO
