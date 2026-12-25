# 🗄️ Opis bazy danych — hurtownia `Nowcasting`

## Charakterystyka (jednym zdaniem)
Baza to **hurtownia danych** (data warehouse) w architekturze **dwuwarstwowej**: warstwa
**stagingu (DSA)** przyjmuje surowe dane, a warstwa **analityczna (DW)** przechowuje je
w **schemacie gwiazdy** (star schema) — tabele wymiarów + tabele faktów.

Silnik: **Microsoft SQL Server (LocalDB)**, instancja `(localdb)\Nowcasting`, baza `Nowcasting`.

---

## Architektura warstwowa

```
Źródła (API)  →  DSA (staging, bufor)  →  DW (gwiazda: wymiary + fakty)  →  Widoki → mapa
```

Baza ma **dwa schematy**:
- **`dsa`** — *Data Staging Area*: dane „w drodze" (surowe → sparsowane → wektory ML → predykcje),
  tymczasowe, czyszczone po 24 h procedurą `sp_CleanupDSA`.
- **`dw`** — *Data Warehouse*: docelowe dane analityczne w schemacie gwiazdy + audyt ETL.

---

## Warstwa DSA (staging) — 4 tabele
| Tabela | Co przechowuje | Powiązanie |
|---|---|---|
| `stg_RawApiResponse` | surowe odpowiedzi JSON z API (bufor wejściowy) | — |
| `stg_ParsedMeasurements` | sparsowane pomiary (JSON → kolumny), mapowane na siatkę | FK → RawApiResponse |
| `stg_MLInputVectors` | wektory cech dla modelu (z cechami pochodnymi: trendy, uskok wiatru) | — |
| `stg_MLPredictions` | tymczasowe wyniki predykcji, przed załadowaniem do DW | FK → MLInputVectors |

Łańcuch przetwarzania: `RawApiResponse → ParsedMeasurements → MLInputVectors → MLPredictions`.

---

## Warstwa DW — schemat gwiazdy

### Tabele wymiarów (Dim — „gdzie / co / kiedy")
| Wymiar | Opis | Klucz główny | Cechy szczególne |
|---|---|---|---|
| `Dim_Lokalizacja` | 238 lokalizacji nad Polską (212 miast, 26 punktów siatki) | `LocationID` | typ przestrzenny **GEOGRAPHY** + indeks przestrzenny |
| `Dim_Kategorie_Zjawisk` | 5 rodzajów zjawisk + progi alertów (Y/O/R) | `CategoryID` | dane referencyjne (słownik) |
| `Dim_Czas` | wymiar czasu, granulacja 15 min (od 2026-01-01 do końca następnego roku), czas lokalny Europe/Warsaw | `TimeKey` | rok, miesiąc, godzina, kwartał, pora roku, weekend |

### Tabele faktów (Fact — „pomiary / zdarzenia / predykcje")
| Fakt | Opis | Ziarno (grain) | Powiązania (FK) |
|---|---|---|---|
| `Fact_Pomiary_API` | rzeczywiste pomiary atmosferyczne z API | lokalizacja × czas | Lokalizacja, Czas |
| `Fact_Predykcje_Modelu` | **główna** — prawdopodobieństwa zjawisk + poziom alertu | lokalizacja × kategoria × czas × horyzont | Lokalizacja, Kategorie, Czas |
| `Fact_Zjawiska_Historyczne` | historyczne obserwowane zjawiska (ground truth) | zdarzenie: lokalizacja × kategoria × czas | Lokalizacja, Kategorie, Czas |

### Tabele pomocnicze
- `Fact_Ostrzezenia_IMGW` — aktualne oficjalne ostrzeżenia IMGW; `Alert_NotificationLog` — wysłane powiadomienia (histereza 60 min).
- `ETL_AuditLog` — **audyt ETL**: co cykl zapisuje ile rekordów pobrano/przetworzono/załadowano,
  status (Running/Success/Failed), czas trwania i ewentualny błąd.

---

## Diagram ERD (schemat gwiazdy)

Obraz do wklejenia na slajd: **[erd.svg](erd.svg)** (można wstawić bezpośrednio w PowerPoint).

