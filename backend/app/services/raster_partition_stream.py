"""Analysing a large selection one stored raster partition at a time.

A region-sized selection is acquired as many bounded partitions. Each partition
dataset covers its own grid cell plus a small margin, because the request is a
WGS84 envelope around a Lambert cell, so neighbouring partitions overlap.

Building one mosaic of every partition is exact but its memory grows with the
selection, so it stops at the provider's pixel budget. Analysing only the first
partition is cheap but silently answers for a fraction of the selection.

This module walks the partitions one by one instead. Every partition receives
the part of the selection that falls inside its own extent and that no earlier
partition claimed, so each cell of the selection is counted exactly once,
whatever the overlap. Memory stays bounded by one partition. The part of the
selection that no partition covers is measured and reported, never ignored.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from pyproj import Transformer
from shapely.geometry import box, mapping

from app.core.errors import AppError
from app.models import Dataset
from app.utils.geometry import project_selection

# Below this share of the selection the partitions are reported as incomplete.
COMPLETE_COVERAGE_RATIO = 0.999
MAX_STREAMED_PARTITIONS = 4096


def load_partition_datasets(
    db,
    project_id: UUID,
    dataset_ids: list[UUID],
    *,
    source_name: str,
    product_key: str,
) -> list[Dataset]:
    """Load the named partitions and prove they are one governed product."""

    unique_ids = list(dict.fromkeys(dataset_ids))
    if len(unique_ids) > MAX_STREAMED_PARTITIONS:
        raise AppError(
            code="RASTER_PARTITION_LIMIT_EXCEEDED",
            message="The selection intersects too many raster partitions",
            details={"partition_count": len(unique_ids), "max_partitions": MAX_STREAMED_PARTITIONS},
            status_code=422,
        )
    rows = (
        db.query(Dataset)
        .filter(Dataset.project_id == project_id, Dataset.id.in_(unique_ids))
        .all()
    )
    if len(rows) != len(unique_ids):
        raise AppError(
            code="RASTER_PARTITIONS_NOT_FOUND",
            message="Not every requested raster partition exists in this project",
            details={"requested_count": len(unique_ids), "found_count": len(rows)},
            status_code=404,
        )
    mismatched = [
        str(dataset.id)
        for dataset in rows
        if dataset.source_name != source_name
        or dataset.dataset_type != "raster"
        or dataset.status != "ready"
        or not dataset.storage_path
        or not Path(dataset.storage_path).is_file()
        or str((dataset.source_metadata or {}).get("product_key") or "") != product_key
    ]
    if mismatched:
        raise AppError(
            code="RASTER_PARTITION_SOURCE_MISMATCH",
            message="Every requested raster partition must be a ready dataset of the same governed product",
            details={"mismatched_dataset_ids": mismatched, "product_key": product_key},
            status_code=409,
        )
    rows.sort(key=lambda dataset: (str(dataset.area_id or ""), str(dataset.id)))
    return rows


def extent_coverage_ratio(selection, analysed) -> float:
    """Share of a selection that one raster's extent actually covers."""

    area = float(selection.area)
    if area <= 0:
        return 1.0
    return min(1.0, float(analysed.area) / area)


def extent_note(ratio: float) -> str | None:
    """Say so when a single raster answers for only part of the selection."""

    if ratio >= COMPLETE_COVERAGE_RATIO:
        return None
    share = math.floor(ratio * 1000) / 10
    return f"Deze rasteruitsnede dekt {share:.1f} % van de selectie; de rest is niet meegerekend."


@dataclass(frozen=True)
class PartitionWindow:
    """The cells of one partition that belong to this selection."""

    dataset: Dataset
    band: Any
    selected: Any
    transform: Any
    resolution_x: float
    resolution_y: float
    nodata: float | None

    @property
    def cell_area_m2(self) -> float:
        return self.resolution_x * self.resolution_y


