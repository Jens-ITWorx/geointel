"""Large selections are analysed over every stored partition, each cell once.

A region-sized selection is acquired as several partitions whose extents
overlap slightly. These tests pin the three ways that used to go wrong: only
the first partition answering for the whole selection, overlapping cells
counted twice, and an uncovered part of the selection passing as complete.
"""

from __future__ import annotations

from uuid import uuid4

import numpy as np
import pytest
import rasterio
from pyproj import Transformer
from rasterio.transform import from_origin

from app.core.config import Settings
from app.core.errors import AppError
from app.models import Dataset
from app.schemas.dhmv import TerrainPartitionSelectionRequest
from app.schemas.flood_hazard import FloodHazardPartitionSelectionRequest
from app.schemas.thematic_raster import ThematicRasterSelectionRequest
from app.services.flanders_land_cover_service import FlandersLandCoverService
from app.services.flood_hazard_analysis_service import FloodHazardAnalysisService
from app.services.raster_partition_stream import StreamingDistribution
from app.services.terrain_analysis_service import TerrainAnalysisService
from app.services.thematic_raster_acquisition_service import ThematicRasterAcquisitionService
from app.services.thematic_raster_analysis_service import ThematicRasterAnalysisService
from app.services.walous_land_cover_service import WalousLandCoverService


class _Query:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, *_args):
        return self

    def all(self):
        return list(self.rows)


class _Session:
    """Serves a fixed set of datasets, as the project query would."""

    def __init__(self, datasets):
        self.datasets = {dataset.id: dataset for dataset in datasets}

    def get(self, _model, row_id):
        return self.datasets.get(row_id)

    def query(self, _model):
        return _Query(self.datasets.values())


def _write(path, *, crs, left, bottom, right, top, resolution, value, dtype="float32", nodata=-9999.0, grid=None):
    width = round((right - left) / resolution)
    height = round((top - bottom) / resolution)
    values = grid if grid is not None else np.full((height, width), value, dtype=dtype)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=width,
        height=height,
        count=1,
        dtype=dtype,
        crs=crs,
        transform=from_origin(left, top, resolution, resolution),
        nodata=nodata,
    ) as target:
        target.write(values.astype(dtype), 1)


def _selection(crs: str, left: float, bottom: float, right: float, top: float) -> dict:
    to_wgs84 = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    min_x, min_y = to_wgs84.transform(left, bottom)
    max_x, max_y = to_wgs84.transform(right, top)
    return {"min_x": min_x, "min_y": min_y, "max_x": max_x, "max_y": max_y, "crs": "EPSG:4326"}


def _selection_area_ha(crs: str, bbox: dict) -> float:
    from shapely.geometry import box
    from shapely.ops import transform

    to_metric = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    return transform(to_metric.transform, box(bbox["min_x"], bbox["min_y"], bbox["max_x"], bbox["max_y"])).area / 10_000


def _dataset(project_id, path, *, source_name: str, metadata: dict) -> Dataset:
    return Dataset(
        id=uuid4(),
        project_id=project_id,
        area_id=None,
        name=path.name,
        dataset_type="raster",
        source="official source",
        source_name=source_name,
        source_metadata=metadata,
        status="ready",
        storage_path=str(path),
    )


def _metrics(result: dict) -> dict[str, float]:
    return {item["metric_key"]: item["metric_value"] for item in result["summary"]["metrics"]}


def _overlapping_forest_partitions(tmp_path, project_id):
    """Two forest partitions that overlap by 100 m, plus a 4 km selection."""

    product = ThematicRasterAcquisitionService._products()["forest_land_use_2025"]
    metadata = {"product_key": product.key, "coverage_id": product.coverage_id}
    left = tmp_path / "forest-left.tif"
    right = tmp_path / "forest-right.tif"
    # The selection spans x 200 000-204 000; the partitions meet with overlap.
    _write(left, crs="EPSG:31370", left=199_900, bottom=209_900, right=202_100, top=212_100, resolution=10, value=1)
    _write(right, crs="EPSG:31370", left=202_000, bottom=209_900, right=204_100, top=212_100, resolution=10, value=1)
    datasets = [
        _dataset(project_id, left, source_name=ThematicRasterAcquisitionService.PROVIDER, metadata=metadata),
        _dataset(project_id, right, source_name=ThematicRasterAcquisitionService.PROVIDER, metadata=metadata),
    ]
    bbox = _selection("EPSG:31370", 200_000, 210_000, 204_000, 212_000)
    return datasets, bbox


