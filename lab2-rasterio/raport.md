# Analiza danych rastrowych – obliczanie wskaźnika NDVI z wykorzystaniem biblioteki Rasterio Pythona

## Przygotowanie środowiska i danych

Celem ćwiczenia było obliczenie wskaźnika NDVI dla Opola i okolic, klasyfikacja pikseli według wartości wskaźnika oraz wyznaczenie statystyk strefowych dla dzielnic miasta.

W katalogu projektu utworzono środowisko wirtualne i zainstalowano zależności:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

W katalogu `data` umieszczono pliki:

- `S2_L2A_2026-10-06_B04.tiff` – pasmo czerwone (Red, 665 nm),
- `S2_L2A_2026-10-06_B08.tiff` – pasmo bliskiej podczerwieni (NIR, 842 nm),
- `opole-districts.geojson` – granice dzielnic Opola.

Wykorzystano biblioteki Rasterio, NumPy, GeoPandas, Shapely i Matplotlib.

## 1. Raster i GeoTIFF

Raster stanowi macierz pikseli wraz z informacją o ich położeniu przestrzennym. Format GeoTIFF przechowuje wartości pikseli oraz metadane, w tym układ współrzędnych (CRS), transformację afiniczną i wartość oznaczającą brak danych (`nodata`).

Do oceny roślinności wykorzystano wskaźnik NDVI (Normalized Difference Vegetation Index). Zdrowa roślinność silnie odbija bliską podczerwień i pochłania światło czerwone, dlatego zwykle charakteryzuje się wysokimi wartościami NDVI.

## 2. Otwarcie plików i odczyt metadanych

Oba pliki otwarto za pomocą `rasterio.open()` w bloku `with`, zapewniającym automatyczne zamknięcie zasobów. Dla każdego pasma odczytano profil, zasięg, rozdzielczość i transformację:

```python
with rasterio.open(B04_PATH) as red_src, rasterio.open(B08_PATH) as nir_src:
    for src in (red_src, nir_src):
        print(src.profile)
        print(src.bounds, src.res, src.transform)
```

Powyżej przedstawiono skrócony fragment operacji wykonywanych w pętli programu. Samo otwarcie pliku pozwala odczytać metadane bez wczytywania całej macierzy pikseli.

Parametry wejściowe przedstawione w materiale dydaktycznym:

| Parametr | B04 i B08 |
|---|---|
| Format | GeoTIFF |
| Szerokość × wysokość | 2083 × 1717 pikseli |
| Liczba pasm | 1 |
| Typ danych | `float32` |
| CRS | EPSG:4326 |
| Rozdzielczość | około 0,00009° × 0,00009° |
| NoData | `None` |

## 3. Przeliczanie pikseli na współrzędne

Transformacja afiniczna określa zależność między indeksami macierzy a współrzędnymi przestrzennymi. Wybrano środkowy piksel pasma B04, wyznaczono współrzędne jego środka i wykonano transformację odwrotną:

```python
row, col = red_src.height // 2, red_src.width // 2
x, y = red_src.xy(row, col)
print('Pixel:', (row, col), 'Coordinates:', (x, y), 'Inverse:', red_src.index(x, y))
print('B04 pixel:', red_src.read(1, window=((row, row + 1), (col, col + 1))))
```

Funkcja `xy()` przelicza indeks wiersza i kolumny na współrzędne, a `index()` wykonuje operację odwrotną. Parametr `window` umożliwia odczyt jedynie wybranego fragmentu rastra. W tym przypadku odczytano pojedynczy piksel bez ponownego wczytywania całego pasma.

## 4. Odczyt pasm i statystyki opisowe

Dla każdego pasma odczytano macierz wartości i obliczono statystyki opisowe:

```python
band = np.ma.masked_invalid(src.read(1, masked=True).astype('float32'))
print('Min:', band.min(), 'Max:', band.max(), 'Mean:', band.mean(),
      'Median:', np.ma.median(band), 'Std:', band.std(),
      'Invalid:', np.ma.getmaskarray(band).sum())
```

