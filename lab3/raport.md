# Raport z zadania 3
## Cel ćwiczenia
Celem ćwiczenia było zbudowanie krok po kroku aplikacji webowej **Simple Cars Detector** w bibliotece **Streamlit**. Aplikacja wczytuje zdjęcie lotnicze w formacie GeoTIFF, wykrywa na nim pojazdy modelem **YOLO**, zaznacza je na interaktywnym podglądzie i pozwala filtrować wyniki według pewności i koloru. Aplikację rozbudowywano w pięciu etapach:
1. pusta strona w Streamlit,
2. wczytywanie obrazów, w tym geoprzestrzennych (GeoTIFF),
3. model YOLO,
4. wykrywanie i zaznaczanie pojazdów,
5. filtrowanie po kolorze.

## Przebieg ćwiczenia

### Przygotowanie środowiska
Pracę wykonano w wirtualnym środowisku `.venv`. Zależności zapisano w pliku `requirements.txt` z dokładnymi wersjami: **streamlit 1.67.0**, **ultralytics 8.4.218**, **rasterio 1.5.2** i **plotly 7.1.0**. PyTorch (**torch 2.15.0**, **torchvision 0.29.2**) zainstalowano w wersji CPU z dodatkowego indeksu PyTorch, co znacznie zmniejsza rozmiar instalacji. W pliku `.gitignore` wykluczono z repozytorium środowisko, wagi modelu (`*.pt`) i katalog `data/` z danymi.

### Dane
Do testów wykorzystano dwa wycinki ortofotomapy tego samego fragmentu Opola: parkingu przy budynkach handlowo-usługowych (Rys. 1, Rys. 2). Oba pliki są w układzie **PL-1992 (EPSG:2180)** i różnią się tylko rozdzielczością:

| Plik | Rozmiar [px] | Rozmiar piksela | Pasma |
|---|---|---|---|
| `opole_25cm.tif` | 410 × 410 | 0,25 m | 3 × `uint8` (RGB) |
| `opole_10cm.tif` | 1024 × 1024 | 0,10 m | 3 × `uint8` (RGB) |

![Ortofotomapa 25 cm](images/01_opole_25cm.png)
*Rys. 1. Obraz `opole_25cm.tif` (piksel 0,25 m).*

![Ortofotomapa 10 cm](images/02_opole_10cm.png)
*Rys. 2. Obraz `opole_10cm.tif` (piksel 0,10 m).*

### Etap 1. Strona w Streamlit
Utworzono plik `app.py` z tytułem strony i krótką instrukcją. Wywołanie `st.set_page_config(layout="wide")` ustawia tytuł karty, ikonę i układ na pełną szerokość okna. Aplikację uruchamia się poleceniem `streamlit run app.py`, a strona otwiera się pod adresem `http://localhost:8501`.

Najważniejsza cecha Streamlit, która wpływa na budowę całej aplikacji: **przy każdej interakcji użytkownika** (kliknięcie, przesunięcie suwaka, wgranie pliku) **cały skrypt wykonuje się od nowa**. Dlatego wyniki trzeba przechowywać w `st.session_state`, a kosztowne operacje buforować dekoratorami `@st.cache_data` i `@st.cache_resource`.

### Etap 2. Wczytywanie obrazów
Zwykły obraz PNG lub JPG to tylko siatka pikseli, bez informacji o położeniu na Ziemi. GeoTIFF zawiera dodatkowo układ współrzędnych (CRS), transformację afiniczną (`transform`), rozmiar piksela w terenie (`res`) i dowolną liczbę pasm.

