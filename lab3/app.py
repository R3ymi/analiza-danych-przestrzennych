import numpy as np
import streamlit as st
from rasterio.io import MemoryFile
from ultralytics import YOLO
import base64
import io
import plotly.graph_objects as go
from PIL import Image
import pandas as pd
import json

MODEL_FILE = "yolo11n-obb.pt" #trained on DOTA (aerial images), downloaded on first use
VEHICLE_CLASSES = {"small vehicle", "large vehicle"}

TILE = 1024 # the model sees the image in tiles of this size
OVERLAP = 128 # tiles overlap, so a car on a title edge is whole in one of them
MIN_CONF = 0.1 # detection keeps weak boxes too; the slider filters them afterwards

DISPLAY_MAX_PX = 3000
BOX_COLOR = "#ffe600"
PLOTLY_CONFIG = {"scrollZoom": True, "displaylogo": False}

COLOR_PATCH = 5 # side (px) of the square in the box centre whose mean colour describes the car

def centre_color(tile: np.ndarray, cx: float, cy:float, stat=np.mean) -> tuple[int,int,int]:
    """Mean (or median, with stat=np.median) RGB of a small square around (cx, cy): the car roof, i.e. its approximate colour."""
    half = COLOR_PATCH //2
    x,y = int(cx), int(cy)
    patch = tile[max(y-half, 0):y + half + 1, max(x-half, 0):x + half + 1]
    return tuple(int(v) for v in stat(patch.reshape(-1,3), axis=0).round())

def to_hex(color: tuple[int,int,int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*color)

def color_distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    """Euclidean distance in RGB: 0 = the same colour, about 441 = black vs white."""
    return float(np.linalg.norm(np.subtract(a,b)))

def rgb_to_lab(color: tuple[int, int, int]) -> np.ndarray:
    """sRGB (0-255) -> CIELAB (L*, a*, b*), D65 white point; the same formulas as skimage.color.rgb2lab."""
    c = np.asarray(color, dtype=float) / 255
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)  # undo the sRGB gamma -> linear light
    xyz = np.array([[0.412453, 0.357580, 0.180423],
                    [0.212671, 0.715160, 0.072169],
                    [0.019334, 0.119193, 0.950227]]) @ c
    xyz /= (0.95047, 1.0, 1.08883)  # relative to the D65 white
    f = np.where(xyz > (6 / 29) ** 3, np.cbrt(xyz), xyz / (3 * (6 / 29) ** 2) + 4 / 29)
    return np.array([116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])])

