-- ============================================================
-- 09_generate_dim_czas.sql
-- Generator wymiaru czasu (granulacja 15 min)
-- TimeKey = YYYYMMDDHHMM (BIGINT)
-- ============================================================

USE Nowcasting;
GO

SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

DECLARE @StartDate DATETIME2(0) = '2026-01-01T00:00:00';
DECLARE @EndDate   DATETIME2(0) = '2026-12-31T23:45:00';
DECLARE @StepMin   INT = 15;

;WITH Numbers AS (
    SELECT TOP (DATEDIFF(MINUTE, @StartDate, @EndDate) / @StepMin + 1)
        ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) - 1 AS n
    FROM sys.all_objects a CROSS JOIN sys.all_objects b
),
Times AS (
    SELECT DATEADD(MINUTE, n * @StepMin, @StartDate) AS dt
    FROM Numbers
)
INSERT INTO dw.Dim_Czas
    (TimeKey, FullDateTime, DateOnly, TimeOnly, Year, Month, Day, Hour, Minute,
     Quarter, DayOfWeek, DayOfWeekName, MonthName, IsWeekend, Season)
SELECT
    CAST(FORMAT(dt, 'yyyyMMddHHmm') AS BIGINT) AS TimeKey,
    dt,
    CAST(dt AS DATE),
    CAST(dt AS TIME(0)),
    YEAR(dt), MONTH(dt), DAY(dt), DATEPART(HOUR, dt), DATEPART(MINUTE, dt),
    DATEPART(QUARTER, dt),
    DATEPART(WEEKDAY, dt),
    DATENAME(WEEKDAY, dt),
    DATENAME(MONTH, dt),
    CASE WHEN DATEPART(WEEKDAY, dt) IN (1, 7) THEN 1 ELSE 0 END,  -- zalezne od DATEFIRST
    CASE
        WHEN MONTH(dt) IN (3,4,5)  THEN N'Wiosna'
        WHEN MONTH(dt) IN (6,7,8)  THEN N'Lato'
        WHEN MONTH(dt) IN (9,10,11) THEN N'Jesien'
        ELSE N'Zima'
    END
FROM Times t
WHERE NOT EXISTS (
    SELECT 1 FROM dw.Dim_Czas d
    WHERE d.TimeKey = CAST(FORMAT(t.dt, 'yyyyMMddHHmm') AS BIGINT)
);
GO

DECLARE @cntCzas INT = (SELECT COUNT(*) FROM dw.Dim_Czas);
PRINT CONCAT('Dim_Czas wygenerowany: ', @cntCzas, ' wierszy.');
GO