Plik z `st.file_uploader` jest w pamięci, dlatego otwierany jest przez `rasterio.io.MemoryFile`, bez zapisu na dysk. Funkcja `read_geotiff`:
- czyta maksymalnie trzy pierwsze pasma (rasterio numeruje pasma od 1),
- zmienia kolejność osi z (pasma, wysokość, szerokość) na (wysokość, szerokość, pasma) przez `transpose(1, 2, 0)`,
- powiela obraz jednopasmowy do trzech kanałów, aby dalsza część programu zawsze dostawała RGB,
- rozciąga dane w typie innym niż `uint8` (np. 16-bitowe) do zakresu 0–255 na podstawie 2. i 98. percentyla (funkcja `to_uint8`),
- zwraca metadane: rozmiar, liczbę pasm, typ danych, CRS, rozmiar piksela i `transform`.

Funkcja jest buforowana przez `@st.cache_data`, więc plik nie jest dekodowany ponownie przy każdym kliknięciu. Metadane wyświetlane są w panelu bocznym (`with st.sidebar`).

**Pytanie z kroku 2.2:** jaki obszar obejmuje obraz i ile pikseli ma samochód? Obraz `opole_10cm.tif` ma 1024 px boku przy pikselu 0,1 m, więc obejmuje **102,4 × 102,4 m**. Samochód osobowy o długości ok. 4,5 m ma na nim ok. **45 px**, a na obrazie `opole_25cm.tif` tylko ok. **18 px**. Dla obrazu z instrukcji (8000 px, piksel 0,1 m) byłoby to 800 × 800 m.

**Zadanie z etapu 2:** do panelu bocznego dopisano współrzędne narożników obrazu w układzie mapy. Lewy górny narożnik to `transform * (0, 0)`, a prawy dolny `transform * (width, height)`. Dla `opole_10cm.tif`:
- lewy górny narożnik: x = 420 981,00, y = 312 999,40,
- prawy dolny narożnik: x = 421 083,40, y = 312 897,00.

Różnica współrzędnych wynosi 102,4 m w obu kierunkach, co zgadza się z wyliczonym zasięgiem obrazu. Współrzędna `y` maleje w dół obrazu, bo numery wierszy rosną w dół, a współrzędne północne w górę.

Do podglądu zamiast `st.image` użyto wykresu **Plotly**, który pozwala przybliżać obraz kółkiem myszy i przesuwać go przeciąganiem. Duże obrazy przed wyświetleniem są zmniejszane do maks. **3000 px** i wysyłane do przeglądarki jako JPEG zakodowany w base64 (funkcja `image_source`). Parametry `dx`, `dy` rozciągają zmniejszoną kopię tak, aby osie wykresu pozostały w pikselach oryginalnego obrazu. Oś Y jest odwrócona (wiersz 0 na górze), a `scaleanchor="x"` blokuje proporcje obrazu.

### Etap 3. Model YOLO
Wybrano model **YOLO11n-OBB** z biblioteki Ultralytics:
- **YOLO** (*You Only Look Once*) zwraca wszystkie wykryte obiekty w jednym przejściu sieci,
- **n** (*nano*) to najmniejsza i najszybsza wersja, działająca także na CPU,
- **OBB** (*oriented bounding box*) oznacza obrócone prostokąty, które dobrze przylegają do samochodów stojących pod różnymi kątami,
- model trenowano na zbiorze **DOTA** (zdjęcia lotnicze i satelitarne). Ma 15 klas, m.in. `plane`, `ship`, `storage tank`, `bridge`, `roundabout`. W aplikacji wykorzystano dwie: `small vehicle` i `large vehicle`.

Model ładowany jest funkcją z dekoratorem `@st.cache_resource`. W przeciwieństwie do `cache_data`, który zwraca kopię danych, `cache_resource` przechowuje jedną instancję obiektu na cały czas działania aplikacji. Działanie modelu sprawdzono w skrypcie `test.py`, który wypisuje listę klas (`model.names`), liczbę wykrytych obiektów, narożniki pierwszej ramki (`result.obb.xyxyxyxy`) i klasy pięciu pierwszych detekcji.

Model oczekuje obrazu w kolejności kanałów BGR (jak OpenCV), dlatego kanały odwracane są przez `image[..., ::-1].copy()`. Wywołanie `.copy()` tworzy ciągłą w pamięci kopię tablicy.

