# Ewaluacja modelu v2_real (dane rzeczywiste IMGW + Open-Meteo 2024)

Próbki razem: **87655** (10 stacji)  |  Trening (< 2024-08-01): **51104**  |  Test (>= 2024-08-01): **36551**

## Wyniki na zbiorze testowym (wspólne dla +0h..+3h)

Model jest jeden dla wszystkich horyzontów: ETL podaje dla +h prognozę NWP na chwilę t0+h. Archiwum nie zawiera wyprzedzenia prognozy, więc dla +1h..+3h są to **górne ograniczenia** skuteczności.

CSI / POD / FAR liczone przy obecnych progach żółtego alertu z `config/alert_thresholds.json`. „—” = metryka nieokreślona (brak zdarzeń albo brak alertów).

| Kategoria | Zdarzenia (trening) | Zdarzenia (test) | ROC-AUC | F1@0.3 | CSI | POD | FAR | BSS | Brier |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| heavy_rain | 857 | 579 | 0.8719 | 0.0 | 0.0 | 0.0 | — | 0.053 | 0.0148 |
| hail | 26 | 11 | 0.9624 | 0.0 | 0.0 | 0.0 | — | 0.018 | 0.0003 |
| thunderstorm | 624 | 173 | 0.9643 | 0.2072 | 0.116 | 0.15 | 0.667 | 0.123 | 0.0041 |
| hurricane_wind | 1768 | 1054 | 0.9783 | 0.6906 | 0.527 | 0.786 | 0.384 | 0.514 | 0.0136 |
| tornado | 0 | 0 | — | — | — | — | — | — | — |

## Propozycja progów żółtego alertu (niewdrożona)

Próg o najwyższym CSI na walidacji (2024-06-01 – 2024-08-01, model uczony tylko na danych wcześniejszych), oceniony na teście. Bez propozycji, gdy w walidacji jest mniej niż 20 zdarzeń. Progi w konfiguracji są wspólne dla v1 i v2_real, dlatego skrypt ich nie zmienia.

| Kategoria | Zdarzenia (walidacja) | Próg obecny | Wykryte | Fałszywe alarmy | CSI | Próg proponowany | Wykryte | Fałszywe alarmy | CSI |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| heavy_rain | 271 | 30% | 0/579 | 0 | 0.0 | 6% | 232/579 | 1680 | 0.103 |
| hail | 3 | 30% | 0/11 | 0 | 0.0 | — | — | — | — |
| thunderstorm | 383 | 30% | 26/173 | 52 | 0.116 | 16% | 56/173 | 172 | 0.162 |
| hurricane_wind | 186 | 30% | 828/1054 | 516 | 0.527 | 33% | 804/1054 | 443 | 0.537 |
| tornado | 0 | 10% | 0/0 | 0 | — | — | — | — | — |
