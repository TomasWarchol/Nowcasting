-- ============================================================
-- 03_create_dw_dimensions.sql
-- WARSTWA DW - Wymiary (Dimensions)
-- ============================================================

USE Nowcasting;
GO

-- Wymiar: Lokalizacja (siatka geograficzna / glowne miasta PL)
IF OBJECT_ID('dw.Dim_Lokalizacja', 'U') IS NULL
CREATE TABLE dw.Dim_Lokalizacja (
    LocationID          INT IDENTITY(1,1) PRIMARY KEY,
    Latitude            DECIMAL(8,5)    NOT NULL,
    Longitude           DECIMAL(8,5)    NOT NULL,
    GridCellID          NVARCHAR(20)    NOT NULL,  -- np. 'PL_52.23_21.01'
    RegionName          NVARCHAR(100)   NULL,
    CityName            NVARCHAR(100)   NULL,
    Voivodeship         NVARCHAR(50)    NULL,       -- wojewodztwo
    Country             NVARCHAR(50)    NOT NULL DEFAULT 'Polska',
    GeoPoint            GEOGRAPHY       NULL,       -- typ przestrzenny SQL Server
    IsActive            BIT             NOT NULL DEFAULT 1,
    CreatedDate         DATETIME2(0)    NOT NULL DEFAULT SYSDATETIME(),

    CONSTRAINT UQ_GridCell UNIQUE (GridCellID)
);
GO

-- Wymiar: Kategorie Zjawisk Pogodowych
-- UWAGA: progi ponizej dotycza PRAWDOPODOBIENSTWA (%) zwracanego przez model ML
-- i sluza do wyliczenia AlertLevel w Fact_Predykcje_Modelu.
-- Fizyczne progi pomiarowe (mm/h, J/kg, km/h) z sekcji 1.3 dokumentacji
-- sa stosowane na etapie etykietowania danych treningowych, nie tutaj.
IF OBJECT_ID('dw.Dim_Kategorie_Zjawisk', 'U') IS NULL
CREATE TABLE dw.Dim_Kategorie_Zjawisk (
    CategoryID          INT             PRIMARY KEY,
    CategoryName        NVARCHAR(50)    NOT NULL,
    CategoryNameEN      NVARCHAR(50)    NOT NULL,
    Description         NVARCHAR(200)   NULL,
    ThresholdYellow     DECIMAL(8,2)    NULL,  -- prog zolty (% prawdopodobienstwa)
    ThresholdOrange     DECIMAL(8,2)    NULL,  -- prog pomaranczowy
    ThresholdRed        DECIMAL(8,2)    NULL,  -- prog czerwony
    ThresholdUnit       NVARCHAR(20)    NULL,  -- jednostka progu
    SortOrder           INT             NOT NULL DEFAULT 0,
    IsActive            BIT             NOT NULL DEFAULT 1
);
GO

-- Wymiar: Czas
IF OBJECT_ID('dw.Dim_Czas', 'U') IS NULL
CREATE TABLE dw.Dim_Czas (
    TimeKey             BIGINT          PRIMARY KEY,  -- YYYYMMDDHHMM (BIGINT: 12 cyfr przekracza INT)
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
    Season              NVARCHAR(10)    NOT NULL  -- 'Wiosna','Lato','Jesien','Zima'
);
GO

PRINT 'Tabele wymiarow DW gotowe.';
GO