**Obserwacja z kroku 3.4:** predykcja na całym obrazie naraz (domyślny `imgsz=640`, próg 0,25) dała:
- `opole_10cm.tif`: **147 obiektów** (144 `small vehicle`, 3 `large vehicle`),
- `opole_25cm.tif`: **0 obiektów**.

Na obrazie 10 cm efekt opisany w instrukcji (dla obrazu 8000 px tylko ok. 50 obiektów) nie wystąpił. Obraz 1024 px jest zmniejszany do 640 px tylko 1,6-krotnie, więc samochód ma nadal ok. 28 px długości i model go rozpoznaje. Dla obrazu 8000 px zmniejszenie byłoby ok. 12,5-krotne i samochód zmieniłby się w plamkę o długości kilku pikseli. Tak samo wyjaśnia się wynik dla obrazu 25 cm: samochód o długości ok. 18 px jest dla modelu za mały, nawet bez zmniejszania (Rys. 3).

![Detekcja na obrazie 25 cm](images/03_detekcja_25cm.png)
*Rys. 3. Wynik detekcji dla `opole_25cm.tif` przy najniższym progu 0,1: tylko dwie słabe detekcje.*

### Etap 4. Wykrywanie i zaznaczanie pojazdów

#### Kafelki
Aby model widział obraz w natywnej rozdzielczości, obraz dzielony jest na kafelki **1024 × 1024 px** z zakładką **128 px** (funkcja `tiles`). Kolejne kafelki przesunięte są o 896 px. Dla obrazu 8000 × 8000 px powstaje 9 × 9 = 81 kafelków.

Dla każdego kafelka funkcja `detect_tile` wywołuje `predict` z parametrami:
- `imgsz=1024`: kafelek trafia do modelu bez zmniejszania,
- `conf=0.1`: zbierane są także słabe detekcje, a właściwy próg ustawia użytkownik suwakiem, bez ponownego uruchamiania modelu,
- `agnostic_nms=True`: tłumienie niemaksymalne niezależne od klasy, aby jeden samochód nie wrócił jednocześnie jako `small vehicle` i `large vehicle`.

Samochód w pasie zakładki widzą dwa sąsiednie kafelki. Zachowywany jest tylko w tym, w którego wewnętrznej części (bez 64 px od brzegu) leży środek ramki. Narożniki ramek przesuwane są o położenie kafelka (`corners + (col, row)`), aby były wyrażone w pikselach całego obrazu.

Oba obrazy testowe mieszczą się w jednym kafelku, dlatego podział na kafelki sprawdzono dodatkowo na mozaice 2 × 2 złożonej z obrazu `opole_10cm.tif` (2048 × 2048 px, 9 kafelków). Ramki pokryły cały obraz, a żaden pojazd leżący na granicy kafelków nie został policzony dwa razy.

#### Interfejs i `st.session_state`
Po kliknięciu **Wykrywaj** aplikacja przetwarza kolejne kafelki, a pasek `st.progress` pokazuje numer kafelka i liczbę dotąd wykrytych pojazdów. Wyniki zapisywane są w `st.session_state`, więc przesunięcie suwaka nie uruchamia modelu ponownie. Wgranie nowego pliku (zmiana `uploaded.file_id`) czyści stare wyniki.

Wszystkie ramki rysowane są w Plotly jako jedna seria `go.Scatter`: każda ramka to zamknięta łamana z 4 narożników, a kolejne ramki rozdziela wartość `None`. Dzięki temu nawet tysiące ramek rysują się szybko. Druga seria to niewidoczne punkty w środkach ramek, które po najechaniu myszą pokazują klasę i pewność.

#### Tabela wyników ze współrzędnymi mapy
Dla każdego pojazdu tabela zawiera klasę, pewność, położenie środka ramki w pikselach (`kolumna`, `wiersz`) oraz współrzędne `x`, `y` w układzie mapy. Współrzędne liczone są przez przemnożenie położenia piksela przez transformację afiniczną: `transform * (kolumna, wiersz)`. Przed przeliczeniem narożniki zamieniane są na `float64`, bo `float32` z modelu ma ok. 7 cyfr znaczących, a współrzędne PL-1992 mają 6 cyfr przed przecinkiem.

