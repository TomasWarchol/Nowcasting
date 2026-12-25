-- ============================================================
-- 14_data_source.sql
-- Pochodzenie danych: 'LIVE' (realne API) albo 'SYNTHETIC' (--synthetic / --demo-storm).
-- Wiersze sprzed migracji dostaja 'LIVE' (nie da sie ich juz odroznic; niczego nie usuwamy).
-- Wykonywany PRZED 06_create_views.sql (widoki uzywaja DataSource). Skrypt idempotentny.
-- ============================================================

USE Nowcasting;
GO

SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

IF COL_LENGTH('dsa.stg_MLInputVectors', 'DataSource') IS NULL
    ALTER TABLE dsa.stg_MLInputVectors
        ADD DataSource NVARCHAR(20) NOT NULL
            CONSTRAINT DF_stg_MLInput_DataSource DEFAULT 'LIVE';
GO

IF COL_LENGTH('dsa.stg_MLPredictions', 'DataSource') IS NULL
    ALTER TABLE dsa.stg_MLPredictions
        ADD DataSource NVARCHAR(20) NOT NULL
            CONSTRAINT DF_stg_MLPred_DataSource DEFAULT 'LIVE';
GO

IF COL_LENGTH('dw.Fact_Predykcje_Modelu', 'DataSource') IS NULL
    ALTER TABLE dw.Fact_Predykcje_Modelu
        ADD DataSource NVARCHAR(20) NOT NULL
            CONSTRAINT DF_Pred_DataSource DEFAULT 'LIVE'
            CONSTRAINT CK_Pred_DataSource CHECK (DataSource IN ('LIVE', 'SYNTHETIC'));
GO

PRINT 'Migracja 14_data_source zakonczona.';
GO
