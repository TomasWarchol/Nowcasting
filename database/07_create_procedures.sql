-- ============================================================
-- 07_create_procedures.sql
-- Procedury skladowane: monitoring, AlertLevel, czyszczenie DSA
-- ============================================================

USE Nowcasting;
GO

SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

-- Monitoring - ostatnie cykle ETL
CREATE OR ALTER PROCEDURE dw.sp_MonitorETL
AS
BEGIN
    SET NOCOUNT ON;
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
GO

-- Wyliczenie AlertLevel na podstawie progow z Dim_Kategorie_Zjawisk.
-- Funkcja pomocnicza uzywana przy ladowaniu predykcji.
CREATE OR ALTER FUNCTION dw.fn_AlertLevel
(
    @CategoryID INT,
    @Probability DECIMAL(5,2)
)
RETURNS NVARCHAR(10)
AS
BEGIN
    DECLARE @y DECIMAL(8,2), @o DECIMAL(8,2), @r DECIMAL(8,2);
    SELECT @y = ThresholdYellow, @o = ThresholdOrange, @r = ThresholdRed
    FROM dw.Dim_Kategorie_Zjawisk
    WHERE CategoryID = @CategoryID;

    RETURN
        CASE
            WHEN @Probability >= @r THEN 'RED'
            WHEN @Probability >= @o THEN 'ORANGE'
            WHEN @Probability >= @y THEN 'YELLOW'
            ELSE 'GREEN'
        END;
END;
GO

-- Czyszczenie staging area (retencja 24h dla DSA)
CREATE OR ALTER PROCEDURE dsa.sp_CleanupDSA
    @RetentionHours INT = 24
AS
BEGIN
    SET NOCOUNT ON;
    -- RequestTimestamp to czas serwera, GenerationTime to czas lokalny Europe/Warsaw
    DECLARE @cutoff DATETIME2(3) = DATEADD(HOUR, -@RetentionHours, SYSDATETIME());
    DECLARE @cutoffLocal DATETIME2(3) = CAST(DATEADD(HOUR, -@RetentionHours, SYSDATETIMEOFFSET())
        AT TIME ZONE 'Central European Standard Time' AS DATETIME2(3));

    -- Takze predykcje niezaladowane: po przerwanym cyklu blokowalyby (FK) usuniecie wektorow
    DELETE FROM dsa.stg_MLPredictions
    WHERE VectorID IN (SELECT VectorID FROM dsa.stg_MLInputVectors WHERE GenerationTime < @cutoffLocal);

    DELETE FROM dsa.stg_MLInputVectors WHERE GenerationTime < @cutoffLocal;

    -- Takze odpowiedzi nieprzetworzone (cykle zakonczone bledem), inaczej rosna bez konca
    DELETE FROM dsa.stg_ParsedMeasurements
    WHERE ResponseID IN (SELECT ResponseID FROM dsa.stg_RawApiResponse WHERE RequestTimestamp < @cutoff);

    DELETE FROM dsa.stg_RawApiResponse WHERE RequestTimestamp < @cutoff;
END;
GO

PRINT 'Procedury i funkcje gotowe.';
GO