Przykładowe wiersze dla `opole_10cm.tif` (próg 0,25):

| klasa | pewność | kolor | kolumna | wiersz | x [m] | y [m] |
|---|---|---|---|---|---|---|
| small vehicle | 0,85 | `#fafefd` | 759 | 54 | 421056,88 | 312994,00 |
| small vehicle | 0,84 | `#dbdce1` | 704 | 766 | 421051,36 | 312922,84 |
| small vehicle | 0,84 | `#f3f5f6` | 917 | 958 | 421072,72 | 312903,61 |
| small vehicle | 0,83 | `#b3c2cb` | 769 | 645 | 421057,94 | 312934,89 |

#### Wynik detekcji
Przy domyślnym progu 0,25 na obrazie `opole_10cm.tif` wykryto **145 pojazdów** (142 `small vehicle` i 3 `large vehicle`) (Rys. 4). Na obrazie `opole_25cm.tif` nie wykryto żadnego. Liczba pojazdów zależnie od progu pewności:

| Próg pewności | `opole_25cm.tif` | `opole_10cm.tif` | w tym `large vehicle` (10 cm) |
|---|---|---|---|
| 0,10 | 2 | 151 | 5 |
| 0,25 (domyślny) | 0 | 145 | 3 |
| 0,50 | 0 | 138 | 3 |
| 0,75 | 0 | 104 | 0 |

![Detekcja na obrazie 10 cm](images/04_detekcja_10cm.png)
*Rys. 4. Pojazdy wykryte na `opole_10cm.tif` przy progu pewności 0,25 (145 ramek).*

#### Zadanie 4a. Próg pewności a fałszywe wykrycia
Rozkład pewności jest wyraźnie dwumodalny: 121 ze 151 detekcji ma pewność 0,7–0,9, a tylko 13 poniżej 0,5. Detekcje o pewności poniżej 0,5 obejrzano w przybliżeniu (Rys. 5, Rys. 6):
- **poniżej ok. 0,25 pojawiają się fałszywe wykrycia**: podłużna konstrukcja na parkingu rozpoznana jako `large vehicle` (0,20), cień drzewa obok białego samochodu (0,20) i druga, przesunięta ramka na już wykrytym ciemnym aucie (0,14),
- **w zakresie 0,25–0,5 prawie wszystkie wykrycia to prawdziwe samochody**, ale trudne dla modelu: ciemne auta w cieniu budynków, czerwony samochód i auta przycięte krawędzią obrazu. Wyjątkiem jest jedna przesunięta, podwójna ramka na ciemnym aucie (0,41),
- **powyżej ok. 0,5 zaczynają znikać prawdziwe samochody**. Między progami 0,5 i 0,75 ubywa 34 pojazdów, w tym wszystkie `large vehicle`.

Domyślny próg 0,25 jest więc dobrym kompromisem: odrzuca fałszywe wykrycia, a zachowuje prawie wszystkie samochody.

![Detekcje o niskiej pewności](images/05_niska_pewnosc.png)
*Rys. 5. Wszystkie detekcje przy progu 0,1. Kolor ramki: żółty ≥ 0,5, pomarańczowy 0,25–0,5, czerwony < 0,25. Liczby to pewność detekcji poniżej 0,5.*

![Zbliżenia detekcji o niskiej pewności](images/06_niska_pewnosc_zblizenia.png)
*Rys. 6. Zbliżenia 13 detekcji o pewności poniżej 0,5 (czerwona ramka) uporządkowane od najniższej pewności.*

#### Zadanie 4b. Działanie bez zakładki (`OVERLAP = 0`)
Obraz `opole_10cm.tif` mieści się w jednym kafelku 1024 px, więc nie ma na nim granic kafelków. Na potrzeby tego zadania zmniejszono kafelek do `TILE = 512` (model dalej widzi obraz bez skalowania) i porównano oba warianty zakładki:

