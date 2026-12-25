from __future__ import annotations

from pydantic import BaseModel


class SourceStockProductStatus(BaseModel):
    provider: str
    product_key: str
    zone: str
    enabled: bool
    max_age_days: int
    cell_count: int
    ready: int
    stale: int
    failed: int
    missing: int
    feature_count: int
    stored_bytes: int
    oldest_fetched_at: str | None = None
    newest_fetched_at: str | None = None


class SourceStockWindow(BaseModel):
    start_hour: int
    end_hour: int
    timezone: str
    open: bool


class SourceStockStatus(BaseModel):
    enabled: bool
    fill_enabled: bool
    cell_size_m: int
    window: SourceStockWindow
    products: list[SourceStockProductStatus]
    disk_free_gb: float | None = None
    min_free_gb: float
    active: bool
    paused_reason: str | None = None
    last_tile: str | None = None
    last_tile_at: str | None = None
    last_error: str | None = None
