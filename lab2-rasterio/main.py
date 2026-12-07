from pathlib import Path

import numpy as np
import matplotlib.pyplot as plt
import geopandas as gpd
import rasterio
import rasterio.mask
from rasterio.warp import Resampling, calculate_default_transform, reproject
from shapely.geometry import box


ROOT = Path(__file__).parent
B04_PATH = ROOT / "data" / "S2_L2A_2026-10-06_B04.tiff"
B08_PATH = ROOT / "data" / "S2_L2A_2026-10-06_B08.tiff"
ZONES_PATH = ROOT / "data" / "opole-districts.geojson"
OUTPUT_PATH = ROOT / "outputs" / "ndvi.tif"
PNG_PATH = ROOT / "outputs" / "ndvi.png"
STATS_PATH = ROOT / "outputs" / "ndvi_stats.csv"

DST_CRS = "EPSG:2180"
RESOLUTION = 10

with rasterio.open(B04_PATH) as red_src, rasterio.open(B08_PATH) as nir_src:
    dst_transform, width, height = calculate_default_transform(
        red_src.crs,
        DST_CRS,
        red_src.width,
        red_src.height,
        *red_src.bounds,
        resolution=RESOLUTION,
    )

    red = np.full((height, width), np.nan, dtype=np.float32)
    nir = np.full((height, width), np.nan, dtype=np.float32)

    reproject(
        source=rasterio.band(red_src, 1),
        destination=red,
        src_transform=red_src.transform,
        src_crs=red_src.crs,
        dst_transform=dst_transform,
        dst_crs=DST_CRS,
        dst_nodata=np.nan,
        resampling=Resampling.bilinear,
    )

    reproject(
        source=rasterio.band(nir_src, 1),
        destination=nir,
        src_transform=nir_src.transform,
        src_crs=nir_src.crs,
        dst_transform=dst_transform,
        dst_crs=DST_CRS,
        dst_nodata=np.nan,
        resampling=Resampling.bilinear,
    )

    denominator = nir + red
    ndvi = np.full((height, width), np.nan, dtype=np.float32)
    np.divide(nir - red, denominator, out=ndvi, where=denominator != 0)

    profile = red_src.profile.copy()
    profile.update(
        driver="GTiff",
        height=height,
        width=width,
        count=1,
        crs=DST_CRS,
        transform=dst_transform,
        dtype="float32",
        nodata=np.nan,
        compress="deflate",
    )

with rasterio.open(OUTPUT_PATH, "w", **profile) as dst:
    dst.write(ndvi, 1)
    dst.set_band_description(1, "NDVI")

left, bottom, right, top = rasterio.transform.array_bounds(height, width, dst_transform)
with rasterio.open(OUTPUT_PATH) as src:
    zones = gpd.read_file(ZONES_PATH).to_crs(src.crs)
    pixel_area = abs(src.transform.a * src.transform.e)
    raster_extent = box(*src.bounds)

    zones["coverage"] = 0.0
    zones["ndvi_mean"] = np.nan

    for i, zone in zones.iterrows():
        if not zone.geometry.intersects(raster_extent):
            continue

        clipped, _ = rasterio.mask.mask(
            src,
            [zone.geometry],
            crop=True,
            nodata=np.nan,
        )
        values = clipped[np.isfinite(clipped)]
        zones.loc[i, "coverage"] = values.size * pixel_area / zone.geometry.area
        zones.loc[i, "ndvi_mean"] = values.mean()

if "name" in zones.columns:
    zone_name_column = "name"
elif "zone_id" in zones.columns:
    zone_name_column = "zone_id"
else:
    zone_name_column = zones.columns[0]

zones.drop(columns="geometry").to_csv(STATS_PATH, index=False)

fig, ax = plt.subplots(figsize=(12, 7))
ax.imshow(
    np.flipud(np.ma.masked_invalid(ndvi)),
    cmap="RdYlGn",
    vmin=-1,
    vmax=1,
    extent=(left, right, bottom, top),
    origin="lower",
)
fig.colorbar(ax.images[0], ax=ax, label="NDVI")

visible_zones = zones[zones["ndvi_mean"].notna()]
visible_zones.plot(
    column="ndvi_mean",
    ax=ax,
    cmap="RdYlGn",
    vmin=-1,
    vmax=1,
    edgecolor="#00FFFF",
    linewidth=1.2,
    alpha=0.7,
)
for _, zone in visible_zones.iterrows():
    visible_geometry = zone.geometry.intersection(raster_extent)
    if visible_geometry.is_empty:
        continue
    label_point = visible_geometry.representative_point()
    ax.text(
        label_point.x,
        label_point.y,
        f"{zone[zone_name_column]}\n{zone['ndvi_mean']:.2f}",
        color="white",
        ha="center",
        va="center",
        fontsize=7,
        bbox={"facecolor": "black", "alpha": 0.7, "pad": 2},
    )

ax.set_xlim(left, right)
ax.set_ylim(bottom, top)
ax.set_title("NDVI — Sentinel-2 i średnia NDVI w poligonach GeoJSON")
ax.set_xlabel("X (m)")
ax.set_ylabel("Y (m)")
fig.tight_layout()
fig.savefig(PNG_PATH, dpi=200, bbox_inches="tight")
plt.close(fig)

