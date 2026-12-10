"""Compare co-registered CLCplus editions on equal-area Belgian land cells."""

from __future__ import annotations

from hashlib import sha256
from math import ceil, floor

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.errors import RasterioError
from rasterio.transform import from_origin
from rasterio.windows import Window
from shapely.geometry import box
from shapely.ops import transform

from app.core.errors import AppError
from app.services.raster_cell_selection import select_cells

CATALOG = "https://land.copernicus.eu/en/products/clc-backbone"
DISTRIBUTION = "https://aquainfra-fgi.a3s.fi/europe/clcplus_3035"
EDITION_DOIS = {2018: "10.2909/cd534ebf-f553-42f0-9ac1-62c1dc36d32c", 2021: "10.2909/71fc9d1b-479f-4da1-aa66-662a2fff2cf7"}
CLASSES = {
    1: "Verhard", 2: "Naaldbomen", 3: "Loofbomen", 4: "Groenblijvende loofbomen",
    5: "Laag houtig gewas", 6: "Permanente kruidlaag", 7: "Periodieke kruidlaag",
    8: "Korstmossen en mossen", 9: "Onbegroeide of schaars begroeide bodem", 10: "Water",
    11: "Sneeuw en ijs",
}
_TILE_ORIGINS = (2_900_000, 3_900_000)
_TILE_TOP = 3_500_000
_TILE_SIZE = 1_000_000
_GRID_BOUNDS = (_TILE_ORIGINS[0], _TILE_TOP - _TILE_SIZE, _TILE_ORIGINS[-1] + _TILE_SIZE, _TILE_TOP)
_MAX_CELLS = 1_000_000
_TO_GRID = Transformer.from_crs(4326, 3035, always_xy=True)


def _read_edition(year: int, grid_bounds: tuple[int, int, int, int]):
    west, south, east, north = grid_bounds
    cells = np.full(((north - south) // 10, (east - west) // 10), 255, dtype=np.uint8)
    urls = []
    for tile_left in _TILE_ORIGINS:
        left, right = max(west, tile_left), min(east, tile_left + _TILE_SIZE)
        if right <= left:
            continue
        url = f"{DISTRIBUTION}/{year}/clcplus3035_{year}_{tile_left}_{_TILE_TOP}.tif"
        urls.append(url)
        expected_grid = from_origin(tile_left, _TILE_TOP, 10, 10)
        with rasterio.open(url) as source:
            if (
                source.driver != "GTiff" or source.crs is None or source.crs.to_epsg() != 3035
                or source.count != 1 or source.dtypes != ("uint8",) or source.nodata != 255
                or source.transform != expected_grid or (source.width, source.height) != (100_000, 100_000)
            ):
                raise AppError(code="CLCPLUS_INVALID_GRID", message="Het bronraster wijkt af van het verwachte 10m-raster.", status_code=502)
            window = Window((left - tile_left) // 10, (_TILE_TOP - north) // 10, (right - left) // 10, cells.shape[0])
            cells[:, (left - west) // 10:(right - west) // 10] = source.read(1, window=window)
    return cells, {"year": year, "urls": urls, "doi": f"https://doi.org/{EDITION_DOIS[year]}", "window_sha256": sha256(cells.tobytes()).hexdigest()}


def summarize_cells(before: np.ndarray, after: np.ndarray, inside: np.ndarray):
    if before.shape != after.shape or before.shape != inside.shape:
        raise ValueError("Both editions and the selection must use the same grid")
    known_codes = (*CLASSES, 253, 254, 255)
    if not np.isin(before[inside], known_codes).all() or not np.isin(after[inside], known_codes).all():
        raise AppError(code="CLCPLUS_UNKNOWN_CLASS", message="De bron bevat een niet-gedocumenteerde landbedekkingsklasse.", status_code=502)
    common = inside & np.isin(before, tuple(CLASSES)) & np.isin(after, tuple(CLASSES))
    count = int(common.sum())
    if not count:
        raise AppError(code="CLCPLUS_NO_COMMON_CELLS", message="Dit kader bevat geen geldige cellen in beide edities.", status_code=422)
    first = np.bincount(before[common], minlength=12)
    last = np.bincount(after[common], minlength=12)
    return {
        "selection_cells": int(inside.sum()),
        "comparable_cells": count,
        "changed_cells": int((before[common] != after[common]).sum()),
        "classes": [
            {"code": code, "label": label, "area_2018_ha": int(first[code]) / 100, "area_2021_ha": int(last[code]) / 100}
            for code, label in CLASSES.items() if first[code] or last[code]
        ],
    }


def compare_clcplus(selection_wgs84):
    selection = transform(_TO_GRID.transform, selection_wgs84)
    if selection.is_empty or not selection.is_valid or selection.area <= 0 or not box(*_GRID_BOUNDS).covers(selection):
        raise AppError(code="CLCPLUS_OUTSIDE_COVERAGE", message="Het kader overlapt het geschikte Belgische landraster niet volledig.", status_code=422)
    west, south, east, north = selection.bounds
    grid_bounds = (floor(west / 10) * 10, floor(south / 10) * 10, ceil(east / 10) * 10, ceil(north / 10) * 10)
    left, bottom, right, top = grid_bounds
    if ((right - left) // 10) * ((top - bottom) // 10) > _MAX_CELLS:
        raise AppError(code="CLCPLUS_SELECTION_TOO_LARGE", message="Kies een kleiner kader voor landbedekkingshistoriek.", status_code=422)
    try:
        with rasterio.Env(
            GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_TIMEOUT="15", GDAL_HTTP_MAX_RETRY="0",
            CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
        ):
            before, first_receipt = _read_edition(2018, grid_bounds)
            after, last_receipt = _read_edition(2021, grid_bounds)
    except (OSError, RasterioError) as exc:
        raise AppError(code="CLCPLUS_UNAVAILABLE", message="Het CLCplus-bronraster is tijdelijk onbereikbaar.", status_code=502) from exc
    grid = from_origin(left, top, 10, 10)
    sampled = select_cells(selection, out_shape=before.shape, transform=grid, cell_area_m2=100)
    return {
        **summarize_cells(before, after, sampled.mask),
        "resolution_m": 10,
        "crs": "EPSG:3035",
        "grid_transform": tuple(grid)[:6],
        "window_shape": before.shape,
        "selection_warning": sampled.warning,
        "sources": [first_receipt, last_receipt],
        "catalog_url": CATALOG,
        "attribution": "Copernicus Land Monitoring Service (CLCplus Backbone), distributie Finnish Geospatial Research Institute (AquaINFRA).",
        "limitation": "Oppervlakten volgen de celmiddelpunten. Het verschil tussen rasterklassen kan ook door de classificatiemethode komen.",
    }