Parametr `masked=True` pozwala uwzględnić maskę danych źródłowych, a `masked_invalid()` dodatkowo maskuje wartości NaN i nieskończone. Wyznaczono minimum, maksimum, średnią, medianę, odchylenie standardowe i liczbę zamaskowanych pikseli.

Oba pasma zwizualizowano w skali szarości za pomocą `imshow()`, wykorzystując zasięg rastra do określenia współrzędnych osi.

![Wizualizacja pasm B04 i B08](outputs/bands.png)

## 5. Sprowadzenie rastrów do wspólnej siatki w metrach

Sprawdzono zgodność układów współrzędnych, transformacji afinicznych i wymiarów rastrów:

```python
same_grid = (red_src.crs == nir_src.crs and red_src.transform == nir_src.transform
             and red_src.shape == nir_src.shape)
```

Pomimo zgodności siatek wejściowych konieczne było przejście z układu geograficznego EPSG:4326, wyrażonego w stopniach, do układu metrycznego EPSG:2180. Umożliwiło to szacowanie powierzchni na podstawie liczby pikseli.

```python
DST_CRS = 'EPSG:2180'
RESOLUTION = 10
```

Na podstawie zasięgu pasma czerwonego wyznaczono parametry siatki docelowej:

```python
dst_transform, width, height = calculate_default_transform(
    red_src.crs, DST_CRS, red_src.width, red_src.height,
    *red_src.bounds, resolution=RESOLUTION)
```

Następnie zdefiniowano funkcję pomocniczą przeprowadzającą reprojekcję dowolnego pasma:

```python
def warp(src):
    out = np.full((height, width), np.nan, dtype=np.float32)
    reproject(source=rasterio.band(src, 1), destination=out,
              src_transform=src.transform, src_crs=src.crs,
              dst_transform=dst_transform, dst_crs=DST_CRS,
              dst_nodata=np.nan, resampling=Resampling.bilinear)
    return np.ma.masked_invalid(out)

red, nir = warp(red_src), warp(nir_src)
```

Zastosowano interpolację biliniową, odpowiednią dla danych ciągłych. Oba pasma sprowadzono do identycznej siatki o rozdzielczości 10 × 10 m. Według materiału dydaktycznego wymiary docelowe wynoszą 1348 × 1736 pikseli (szerokość × wysokość). Powierzchnia pojedynczego piksela wynosi 100 m².

## 6. Obliczenie NDVI

Wskaźnik obliczono zgodnie ze wzorem:

$$
NDVI = \frac{NIR-Red}{NIR+Red} = \frac{B08-B04}{B08+B04}
$$

Przykładowo, dla wartości B04 = 0,062 i B08 = 0,2895 przedstawionych w materiale dydaktycznym otrzymuje się NDVI około 0,647.

```python
with np.errstate(divide='ignore', invalid='ignore'):
    ndvi = np.ma.masked_invalid((nir - red) / (nir + red))
valid = ndvi.compressed()
if not valid.size:
    raise ValueError('No valid NDVI pixels')
print('NDVI mean:', valid.mean(), 'Range:', (valid.min(), valid.max()))
```

Obliczenia wykonano elementowo za pomocą NumPy. Funkcja `np.errstate()` wycisza ostrzeżenia związane z dzieleniem przez zero i nieprawidłowymi operacjami, natomiast `masked_invalid()` maskuje nieprawidłowe wyniki. Metoda `compressed()` zwraca wyłącznie niezamaskowane wartości.

Przygotowano histogram złożony ze 100 przedziałów w zakresie od −1 do 1:

```python
ax.hist(valid, bins=100, range=(-1, 1))
```

![Histogram NDVI](outputs/ndvi_histogram.png)