```mermaid
erDiagram
    Dim_Lokalizacja        ||--o{ Fact_Pomiary_API          : "gdzie"
    Dim_Czas               ||--o{ Fact_Pomiary_API          : "kiedy"
    Dim_Lokalizacja        ||--o{ Fact_Predykcje_Modelu     : "gdzie"
    Dim_Kategorie_Zjawisk  ||--o{ Fact_Predykcje_Modelu     : "co"
    Dim_Czas               ||--o{ Fact_Predykcje_Modelu     : "kiedy"
    Dim_Lokalizacja        ||--o{ Fact_Zjawiska_Historyczne : "gdzie"
    Dim_Kategorie_Zjawisk  ||--o{ Fact_Zjawiska_Historyczne : "co"
    Dim_Czas               ||--o{ Fact_Zjawiska_Historyczne : "kiedy"

    Dim_Lokalizacja {
        int LocationID PK
        decimal Latitude
        decimal Longitude
        nvarchar CityName
        geography GeoPoint
    }
    Dim_Kategorie_Zjawisk {
        int CategoryID PK
        nvarchar CategoryName
        decimal ThresholdYellow
        decimal ThresholdRed
    }
    Dim_Czas {
        bigint TimeKey PK
        datetime2 FullDateTime
        int Year
        int Hour
        nvarchar Season
    }
    Fact_Pomiary_API {
        bigint MeasurementID PK
        int LocationID FK
        bigint TimeKey FK
        decimal CAPE_Jkg
        decimal Temperature_C
    }
    Fact_Predykcje_Modelu {
        bigint PredictionID PK
        int LocationID FK
        int CategoryID FK
        bigint TimeKey FK
        decimal Probability_Pct
        nvarchar AlertLevel
    }
    Fact_Zjawiska_Historyczne {
        bigint HistoricalEventID PK
        int LocationID FK
        int CategoryID FK
        bigint TimeKey FK
        decimal Intensity
    }
```

---

## Obiekty programistyczne
| Obiekt | Typ | Rola |
|---|---|---|
| `vw_CurrentPredictions` | widok | aktualne predykcje (fakty ⋈ wymiary) dla mapy |
| `vw_ModelAccuracy` | widok | porównanie predykcji z faktycznymi zjawiskami (skuteczność) |
| `sp_MonitorETL` | procedura | monitoring ostatnich cykli ETL |
| `sp_CleanupDSA` | procedura | czyszczenie stagingu (retencja 24 h) |
| `fn_AlertLevel` | funkcja | wylicza poziom alertu (GREEN/YELLOW/ORANGE/RED) z prawdopodobieństwa i progów |

---

## Cechy „hurtowniane" (do podkreślenia na obronie)
- **Schemat gwiazdy** — denormalizacja pod analizę (nie transakcje).
- **Warstwa staging (DSA)** oddzielona od DW — surowe dane nie mieszają się z analitycznymi.
- **Integralność referencyjna** — 10 kluczy obcych (fakty → wymiary).
- **Indeksy:** przestrzenny (GEOGRAPHY), klastrowane na `TimeKey`, filtrowane (tylko aktywne alerty).
- **Ograniczenia CHECK:** prawdopodobieństwo 0–100%, dozwolone horyzonty `+0h..+3h`.
- **Pochodzenie danych** — kolumna `DataSource` (`LIVE` / `SYNTHETIC`) oddziela dane demo od rzeczywistych.
- **Audyt i retencja** — log ETL + automatyczne czyszczenie stagingu.
- **Klucz czasowy** `TimeKey` (`YYYYMMDDHHMM`, typ BIGINT) łączy fakty z wymiarem czasu.

---

## Gotowy akapit do wypowiedzenia
> „Zaprojektowaliśmy hurtownię danych w architekturze warstwowej. Dane z API trafiają najpierw do
> warstwy stagingu (DSA), gdzie są parsowane i przygotowywane. Proces ETL ładuje je do hurtowni
> w schemacie gwiazdy: trzy wymiary — lokalizacja (z danymi przestrzennymi), kategorie zjawisk
> i czas — oraz trzy tabele faktów: pomiary, predykcje modelu i zjawiska historyczne. Każdy cykl
> ETL jest audytowany, a warstwa prezentacji korzysta z widoków."
