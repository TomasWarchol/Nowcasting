# Wariant Power BI (wierny dokumentacji)

Demo używa interaktywnej mapy HTML/Leaflet (`dashboard/`), bo Power BI Desktop wymaga
GUI i nie da się go uruchomić/zbudować kodem. Poniżej instrukcja odtworzenia tej samej
warstwy w Power BI — korzysta z **tych samych widoków SQL**, które już istnieją w hurtowni.

## 1. Połączenie
- **Get Data → SQL Server**
- Serwer: `(localdb)\Nowcasting` (lub pełny serwer), Baza: `Nowcasting`
- Tryb: **Import** z odświeżaniem co 15 min (lub **DirectQuery** dla danych na żywo)
- Tabele/widoki: `dw.vw_CurrentPredictions`, `dw.vw_ModelAccuracy`, `dw.Dim_Lokalizacja`,
  `dw.Dim_Kategorie_Zjawisk`

## 2. Wizualizacje
| Element | Wizual Power BI | Pola |
|---------|-----------------|------|
| Mapa heatmap | **Azure Map / Filled Map** | Latitude, Longitude, `Probability_Pct` (nasycenie), filtr po `AlertLevel` |
| Filtr zjawiska | Slicer | `CategoryName` |
| Filtr horyzontu | Slicer | `ForecastPeriod` (+0h .. +3h) |
| KPI: liczba ostrzeżeń | Card | `COUNT` wierszy z `AlertLevel <> 'GREEN'` |
| KPI: maks. prawdopodobieństwo | Card | `MAX(Probability_Pct)` |
| Tabela ostrzeżeń | Table | Region, Zjawisko, P(%), AlertLevel (sort po AlertLevel) |
| Skuteczność modelu | Line/Matrix | `vw_ModelAccuracy` (Predicted vs Actual) |

## 3. Skala kolorów (zgodna z dokumentacją, sekcja 8.2)
| Zakres | Kolor | HEX |
|--------|-------|-----|
| 0–10% | zielony | `#2ECC40` |
| 10–30% | żółty | `#FFDC00` |
| 30–60% | pomarańczowy | `#FF851B` |
| 60–80% | czerwony | `#FF4136` |
| 80–100% | fioletowy | `#B10DC9` |

## 4. Miara DAX — poziom alertu (gdyby liczyć po stronie Power BI)
```DAX
AlertLevel =
VAR p = SELECTEDVALUE(vw_CurrentPredictions[Probability_Pct])
VAR cat = SELECTEDVALUE(vw_CurrentPredictions[CategoryName])
VAR y = IF(cat = "Tornado/Trąba powietrzna", 10, 30)
VAR o = IF(cat = "Tornado/Trąba powietrzna", 30, 60)
VAR r = IF(cat = "Tornado/Trąba powietrzna", 50, 80)
RETURN SWITCH(TRUE(), p>=r,"RED", p>=o,"ORANGE", p>=y,"YELLOW", "GREEN")
```

> Zapis pliku `Nowcasting_Dashboard.pbix` wymaga ręcznego utworzenia w Power BI Desktop —
> wszystkie potrzebne źródła (widoki) są już gotowe w bazie.