Zasięg przestrzenny rastra wyznaczono funkcją `rasterio.transform.array_bounds()`. Do wizualizacji zastosowano własną ciągłą skalę kolorów `ndvi_cmap` oraz orientację `origin='upper'`, odpowiadającą kolejności wierszy rastra:

```python
image = ax.imshow(ndvi, cmap=ndvi_cmap, vmin=-1, vmax=1,
                  extent=extent, origin='upper')
fig.colorbar(image, ax=ax, label='NDVI')
```

![Mapa wskaźnika NDVI](outputs/ndvi_raster.png)

## 7. Klasyfikacja i obliczenie powierzchni

Piksele przypisano do czterech klas na podstawie progów 0,0; 0,2 oraz 0,5:

| Klasa | Przedział NDVI | Typowa interpretacja |
|---|---|---|
| 0 | NDVI < 0 | Woda |
| 1 | 0 ≤ NDVI < 0,2 | Zabudowa / goła gleba |
| 2 | 0,2 ≤ NDVI < 0,5 | Rzadka roślinność |
| 3 | NDVI ≥ 0,5 | Gęsta roślinność |

Klasy mają charakter orientacyjny i nie stanowią niezależnie zweryfikowanej klasyfikacji pokrycia terenu.

```python
classes = np.digitize(ndvi.filled(np.nan), bins=[0.0, 0.2, 0.5])
classes = np.ma.masked_where(np.ma.getmaskarray(ndvi), classes)
pixel_area = abs(dst_transform.a * dst_transform.e)
counts = np.bincount(classes.compressed(), minlength=4)
areas = counts * pixel_area / 10_000
```

Funkcja `np.digitize()` przypisuje numer klasy na podstawie progów, a `np.bincount()` zlicza piksele w każdej klasie. Przy obliczaniu powierzchni pominięto zamaskowane piksele. Powierzchnię w metrach kwadratowych przeliczono na hektary przez podzielenie przez 10 000. Udział procentowy obliczono jako `100 * count / counts.sum()`.

Wyniki zapisano w `ndvi_classes.csv`, a mapę klas przygotowano za pomocą `ListedColormap` i `BoundaryNorm`, przypisując odrębny kolor każdej klasie.

![Klasy NDVI](outputs/ndvi_classes.png)

## 8. Zapis wyniku do GeoTIFF

Przed analizą strefową zapisano raster NDVI na dysku, ponieważ kolejny etap odczytuje go z pliku. Skopiowano profil pasma B04 i zaktualizowano parametry:

```python
profile.update(driver='GTiff', height=height, width=width, count=1,
               crs=DST_CRS, transform=dst_transform, dtype='float32',
               nodata=np.nan, compress='deflate')
with rasterio.open(OUTPUT / 'ndvi.tif', 'w', **profile) as dst:
    dst.write(ndvi.filled(np.nan).astype('float32'), 1)
    dst.set_band_description(1, 'NDVI')
```

Zapisano jednopasmowy raster typu `float32` w układzie EPSG:2180, z bezstratną kompresją DEFLATE. Zamaskowane wartości zastąpiono NaN. Zachowano transformację afiniczną siatki docelowej.

## 9. Statystyki strefowe z GeoPandas

Wczytano granice dzielnic i przekształcono je do układu współrzędnych rastra. Zainicjalizowano kolumny przeznaczone na wyniki:

```python
with rasterio.open(OUTPUT / 'ndvi.tif') as src:
    zones = gpd.read_file(ZONES_PATH).to_crs(src.crs)
    raster_extent = box(*src.bounds)
    zones['coverage'] = 0.0
    for column in ('ndvi_mean', 'ndvi_min', 'ndvi_max'):
        zones[column] = np.nan
```

Dla każdej dzielnicy sprawdzono poprawność geometrii w zakresie jej obecności, niepustości, dodatniej powierzchni i przecięcia z zasięgiem rastra. Następnie wykonano maskowanie i obliczono statystyki:

