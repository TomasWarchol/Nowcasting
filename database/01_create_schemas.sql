-- ============================================================
-- 01_create_schemas.sql
-- Tworzenie bazy danych i schematow dsa, dw
-- ============================================================

IF DB_ID('Nowcasting') IS NULL
BEGIN
    CREATE DATABASE Nowcasting;
END
GO

USE Nowcasting;
GO

IF SCHEMA_ID('dsa') IS NULL
    EXEC('CREATE SCHEMA dsa;');
GO

IF SCHEMA_ID('dw') IS NULL
    EXEC('CREATE SCHEMA dw;');
GO

PRINT 'Schematy dsa, dw gotowe w bazie Nowcasting.';
GO
