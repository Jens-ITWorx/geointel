from __future__ import annotations

from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import numpy as np
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from app.core.config import Settings
from app.core.errors import AppError
from app.models import Dataset, Project
from app.schemas.thematic_raster import ThematicRasterSelectionRequest
from app.services.aoi_operation_service import AoiOperationService
from app.services.coverage_registry_service import FLANDERS_THEME_DATASETS
from app.services.dataset_service import DatasetService
from app.services.flanders_land_cover_service import FlandersLandCoverService
from app.services.source_registry_service import SourceRegistryService
from tests.test_sprint213_thematic_rasters import FakeResponse, FakeSession, payload

BUILDINGS = FlandersLandCoverService.CLASS_COLORS[1]
TREES = FlandersLandCoverService.CLASS_COLORS[9]
OUTSIDE = FlandersLandCoverService.OUTSIDE_COLOR


def rgb_coverage(request, paint) -> FakeResponse:
    """Answer a WCS request with a three-band legend raster on its exact grid."""
    query = {key.upper(): values[0] for key, values in parse_qs(urlsplit(request.full_url).query).items()}
    min_x, min_y, max_x, max_y = (float(value) for value in query["BBOX"].split(","))
    resolution = float(query["RESX"])
    width, height = round((max_x - min_x) / resolution), round((max_y - min_y) / resolution)
    columns = min_x + (np.arange(width) + 0.5) * resolution
    rgb = np.zeros((3, height, width), dtype="uint8")
    for band, values in enumerate(zip(*(paint(x) for x in columns))):
        rgb[band, :, :] = np.asarray(values, dtype="uint8")
    with MemoryFile() as memory:
        with memory.open(
            driver="GTiff", width=width, height=height, count=3, dtype="uint8", crs="EPSG:31370",
            transform=from_origin(min_x, max_y, resolution, resolution),
        ) as output:
            output.write(rgb)
        return FakeResponse(memory.read())


def settings(**overrides) -> Settings:
    return Settings(_env_file=None, flanders_land_cover_analysis_resolution_m=2.0, **overrides)


