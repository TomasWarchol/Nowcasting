# Raport ewaluacji modelu nowcastingu

Wersja modelu: **v1**  |  Zbior testowy: **6000** probek

_Dane syntetyczne: metryki mierza odtworzenie zalozonych w generatorze zaleznosci, a nie umiejetnosc prognozowania rzeczywistej pogody (ta: real_evaluation_report.md)._

## Horyzont +0h

| Kategoria | Czestosc | ROC-AUC | F1@0.5 | P@0.5 | R@0.5 | best_thr | F1@best | Brier |
|-----------|----------|---------|--------|-------|-------|----------|---------|-------|
| heavy_rain | 4.93% | 0.720 | 0.027 | 1.000 | 0.014 | 0.10 | 0.221 | 0.0442 |
| hail | 3.15% | 0.957 | 0.518 | 0.696 | 0.413 | 0.40 | 0.578 | 0.0179 |
| thunderstorm | 6.37% | 0.857 | 0.453 | 0.724 | 0.330 | 0.20 | 0.556 | 0.0403 |
| hurricane_wind | 2.52% | 0.839 | 0.176 | 0.516 | 0.106 | 0.15 | 0.340 | 0.0211 |
| tornado | 0.28% | 0.904 | 0.000 | 0.000 | 0.000 | 0.10 | 0.222 | 0.0027 |

**Macro ROC-AUC (+0h): 0.855**

## Horyzont +1h

| Kategoria | Czestosc | ROC-AUC | F1@0.5 | P@0.5 | R@0.5 | best_thr | F1@best | Brier |
|-----------|----------|---------|--------|-------|-------|----------|---------|-------|
| heavy_rain | 5.30% | 0.683 | 0.012 | 0.400 | 0.006 | 0.10 | 0.178 | 0.0486 |
| hail | 3.30% | 0.908 | 0.380 | 0.769 | 0.253 | 0.20 | 0.489 | 0.0225 |
| thunderstorm | 6.33% | 0.769 | 0.275 | 0.699 | 0.171 | 0.20 | 0.397 | 0.0493 |
| hurricane_wind | 3.30% | 0.791 | 0.020 | 0.333 | 0.010 | 0.10 | 0.312 | 0.0293 |
| tornado | 0.45% | 0.855 | 0.000 | 0.000 | 0.000 | 0.05 | 0.000 | 0.0044 |

**Macro ROC-AUC (+1h): 0.801**

## Horyzont +2h

| Kategoria | Czestosc | ROC-AUC | F1@0.5 | P@0.5 | R@0.5 | best_thr | F1@best | Brier |
|-----------|----------|---------|--------|-------|-------|----------|---------|-------|
| heavy_rain | 5.20% | 0.615 | 0.000 | 0.000 | 0.000 | 0.05 | 0.127 | 0.0487 |
| hail | 3.23% | 0.834 | 0.121 | 0.619 | 0.067 | 0.10 | 0.377 | 0.0262 |
| thunderstorm | 6.37% | 0.697 | 0.093 | 0.704 | 0.050 | 0.15 | 0.279 | 0.0551 |
| hurricane_wind | 3.48% | 0.688 | 0.000 | 0.000 | 0.000 | 0.05 | 0.170 | 0.0327 |
| tornado | 0.33% | 0.623 | 0.000 | 0.000 | 0.000 | 0.05 | 0.000 | 0.0033 |

**Macro ROC-AUC (+2h): 0.692**

## Horyzont +3h

| Kategoria | Czestosc | ROC-AUC | F1@0.5 | P@0.5 | R@0.5 | best_thr | F1@best | Brier |
|-----------|----------|---------|--------|-------|-------|----------|---------|-------|
| heavy_rain | 4.88% | 0.557 | 0.000 | 0.000 | 0.000 | 0.05 | 0.100 | 0.0463 |
| hail | 3.25% | 0.690 | 0.000 | 0.000 | 0.000 | 0.10 | 0.192 | 0.0301 |
| thunderstorm | 6.22% | 0.606 | 0.000 | 0.000 | 0.000 | 0.10 | 0.164 | 0.0573 |
| hurricane_wind | 2.88% | 0.613 | 0.000 | 0.000 | 0.000 | 0.05 | 0.096 | 0.0278 |
| tornado | 0.35% | 0.575 | 0.000 | 0.000 | 0.000 | 0.05 | 0.000 | 0.0035 |

**Macro ROC-AUC (+3h): 0.608**

## Kalibracja (przyklad: Burza, +0h)

| Koszyk prawdop. | Sredni prog | Obserwowana czestosc | N |
|-----------------|-------------|----------------------|---|
| 0.0-0.2 | 0.030 | 0.028 | 5580 |
| 0.2-0.4 | 0.285 | 0.362 | 185 |
| 0.4-0.6 | 0.500 | 0.538 | 119 |
| 0.6-0.8 | 0.689 | 0.716 | 74 |
| 0.8-1.0 | 0.868 | 0.929 | 42 |

_Bliskie wartosci 'sredni prog' i 'obserwowana czestosc' = dobra kalibracja._