def test_thematic_partitions_count_each_overlapping_cell_once(tmp_path) -> None:
    project_id = uuid4()
    datasets, bbox = _overlapping_forest_partitions(tmp_path, project_id)
    payload = ThematicRasterSelectionRequest(bbox=bbox, dataset_ids=[dataset.id for dataset in datasets])

    result = ThematicRasterAnalysisService.analyze(
        _Session(datasets), project_id, datasets[0].id, payload, settings=Settings(_env_file=None)
    )

    expected_ha = _selection_area_ha("EPSG:31370", bbox)
    forest_ha = _metrics(result)["forest_area_ha"]
    # Double counting the 100 m overlap would add about 20 ha (2.5 %).
    assert forest_ha == pytest.approx(expected_ha, rel=0.005)
    assert result["partition_count"] == 2
    assert set(result["dataset_ids"]) == {str(dataset.id) for dataset in datasets}
    assert result["coverage_ratio"] == pytest.approx(1.0, abs=0.001)
    assert "elke rastercel van de selectie telt één keer" in result["limitation_message"]
    assert "niet meegerekend" not in result["limitation_message"]


def test_one_partition_cannot_answer_for_the_whole_selection_unannounced(tmp_path) -> None:
    project_id = uuid4()
    datasets, bbox = _overlapping_forest_partitions(tmp_path, project_id)
    payload = ThematicRasterSelectionRequest(bbox=bbox)

    result = ThematicRasterAnalysisService.analyze(
        _Session(datasets), project_id, datasets[0].id, payload, settings=Settings(_env_file=None)
    )

    # The first partition covers about 52 % of the selection and says so.
    assert result["coverage_ratio"] == pytest.approx(0.525, abs=0.02)
    assert "dekt 52" in result["limitation_message"]
    assert "de rest is niet meegerekend" in result["limitation_message"]


def test_partitions_that_leave_a_gap_report_the_uncovered_share(tmp_path) -> None:
    project_id = uuid4()
    datasets, _bbox = _overlapping_forest_partitions(tmp_path, project_id)
    # Stretch the selection 4 km further east, where no partition exists.
    bbox = _selection("EPSG:31370", 200_000, 210_000, 208_000, 212_000)
    payload = ThematicRasterSelectionRequest(bbox=bbox, dataset_ids=[dataset.id for dataset in datasets])

    result = ThematicRasterAnalysisService.analyze(
        _Session(datasets), project_id, datasets[0].id, payload, settings=Settings(_env_file=None)
    )

    assert result["coverage_ratio"] == pytest.approx(0.5125, abs=0.01)
    assert "De partities dekken 51" in result["limitation_message"]
    assert _metrics(result)["forest_area_ha"] == pytest.approx(_selection_area_ha("EPSG:31370", bbox) * 0.5125, rel=0.01)


def test_partitions_of_another_product_are_refused(tmp_path) -> None:
    project_id = uuid4()
    datasets, bbox = _overlapping_forest_partitions(tmp_path, project_id)
    other = ThematicRasterAcquisitionService._products()["open_space_2022"]
    datasets[1].source_metadata = {"product_key": other.key, "coverage_id": other.coverage_id}
    payload = ThematicRasterSelectionRequest(bbox=bbox, dataset_ids=[dataset.id for dataset in datasets])

    with pytest.raises(AppError) as error:
        ThematicRasterAnalysisService.analyze(
            _Session(datasets), project_id, datasets[0].id, payload, settings=Settings(_env_file=None)
        )

    assert error.value.code == "RASTER_PARTITION_SOURCE_MISMATCH"


def test_flanders_land_cover_partitions_add_class_areas_without_overlap(tmp_path) -> None:
    project_id = uuid4()
    metadata = {"product_key": "bbk_land_cover_2021"}
    left = tmp_path / "bbk-left.tif"
    right = tmp_path / "bbk-right.tif"
    # Class 9 (trees) on the left, class 7 (cropland) on the right.
    _write(left, crs="EPSG:31370", left=199_900, bottom=209_900, right=202_100, top=212_100, resolution=10, value=9, dtype="uint8", nodata=255)
    _write(right, crs="EPSG:31370", left=202_000, bottom=209_900, right=204_100, top=212_100, resolution=10, value=7, dtype="uint8", nodata=255)
    datasets = [
        _dataset(project_id, left, source_name=FlandersLandCoverService.PROVIDER, metadata=metadata),
        _dataset(project_id, right, source_name=FlandersLandCoverService.PROVIDER, metadata=metadata),
    ]
    bbox = _selection("EPSG:31370", 200_000, 210_000, 204_000, 212_000)
    payload = ThematicRasterSelectionRequest(bbox=bbox, dataset_ids=[dataset.id for dataset in datasets])

    result = FlandersLandCoverService.analyze(_Session(datasets), project_id, datasets[1].id, payload)

    metrics = _metrics(result)
    total_ha = _selection_area_ha("EPSG:31370", bbox)
    assert metrics["land_cover_observed_area_ha"] == pytest.approx(total_ha, rel=0.005)
    assert metrics["forest_cover_area_ha"] + metrics["cropland_cover_area_ha"] == pytest.approx(
        metrics["land_cover_observed_area_ha"], abs=0.01
    )
    # The 100 m overlap goes once to whichever partition comes first: trees
    # then cover 52.5 % (left first) or 50 % (right first) of the selection.
    forest_share = metrics["forest_cover_area_ha"] / total_ha
    assert min(abs(forest_share - 0.525), abs(forest_share - 0.5)) < 0.005
    assert result["partition_count"] == 2


