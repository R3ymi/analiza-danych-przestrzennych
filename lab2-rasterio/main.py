from pathlib import Path

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap, BoundaryNorm, LinearSegmentedColormap
import matplotlib.patheffects as pe
from matplotlib.patches import Patch
import geopandas as gpd
import rasterio
import rasterio.mask
from rasterio.warp import Resampling, calculate_default_transform, reproject
from shapely.geometry import box
import csv

ROOT = Path(__file__).parent
B04_PATH = ROOT / 'data/S2_L2A_2026-10-06_B04.tiff'
B08_PATH = ROOT / 'data/S2_L2A_2026-10-06_B08.tiff'
ZONES_PATH = ROOT / 'data/opole-districts.geojson'
OUTPUT = ROOT / 'outputs'
OUTPUT.mkdir(exist_ok=True)
DST_CRS = 'EPSG:2180'
RESOLUTION = 10

with rasterio.open(B04_PATH) as red_src, rasterio.open(B08_PATH) as nir_src:
    fig, axes = plt.subplots(1, 2, figsize=(12, 6))
    for src, name, ax in zip((red_src, nir_src), ('B04', 'B08'), axes):
        print(f'\n{name}: {src.profile}')
        print('Bounds:', src.bounds, 'Resolution:', src.res, 'Transform:', src.transform)
        band = np.ma.masked_invalid(src.read(1, masked=True).astype('float32'))
        print('Min:', band.min(), 'Max:', band.max(), 'Mean:', band.mean(),
              'Median:', np.ma.median(band), 'Std:', band.std(),
              'Invalid:', np.ma.getmaskarray(band).sum())
        image = ax.imshow(band, cmap='gray', extent=(src.bounds.left, src.bounds.right,
                          src.bounds.bottom, src.bounds.top))
        ax.set_title(name)
        fig.colorbar(image, ax=ax)
    fig.tight_layout()
    fig.savefig(OUTPUT / 'bands.png', dpi=200)
    plt.close(fig)

    row, col = red_src.height // 2, red_src.width // 2
    x, y = red_src.xy(row, col)
    print('Pixel:', (row, col), 'Coordinates:', (x, y), 'Inverse:', red_src.index(x, y))
    print('B04 pixel:', red_src.read(1, window=((row, row + 1), (col, col + 1))))

    same_grid = (red_src.crs == nir_src.crs and red_src.transform == nir_src.transform
                 and red_src.shape == nir_src.shape)
    print('Same source grid:', same_grid)
    dst_transform, width, height = calculate_default_transform(
        red_src.crs, DST_CRS, red_src.width, red_src.height,
        *red_src.bounds, resolution=RESOLUTION)

    def warp(src):
        out = np.full((height, width), np.nan, dtype=np.float32)
        reproject(source=rasterio.band(src, 1), destination=out,
                  src_transform=src.transform, src_crs=src.crs,
                  dst_transform=dst_transform, dst_crs=DST_CRS,
                  dst_nodata=np.nan, resampling=Resampling.bilinear)
        return np.ma.masked_invalid(out)

    red, nir = warp(red_src), warp(nir_src)
    profile = red_src.profile.copy()

with np.errstate(divide='ignore', invalid='ignore'):
    ndvi = np.ma.masked_invalid((nir - red) / (nir + red))
valid = ndvi.compressed()
if not valid.size:
    raise ValueError('No valid NDVI pixels')
print('NDVI mean:', valid.mean(), 'Range:', (valid.min(), valid.max()))
left, bottom, right, top = rasterio.transform.array_bounds(height, width, dst_transform)
extent = (left, right, bottom, top)
fig, ax = plt.subplots()
ax.hist(valid, bins=100, range=(-1, 1))
ax.set(xlabel='NDVI', ylabel='Liczba pikseli', title='Histogram NDVI')
fig.savefig(OUTPUT / 'ndvi_histogram.png', dpi=200, bbox_inches='tight')
plt.close(fig)

