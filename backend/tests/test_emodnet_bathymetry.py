from unittest.mock import Mock
from uuid import uuid4

import numpy as np
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds
from shapely.geometry import box

from app.core.errors import AppError
from app.schemas.bathymetry import MarineBathymetryAcquireRequest
from app.services.emodnet_bathymetry_acquisition_service import (
    EmodnetBathymetryAcquisitionService,
    _bounded_grid,
    _clip_raster,
    _validate_edition,
)


def test_edition_is_bound_to_describe_coverage_metadata():
    current = """<CoverageDescription xmlns="http://www.opengis.net/wcs"
        xmlns:xlink="http://www.w3.org/1999/xlink">
        <CoverageOffering><metadataLink
          xlink:href="https://emodnet.ec.europa.eu/catalogue?id=cf51df64-56f9-4a99-b1aa-36b8d7b743a1"/>
        </CoverageOffering>
    </CoverageDescription>"""
    _validate_edition(current.encode())
    with pytest.raises(AppError) as error:
        _validate_edition(current.replace("cf51df64", "00000000").encode())
    assert error.value.code == "EMODNET_EDITION_UNVERIFIED"


def test_coastal_clip_preserves_sign_and_masks_cells_beyond_the_scope():
    bounds = (2520 / 960, 49392 / 960, 2523 / 960, 49394 / 960)
    scope = box(bounds[0], bounds[1], 2522 / 960, bounds[3])
    assert _bounded_grid(scope) == ((bounds[0], bounds[1], 2522 / 960, bounds[3]), 2, 2)
    values = np.array([[-23, -22, 400], [-19, -99999, 500]], dtype=np.float32)
    with MemoryFile() as temp:
        with temp.open(
            driver="GTiff", width=3, height=2, count=1, dtype="float32", crs="EPSG:4326",
            transform=from_bounds(*bounds, 3, 2), nodata=-99999,
        ) as src:
            src.write(values, 1)
        coverage = temp.read()
    clipped = _clip_raster(coverage, bounds, 3, 2, scope)
    with MemoryFile(clipped) as temp, temp.open() as raster:
        assert raster.read(1, masked=True).compressed().tolist() == [-23, -22, -19]
    with pytest.raises(AppError) as error:
        _clip_raster(coverage, bounds, 4, 2, scope)
    assert error.value.code == "EMODNET_INVALID_GRID"


def test_land_selection_does_not_query_the_provider(monkeypatch):
    module = "app.services.emodnet_bathymetry_acquisition_service"
    monkeypatch.setattr(
        f"{module}.CoverageBoundaryService.canonical_areas",
        lambda *_: {"belgian_north_sea": Mock(geometry=box(2.4, 51.3, 3.2, 51.75))},
    )
    payload = MarineBathymetryAcquireRequest(
        bbox={"min_x": 4.2, "min_y": 50.8, "max_x": 4.21, "max_y": 50.81},
    )
    opener = Mock()
    with pytest.raises(AppError) as error:
        EmodnetBathymetryAcquisitionService.acquire(Mock(), uuid4(), payload, opener=opener)
    assert error.value.code == "EMODNET_OUTSIDE_COVERAGE"
    opener.assert_not_called()
