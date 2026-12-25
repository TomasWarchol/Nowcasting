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

-- Zakres: od 2026-01-01 do konca nastepnego roku (ponowne wdrozenie go przedluza);
-- chwile spoza zakresu dopisuje na biezaco etl/db.py: ensure_time_key().
-- Konwencja (jedna dla obu): DayOfWeek 1=niedziela..7=sobota, nazwy angielskie.
-- Liczone arytmetycznie, bo DATEPART(WEEKDAY)/DATENAME zaleza od DATEFIRST i jezyka sesji.
DECLARE @StartDate DATETIME2(0) = DATETIME2FROMPARTS(2026, 1, 1, 0, 0, 0, 0, 0);
DECLARE @EndDate   DATETIME2(0) = DATETIME2FROMPARTS(YEAR(SYSDATETIME()) + 1, 12, 31, 23, 45, 0, 0, 0);
DECLARE @StepMin   INT = 15;

;WITH Numbers AS (
    SELECT TOP (DATEDIFF(MINUTE, @StartDate, @EndDate) / @StepMin + 1)
        ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) - 1 AS n
    FROM sys.all_objects a CROSS JOIN sys.all_objects b
),
Times AS (
    SELECT DATEADD(MINUTE, n * @StepMin, @StartDate) AS dt
    FROM Numbers
),
Keyed AS (
    SELECT dt,
           CAST(YEAR(dt) AS BIGINT) * 100000000 + MONTH(dt) * 1000000 + DAY(dt) * 10000
               + DATEPART(HOUR, dt) * 100 + DATEPART(MINUTE, dt) AS TimeKey,
           (DATEDIFF(DAY, 0, dt) + 1) % 7 + 1 AS dow   -- dzien 0 (1900-01-01) to poniedzialek
    FROM Times
)
INSERT INTO dw.Dim_Czas
    (TimeKey, FullDateTime, DateOnly, TimeOnly, Year, Month, Day, Hour, Minute,
     Quarter, DayOfWeek, DayOfWeekName, MonthName, IsWeekend, Season)
SELECT
    TimeKey,
    dt,
    CAST(dt AS DATE),
    CAST(dt AS TIME(0)),
    YEAR(dt), MONTH(dt), DAY(dt), DATEPART(HOUR, dt), DATEPART(MINUTE, dt),
    DATEPART(QUARTER, dt),
    dow,
    CHOOSE(dow, N'Sunday', N'Monday', N'Tuesday', N'Wednesday', N'Thursday', N'Friday', N'Saturday'),
    CHOOSE(MONTH(dt), N'January', N'February', N'March', N'April', N'May', N'June', N'July',
           N'August', N'September', N'October', N'November', N'December'),
    CASE WHEN dow IN (1, 7) THEN 1 ELSE 0 END,
    CASE
        WHEN MONTH(dt) IN (3,4,5)  THEN N'Wiosna'
        WHEN MONTH(dt) IN (6,7,8)  THEN N'Lato'
        WHEN MONTH(dt) IN (9,10,11) THEN N'Jesien'
        ELSE N'Zima'
    END
FROM Keyed k
WHERE NOT EXISTS (SELECT 1 FROM dw.Dim_Czas d WHERE d.TimeKey = k.TimeKey);
GO

-- Wiersze dopisane wczesniej w innej konwencji (dawne ensure_time_key: 1=poniedzialek;
-- sesja z innym DATEFIRST lub jezykiem). Zmienia tylko atrybuty dnia, klucze zostaja.
UPDATE d SET
    DayOfWeek = c.dow,
    DayOfWeekName = c.dayName,
    MonthName = c.monthName,
    IsWeekend = CASE WHEN c.dow IN (1, 7) THEN 1 ELSE 0 END
FROM dw.Dim_Czas d
CROSS APPLY (SELECT (DATEDIFF(DAY, 0, d.FullDateTime) + 1) % 7 + 1 AS dow) x
CROSS APPLY (SELECT x.dow,
    CHOOSE(x.dow, N'Sunday', N'Monday', N'Tuesday', N'Wednesday', N'Thursday', N'Friday', N'Saturday') AS dayName,
    CHOOSE(d.Month, N'January', N'February', N'March', N'April', N'May', N'June', N'July',
           N'August', N'September', N'October', N'November', N'December') AS monthName) c
WHERE d.DayOfWeek <> c.dow OR d.DayOfWeekName <> c.dayName OR d.MonthName <> c.monthName
   OR d.IsWeekend <> CASE WHEN c.dow IN (1, 7) THEN 1 ELSE 0 END;
GO

DECLARE @cntCzas INT = (SELECT COUNT(*) FROM dw.Dim_Czas);
PRINT CONCAT('Dim_Czas wygenerowany: ', @cntCzas, ' wierszy.');
GO
