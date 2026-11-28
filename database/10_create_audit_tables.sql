-- ============================================================
-- 10_create_audit_tables.sql
-- Tabela audytu - sledzenie cykli ETL
-- ============================================================

USE Nowcasting;
GO

IF OBJECT_ID('dw.ETL_AuditLog', 'U') IS NULL
CREATE TABLE dw.ETL_AuditLog (
    AuditID             INT IDENTITY(1,1) PRIMARY KEY,
    PackageName         NVARCHAR(100)   NOT NULL,
    ExecutionStart      DATETIME2(3)    NOT NULL,
    ExecutionEnd        DATETIME2(3)    NULL,
    Status              NVARCHAR(20)    NOT NULL,   -- 'Running','Success','Failed'
    RowsExtracted       INT             NULL,
    RowsTransformed     INT             NULL,
    RowsLoaded          INT             NULL,
    PredictionsGenerated INT            NULL,
    ErrorMessage        NVARCHAR(MAX)   NULL
);
GO

PRINT 'Tabela audytu ETL gotowa.';
GO
