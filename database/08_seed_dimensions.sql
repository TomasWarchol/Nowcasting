-- ============================================================
-- 08_seed_dimensions.sql
-- Dane referencyjne: kategorie zjawisk + siatka ~50 glownych miast PL
-- (reszte siatki, razem 238 punktow, dodaje seed_dense_grid.py)
-- ============================================================

USE Nowcasting;
GO

SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

-- ---- Kategorie zjawisk (progi w % prawdopodobienstwa modelu) ----
IF NOT EXISTS (SELECT 1 FROM dw.Dim_Kategorie_Zjawisk)
INSERT INTO dw.Dim_Kategorie_Zjawisk
    (CategoryID, CategoryName, CategoryNameEN, ThresholdYellow, ThresholdOrange, ThresholdRed, ThresholdUnit, SortOrder)
VALUES
    (1, N'Intensywny deszcz',       'Heavy Rain',       30, 60, 80, '%', 1),
    (2, N'Grad',                     'Hail',             30, 60, 80, '%', 2),
    (3, N'Burza',                    'Thunderstorm',     16, 40, 60, '%', 3),
    (4, N'Huragan/Porywisty wiatr',  'Hurricane Wind',   30, 60, 80, '%', 4),
    (5, N'Tornado/Traba powietrzna', 'Tornado',          10, 30, 50, '%', 5);
GO

-- Bazy utworzone wczesniej: progi burzy 30/60/80 -> 16/40/60 (jak w config/alert_thresholds.json).
-- Warunek na dawne wartosci domyslne nie rusza progow zmienionych recznie.
UPDATE dw.Dim_Kategorie_Zjawisk SET ThresholdYellow = 16, ThresholdOrange = 40, ThresholdRed = 60
WHERE CategoryID = 3 AND ThresholdYellow IN (16, 30) AND ThresholdOrange = 60 AND ThresholdRed = 80;
GO

-- ---- Siatka: ~50 glownych miast Polski ----
IF NOT EXISTS (SELECT 1 FROM dw.Dim_Lokalizacja)
BEGIN
    ;WITH Cities(City, Voiv, Lat, Lon) AS (
        SELECT * FROM (VALUES
            (N'Warszawa',        N'mazowieckie',          52.2297, 21.0122),
            (N'Krakow',          N'malopolskie',          50.0647, 19.9450),
            (N'Lodz',            N'lodzkie',              51.7592, 19.4560),
            (N'Wroclaw',         N'dolnoslaskie',         51.1079, 17.0385),
            (N'Poznan',          N'wielkopolskie',        52.4064, 16.9252),
            (N'Gdansk',          N'pomorskie',            54.3520, 18.6466),
            (N'Szczecin',        N'zachodniopomorskie',   53.4285, 14.5528),
            (N'Bydgoszcz',       N'kujawsko-pomorskie',   53.1235, 18.0084),
            (N'Lublin',          N'lubelskie',            51.2465, 22.5684),
            (N'Bialystok',       N'podlaskie',            53.1325, 23.1688),
            (N'Katowice',        N'slaskie',              50.2649, 19.0238),
            (N'Gdynia',          N'pomorskie',            54.5189, 18.5305),
            (N'Czestochowa',     N'slaskie',              50.8118, 19.1203),
            (N'Radom',           N'mazowieckie',          51.4027, 21.1471),
            (N'Torun',           N'kujawsko-pomorskie',   53.0138, 18.5984),
            (N'Sosnowiec',       N'slaskie',              50.2862, 19.1040),
            (N'Rzeszow',         N'podkarpackie',         50.0412, 21.9991),
            (N'Kielce',          N'swietokrzyskie',       50.8661, 20.6286),
            (N'Gliwice',         N'slaskie',              50.2945, 18.6714),
            (N'Olsztyn',         N'warminsko-mazurskie',  53.7784, 20.4801),
            (N'Bielsko-Biala',   N'slaskie',              49.8224, 19.0584),
            (N'Zielona Gora',    N'lubuskie',             51.9356, 15.5062),
            (N'Rybnik',          N'slaskie',              50.0971, 18.5416),
            (N'Opole',           N'opolskie',             50.6751, 17.9213),
            (N'Plock',           N'mazowieckie',          52.5468, 19.7064),
            (N'Elblag',          N'warminsko-mazurskie',  54.1561, 19.4045),
            (N'Walbrzych',       N'dolnoslaskie',         50.7710, 16.2843),
            (N'Wloclawek',       N'kujawsko-pomorskie',   52.6483, 19.0677),
            (N'Tarnow',          N'malopolskie',          50.0121, 20.9858),
            (N'Koszalin',        N'zachodniopomorskie',   54.1943, 16.1714),
            (N'Kalisz',          N'wielkopolskie',        51.7611, 18.0910),
            (N'Legnica',         N'dolnoslaskie',         51.2070, 16.1619),
            (N'Grudziadz',       N'kujawsko-pomorskie',   53.4837, 18.7536),
            (N'Slupsk',          N'pomorskie',            54.4641, 17.0287),
            (N'Jaworzno',        N'slaskie',              50.2050, 19.2741),
            (N'Jastrzebie-Zdroj',N'slaskie',              49.9495, 18.5734),
            (N'Nowy Sacz',       N'malopolskie',          49.6175, 20.7155),
            (N'Jelenia Gora',    N'dolnoslaskie',         50.9044, 15.7197),
            (N'Siedlce',         N'mazowieckie',          52.1676, 22.2902),
            (N'Myslowice',       N'slaskie',              50.2070, 19.1666),
            (N'Pila',            N'wielkopolskie',        53.1515, 16.7383),
            (N'Ostrow Wlkp.',    N'wielkopolskie',        51.6493, 17.8074),
            (N'Suwalki',         N'podlaskie',            54.1118, 22.9309),
            (N'Gorzow Wlkp.',    N'lubuskie',             52.7368, 15.2288),
            (N'Przemysl',        N'podkarpackie',         49.7838, 22.7677),
            (N'Stargard',        N'zachodniopomorskie',   53.3367, 15.0499),
            (N'Zamosc',          N'lubelskie',            50.7231, 23.2519),
            (N'Chelm',           N'lubelskie',            51.1431, 23.4716),
            (N'Lomza',           N'podlaskie',            53.1786, 22.0593),
            (N'Zakopane',        N'malopolskie',          49.2992, 19.9496)
        ) AS v(City, Voiv, Lat, Lon)
    )
    INSERT INTO dw.Dim_Lokalizacja (Latitude, Longitude, GridCellID, RegionName, CityName, Voivodeship, Country, GeoPoint)
    SELECT
        Lat, Lon,
        'PL_' + FORMAT(Lat, '0.00', 'en-US') + '_' + FORMAT(Lon, '0.00', 'en-US'),
        City, City, Voiv, N'Polska',
        geography::Point(Lat, Lon, 4326)
    FROM Cities;
END
GO

DECLARE @cntLoc INT = (SELECT COUNT(*) FROM dw.Dim_Lokalizacja);
PRINT CONCAT('Siatka zaladowana: ', @cntLoc, ' lokalizacji.');
GO