def delta_e(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    """CIE76 colour difference: Euclidean distance in CIELAB; about 2.3 = just noticeable, 100 = black vs white."""
    return float(np.linalg.norm(rgb_to_lab(a) - rgb_to_lab(b)))

@st.cache_resource
def load_model() -> YOLO:
    return YOLO(MODEL_FILE)

@st.cache_data
def read_geotiff(data: bytes) -> tuple[np.ndarray, dict]:
    """GeoTIFF bytes -> RGB image (H,W,3, uint8) + basic metadata."""
    with MemoryFile(data) as memfile, memfile.open() as src:
        bands = src.read(list(range(1, min(src.count,3) +1)))
        meta = {
            "width": src.width, "height": src.height, "count": src.count, "dtype": src.dtypes[0],
            "crs":src.crs.to_string() if src.crs else None, "res": src.res, "transform": src.transform,
            "projected": bool(src.crs and src.crs.is_projected),  # True: res is in metres, so areas make sense
        }
    if bands.shape[0] == 1: # single band -> grayscale shown as RGB
        bands = np.repeat(bands, 3, axis=0)
    return to_uint8(bands).transpose(1,2,0), meta

def to_uint8(bands: np.ndarray) -> np.array:
    """Stretch any data type to 0-255 (2-98 percentile), so e.g. 16-bit images are visible."""
    if bands.dtype == np.uint8:
        return bands
    low, high = np.nanpercentile(bands, (2,98))
    return (np.clip((bands-low)/max(high-low, 1e-9), 0, 1) * 255).astype(np.uint8)

def tiles(width:int, height: int) -> list[tuple[int,int]]:
    """Top-left corners (col, row) of overlapping tiles covering the whole image."""
    step = TILE-OVERLAP
    return [(col, row) for row in range(0, max(height-OVERLAP,1), step)
            for col in range(0, max(width-OVERLAP, 1), step)]

def detect_tile(image: np.ndarray, col: int, row: int) -> list[dict]:
    """Vehicles in one tile, with corners in pixels of the whole image."""
    tile = image[row:row + TILE, col:col + TILE]
    # The model expects BGR, agnostic_nms: one car must not come back as both "small" and "large vehicle".
    result = load_model().predict(tile[...,::-1].copy(), imgsz=TILE, conf=MIN_CONF, agnostic_nms=True, verbose=False)[0]
    boxes = []
    for corners, cls, score in zip(result.obb.xyxyxyxy.cpu().numpy(), result.obb.cls.tolist(), result.obb.conf.tolist()):
        label = result.names[int(cls)]
        cx, cy = corners.mean(axis = 0)
        # Overlapping tiles see the same car twice; keep it only in the tile whose inner part holds its centre (why british centre chat, why?).
        inner = (col == 0 or cx >= OVERLAP / 2) and (row == 0 or cy >= OVERLAP / 2) \
            and (col + TILE >= image.shape[1] or cx < TILE - OVERLAP / 2) \
            and (row + TILE >= image.shape[0] or cy < TILE - OVERLAP / 2)
        if label in VEHICLE_CLASSES and inner:
            box = {"label":label, "score":score, "corners":corners + (col, row)}
            box["color"] = centre_color(tile,cx,cy)
            box["color_median"] = centre_color(tile, cx, cy, np.median)  # median ignores a few glare pixels
            boxes.append(box)
    return boxes

@st.cache_data
def image_source(image: np.ndarray) -> tuple[str,float]:
    """Image as a JPEG data URI (shrunk to DISPLAY_MAX_PX) + how many original pixels one shown pixel covers."""
    picture = Image.fromarray(image)
    picture.thumbnail((DISPLAY_MAX_PX, DISPLAY_MAX_PX))
    buffer = io.BytesIO()
    picture.save(buffer, format="JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode(), image.shape[1] / picture.width

def interactive_view(image: np.ndarray, boxes = list[dict]) -> go.Figure:
    """Zoomable image (scroll wheel, drag to pan) with vehicle boxes; axes are pixels of the original image."""
    source, scale = image_source(image)
    # x0/y0: plotly places pixel centres at x0, x0+ dx, ...; box corners use pixel edges (0 = left edge).
    fig = go.Figure(go.Image(source=source, dx=scale, dy=scale, x0=scale /2, y0=scale/2, hoverinfo="skip"))
    xs, ys = [], [] 
    for box in boxes: #all boxes in one trace, separated by None, so even thousands draw fast
        corners = box["corners"]
        xs += [*corners[:, 0], corners[0,0], None]
        ys += [*corners[:, 1], corners[0,1], None]
    # go.Scatter(SVG), not Scattergl: the WebGL layer gets a wrong size over an image with locked aspect ratio.
    fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line={"color":BOX_COLOR, "width": 2}, hoverinfo="skip"))
    centres = np.array([box["corners"].mean(axis=0) for box in boxes]).reshape(-1,2)
    fig.add_trace(go.Scatter( #invisible points in box centres, only for the hover label
        #plain lists: numpy arrays get a binary encoding that older plotly.js bundled in Streamlit may not read
        x=centres[:, 0].tolist(), y=centres[:,1].tolist(), mode="markers", marker={"size":10, "opacity":0},
        customdata=[[box["label"], box["score"]] for box in boxes],
        hovertemplate="%{customdata[0]}<br>pewność: %{customdata[1]:.2f}<extra></extra>",
    ))
    fig.update_layout(height=750, margin={"l":0,"r":0,"t":0,"b":0}, dragmode="pan", showlegend=False)
    fig.update_xaxes(visible=False, range=[0, image.shape[1]])
    fig.update_yaxes(visible=False, range=[image.shape[0],0], scaleanchor="x") #rows graph downwards
    
    return fig

