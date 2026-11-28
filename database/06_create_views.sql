-- ============================================================
-- 06_create_views.sql
-- Widoki dla warstwy prezentacji (Power BI / mapa)
-- ============================================================

USE Nowcasting;
GO

SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

-- Widok: Aktualne predykcje (ostatnie ~2h)
CREATE OR ALTER VIEW dw.vw_CurrentPredictions AS
SELECT
    p.PredictionID,
    l.LocationID,
    l.Latitude,
    l.Longitude,
    l.GridCellID,
    l.RegionName,
    l.CityName,
    l.Voivodeship,
    k.CategoryID,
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
GO

-- Widok: Analiza skutecznosci modelu (predykcja +1h vs. faktyczne zjawisko w oknie 0-120 min)
CREATE OR ALTER VIEW dw.vw_ModelAccuracy AS
SELECT
    pred.PredictionID,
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
    AND DATEDIFF(MINUTE, pred_time.FullDateTime,
        DATEADD(SECOND, DATEDIFF(SECOND, 0, ISNULL(hist.EventTime, CAST('00:00:00' AS TIME(0)))),
                CAST(hist.EventDate AS DATETIME2(0)))) BETWEEN 0 AND 120
WHERE pred.ForecastPeriod = '+1h';
GO

PRINT 'Widoki gotowe.';
GO
