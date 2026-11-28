-- ============================================================
-- 13_create_notifications_and_verification.sql
-- Etap 4: tabela logow powiadomien (histereza) + indeks deduplikacji ground truth.
-- Skrypt idempotentny.
-- ============================================================

USE Nowcasting;
GO

SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

IF OBJECT_ID('dw.Alert_NotificationLog', 'U') IS NULL
CREATE TABLE dw.Alert_NotificationLog (
    NotificationID  BIGINT IDENTITY(1,1) PRIMARY KEY,
    LocationID      INT             NOT NULL,
    CategoryID      INT             NOT NULL,
    ForecastPeriod  NVARCHAR(10)    NOT NULL,
    AlertLevel      NVARCHAR(10)    NOT NULL,
    Probability_Pct DECIMAL(5,2)    NOT NULL,
    Channel         NVARCHAR(30)    NOT NULL,
    Status          NVARCHAR(20)    NOT NULL,
    Message         NVARCHAR(500)   NULL,
    SentAt          DATETIME2(3)    NOT NULL DEFAULT SYSDATETIME(),

    CONSTRAINT FK_Notif_Lokalizacja
        FOREIGN KEY (LocationID) REFERENCES dw.Dim_Lokalizacja(LocationID),
    CONSTRAINT FK_Notif_Kategoria
        FOREIGN KEY (CategoryID) REFERENCES dw.Dim_Kategorie_Zjawisk(CategoryID)
);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Notif_Cooldown')
    CREATE NONCLUSTERED INDEX IX_Notif_Cooldown
        ON dw.Alert_NotificationLog (LocationID, CategoryID, AlertLevel, SentAt DESC);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_HistEvent_Dedup')
    CREATE NONCLUSTERED INDEX IX_HistEvent_Dedup
        ON dw.Fact_Zjawiska_Historyczne (LocationID, CategoryID, TimeKey, SourceDatabase);
GO

PRINT 'Migracja 13_create_notifications_and_verification zakonczona.';
GO