```python
for i, zone in zones.iterrows():
    geom = zone.geometry
    if geom is None or geom.is_empty or geom.area <= 0 or not geom.intersects(raster_extent):
        continue
    try:
        clipped, _ = rasterio.mask.mask(src, [geom], crop=True, nodata=np.nan)
    except ValueError:
        continue
    values = clipped[np.isfinite(clipped)]
    zones.loc[i, 'coverage'] = values.size * pixel_area / geom.area
    if values.size:
        zones.loc[i, 'ndvi_mean'] = values.mean()
        zones.loc[i, 'ndvi_min'] = values.min()
        zones.loc[i, 'ndvi_max'] = values.max()
```

Funkcja `rasterio.mask.mask()` wyodrębnia piksele odpowiadające poligonowi. Parametr `crop=True` ogranicza rozmiar macierzy do otoczenia geometrii, a `np.isfinite()` odrzuca wartości nieokreślone i nieskończone.

Wyznaczono średnią, minimalną i maksymalną wartość NDVI oraz przybliżony stopień pokrycia dzielnicy poprawnymi danymi. Wartość `coverage` jest ilorazem powierzchni poprawnych pikseli i powierzchni poligonu; 1 odpowiada 100%. Ze względu na przybliżenie pikselowe wynik może nieznacznie przekroczyć 1. Dla stref bez poprawnych pikseli statystyki pozostają nieokreślone.

Statystyki zapisano do pliku CSV:

```python
zones.drop(columns='geometry').to_csv(OUTPUT / 'ndvi_stats.csv', index=False)
```

### Wyniki statystyk strefowych

W poniższej tabeli przedstawiono rzeczywiste wyniki zapisane w pliku [ndvi_stats.csv](outputs/ndvi_stats.csv). Pokrycie wyrażono w procentach, a wartości NDVI zaokrąglono do czterech miejsc po przecinku.

| Dzielnica | Pokrycie [%] | Średnie NDVI | Minimalne NDVI | Maksymalne NDVI |
|---|---:|---:|---:|---:|
| Armii Krajowej | 100.03 | 0.4512 | -0.0378 | 0.8591 |
| Bierkowice | 0.00 | — | — | — |
| Borki | 0.00 | — | — | — |
| Brzezie | 0.00 | — | — | — |
| Chabry | 100.02 | 0.3913 | -0.0482 | 0.9307 |
| Chmielowice | 0.00 | — | — | — |
| Czarnowąsy | 42.79 | 0.5067 | 0.0626 | 0.9013 |
| Gosławice | 100.01 | 0.4057 | -0.1810 | 0.9076 |
| Groszowice | 100.03 | 0.4644 | -0.5799 | 0.9134 |
| Grotowice | 84.86 | 0.5092 | -0.1066 | 0.8916 |
| Grudzice | 99.98 | 0.7171 | -0.4602 | 0.9089 |
| Kolonia Gosławicka | 99.99 | 0.4919 | -0.0556 | 0.8989 |
| Krzanowice | 100.02 | 0.4635 | 0.0163 | 0.8974 |
| Malina | 99.99 | 0.5393 | -0.5850 | 0.9011 |
| Malinka | 99.99 | 0.4135 | -0.0599 | 0.8706 |
| Nadodrze | 100.06 | 0.6612 | -0.0244 | 0.9084 |
| Nowa Wieś Królewska | 99.96 | 0.4250 | -0.5449 | 0.8980 |
| Półwieś | 16.12 | 0.5331 | 0.0087 | 0.9130 |
| Stare Miasto | 99.96 | 0.3618 | -0.1808 | 0.8683 |
| Szczepanowice - Wójtowa Wieś | 47.15 | 0.4360 | -0.0497 | 0.9014 |
| Sławice | 0.06 | 0.7967 | 0.5045 | 0.8566 |
| Winów | 99.95 | 0.4226 | 0.0107 | 0.9035 |
| Wrzoski | 0.00 | — | — | — |
| Wróblin | 78.84 | 0.4246 | -0.2097 | 0.9014 |
| Zakrzów | 99.98 | 0.4002 | -0.4649 | 0.8954 |
| Zaodrze | 39.59 | 0.5484 | 0.0132 | 0.8918 |
| Śródmieście | 100.04 | 0.3697 | -0.1075 | 0.8906 |
| Świerkle | 0.24 | 0.7738 | 0.5358 | 0.8571 |
| Żerkowice | 0.00 | — | — | — |