| Wariant | Kafelki | Pojazdy (próg 0,25) | Pary zdublowanych ramek |
|---|---|---|---|
| `OVERLAP = 0` | 4 | 152 | 7 |
| `OVERLAP = 128` | 9 | 144 | 1 |

Bez zakładki samochody leżące na granicy kafelków są przecięte na dwie części. Model wykrywa wtedy osobno każdą połówkę, więc jeden samochód dostaje dwie krótsze ramki i jest liczony podwójnie. Część aut przy granicy dostaje tylko jedną, zbyt małą ramkę (Rys. 7). Z tego powodu wariant bez zakładki daje więcej detekcji (152 zamiast 144), choć samochodów jest tyle samo. Z zakładką 128 px każdy samochód mieści się w całości w jednym kafelku i ma jedną poprawną ramkę. Pozostała jedna para to podwójna ramka na ciemnym aucie, niezwiązana z granicą kafelków.

![Porównanie OVERLAP 0 i 128](images/07_overlap.png)
*Rys. 7. Fragment obrazu przy granicy kafelków (linia przerywana, x = 512 px) dla `TILE = 512`: bez zakładki (z lewej) i z zakładką 128 px (z prawej).*

### Etap 5. Filtrowanie po kolorze
Kolor pojazdu wyznaczany jest jako średnia RGB z kwadratu **5 × 5 px** w środku ramki, czyli zwykle z dachu samochodu (funkcja `centre_color`). Uśrednienie zmniejsza wpływ szumu i odblasków. Kolor odczytywany jest z kafelka, więc używane są współrzędne środka względem kafelka, jeszcze przed dodaniem `(col, row)`. Podobieństwo kolorów mierzone jest odległością euklidesową w przestrzeni RGB (`color_distance`): 0 to identyczny kolor, a największa możliwa odległość (czarny–biały) wynosi √(3 · 255²) ≈ 441.

W interfejsie dodano pole wyboru **Filtruj po kolorze**, wybór koloru wzorcowego (`st.color_picker`) i suwak tolerancji (10–200). Filtry działają łańcuchowo: najpierw próg pewności, potem kolor. Wykres, licznik i tabela korzystają z tej samej listy pojazdów. Tabela wyników zawiera dodatkowo kolor w zapisie `#rrggbb`, jego składowe R, G, B i kolumnę `próbka`, w której tło i tekst mają kolor pojazdu (`DataFrame.style.map`).

**Sprawdzenie z kroku 5.4:** liczba pojazdów, które przechodzą przez filtr koloru dla `opole_10cm.tif` (próg pewności 0,25, łącznie 145 pojazdów):

| Kolor wzorcowy | tolerancja 60 | 100 | 150 | 200 |
|---|---|---|---|---|
| biały `#ffffff` | 51 | 56 | 66 | 74 |
| czarny `#000000` | 0 | 6 | 38 | 52 |
| czerwony `#ff0000` | 0 | 0 | 4 | 10 |

Przy domyślnej tolerancji 60 filtr znajduje tylko białe samochody (Rys. 8). Czarne i czerwone pojawiają się dopiero przy dużej tolerancji, ponieważ zmierzony kolor dachu znacznie różni się od wzorca:
- **czarne auta** mają zmierzony kolor ok. (50, 65, 80), czyli ciemnoszaroniebieski, bo lakier odbija niebo. Odległość od czystej czerni wynosi ok. 115,
- **czerwone auta** mają zmierzony kolor ok. (120–230, 65–110, 75–110), czyli przyciemnioną, nienasyconą czerwień. Odległość od `#ff0000` przekracza 100.

Przy tolerancji 150–200 filtr „czarny” zaczyna obejmować też auta granatowe i ciemnoszare, a filtr „czerwony” auta brązowe i bordowe.