def acquire(monkeypatch, paint, *, side_m: float = 200.0, **setting_overrides):
    project_id = uuid4()
    db = FakeSession({(Project, project_id): Project(id=project_id, name="Geel")})
    captured: dict = {}
    calls: list[str] = []

    def fake_import(_db, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(id=uuid4())

    def opener(request, timeout):
        calls.append(request.full_url)
        return rgb_coverage(request, paint)

    monkeypatch.setattr(DatasetService, "import_raster_bytes", fake_import)
    request = payload("bbk_land_cover_2021", side_m=side_m)
    result = FlandersLandCoverService.acquire(db, project_id, request, settings=settings(**setting_overrides), opener=opener)
    return result, captured, calls


def stored_classes(captured) -> np.ndarray:
    with MemoryFile(captured["content"]) as memory, memory.open() as source:
        assert source.count == 1 and source.nodata == FlandersLandCoverService.NODATA
        return source.read(1)


def test_acquisition_maps_legend_colours_to_classes_and_records_provenance(monkeypatch) -> None:
    result, captured, calls = acquire(monkeypatch, lambda x: BUILDINGS if x < 200_100 else TREES)

    query = parse_qs(urlsplit(calls[0]).query)
    assert query["COVERAGE"] == ["BBK1_21"] and query["INTERPOLATION"] == ["nearest neighbor"]
    classes = stored_classes(captured)
    valid = classes[classes != FlandersLandCoverService.NODATA]
    assert set(np.unique(valid)) == {1, 9}
    assert result["provider"] == FlandersLandCoverService.PROVIDER
    assert result["resolution_m"] == 2.0
    assert captured["source_name"] == "digitaal_vlaanderen_land_cover"
    assert captured["derived_product_key"] == "bbk_land_cover_2021"
    assert captured["source_metadata"]["classes_present"] == [1, 9]
    assert captured["provenance_metadata"]["colour_to_class"] == "official_legend_exact_match"
    colors = captured["source_metadata"]["class_colors"]
    assert colors[1] == "#af0000" and colors[9] == "#00c800"
    assert set(colors) == set(captured["source_metadata"]["class_labels"])


def test_colour_outside_the_legend_fails_closed(monkeypatch) -> None:
    with pytest.raises(AppError) as error:
        acquire(monkeypatch, lambda x: (12, 34, 56))
    assert error.value.code == "FLANDERS_LAND_COVER_UNKNOWN_COLOUR"
    assert error.value.details["unknown_rgb"] == [[12, 34, 56]]


def test_selection_outside_flanders_reports_no_data_instead_of_zero(monkeypatch) -> None:
    with pytest.raises(AppError) as error:
        acquire(monkeypatch, lambda x: OUTSIDE)
    assert error.value.code == "FLANDERS_LAND_COVER_NO_VALID_DATA"


def test_large_windows_are_fetched_in_aligned_tiles(monkeypatch) -> None:
    monkeypatch.setattr(FlandersLandCoverService, "WCS_TILE_PIXELS", 40)
    _result, captured, calls = acquire(monkeypatch, lambda x: BUILDINGS if x < 200_100 else TREES)

    assert len(calls) > 1
    classes = stored_classes(captured)
    assert not np.any(classes == 0)
    assert captured["provenance_metadata"]["validation"]["tile_count"] == len(calls)


def test_oversized_selection_is_refused_before_any_request(monkeypatch) -> None:
    with pytest.raises(AppError) as error:
        acquire(monkeypatch, lambda x: BUILDINGS, side_m=3_000.0, flanders_land_cover_max_side_m=2_000.0)
    assert error.value.code == "FLANDERS_LAND_COVER_SELECTION_TOO_LARGE"


def test_analysis_reports_the_official_summary_classes(tmp_path) -> None:
    project_id, dataset_id = uuid4(), uuid4()
    classes = np.full((10, 10), FlandersLandCoverService.NODATA, dtype="uint8")
    classes[:, 0:2] = 1   # buildings
    classes[:, 2:4] = 2   # roads
    classes[:, 4:6] = 9   # trees
    classes[:, 6:7] = 12  # trees in a road surface
    classes[:, 7:8] = 10  # grass on an agricultural parcel
    classes[:, 8:9] = 7   # cropland
    classes[:, 9:10] = 5  # water
    path = tmp_path / "bbk.tif"
    with MemoryFile() as memory:
        with memory.open(
            driver="GTiff", width=10, height=10, count=1, dtype="uint8", crs="EPSG:31370",
            transform=from_origin(200_000, 210_020, 2.0, 2.0), nodata=FlandersLandCoverService.NODATA,
        ) as output:
            output.write(classes, 1)
        path.write_bytes(memory.read())
    dataset = Dataset(
        id=dataset_id,
        project_id=project_id,
        name="bbk.tif",
        dataset_type="raster",
        source="official",
        source_name=FlandersLandCoverService.PROVIDER,
        source_metadata={"product_key": "bbk_land_cover_2021"},
        status="ready",
        storage_path=str(path),
    )
    result = FlandersLandCoverService.analyze(
        FakeSession({(Dataset, dataset_id): dataset}),
        project_id,
        dataset_id,
        ThematicRasterSelectionRequest(bbox=payload(side_m=20.0).bbox),
    )
    metrics = {item["metric_key"]: item["metric_value"] for item in result["summary"]["metrics"]}

    cell = 2.0 * 2.0 / 10_000
    assert result["valid_cell_count"] == 100
    assert metrics["land_cover_observed_area_ha"] == pytest.approx(100 * cell)
    assert metrics["building_cover_area_ha"] == pytest.approx(20 * cell)
    assert metrics["artificial_cover_area_ha"] == pytest.approx(40 * cell)
    assert metrics["forest_cover_area_ha"] == pytest.approx(30 * cell)
    assert metrics["grass_shrub_cover_area_ha"] == pytest.approx(10 * cell)
    assert metrics["cropland_cover_area_ha"] == pytest.approx(10 * cell)
    assert metrics["surface_water_area_ha"] == pytest.approx(10 * cell)
    assert result["theme"] == "land_cover_use"


def test_legend_holds_sixteen_distinct_classes_and_every_summary_class_is_known() -> None:
    colours = FlandersLandCoverService.CLASS_COLORS
    assert sorted(colours) == list(range(1, 17)) == sorted(FlandersLandCoverService.CLASS_LABELS)
    assert len(set(colours.values())) == 16 and FlandersLandCoverService.OUTSIDE_COLOR not in colours.values()
    for _key, _label, classes in FlandersLandCoverService.METRIC_SPECS:
        assert set(classes) <= set(colours)


def test_provider_is_registered_for_flanders_land_cover_and_regional_partitions() -> None:
    definition = SourceRegistryService.definition_for("digitaal_vlaanderen_land_cover")
    assert definition.authority_name == "Digitaal Vlaanderen"
    assert "digitaal_vlaanderen_land_cover" in FLANDERS_THEME_DATASETS["land_cover_use"]
    assert AoiOperationService._partition_side("flanders_land_cover", None) > 0
