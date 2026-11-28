# Raport ewaluacji modelu nowcastingu

Wersja modelu: **v1**  |  Zbior testowy: **6000** probek

## Horyzont +0h

| Kategoria | ROC-AUC | F1@0.5 | P@0.5 | R@0.5 | best_thr | F1@best | Brier |
|-----------|---------|--------|-------|-------|----------|---------|-------|
| heavy_rain | 0.913 | 0.584 | 0.826 | 0.452 | 0.30 | 0.639 | 0.0682 |
| hail | 0.978 | 0.783 | 0.853 | 0.723 | 0.35 | 0.790 | 0.0281 |
| thunderstorm | 0.951 | 0.730 | 0.834 | 0.649 | 0.40 | 0.744 | 0.0478 |
| hurricane_wind | 0.938 | 0.593 | 0.749 | 0.490 | 0.30 | 0.641 | 0.0429 |
| tornado | 0.982 | 0.721 | 0.805 | 0.653 | 0.40 | 0.735 | 0.0166 |

**Macro ROC-AUC (+0h): 0.952**

## Horyzont +1h

| Kategoria | ROC-AUC | F1@0.5 | P@0.5 | R@0.5 | best_thr | F1@best | Brier |
|-----------|---------|--------|-------|-------|----------|---------|-------|
| heavy_rain | 0.871 | 0.504 | 0.766 | 0.376 | 0.30 | 0.592 | 0.0925 |
| hail | 0.935 | 0.658 | 0.797 | 0.560 | 0.35 | 0.681 | 0.0475 |
| thunderstorm | 0.913 | 0.647 | 0.796 | 0.545 | 0.35 | 0.682 | 0.0664 |
| hurricane_wind | 0.866 | 0.455 | 0.710 | 0.334 | 0.25 | 0.549 | 0.0696 |
| tornado | 0.939 | 0.579 | 0.831 | 0.444 | 0.30 | 0.600 | 0.0296 |

**Macro ROC-AUC (+1h): 0.905**

## Kalibracja (przyklad: Burza, +0h)

| Koszyk prawdop. | Sredni prog | Obserwowana czestosc | N |
|-----------------|-------------|----------------------|---|
| 0.0-0.2 | 0.026 | 0.027 | 4947 |
| 0.2-0.4 | 0.286 | 0.284 | 342 |
| 0.4-0.6 | 0.490 | 0.532 | 186 |
| 0.6-0.8 | 0.696 | 0.698 | 169 |
| 0.8-1.0 | 0.943 | 0.955 | 356 |

_Bliskie wartosci 'sredni prog' i 'obserwowana czestosc' = dobra kalibracja._