def test_walous_partitions_in_lambert_2008_are_combined(tmp_path) -> None:
    project_id = uuid4()
    metadata = {"product_key": "walous_land_cover_2023"}
    left = tmp_path / "walous-left.tif"
    right = tmp_path / "walous-right.tif"
    _write(left, crs="EPSG:3812", left=679_900, bottom=609_900, right=682_100, top=612_100, resolution=10, value=7, dtype="uint8", nodata=255)
    _write(right, crs="EPSG:3812", left=682_000, bottom=609_900, right=684_100, top=612_100, resolution=10, value=5, dtype="uint8", nodata=255)
    datasets = [
        _dataset(project_id, left, source_name=WalousLandCoverService.PROVIDER, metadata=metadata),
        _dataset(project_id, right, source_name=WalousLandCoverService.PROVIDER, metadata=metadata),
    ]
    bbox = _selection("EPSG:3812", 680_000, 610_000, 684_000, 612_000)
    payload = ThematicRasterSelectionRequest(bbox=bbox, dataset_ids=[dataset.id for dataset in datasets])

    result = WalousLandCoverService.analyze(_Session(datasets), project_id, datasets[0].id, payload)

    metrics = _metrics(result)
    total_ha = _selection_area_ha("EPSG:3812", bbox)
    assert metrics["land_cover_observed_area_ha"] == pytest.approx(total_ha, rel=0.005)
    assert metrics["surface_water_area_ha"] + metrics["permanent_herbaceous_cover_area_ha"] == pytest.approx(
        metrics["land_cover_observed_area_ha"], abs=0.01
    )


def _terrain_partitions(tmp_path, project_id):
    metadata = {"product_key": "dtm_1m", "surface_model": "terrain"}
    rng = np.random.default_rng(7)
    datasets = []
    for index, (left, right) in enumerate(((199_900, 202_100), (202_000, 204_100))):
        path = tmp_path / f"terrain-{index}.tif"
        grid = rng.uniform(10.0, 60.0, size=(round(2_200 / 5), round((right - left) / 5)))
        _write(path, crs="EPSG:31370", left=left, bottom=209_900, right=right, top=212_100, resolution=5, value=0, grid=grid)
        datasets.append(_dataset(project_id, path, source_name="digitaal_vlaanderen_dhmv", metadata=metadata))
    bbox = _selection("EPSG:31370", 200_000, 210_000, 204_000, 212_000)
    return datasets, bbox


def test_terrain_beyond_the_mosaic_budget_streams_to_the_same_answer(tmp_path) -> None:
    project_id = uuid4()
    datasets, bbox = _terrain_partitions(tmp_path, project_id)
    payload = TerrainPartitionSelectionRequest(
        bbox=bbox, product_key="dtm_1m", dataset_ids=[dataset.id for dataset in datasets]
    )

    exact = TerrainAnalysisService.analyze_partitions(
        _Session(datasets), project_id, payload, settings=Settings(_env_file=None)
    )
    # A budget below the 800 x 400 cell selection forces the streaming path.
    streamed = TerrainAnalysisService.analyze_partitions(
        _Session(datasets), project_id, payload, settings=Settings(_env_file=None, DHMV_MAX_PIXELS=200_000)
    )

    exact_metrics, streamed_metrics = _metrics(exact), _metrics(streamed)
    assert streamed["partition_count"] == 2
    assert streamed["sample_count"] == pytest.approx(exact["sample_count"], rel=0.005)
    # The mosaic resamples onto a selection-aligned grid; streaming reads the
    # native cells. Both describe the same surface to well within 0.1 m.
    for key in (
        "terrain_elevation_mean_m",
        "terrain_elevation_min_m",
        "terrain_elevation_max_m",
        "terrain_elevation_p10_m",
        "terrain_elevation_p90_m",
    ):
        assert streamed_metrics[key] == pytest.approx(exact_metrics[key], abs=0.1)
    assert "elke rastercel van de selectie telt één keer" in streamed["limitation_message"]
    assert "gemeentelijke rasterpartities" in exact["limitation_message"]