Wartości NDVI uzyskano dla 23 z 29 dzielnic. Dla pozostałych sześciu nie uzyskano prawidłowych pikseli, dlatego statystyki pozostawiono nieokreślone (—). Najwyższą średnią odnotowano w Sławicach (0,7967), jednak pokrycie wyniosło jedynie około 0,06%, co uniemożliwia uznanie wyniku za reprezentatywny dla całej dzielnicy. Wśród dzielnic o pokryciu co najmniej 99% najwyższą średnią uzyskano w Grudzicach (0,7171), a najniższą w Starym Mieście (0,3618).

W niektórych przypadkach pokrycie nieznacznie przekroczyło 100%. Wynika to z przybliżonego wyznaczania powierzchni na podstawie liczby pełnych pikseli i porównania jej z powierzchnią poligonu. Zachowano wartości źródłowe bez ograniczania ich do 100%.

### Wizualizacja statystyk strefowych

Na mapę NDVI nałożono poligony dzielnic posiadających obliczoną średnią. Geometrie ograniczono do prostokątnego zasięgu rastra, a następnie pokolorowano według `ndvi_mean` z zastosowaniem tej samej skali co raster:

```python
visible = zones[zones['ndvi_mean'].notna()].copy()
if not visible.empty:
    visible.geometry = visible.geometry.intersection(raster_extent)
    visible = visible[~visible.geometry.is_empty]
    visible.plot(column='ndvi_mean', ax=ax, cmap=ndvi_cmap,
                 vmin=-1, vmax=1, edgecolor='#333333', linewidth=1.0)
    partial = visible[visible['coverage'] < 0.99]
    if not partial.empty:
        partial.plot(ax=ax, facecolor='none', edgecolor='#777777',
                     hatch='//', linewidth=0.8)
```

Poligony o pokryciu poniżej 99% oznaczono kreskowaniem. Kreskowanie sygnalizuje niepełne pokrycie całej strefy, nie wyznacza dokładnego położenia brakujących pikseli.

Do etykiet wykorzystano kolumnę `name`, a w przypadku jej braku `zone_id` lub pierwszą kolumnę zbioru. Funkcją `representative_point()` wyznaczono punkt wewnątrz widocznego poligonu:

```python
for _, zone in visible.iterrows():
    point = zone.geometry.representative_point()
    ax.text(point.x, point.y,
            f"{zone[zone_name_column]}\n{zone['ndvi_mean']:.2f}",
            color='#222222', ha='center', va='center', fontsize=8,
            path_effects=[pe.withStroke(linewidth=2.5, foreground='white')])
```

Na etykietach umieszczono nazwę dzielnicy i średnią wartość NDVI zaokrągloną do dwóch miejsc po przecinku. Mapę zapisano jako `ndvi_zonal.png`.

![NDVI i średnie wartości w poligonach dzielnic](outputs/ndvi_zonal.png)


## Podsumowanie

Zaimplementowano procedurę przetwarzania danych satelitarnych obejmującą odczyt metadanych, analizę pasm, reprojekcję, obliczenie i klasyfikację NDVI, szacowanie powierzchni klas oraz analizę strefową. Połączenie danych rastrowych i wektorowych umożliwia porównanie przestrzennego zróżnicowania wskaźnika w granicach dzielnic Opola. Przygotowano również zapis wyników w formatach GeoTIFF, CSV i PNG.