![Filtr koloru białego](images/08_filtr_bialy.png)
*Rys. 8. Pojazdy o kolorze w odległości ≤ 60 od bieli (51 z 145).*

## Zadania dodatkowe
Wszystkie zadania dodatkowe zrealizowano w `app.py`. Wyniki podano dla obrazu `opole_10cm.tif` przy progu pewności 0,25 (145 pojazdów).

### 1. Eksport wyników do CSV
Pod tabelą dodano przycisk **Pobierz CSV** (`st.download_button`), który zapisuje aktualnie wyświetlaną tabelę jako `pojazdy.csv` (`table.to_csv(index=False)`). Plik uwzględnia oba filtry, czyli próg pewności i kolor. Przykładowy wynik zapisano w `wyniki/pojazdy.csv`.

### 2. Eksport do GIS (GeoJSON)
Drugi przycisk, **Pobierz GeoJSON (QGIS)**, zapisuje pojazdy jako warstwę punktową `pojazdy.geojson`. Plik buduje funkcja `results_geojson` przy użyciu samego modułu `json`, bez dodatkowych bibliotek:
- każdy pojazd to obiekt `Feature` z geometrią `Point` w środku ramki,
- atrybuty to kolumny tabeli: klasa, pewność, kolor, R, G, B, kolumna i wiersz,
- współrzędne zapisane są w układzie rastra (EPSG:2180), a nie w WGS 84.

Standard GeoJSON zakłada układ WGS 84, dlatego układ pliku zapisano w polu `crs` (`urn:ogc:def:crs:EPSG::2180`). To pole odczytują GDAL i QGIS, więc punkty trafiają we właściwe miejsce bez ręcznego wybierania układu. Przykładowy plik zapisano w `wyniki/pojazdy.geojson`.

Poprawność współrzędnych sprawdzono, nakładając punkty z pliku na ortofotomapę w układzie EPSG:2180 (Rys. 9). Wszystkie 145 punktów leży na samochodach.

![Punkty z GeoJSON na tle ortofotomapy](images/09_geojson_punkty.png)
*Rys. 9. Pojazdy z pliku `pojazdy.geojson` na tle ortofotomapy, osie we współrzędnych EPSG:2180.*

### 3. Lepsza miara koloru: CIELAB
Odległość w RGB nie odpowiada temu, jak człowiek postrzega różnice kolorów. Dodano więc drugą miarę: różnicę kolorów **ΔE (CIE76)**, czyli odległość euklidesową w przestrzeni **CIELAB**. Polecenie sugerowało bibliotekę scikit-image, ale przeliczenie RGB → CIELAB napisano w NumPy (funkcja `rgb_to_lab`), aby nie dodawać zależności:
1. usunięcie korekcji gamma sRGB (przejście do wartości liniowych),
2. przeliczenie do przestrzeni XYZ macierzą sRGB i normalizacja względem bieli D65,
3. przeliczenie XYZ → L\*a\*b\*.

Funkcję sprawdzono na kolorach wzorcowych: biel daje (100, 0, 0), czerwień `#ff0000` daje (53,24; 80,09; 67,20), a ΔE między czernią i bielą wynosi 100. W interfejsie dodano przełącznik **Miara różnicy** (RGB lub CIELAB). Dla CIELAB suwak tolerancji ma zakres 5–100, domyślnie 25.

Dla czystych kolorów wzorcowych liczba pojazdów, które przechodzą przez filtr:

| Kolor wzorcowy | RGB 60 | RGB 100 | RGB 150 | ΔE 15 | ΔE 25 | ΔE 35 | ΔE 50 |
|---|---|---|---|---|---|---|---|
| biały `#ffffff` | 51 | 56 | 66 | 53 | 62 | 67 | 81 |
| czarny `#000000` | 0 | 6 | 38 | 0 | 4 | 35 | 51 |
| czerwony `#ff0000` | 0 | 0 | 4 | 0 | 0 | 0 | 2 |