def results_table(boxes: list[dict], transform, color_key: str = "color") -> pd.DataFrame:
    """One row per vehicle: class, confidence, colour, centre in pixels and in map coordinates."""
    rows = []
    for box in boxes:
        col, row = box["corners"].astype(float).mean(axis=0) #float64: map coordinates need the precision
        x,y = transform * (col, row) # pixel -> map coordinates of the box centre
        color = box[color_key]
        r, g, b = color
        rows.append({"klasa": box["label"], "pewność": round(box["score"],2),
                     "próbka":to_hex(color), "kolor": to_hex(color), "R":r, "G":g, "B":b,
                     "kolumna": round(col), "wiersz": round(row), "x": round(x,2), "y":round(y,2) 
        })

    return pd.DataFrame(rows, columns=["klasa","pewność","próbka","kolor","R","G","B", "kolumna", "wiersz", "x", "y"])

def results_geojson(table: pd.DataFrame, crs: str | None) -> str:
    """Vehicles as GeoJSON points in box centres, in the raster CRS (e.g. EPSG:2180), ready for QGIS."""
    features = []
    for record in table.drop(columns=["próbka"]).to_dict("records"):
        x, y = record.pop("x"), record.pop("y")
        features.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [x, y]}, "properties": record})
    collection = {"type": "FeatureCollection", "features": features}
    if crs:  # GeoJSON assumes WGS 84; the "crs" member (read by GDAL/QGIS) says the coordinates are in another CRS
        collection["crs"] = {"type": "name", "properties": {"name": "urn:ogc:def:crs:" + crs.replace(":", "::")}}
    return json.dumps(collection, ensure_ascii=False, default=lambda v: v.item())  # numpy scalars -> plain numbers

def confidence_histogram(boxes: list[dict], conf: float) -> go.Figure:
    """Histogram of the confidence of all detections, with the current threshold as a dashed line."""
    fig = go.Figure(go.Histogram(x=[b["score"] for b in boxes], xbins={"start": MIN_CONF, "end": 1.0, "size": 0.05},
                                 marker={"color": BOX_COLOR}))
    fig.add_vline(x=conf, line_dash="dash", line_color="red")
    fig.update_layout(height=250, margin={"l": 0, "r": 0, "t": 10, "b": 0}, bargap=0.05,
                      xaxis_title="pewność", yaxis_title="liczba")
    return fig

######################################### KOD STRONY
st.set_page_config(page_title="Simple Cars Detector", page_icon="🍺", layout="wide")
st.title("🍺Simple Cars Detector")
st.write("Wgraj zdjęcie lotnicze lub ortofotomapę w formacie GeoTIFF i kliknij 'Wykrywaj'.")

uploaded = st.file_uploader("Plik GeoTIFF", type=["tif","tiff"])
if uploaded is None:
    st.stop()

image, meta = read_geotiff(uploaded)

with st.sidebar:
    st.header("Metadane")
    st.write(f"Rozmiar: {meta['width']} x {meta['height']} px, pasma: {meta['count']} ({meta['dtype']})")
    st.write(f"Układ współrzędnych: {meta['crs'] or 'brak (zwykły TIFF)'}")
    if meta['crs']:
        st.write(f"Rozmiar piksela: {meta['res'][0]:.2f} x {meta['res'][1]:.2f}")
        left, top = meta["transform"] * (0, 0)  # pixel corner (col 0, row 0) -> map coordinates
        right, bottom = meta["transform"] * (meta["width"], meta["height"])
        st.write(f"Lewy górny narożnik: x = {left:.2f}, y = {top:.2f}")
        st.write(f"Prawy dolny narożnik: x = {right:.2f}, y = {bottom:.2f}")


