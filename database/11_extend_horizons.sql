-- ============================================================
-- 11_extend_horizons.sql
-- Rozszerzenie dozwolonych horyzontow prognozy o +2h i +3h
-- (aktualizacja CHECK CK_Pred_ForecastPeriod na Fact_Predykcje_Modelu)
-- ============================================================

USE Nowcasting;
GO

SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

IF EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = 'CK_Pred_ForecastPeriod')
    ALTER TABLE dw.Fact_Predykcje_Modelu DROP CONSTRAINT CK_Pred_ForecastPeriod;
GO

ALTER TABLE dw.Fact_Predykcje_Modelu WITH NOCHECK
    ADD CONSTRAINT CK_Pred_ForecastPeriod
    CHECK (ForecastPeriod IN ('+0h', '+1h', '+2h', '+3h'));
GO

PRINT 'CHECK ForecastPeriod rozszerzony o +2h, +3h.';
GO