Dla czystej czerwieni nie pomaga żadna miara. Czerwone samochody na zdjęciu mają kolor ok. L\* = 36–61, a\* = 22–52, czyli są ciemniejsze i znacznie mniej nasycone niż `#ff0000` (a\* = 80). Ich odległość od czystej czerwieni wynosi ΔE 48–87.

Różnicę między miarami widać dopiero przy realistycznym kolorze wzorcowym. Za wzorzec przyjęto medianę kolorów 10 czerwonych samochodów z obrazu: `#a55253`, czyli (165, 82, 83).

| Miara i tolerancja | Wybrane pojazdy | w tym czerwone | inne |
|---|---|---|---|
| RGB 60 | 9 | 9 | 0 |
| RGB 80 | 15 | 10 | 5 |
| RGB 100 | 30 | 10 | 20 |
| ΔE 25 | 9 | 9 | 0 |
| ΔE 30 | 10 | 10 | 0 |
| ΔE 40 | 11 | 10 | 1 |

W RGB nie da się dobrać tolerancji, która wybiera wszystkie czerwone auta i tylko je. Przy tolerancji 80 do wyniku dochodzi 5 aut szarych i srebrnych, np. (100, 107, 115). Szary kolor jest w RGB tak samo daleko od wzorca jak ciemniejsze czerwone auta. W CIELAB przy ΔE 30 filtr wybiera dokładnie 10 czerwonych samochodów (Rys. 10). CIELAB oddziela barwę (a\*, b\*) od jasności (L\*), więc auta szare, o a\* bliskim zera, są w niej daleko od czerwieni, nawet gdy mają podobną jasność.

![Filtr czerwieni w RGB i CIELAB](images/10_filtr_czerwony_rgb_lab.png)
*Rys. 10. Filtr koloru `#a55253`: RGB z tolerancją 80 (z lewej, 15 pojazdów, w tym szare auta) i CIELAB z ΔE ≤ 30 (z prawej, 10 czerwonych pojazdów).*

### 4. Odporność na odblaski: mediana
Funkcja `centre_color` dostała parametr `stat`. Przy detekcji zapisywane są teraz dwa kolory każdego pojazdu: średnia (`color`) i mediana (`color_median`) z kwadratu 5 × 5 px. W interfejsie przełącznik **Kolor pojazdu** wybiera, który z nich używać w filtrze i w tabeli.

Porównanie obu kolorów dla 145 pojazdów:
- dla połowy pojazdów różnica jest mniejsza niż 2,2 (w skali RGB 0–441), czyli praktycznie niewidoczna,
- dla 29 pojazdów różnica przekracza 10, a dla 13 przekracza 20,
- największe różnice (do 48) mają białe i srebrne auta. Na przykład średnia (193, 204, 214) i mediana (221, 231, 243). Kilka ciemnych pikseli (krawędź szyby, szyberdach, bagażnik dachowy) zaniża średnią, a mediana je pomija.

Wpływ na filtrowanie:

| Filtr | średnia | mediana |
|---|---|---|
| biały, RGB 60 | 51 | 53 |
| biały, RGB 150 | 66 | 68 |
| czarny, RGB 200 | 52 | 53 |
| czerwony, RGB 150 | 4 | 5 |
| biały, ΔE 25 | 62 | 62 |
| biały, ΔE 15 | 53 | 55 |

Mediana zmienia wynik tylko nieznacznie: o 0–2 pojazdy. Najbardziej pomaga białym autom, których kolor przestaje być zaniżany przez ciemne elementy dachu. Przy kwadracie 5 × 5 px odblaski i ciemne detale zajmują zwykle tylko kilka pikseli, więc średnia też daje rozsądny wynik.

### 5. Statystyki w panelu bocznym
W panelu bocznym, w sekcji **Statystyki**, dodano:
- liczbę pojazdów każdej klasy po zastosowaniu filtrów (dla progu 0,25: 142 `small vehicle` i 3 `large vehicle`),
- histogram pewności wszystkich wykryć (przedziały co 0,05) z czerwoną linią przerywaną w miejscu aktualnego progu.

