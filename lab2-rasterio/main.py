from pathlib import Path

import numpy as np
import matplotlib.pyplot as plt
import rasterio
from rasterio.warp import Resampling, calculate_default_transform, reproject


ROOT = Path(__file__).parent
B04_PATH = ROOT / "data" / "2026-07-30-00_00_2026-07-30-23_59_Sentinel-2_L2A_B04_(Raw).tiff"
B08_PATH = ROOT / "data" / "2026-07-30-00_00_2026-07-30-23_59_Sentinel-2_L2A_B08_(Raw).tiff"
OUTPUT_PATH = ROOT / "outputs" / "ndvi.tif"
PNG_PATH = ROOT / "outputs" / "ndvi.png"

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
plt.imshow(
    np.ma.masked_invalid(ndvi),
    cmap="RdYlGn",
    vmin=-1,
    vmax=1,
    extent=(left, right, bottom, top),
)
plt.colorbar(label="NDVI")
plt.title("NDVI — Sentinel-2")
plt.xlabel("X (m)")
plt.ylabel("Y (m)")
plt.tight_layout()
plt.savefig(PNG_PATH, dpi=200, bbox_inches="tight")
plt.close()

