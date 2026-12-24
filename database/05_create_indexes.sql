-- ============================================================
-- 05_create_indexes.sql
-- Indeksy i optymalizacje wydajnosciowe
-- ============================================================

USE Nowcasting;
GO

-- Wymagane dla indeksow filtrowanych i przestrzennych
SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

-- ---- DSA ----
-- Indeks na nieprzetworzone rekordy (filtrowany)
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_stg_RawApi_IsProcessed')
    CREATE NONCLUSTERED INDEX IX_stg_RawApi_IsProcessed
        ON dsa.stg_RawApiResponse (IsProcessed)
        INCLUDE (ResponseID, SourceAPI)
        WHERE IsProcessed = 0;
GO

-- Cache prognozy Open-Meteo (najnowsza odpowiedz per lokalizacja) i czas pobrania ostrzezen
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_stg_RawApi_Source_Time')
    CREATE NONCLUSTERED INDEX IX_stg_RawApi_Source_Time
        ON dsa.stg_RawApiResponse (SourceAPI, RequestTimestamp)
        INCLUDE (Latitude, Longitude);
GO

-- Retencja i odczyt najnowszego cyklu
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_stg_MLInput_GenerationTime')
    CREATE NONCLUSTERED INDEX IX_stg_MLInput_GenerationTime
        ON dsa.stg_MLInputVectors (GenerationTime);
GO

-- Klucz obcy do wektorow (bez indeksu usuwanie wektorow skanuje wszystkie predykcje)
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_stg_MLPred_VectorID')
    CREATE NONCLUSTERED INDEX IX_stg_MLPred_VectorID
        ON dsa.stg_MLPredictions (VectorID);
GO

-- ---- DW: Dim_Czas (filtry po czasie w widokach i endpointach) ----
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Czas_FullDateTime')
    CREATE NONCLUSTERED INDEX IX_Czas_FullDateTime
        ON dw.Dim_Czas (FullDateTime);
GO

-- ---- DW: Dim_Lokalizacja (indeks przestrzenny) ----
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'SIX_Lokalizacja_GeoPoint')
    CREATE SPATIAL INDEX SIX_Lokalizacja_GeoPoint
        ON dw.Dim_Lokalizacja(GeoPoint)
        USING GEOGRAPHY_AUTO_GRID;
GO

-- ---- DW: Fact_Pomiary_API ----
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'CIX_Pomiary_TimeKey')
    CREATE CLUSTERED INDEX CIX_Pomiary_TimeKey
        ON dw.Fact_Pomiary_API (TimeKey, LocationID);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Pomiary_Location')
    CREATE NONCLUSTERED INDEX IX_Pomiary_Location
        ON dw.Fact_Pomiary_API (LocationID, TimeKey)
        INCLUDE (CAPE_Jkg, WindGusts_kmh, Precipitation_mm);
GO

-- ---- DW: Fact_Zjawiska_Historyczne ----
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'CIX_HistEvent_Time')
    CREATE CLUSTERED INDEX CIX_HistEvent_Time
        ON dw.Fact_Zjawiska_Historyczne (TimeKey, CategoryID);
GO

-- ---- DW: Fact_Predykcje_Modelu ----
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'CIX_Predykcje_Time')
    CREATE CLUSTERED INDEX CIX_Predykcje_Time
        ON dw.Fact_Predykcje_Modelu (TimeKey DESC, LocationID, CategoryID);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Predykcje_Alert')
    CREATE NONCLUSTERED INDEX IX_Predykcje_Alert
        ON dw.Fact_Predykcje_Modelu (AlertLevel, ForecastPeriod)
        INCLUDE (LocationID, CategoryID, Probability_Pct)
        WHERE AlertLevel IN ('YELLOW', 'ORANGE', 'RED');
GO

PRINT 'Indeksy gotowe.';
GO