def test_flood_hazard_beyond_the_mosaic_budget_streams_counts_exactly(tmp_path) -> None:
    project_id = uuid4()
    metadata = {"product_key": "pluviaal_current_t100"}
    datasets = []
    for index, (left, right, depth) in enumerate(((199_900, 202_100, 0.5), (202_000, 204_100, 0.0))):
        path = tmp_path / f"flood-{index}.tif"
        _write(path, crs="EPSG:31370", left=left, bottom=209_900, right=right, top=212_100, resolution=5, value=depth)
        datasets.append(_dataset(project_id, path, source_name="vmm_flood_hazard", metadata=metadata))
    bbox = _selection("EPSG:31370", 200_000, 210_000, 204_000, 212_000)
    payload = FloodHazardPartitionSelectionRequest(
        bbox=bbox, product_key="pluviaal_current_t100", dataset_ids=[dataset.id for dataset in datasets]
    )

    exact = FloodHazardAnalysisService.analyze_partitions(
        _Session(datasets), project_id, payload, settings=Settings(_env_file=None)
    )
    streamed = FloodHazardAnalysisService.analyze_partitions(
        _Session(datasets), project_id, payload, settings=Settings(_env_file=None, FLOOD_HAZARD_MAX_PIXELS=200_000)
    )

    exact_metrics, streamed_metrics = _metrics(exact), _metrics(streamed)
    assert streamed_metrics["modelled_inundated_area_ha"] == pytest.approx(
        exact_metrics["modelled_inundated_area_ha"], rel=0.01
    )
    assert streamed_metrics["modelled_depth_mean_m"] == pytest.approx(0.5)
    assert streamed["data_coverage_ratio"] == pytest.approx(1.0, abs=0.002)
    assert streamed["partition_count"] == 2


def test_streaming_distribution_is_exact_until_its_limit_then_bounded() -> None:
    values = np.linspace(0.0, 100.0, 10_001)
    exact = StreamingDistribution(lower=0.0, upper=100.0, step=0.01, exact_limit=1_000_000)
    binned = StreamingDistribution(lower=0.0, upper=100.0, step=0.01, exact_limit=1_000)
    for chunk in np.array_split(values, 7):
        exact.add(chunk)
        binned.add(chunk)

    assert not exact.approximate
    assert binned.approximate
    for q in (10, 50, 90):
        assert exact.percentile(q) == pytest.approx(np.percentile(values, q))
        assert binned.percentile(q) == pytest.approx(np.percentile(values, q), abs=0.01)
    assert binned.mean() == pytest.approx(values.mean())
    assert (binned.minimum, binned.maximum) == (0.0, 100.0)
    assert exact.method("percentile_90") == "percentile_90"
    assert binned.method("percentile_90") == "percentile_90_histogram_0_01"


def test_spw_terrain_partitions_are_combined_in_lambert_2008(tmp_path) -> None:
    project_id = uuid4()
    metadata = {
        "product_key": "spw_mnt_1m_2021_2022",
        "surface_model": "terrain",
        "vertical_unit_label": "m DNG",
    }
    datasets = []
    for index, (left, right, height) in enumerate(((679_900, 682_100, 100.0), (682_000, 684_100, 200.0))):
        path = tmp_path / f"spw-{index}.tif"
        _write(path, crs="EPSG:3812", left=left, bottom=609_900, right=right, top=612_100, resolution=5, value=height)
        datasets.append(_dataset(project_id, path, source_name="spw_terrain", metadata=metadata))
    bbox = _selection("EPSG:3812", 680_000, 610_000, 684_000, 612_000)
    payload = TerrainPartitionSelectionRequest(
        bbox=bbox, product_key="spw_mnt_1m_2021_2022", dataset_ids=[dataset.id for dataset in datasets]
    )

    for settings in (Settings(_env_file=None), Settings(_env_file=None, SPW_TERRAIN_MAX_PIXELS=200_000)):
        result = TerrainAnalysisService.analyze_partitions(_Session(datasets), project_id, payload, settings=settings)
        metrics = _metrics(result)
        assert result["partition_count"] == 2
        assert result["product_key"] == "spw_mnt_1m_2021_2022"
        assert result["summary"]["metric_unit"] == "m DNG"
        assert "DNG" in result["vertical_reference"]
        assert (metrics["terrain_elevation_min_m"], metrics["terrain_elevation_max_m"]) == (100.0, 200.0)
        assert metrics["terrain_elevation_mean_m"] == pytest.approx(150.0, abs=2.5)