# Results live in session_state, so they survive reruns (e.g. moving the slider); a new file clears them.
if st.session_state.get("file_id") != uploaded.file_id:
    st.session_state.file_id = uploaded.file_id
    st.session_state.boxes = None

if st.button("Wykrywaj", type="primary"):
    positions = tiles(meta["width"], meta["height"])
    progress = st.progress(0.0, text="Wczytuję model...")
    boxes = []
    for i, (col,row) in enumerate(positions, start=1):
        boxes += detect_tile(image, col, row)
        progress.progress(i / len(positions), text=f"Kafelek {i} z {len(positions)}: wykryto {len(boxes)} pojazdów")
    st.session_state.boxes = boxes

boxes = st.session_state.boxes
if boxes is None:
    st.plotly_chart(interactive_view(image,[]), config=PLOTLY_CONFIG, width="stretch")
    st.stop()

conf = st.slider("Próg pewności",MIN_CONF, 0.95, 0.25, 0.05)
shown = [b for b in boxes if b["score"] >= conf]

# Colour of a car: mean or median of the patch in the box centre (median is less sensitive to glare).
color_key = "color_median" if st.radio("Kolor pojazdu", ["średnia", "mediana"], horizontal=True) == "mediana" else "color"

if st.checkbox("Filtruj po kolorze"):
    left, middle, right = st.columns([1, 1, 3])
    target = left.color_picker("Kolor wzorcowy", "#ffffff")
    metric = middle.radio("Miara różnicy", ["RGB", "CIELAB (ΔE)"])
    if metric == "RGB":
        tolerance = right.slider("Tolerancja koloru (odległość w RGB)", 10, 200, 60, 10)
        distance = color_distance
    else:
        tolerance = right.slider("Tolerancja koloru (ΔE w CIELAB)", 5, 100, 25, 5)
        distance = delta_e
    target_rgb = tuple(int(target[i:i+2], 16) for i in (1,3,5)) #rrggbb" -> (r,g,b)
    shown = [b for b in shown if distance(b[color_key], target_rgb) <= tolerance]

with st.sidebar:
    st.header("Statystyki")
    st.write(pd.Series([b["label"] for b in shown], name="liczba", dtype=str).value_counts().rename_axis("klasa"))
    if meta["projected"]:
        area_ha = meta["width"] * meta["res"][0] * meta["height"] * meta["res"][1] / 10_000  # m2 -> ha
        st.write(f"Powierzchnia obrazu: {area_ha:.3f} ha")
        st.write(f"Gęstość: {len(shown) / area_ha:.0f} pojazdów/ha")
    st.caption("Pewność wszystkich wykryć (linia: próg)")
    st.plotly_chart(confidence_histogram(boxes, conf), config={"displayModeBar": False}, width="stretch")

st.subheader(f"Wykryte pojazdy: {len(shown)}")
st.caption("Kółko myszy przybliża i oddala, przeciąganie przesuwa obraz, podwójne kliknięcie wraca do całości.")
st.plotly_chart(interactive_view(image, shown), config=PLOTLY_CONFIG, width="stretch")

table = results_table(shown, meta["transform"], color_key)
# "próbka": the cell is painted with the car colour (WHY BRITISH) (text in the same color(!!), so only the swatch is visible)
st.dataframe(table.style.map(lambda c: f"background-color: {c}; color: {c}", subset=["próbka"]).format(precision=2), hide_index=True)

left, right = st.columns(2)
left.download_button("Pobierz CSV", table.to_csv(index=False), "pojazdy.csv", "text/csv")
right.download_button("Pobierz GeoJSON (QGIS)", results_geojson(table, meta["crs"]), "pojazdy.geojson",
                      "application/geo+json")
