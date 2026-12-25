from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field

from .operations import VectorSelectionBBox


class ThematicRasterAcquireRequest(BaseModel):
    bbox: VectorSelectionBBox
    area_id: UUID | None = None
    product_key: str
    force_refresh: bool = False


class ThematicRasterProductRead(BaseModel):
    key: str
    display_name: str
    theme: str
    metric_kind: str
    coverage_id: str
    native_resolution_m: float
    source_crs: str
    source_value_unit: str
    observation_year: int
    source_version: str
    catalog_url: str
    attribution: str
    license_note: str
    legend_min_label: str
    legend_max_label: str
    included_source_values: list[int]
    limitation_message: str
    analysis_resolution_m: float | None = None
    coverage_zones: list[str] = Field(default_factory=list)
    configured: bool = True
    status: str = "configured"


class WalousAcquisitionResult(BaseModel):
    output_dataset_id: UUID
    reused: bool
    provider: str
    product_key: str
    display_name: str
    theme: str
    metric_kind: str
    resolution_m: float
    width: int
    height: int
    valid_pixel_count: int
    bbox_epsg4326: list[float]
    bbox_epsg3812: list[float]
    observation_year: int
    source_value_unit: str
    attribution: str
    limitation_message: str


class ThematicRasterAcquisitionResult(BaseModel):
    output_dataset_id: UUID
    reused: bool
    provider: str
    product_key: str
    display_name: str
    theme: str
    metric_kind: str
    coverage_id: str
    resolution_m: float
    width: int
    height: int
    valid_pixel_count: int
    bbox_epsg4326: list[float]
    bbox_epsg31370: list[float]
    observation_year: int
    source_value_unit: str
    attribution: str
    limitation_message: str


class ThematicRasterSelectionRequest(BaseModel):
    bbox: VectorSelectionBBox
    area_id: UUID | None = None
    # A large selection is acquired as several partitions of one product. Name
    # them all so the analysis covers the whole selection, each cell once.
    dataset_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=4096)


class ThematicRasterMetric(BaseModel):
    metric_key: str
    metric_label: str
    metric_value: float
    metric_unit: str
    aggregation_method: str
    derived: bool = True
    is_estimate: bool = True


class ThematicRasterSelectionSummary(BaseModel):
    metric_label: str
    metric_value: float
    metric_unit: str
    aggregation_method: str
    primary_metric_key: str
    metrics: list[ThematicRasterMetric]


class ThematicRasterSelectionResponse(BaseModel):
    dataset_id: UUID
    dataset_ids: list[UUID] = Field(default_factory=list)
    partition_count: int = 1
    product_key: str
    theme: str
    metric_kind: str
    selection_bbox: VectorSelectionBBox
    selection_area_id: UUID | None = None
    selected_cell_count: int
    valid_cell_count: int
    coverage_ratio: float
    # Set when the drawn selection is smaller than one source cell and the
    # analysis was widened to the cells it touches, so the value covers more
    # ground than was requested.
    cell_selection_warning: str | None = None
    resolution_m: float
    observation_year: int
    summary: ThematicRasterSelectionSummary
    unsupported_metrics: list[str]
    limitation_message: str
    generated_at: str