class RasterPartitionStream:
    """Yield each partition's own share of a selection, counting cells once.

    Iterate it once. Afterwards ``coverage_ratio`` states which share of the
    selection the partitions covered at all.
    """

    def __init__(self, datasets: list[Dataset], selection_4326, *, max_pixels_per_partition: int):
        if not datasets:
            raise AppError(
                code="RASTER_PARTITIONS_NOT_FOUND",
                message="No persisted raster partitions cover this selection",
                status_code=404,
            )
        self.datasets = datasets
        self.selection_4326 = selection_4326
        self.max_pixels_per_partition = max_pixels_per_partition
        self.selection_area: float = 0.0
        self.covered_area: float = 0.0
        self.resolution_x: float = 0.0
        self.resolution_y: float = 0.0
        self.contributing: list[Dataset] = []

    @property
    def coverage_ratio(self) -> float:
        if self.selection_area <= 0:
            return 0.0
        return min(1.0, self.covered_area / self.selection_area)

    @property
    def complete(self) -> bool:
        return self.coverage_ratio >= COMPLETE_COVERAGE_RATIO

    def limitation_note(self) -> str:
        """State how the result was assembled, and any part left out."""

        note = (
            f"Berekend over {len(self.datasets)} opgeslagen rasterpartities; "
            "elke rastercel van de selectie telt één keer."
        )
        if not self.complete:
            share = math.floor(self.coverage_ratio * 1000) / 10
            note += (
                f" De partities dekken {share:.1f} % van de selectie; "
                "de rest is niet meegerekend."
            )
        return note

    def __iter__(self) -> Iterator[PartitionWindow]:
        try:
            import numpy as np
            import rasterio
            from rasterio.features import geometry_mask
            from rasterio.mask import mask
        except ImportError as exc:
            raise AppError(
                code="RASTER_PROCESSING_UNAVAILABLE",
                message="Rasterio and numpy are required for partitioned raster analysis",
                status_code=503,
            ) from exc

        crs = None
        selection = None
        claimed = None
        for index, dataset in enumerate(self.datasets):
            try:
                with rasterio.open(dataset.storage_path) as source:
                    resolution_x = abs(float(source.res[0]))
                    resolution_y = abs(float(source.res[1]))
                    if source.crs is None or source.count < 1:
                        raise AppError(
                            code="RASTER_PARTITION_MISMATCH",
                            message="Raster partitions do not share the governed CRS and band layout",
                            details={"invalid_partition_indexes": [index]},
                            status_code=409,
                        )
                    if crs is None:
                        crs = source.crs
                        transformer = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
                        selection = project_selection(transformer.transform, self.selection_4326)
                        self.selection_area = float(selection.area)
                        self.resolution_x, self.resolution_y = resolution_x, resolution_y
                    elif source.crs != crs or not (
                        math.isclose(resolution_x, self.resolution_x, rel_tol=0.001, abs_tol=0.01)
                        and math.isclose(resolution_y, self.resolution_y, rel_tol=0.001, abs_tol=0.01)
                    ):
                        raise AppError(
                            code="RASTER_PARTITION_MISMATCH",
                            message="Raster partitions do not share one CRS and analysis resolution",
                            details={"invalid_partition_indexes": [index]},
                            status_code=409,
                        )
                    footprint = box(*source.bounds)
                    share = selection.intersection(footprint)
                    if claimed is not None and not share.is_empty:
                        share = share.difference(claimed)
                    claimed = footprint if claimed is None else claimed.union(footprint)
                    if share.is_empty or share.area <= 0:
                        continue
                    min_x, min_y, max_x, max_y = share.bounds
                    pixel_count = math.ceil((max_x - min_x) / resolution_x) * math.ceil((max_y - min_y) / resolution_y)
                    if pixel_count > self.max_pixels_per_partition:
                        raise AppError(
                            code="RASTER_PARTITION_TOO_LARGE",
                            message="One stored raster partition exceeds the per-partition analysis budget",
                            details={"pixel_count": pixel_count, "max_pixels": self.max_pixels_per_partition},
                            status_code=422,
                        )
                    clipped, transform = mask(source, [mapping(share)], crop=True, filled=False, indexes=[1])
                    band = np.ma.asarray(clipped[0])
                    selected = geometry_mask([mapping(share)], out_shape=band.shape, transform=transform, invert=True)
                    nodata = None if source.nodata is None else float(source.nodata)
            except AppError:
                raise
            except Exception as exc:
                raise AppError(
                    code="RASTER_PARTITION_ANALYSIS_FAILED",
                    message="A persisted raster partition could not be read for this selection",
                    details={"reason": str(exc), "dataset_id": str(dataset.id)},
                    status_code=500,
                ) from exc
            self.contributing.append(dataset)
            yield PartitionWindow(
                dataset=dataset,
                band=band,
                selected=selected,
                transform=transform,
                resolution_x=resolution_x,
                resolution_y=resolution_y,
                nodata=nodata,
            )
        if selection is not None and claimed is not None:
            self.covered_area = float(selection.intersection(claimed).area)


class StreamingDistribution:
    """Mean, extremes and percentiles of values that arrive in chunks.

    Values are kept exactly up to ``exact_limit``; past that they move into a
    fixed histogram so memory stays bounded. Mean, minimum and maximum stay
    exact either way. ``approximate`` tells whether percentiles came from the
    histogram, so the result can say so.
    """

    def __init__(self, *, lower: float, upper: float, step: float, exact_limit: int = 4_000_000):
        self.lower = float(lower)
        self.step = float(step)
        self.bin_count = max(1, math.ceil((float(upper) - self.lower) / self.step))
        self.exact_limit = exact_limit
        self.count = 0
        self.total = 0.0
        self.minimum = math.inf
        self.maximum = -math.inf
        self._chunks: list[Any] = []
        self._histogram = None

    @property
    def approximate(self) -> bool:
        return self._histogram is not None

    def add(self, values) -> None:
        import numpy as np

        array = np.asarray(values, dtype="float64").ravel()
        if array.size == 0:
            return
        self.count += int(array.size)
        self.total += float(array.sum())
        self.minimum = min(self.minimum, float(array.min()))
        self.maximum = max(self.maximum, float(array.max()))
        if self._histogram is None:
            self._chunks.append(array)
            if self.count > self.exact_limit:
                self._histogram = np.zeros(self.bin_count, dtype="int64")
                for chunk in self._chunks:
                    self._bin(chunk)
                self._chunks = []
        else:
            self._bin(array)

    def _bin(self, array) -> None:
        import numpy as np

        indexes = np.clip(np.floor((array - self.lower) / self.step), 0, self.bin_count - 1).astype("int64")
        self._histogram += np.bincount(indexes, minlength=self.bin_count)

    def mean(self) -> float:
        return self.total / self.count

    def percentile(self, q: float) -> float:
        import numpy as np

        if self._histogram is None:
            return float(np.percentile(np.concatenate(self._chunks), q))
        rank = math.floor(q / 100.0 * (self.count - 1))
        cumulative = np.cumsum(self._histogram)
        bin_index = int(np.searchsorted(cumulative, rank + 1))
        value = self.lower + (bin_index + 0.5) * self.step
        return min(self.maximum, max(self.minimum, value))

    def method(self, base: str) -> str:
        """Name the aggregation, flagging histogram percentiles."""

        if not self.approximate:
            return base
        return f"{base}_histogram_{self.step:g}".replace(".", "_")
