# Raport ewaluacji modelu nowcastingu

Wersja modelu: **v1**  |  Zbior testowy: **18000** probek

_Dane syntetyczne: metryki mierza odtworzenie zalozonych w generatorze zaleznosci, a nie umiejetnosc prognozowania rzeczywistej pogody (ta: real_evaluation_report.md)._

## Horyzont +0h

| Kategoria | Czestosc | ROC-AUC | F1@0.5 | P@0.5 | R@0.5 | best_thr | F1@best | Brier |
|-----------|----------|---------|--------|-------|-------|----------|---------|-------|
| heavy_rain | 2.04% | 0.749 | 0.016 | 0.750 | 0.008 | 0.10 | 0.184 | 0.0190 |
| hail | 0.93% | 0.975 | 0.384 | 0.721 | 0.262 | 0.30 | 0.537 | 0.0062 |
| thunderstorm | 2.00% | 0.909 | 0.317 | 0.730 | 0.203 | 0.25 | 0.447 | 0.0145 |
| hurricane_wind | 3.84% | 0.853 | 0.230 | 0.662 | 0.139 | 0.20 | 0.361 | 0.0305 |
| tornado | 0.29% | 0.869 | 0.000 | 0.000 | 0.000 | 0.10 | 0.207 | 0.0027 |

**Macro ROC-AUC (+0h): 0.871**

## Horyzont +1h

| Kategoria | Czestosc | ROC-AUC | F1@0.5 | P@0.5 | R@0.5 | best_thr | F1@best | Brier |
|-----------|----------|---------|--------|-------|-------|----------|---------|-------|
| heavy_rain | 2.02% | 0.676 | 0.000 | 0.000 | 0.000 | 0.05 | 0.123 | 0.0193 |
| hail | 1.00% | 0.964 | 0.168 | 0.529 | 0.100 | 0.15 | 0.364 | 0.0081 |
| thunderstorm | 1.97% | 0.834 | 0.146 | 0.659 | 0.082 | 0.20 | 0.357 | 0.0162 |
| hurricane_wind | 4.21% | 0.774 | 0.077 | 0.738 | 0.041 | 0.15 | 0.292 | 0.0362 |
| tornado | 0.27% | 0.743 | 0.000 | 0.000 | 0.000 | 0.05 | 0.067 | 0.0027 |

**Macro ROC-AUC (+1h): 0.798**

## Horyzont +2h

| Kategoria | Czestosc | ROC-AUC | F1@0.5 | P@0.5 | R@0.5 | best_thr | F1@best | Brier |
|-----------|----------|---------|--------|-------|-------|----------|---------|-------|
| heavy_rain | 1.97% | 0.584 | 0.000 | 0.000 | 0.000 | 0.05 | 0.083 | 0.0192 |
| hail | 0.92% | 0.862 | 0.000 | 0.000 | 0.000 | 0.15 | 0.211 | 0.0085 |
| thunderstorm | 1.98% | 0.740 | 0.033 | 0.600 | 0.017 | 0.10 | 0.215 | 0.0183 |
| hurricane_wind | 3.91% | 0.706 | 0.000 | 0.000 | 0.000 | 0.10 | 0.196 | 0.0361 |
| tornado | 0.28% | 0.718 | 0.000 | 0.000 | 0.000 | 0.05 | 0.033 | 0.0028 |

**Macro ROC-AUC (+2h): 0.722**

## Horyzont +3h

| Kategoria | Czestosc | ROC-AUC | F1@0.5 | P@0.5 | R@0.5 | best_thr | F1@best | Brier |
|-----------|----------|---------|--------|-------|-------|----------|---------|-------|
| heavy_rain | 1.97% | 0.564 | 0.000 | 0.000 | 0.000 | 0.05 | 0.021 | 0.0193 |
| hail | 1.11% | 0.742 | 0.010 | 1.000 | 0.005 | 0.05 | 0.140 | 0.0106 |
| thunderstorm | 1.99% | 0.663 | 0.000 | 0.000 | 0.000 | 0.05 | 0.148 | 0.0190 |
| hurricane_wind | 4.01% | 0.604 | 0.000 | 0.000 | 0.000 | 0.05 | 0.119 | 0.0381 |
| tornado | 0.31% | 0.576 | 0.000 | 0.000 | 0.000 | 0.05 | 0.000 | 0.0031 |

**Macro ROC-AUC (+3h): 0.630**

## Kalibracja (przyklad: Burza, +0h)

| Koszyk prawdop. | Sredni prog | Obserwowana czestosc | N |
|-----------------|-------------|----------------------|---|
| 0.0-0.2 | 0.010 | 0.010 | 17534 |
| 0.2-0.4 | 0.284 | 0.280 | 293 |
| 0.4-0.6 | 0.477 | 0.455 | 110 |
| 0.6-0.8 | 0.684 | 0.750 | 44 |
| 0.8-1.0 | 0.893 | 0.947 | 19 |

_Bliskie wartosci 'sredni prog' i 'obserwowana czestosc' = dobra kalibracja._