classes = np.digitize(ndvi.filled(np.nan), bins=[0.0, 0.2, 0.5])
classes = np.ma.masked_where(np.ma.getmaskarray(ndvi), classes)
pixel_area = abs(dst_transform.a * dst_transform.e)
counts = np.bincount(classes.compressed(), minlength=4)
areas = counts * pixel_area / 10_000
names = ['Woda', 'Zabudowa / goła gleba', 'Rzadka roślinność', 'Gęsta roślinność']
colors = ['#2869a6', '#b77b26', '#98dfae', '#246b48']
with (OUTPUT / 'ndvi_classes.csv').open('w', encoding='utf-8', newline='') as f:
    writer = csv.writer(f)
    writer.writerow(['class', 'pixels', 'area_ha', 'share_percent'])
    for name, count, area in zip(names, counts, areas):
        writer.writerow([name, count, area, 100 * count / counts.sum()])
fig, ax = plt.subplots(figsize=(10, 8))
ax.imshow(classes, extent=extent, origin='upper', cmap=ListedColormap(colors),
          norm=BoundaryNorm(np.arange(-0.5, 4.5), 4))
ax.legend(handles=[Patch(color=c, label=n) for c, n in zip(colors, names)])
ax.set(title='Klasy NDVI', xlabel='X (m)', ylabel='Y (m)')
fig.savefig(OUTPUT / 'ndvi_classes.png', dpi=200, bbox_inches='tight')
plt.close(fig)

profile.update(driver='GTiff', height=height, width=width, count=1,
               crs=DST_CRS, transform=dst_transform, dtype='float32',
               nodata=np.nan, compress='deflate')
with rasterio.open(OUTPUT / 'ndvi.tif', 'w', **profile) as dst:
    dst.write(ndvi.filled(np.nan).astype('float32'), 1)
    dst.set_band_description(1, 'NDVI')

with rasterio.open(OUTPUT / 'ndvi.tif') as src:
    zones = gpd.read_file(ZONES_PATH).to_crs(src.crs)
    raster_extent = box(*src.bounds)
    zones['coverage'] = 0.0
    for column in ('ndvi_mean', 'ndvi_min', 'ndvi_max'):
        zones[column] = np.nan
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

zone_name_column = next((c for c in ('name', 'zone_id') if c in zones.columns), zones.columns[0])
zones.drop(columns='geometry').to_csv(OUTPUT / 'ndvi_stats.csv', index=False)
# Continuous NDVI map (step 6)
ndvi_cmap = LinearSegmentedColormap.from_list(
    'ndvi_streamlit', ['#234f9e', '#ba302b', '#f4df75', '#24a33b', '#00dd00'])
fig, ax = plt.subplots(figsize=(10, 8))
image = ax.imshow(ndvi, cmap=ndvi_cmap, vmin=-1, vmax=1,
                  extent=extent, origin='upper')
fig.colorbar(image, ax=ax, label='NDVI')
ax.set(title='NDVI', xlabel='Easting (m)', ylabel='Northing (m)')
fig.savefig(OUTPUT / 'ndvi_raster.png', dpi=200, bbox_inches='tight')
plt.close(fig)

fig, ax = plt.subplots(figsize=(12, 10))
ax.set_facecolor('#e5e5e5')
image = ax.imshow(ndvi, cmap=ndvi_cmap, vmin=-1, vmax=1,
                  extent=extent, origin='upper')
fig.colorbar(image, ax=ax, label='NDVI')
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
    for _, zone in visible.iterrows():
        point = zone.geometry.representative_point()
        ax.text(point.x, point.y,
                f"{zone[zone_name_column]}\n{zone['ndvi_mean']:.2f}",
                color='#222222', ha='center', va='center', fontsize=8,
                path_effects=[pe.withStroke(linewidth=2.5, foreground='white')])
ax.set(xlim=(left, right), ylim=(bottom, top), xlabel='Easting (m)',
       ylabel='Northing (m)', title='NDVI + średnie w poligonach')
ax.set_aspect('equal')
fig.tight_layout()
fig.savefig(OUTPUT / 'ndvi_zonal.png', dpi=200, bbox_inches='tight')
plt.close(fig)

