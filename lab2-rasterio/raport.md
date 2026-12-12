# NDVI w dzielnicach Opola

**Analiza danych przestrzennych — laboratorium 2**  
Sentinel-2 L2A, 6 października 2026 r.

## Cel i metoda

Celem ćwiczenia było obliczenie wskaźnika roślinności NDVI dla sceny Sentinel-2 i porównanie jego średniej wartości w dzielnicach Opola. Do wyznaczenia granic dzielnic wykorzystano poligony OpenStreetMap.

Oba pasma satelitarne, czerwień (B04) i bliską podczerwień (B08), przekształcono z EPSG:4326 do wspólnej siatki w układzie EPSG:2180. Przyjęto rozmiar piksela 10 × 10 m i zastosowano interpolację biliniową w bibliotece Rasterio. Dla każdego piksela obliczono wskaźnik według wzoru:

**NDVI = (B08 − B04) / (B08 + B04)**

Wynik zapisano jako jednopasmowy GeoTIFF. Pikselom o zerowym mianowniku przypisano wartość `NaN`. Granice dzielnic przekształcono w GeoPandas do układu współrzędnych rastra. Następnie dla każdego poligonu przecinającego scenę wycięto piksele za pomocą `rasterio.mask.mask` i obliczono średnią ze skończonych wartości NDVI.

## Mapa wynikowa

![Mapa NDVI w Opolu z granicami dzielnic, ich nazwami i średnimi wartościami wskaźnika](outputs/ndvi.png)

*Rys. 1. Kolor wypełnienia poligonu i liczba pod nazwą dzielnicy oznaczają średni NDVI dla części dzielnicy objętej pomiarem. Granice dzielnic © OpenStreetMap contributors.*

## Wyniki i interpretacja

Spośród 29 dzielnic w 23 wystąpiły piksele z poprawną wartością NDVI. W 17 dzielnicach pokrycie wyniosło co najmniej 50%. Pokrycie oszacowano, mnożąc liczbę poprawnych pikseli przez powierzchnię jednego piksela (100 m²) i dzieląc wynik przez powierzchnię całego poligonu.

**Tabela 1. Średni NDVI i pokrycie sceną dla wybranych dzielnic**

| Dzielnica | Pokrycie | Średni NDVI |
|:---|---:|---:|
| Sławice | 0,06% | 0,797 |
| Świerkle | 0,24% | 0,774 |
| Grudzice | 99,98% | 0,717 |
| Nadodrze | 100,06% | 0,661 |
| Malina | 99,99% | 0,539 |
| Grotowice | 84,86% | 0,509 |
| Śródmieście | 100,04% | 0,370 |
| Stare Miasto | 99,96% | 0,362 |

Oszacowania pokrycia nieznacznie przekraczające 100% wynikają z przybliżenia granic poligonu siatką pełnych pikseli.

Wśród dzielnic o pokryciu co najmniej 50% najwyższy średni NDVI miały **Grudzice (0,717)**, a najniższy **Stare Miasto (0,362)**. Różnica 0,355 wskazuje na silniejszy sygnał roślinności w Grudzicach w dniu rejestracji sceny.

Najwyższa średnia w całym zestawieniu przypadła Sławicom (0,797), lecz pomiar obejmował zaledwie 0,06% powierzchni dzielnicy. Podobnie w Świerklach średnia 0,774 opisuje jedynie 0,24% powierzchni. W obu przypadkach małe pokrycie ogranicza możliwość uogólnienia wyniku na całą dzielnicę.

Pełne wyniki obliczeń zawiera [tabela statystyk strefowych](outputs/ndvi_stats.csv) wygenerowana przez [skrypt analizy](main.py).