Histogram od razu pokazuje opisany w zadaniu 4a dwumodalny rozkład pewności: większość wykryć ma pewność 0,7–0,9, a w okolicy progu jest tylko kilka. Widać więc, ile wykryć odetnie zmiana progu.

### 6. Gęstość parkowania
Powierzchnia obrazu liczona jest z rozmiaru i rozdzielczości piksela:

$$
P = (\text{szerokość} \cdot res_x) \cdot (\text{wysokość} \cdot res_y) = (1024 \cdot 0{,}1\ \text{m}) \cdot (1024 \cdot 0{,}1\ \text{m}) = 10\,485{,}76\ \text{m}^2 \approx 1{,}049\ \text{ha}
$$

Gęstość to liczba wyświetlanych pojazdów podzielona przez powierzchnię w hektarach. Dla progu 0,25 wynosi **138 pojazdów/ha**, czyli jeden pojazd na ok. 72 m² obrazu. Wynik dotyczy całego obrazu razem z budynkami, drogami i trawnikami, więc na samych parkingach gęstość jest znacznie wyższa. Gęstość liczona jest tylko dla układów odwzorowanych (`crs.is_projected`), w których rozmiar piksela jest w metrach. W układzie geograficznym (np. EPSG:4326) piksel ma wymiary w stopniach i taka powierzchnia nie miałaby sensu.

## Wyniki i wnioski
Zbudowano działającą aplikację Streamlit, która dla wgranego pliku GeoTIFF wykrywa pojazdy, rysuje obrócone ramki na interaktywnym podglądzie i podaje położenie każdego pojazdu w pikselach i w układzie mapy. Na ortofotomapie 10 cm aplikacja wykryła **145 pojazdów** przy progu 0,25.

Najważniejsze wnioski z ćwiczenia:
- **Rozdzielczość jest kluczowa.** Ten sam model na tym samym obszarze wykrył 145 pojazdów przy pikselu 0,10 m i żadnego przy pikselu 0,25 m. Model potrzebuje samochodu o długości kilkudziesięciu pikseli, dlatego obrazu nie wolno zmniejszać przed detekcją, a standardowe ortofotomapy 25 cm nie wystarczają.
- **Kafelkowanie z zakładką** pozwala analizować dowolnie duże obrazy w natywnej rozdzielczości modelu. Bez zakładki samochody na granicach kafelków są przecinane i liczone podwójnie.
- **Próg pewności 0,25** odrzuca fałszywe wykrycia (cienie, elementy konstrukcji), a zachowuje prawie wszystkie samochody. Wyższe progi usuwają przede wszystkim ciemne auta w cieniu.
- **Model działania Streamlit wymusza inny styl programowania:** skrypt wykonuje się od nowa przy każdej interakcji, więc wyniki trzeba trzymać w `st.session_state`, a model i dane buforować (`cache_resource`, `cache_data`).
- **Georeferencja** pozwala zamienić położenie ramki w pikselach na współrzędne PL-1992 jednym mnożeniem przez `transform`. Wynik detekcji staje się warstwą punktową, którą można dalej analizować w GIS.
- **Kolor z dachu jest tylko przybliżeniem.** Odbicie nieba, cienie i kompresja obrazu zmieniają zmierzony kolor. Filtr dobrze działa dla aut białych, a dla czarnych i kolorowych wymaga realistycznego koloru wzorcowego. Porównywanie kolorów w CIELAB (ΔE) oddziela auta kolorowe od szarych znacznie lepiej niż odległość w RGB, a mediana zamiast średniej tylko nieznacznie poprawia wynik.
- **Wynik detekcji można przenieść do GIS.** Eksport do CSV i GeoJSON w układzie EPSG:2180 pozwala analizować pojazdy dalej, np. w QGIS, lub liczyć wskaźniki takie jak gęstość parkowania (138 pojazdów/ha).
