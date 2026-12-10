from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import pytest
from geoalchemy2.shape import from_shape
from pyproj import Transformer
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from shapely.geometry import Polygon, box, shape
from shapely.ops import transform

from app.core.errors import AppError
from app.models import Area, Dataset, Project
from app.schemas.dhmv import TerrainSelectionRequest
from app.schemas.spw_terrain import BrusselsTerrainAcquireRequest
from app.services.brussels_terrain_service import BrusselsTerrainService
from app.services.coverage_boundary_service import CoverageBoundaryService
from app.services.dataset_service import DatasetService
from app.services.terrain_analysis_service import TerrainAnalysisService


def _feed(*tiles: str) -> bytes:
    return (
        '<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
        f'<link rel="section" sectionID="04000" href="{BrusselsTerrainService.TILE_ROOT}'
        'DTM_31370_TIFF_04000_20211009_50.zip" />'
        + "".join(
            f'<link rel="section" href="{BrusselsTerrainService.TILE_ROOT}DTM_31370_TIFF_{tile}_20211009_50.zip" '
            'time="2021-10-09T00:00:00Z" resolution="50" />'
            for tile in tiles
        )
        + '</entry></feed>'
    ).encode()


def _archive(offset: float = 0.134) -> bytes:
    with MemoryFile() as raster:
        with raster.open(
            driver="GTiff", width=2000, height=2000, count=1, dtype="float32",
            transform=from_origin(0, 0, 1, -1), nodata=np.finfo(np.float32).min,
        ) as dataset:
            dataset.write(np.full((2000, 2000), 60, dtype=np.float32), 1)
        tiff = raster.read()
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as zipped:
        zipped.writestr("UrbDTM_2021_149170.tif", tiff)
        zipped.writestr(
            "UrbDTM_2021_149170.tfw",
            f"0.5\n0\n0\n-0.5\n{149000.25 + offset}\n170999.82156\n",
        )
    return stream.getvalue()


def test_brussels_dtm_uses_only_bounded_published_grid_tiles():
    selection = BrusselsTerrainService._select_tiles(
        _feed("149170", "150170", "153167"), (149990, 170050, 150010, 170080),
    )
    assert list(selection) == ["149170", "150170"]
    with pytest.raises(ValueError, match="native resolution or edition"):
        BrusselsTerrainService._select_tiles(
            _feed("149170").replace(b'time="2021', b'time="2025'), (149020, 170050, 149080, 170080),
        )


@pytest.mark.parametrize("offset", [0.134, 200])
def test_brussels_dtm_validates_world_file_and_masks_clipped_scope(monkeypatch, offset):
    source = _archive(offset)
    calls = []

    def fetch(url, max_bytes):
        calls.append((url, max_bytes))
        return _feed("149170", "153167") if url == BrusselsTerrainService.FEED_URL else source

    monkeypatch.setattr(BrusselsTerrainService, "_fetch", fetch)
    scope = Polygon([(149100, 170100), (149108, 170100), (149100, 170108)])
    if offset == 200:
        with pytest.raises(AppError) as raised:
            BrusselsTerrainService._read_selection(scope, 2)
        assert raised.value.details["reason"] == "UrbIS world file conflicts with the published tile grid"
        return
    content, receipt = BrusselsTerrainService._read_selection(scope, 2)
    assert len(calls) == 2 and calls[1][0].endswith("_149170_20211009_50.zip")
    assert len(receipt["tiles"][0]["sha256"]) == len(receipt["feed_sha256"]) == 64
    with MemoryFile(content) as raster, raster.open() as dataset:
        assert dataset.crs.to_epsg() == 31370
        assert dataset.res == (2, 2)
        values = dataset.read(1, masked=True)
        assert 0 < receipt["valid_pixel_count"] == values.count() < values.size
        assert values.compressed().tolist() == [60] * values.count()


def test_brussels_dtm_persists_canonical_clip_and_uses_ordinary_analysis(monkeypatch, tmp_path):
    project_id, area_id, dataset_id = uuid4(), uuid4(), uuid4()
    to_geographic = Transformer.from_crs(31370, 4326, always_xy=True).transform
    requested = transform(to_geographic, box(149100, 170100, 149120, 170120))
    authority = transform(to_geographic, box(149090, 170090, 149111, 170130))
    work_area = transform(to_geographic, box(149090, 170090, 149130, 170111))
    bounds = requested.bounds
    bbox = dict(zip(("min_x", "min_y", "max_x", "max_y"), bounds, strict=True))
    path = tmp_path / "brussels.tif"
    records = {
        (Project, project_id): SimpleNamespace(id=project_id),
        (Area, area_id): SimpleNamespace(project_id=project_id, geometry=from_shape(work_area, srid=4326)),
    }

    def persist(_db, **kwargs):
        assert kwargs["observed_at"] == BrusselsTerrainService.OBSERVED_AT
        assert kwargs["source_name"] == "brussels_terrain"
        assert kwargs["source_metadata"]["vertical_unit_label"] == "m TAW"
        geometry = shape(kwargs["provenance_metadata"]["coverage_geometry"])
        assert geometry.equals(requested.envelope.intersection(authority).intersection(work_area))
        assert kwargs["provenance_metadata"]["validation"]["tiles"][0]["tile_id"] == "149170"
        path.write_bytes(kwargs["content"])
        records[Dataset, dataset_id] = SimpleNamespace(
            id=dataset_id, project_id=project_id, dataset_type="raster",
            source_name=kwargs["source_name"], source_metadata=kwargs["source_metadata"],
            storage_path=str(path), status="ready", observed_at=kwargs["observed_at"],
        )
        return records[Dataset, dataset_id]

    source = _archive()
    monkeypatch.setattr(BrusselsTerrainService, "_fetch", lambda url, _budget: (
        _feed("149170") if url == BrusselsTerrainService.FEED_URL else source
    ))
    monkeypatch.setattr(CoverageBoundaryService, "canonical_areas", lambda _db, _zones: {
        "brussels": SimpleNamespace(geometry=authority),
    })
    monkeypatch.setattr(DatasetService, "import_raster_bytes", persist)
    db = SimpleNamespace(get=lambda model, identity: records.get((model, identity)))

    result = BrusselsTerrainService.acquire(
        db, project_id, BrusselsTerrainAcquireRequest(bbox=bbox, area_id=area_id, force_refresh=True),
    )
    assert result["output_dataset_id"] == str(dataset_id)
    selected = TerrainAnalysisService.analyze(
        db, project_id, dataset_id, TerrainSelectionRequest(bbox=bbox, area_id=area_id),
    )
    assert selected["summary"]["metric_value"] == 60
    assert selected["summary"]["metric_unit"] == "m TAW"
    assert selected["coverage_ratio"] < 1
