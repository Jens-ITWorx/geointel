"""Stored source stock on a fixed national grid.

See ``docs/GRB_FLANDERS_STOCK_PLAN.md``. Objects of a heavy vector source are
fetched once per 5 km EPSG:31370 grid cell and product, kept unclipped in
PostGIS with the request receipt, and reused by every selection that touches
the cell. A selection clips the stored objects locally through the same
normalisation and clipping code as a live fetch, so the results are the same.

Coverage argument: a cell's request box is the WGS84 envelope of the cell
grown by ``REQUEST_MARGIN_M``, so it covers the whole cell however the
service maps the box back to its own CRS. An object that intersects a
selection intersects it at a point inside some cell that intersects the
selection, so the object is in that cell's tile. The selection takes every
cell it intersects. A cell too dense for one request is fetched as four
quadrants, each with the same margin, which together cover the cell.
"""

from __future__ import annotations

import argparse
import logging
import math
import shutil
import sys
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import shapely
from geoalchemy2.shape import to_shape
from pyproj import Transformer
from shapely.geometry import box, shape
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.models import SourceStockTile
from app.services import source_stock_codec
from app.services.source_stock_codec import StockObject
from app.utils.geometry import project_selection

logger = logging.getLogger("geointel.source_stock")

_TO_METRIC = Transformer.from_crs("EPSG:4326", "EPSG:31370", always_xy=True)
_TO_WGS84 = Transformer.from_crs("EPSG:31370", "EPSG:4326", always_xy=True)

GRB = "grb"
OFFICIAL_VECTOR = "official_vector"


@dataclass(frozen=True)
class StockProduct:
    """One product kept in stock for one coverage zone."""

    provider: str
    product_key: str
    zone: str
    # A published edition that does not change between releases of the source.
    fixed_edition: bool = False
    # Fetch missing cells during a selection. Off where fetching whole cells
    # takes longer than the live request for the selection itself.
    fetch_missing: bool = False

    @property
    def ref(self) -> str:
        return f"{self.provider}/{self.product_key}"

    def max_age_days(self, settings: Settings) -> int:
        return int(
            settings.source_stock_fixed_edition_max_age_days
            if self.fixed_edition
            else settings.source_stock_max_age_days
        )

    def enabled(self, settings: Settings) -> bool:
        if not settings.source_stock_enabled:
            return False
        if self.provider == GRB:
            return bool(settings.grb_enabled)
        return bool(settings.official_vector_enabled) and {
            "spw_picc_buildings": bool(settings.spw_picc_enabled),
            "spw_flood_hazard_2021": bool(settings.spw_flood_hazard_enabled),
        }.get(self.product_key, True)


# In fill order: buildings and parcels carry most selections.
STOCK_PRODUCTS = (
    StockProduct(GRB, "buildings", "flanders", fetch_missing=True),
    StockProduct(GRB, "parcels", "flanders", fetch_missing=True),
    StockProduct(GRB, "roads", "flanders", fetch_missing=True),
    StockProduct(GRB, "water", "flanders", fetch_missing=True),
    StockProduct(OFFICIAL_VECTOR, "bwk_natura2000_2025", "flanders", fixed_edition=True),
    StockProduct(OFFICIAL_VECTOR, "spw_picc_buildings", "wallonia"),
    StockProduct(OFFICIAL_VECTOR, "aapd_cadastral_parcels", "wallonia"),
    StockProduct(OFFICIAL_VECTOR, "spw_flood_hazard_2021", "wallonia", fixed_edition=True),
)
_PRODUCTS = {(item.provider, item.product_key): item for item in STOCK_PRODUCTS}
_TOO_LARGE_CODES = {
    "SOURCE_STOCK_TILE_TOO_LARGE",
    "GRB_PROVIDER_RESPONSE_TOO_LARGE",
    "OFFICIAL_VECTOR_SELECTION_TOO_LARGE",
    "OFFICIAL_VECTOR_PROVIDER_RESPONSE_TOO_LARGE",
}


@dataclass(frozen=True)
class StockSelection:
    """Stored source objects whose bounding box meets one selection."""

    objects: list[StockObject]
    tiles: list[dict[str, Any]]
    fetched_tile_count: int
    cell_size_m: int

    def objects_of(self, collection: str) -> list[tuple[str, dict[str, Any], Any]]:
        return [item[1:4] for item in self.objects if item.collection == collection]

    @property
    def oldest_fetched_at(self) -> str:
        return min(tile["fetched_at"] for tile in self.tiles)

    def provenance(self) -> dict[str, Any]:
        """What a result built from the stock records about its tiles."""

        return {
            "stock_tiles": [
                {key: tile[key] for key in ("cell_id", "fetched_at", "feature_count", "page_count", "response_sha256")}
                for tile in self.tiles
            ],
            "stock_fetched_tile_count": self.fetched_tile_count,
            "stock_cell_size_m": self.cell_size_m,
            "source_fetched_at": self.oldest_fetched_at,
        }


class SourceStockService:
    # Grow each cell before taking its WGS84 envelope: EPSG:31370 is rotated
    # up to about 1.5 degrees against WGS84 at the edges of Belgium, and the
    # service may map the box back to its own CRS by its corners only.
    REQUEST_MARGIN_M = 200.0
    # A dense cell is split into quadrants at most this many times over.
    MAX_SPLIT_DEPTH = 3
    # The status calls the stock active when a tile was tried this recently.
    ACTIVE_WITHIN = timedelta(minutes=5)

    _paused_reason: str | None = None
    _zone_cells_cache: dict[str, tuple[Any, list[str]]] = {}

    @staticmethod
    def product(provider: str, product_key: str) -> StockProduct | None:
        return _PRODUCTS.get((provider, product_key))

    # -- grid ---------------------------------------------------------------

    @staticmethod
    def cell_id(ix: int, iy: int) -> str:
        return f"e{ix}n{iy}"

    @staticmethod
    def parse_cell_id(cell_id: str) -> tuple[int, int]:
        if not cell_id.startswith("e") or "n" not in cell_id:
            raise ValueError(f"Invalid stock cell id: {cell_id}")
        east, north = cell_id[1:].split("n", 1)
        return int(east), int(north)

    @staticmethod
    def cell_box_metric(ix: int, iy: int, size_m: int):
        return box(ix * size_m, iy * size_m, (ix + 1) * size_m, (iy + 1) * size_m)

    @staticmethod
    def cell_request_bbox(ix: int, iy: int, size_m: int) -> tuple[float, float, float, float]:
        margin = SourceStockService.REQUEST_MARGIN_M
        min_x, min_y, max_x, max_y = _TO_WGS84.transform_bounds(
            ix * size_m - margin,
            iy * size_m - margin,
            (ix + 1) * size_m + margin,
            (iy + 1) * size_m + margin,
            densify_pts=21,
        )
        return (min_x, min_y, max_x, max_y)

    @staticmethod
    def cells_for_geometry(geometry_wgs84, size_m: int) -> list[tuple[int, int]]:
        """Grid cells whose square shares area or length with the geometry."""

        metric = project_selection(_TO_METRIC.transform, geometry_wgs84)
        if metric.is_empty:
            return []
        min_x, min_y, max_x, max_y = metric.bounds
        shapely.prepare(metric)
        cells = []
        for ix in range(math.floor(min_x / size_m), math.floor(max_x / size_m) + 1):
            for iy in range(math.floor(min_y / size_m), math.floor(max_y / size_m) + 1):
                square = SourceStockService.cell_box_metric(ix, iy, size_m)
                if metric.intersects(square) and not metric.touches(square):
                    cells.append((ix, iy))
        return cells

    # -- freshness ----------------------------------------------------------

    @staticmethod
    def _aware(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)

    @staticmethod
    def is_fresh(
        product: StockProduct, tile: Any | None, settings: Settings, now: datetime | None = None
    ) -> bool:
        if tile is None or tile.status != "ready" or tile.fetched_at is None:
            return False
        now = now or datetime.now(UTC)
        return SourceStockService._aware(tile.fetched_at) >= now - timedelta(days=product.max_age_days(settings))

    @staticmethod
    def usable(db) -> bool:
        """The stock needs a real PostgreSQL session; test doubles use the live path."""

        if not isinstance(db, Session):
            return False
        try:
            return db.get_bind().dialect.name == "postgresql"
        except Exception:
            return False

    # -- fetching one tile ----------------------------------------------------

    @staticmethod
    def _fetch_grb_objects(
        product,
        bbox: tuple[float, float, float, float],
        settings: Settings,
        opener: Callable[..., Any] | None,
    ) -> tuple[list[StockObject], dict[str, Any]]:
        from app.services.grb_acquisition_service import GrbAcquisitionService as Grb

        objects: list[tuple[str, str, dict[str, Any], Any]] = []
        seen: set[str] = set()
        request_urls: list[str] = []
        response_sha256: list[str] = []
        total_bytes = 0
        for collection in product.collections:
            url: str | None = Grb._collection_url(settings, collection, bbox)
            seen_pages: set[str] = set()
            while url:
                url = Grb._validated_page_url(url, settings, product, bbox)
                if url in seen_pages:
                    raise AppError(
                        code="GRB_PROVIDER_PAGINATION_LOOP",
                        message="The GRB OGC API repeated a pagination URL",
                        status_code=502,
                    )
                if len(request_urls) >= settings.grb_max_pages:
                    raise AppError(
                        code="SOURCE_STOCK_TILE_TOO_LARGE",
                        message="A GRB stock tile exceeded the configured page limit",
                        details={"max_pages": settings.grb_max_pages},
                        status_code=422,
                    )
                seen_pages.add(url)
                payload, digest, size = Grb._read_page(url, settings, opener)
                request_urls.append(url)
                response_sha256.append(digest)
                total_bytes += size
                if total_bytes > settings.grb_max_total_response_mb * 1024 * 1024:
                    raise AppError(
                        code="GRB_PROVIDER_RESPONSE_TOO_LARGE",
                        message="A GRB stock tile exceeded the configured transfer limit",
                        status_code=502,
                    )
                features = payload.get("features")
                if not isinstance(features, list):
                    raise AppError(
                        code="GRB_PROVIDER_INVALID_RESPONSE",
                        message="The GRB FeatureCollection has no valid feature list",
                        status_code=502,
                    )
                for feature in features:
                    if not isinstance(feature, dict):
                        raise AppError(code="GRB_PROVIDER_INVALID_RESPONSE", message="Invalid GRB feature", status_code=502)
                    raw_id = str(feature.get("id") or "").strip()
                    if not raw_id:
                        raise AppError(
                            code="GRB_PROVIDER_INVALID_RESPONSE",
                            message=f"GRB {collection.name} returned a feature without an official identity",
                            status_code=502,
                        )
                    feature_id = f"{collection.name}:{raw_id}"
                    if feature_id in seen:
                        continue
                    seen.add(feature_id)
                    try:
                        geometry = shape(feature.get("geometry"))
                    except Exception as exc:
                        raise AppError(
                            code="GRB_PROVIDER_INVALID_GEOMETRY",
                            message=f"GRB {collection.name} returned invalid geometry",
                            status_code=502,
                        ) from exc
                    if geometry.is_empty:
                        raise AppError(
                            code="GRB_PROVIDER_INVALID_RESPONSE",
                            message="Unexpected GRB geometry dimension",
                            status_code=502,
                        )
                    objects.append(
                        StockObject(collection.name, feature_id, dict(feature.get("properties") or {}), geometry)
                    )
                next_url = Grb._next_url(payload, url)
                url = next_url or None
        return objects, {
            "request_urls": request_urls,
            "response_sha256": response_sha256,
            "response_size_bytes": total_bytes,
            "page_count": len(request_urls),
        }

    @staticmethod
    def _fetch_official_objects(
        product,
        bounds_metric: tuple[float, float, float, float],
        settings: Settings,
        opener: Callable[..., Any] | None,
        depth: int = 0,
    ) -> tuple[list[StockObject], dict[str, Any]]:
        """Every source object for a metric box, through the live request path.

        The live path keeps its completeness checks (counts, OBJECTID lists,
        page hashes); only its clipping is left out.
        """

        from app.services.official_vector_acquisition_service import OfficialVectorAcquisitionService as Official

        margin = SourceStockService.REQUEST_MARGIN_M
        min_x, min_y, max_x, max_y = bounds_metric
        grown = (min_x - margin, min_y - margin, max_x + margin, max_y + margin)
        source_features: list[dict[str, Any]] = []
        try:
            _, transfer = Official._fetch_features(
                product,
                box(*_TO_WGS84.transform_bounds(*grown, densify_pts=21)),
                box(*grown),
                "",
                settings,
                opener,
                raw_sink=source_features,
            )
        except AppError as exc:
            if exc.code not in _TOO_LARGE_CODES or depth >= SourceStockService.MAX_SPLIT_DEPTH:
                raise
            middle_x, middle_y = (min_x + max_x) / 2, (min_y + max_y) / 2
            merged: dict[str, StockObject] = {}
            receipt: dict[str, Any] = {
                "request_urls": [], "response_sha256": [], "response_size_bytes": 0, "page_count": 0,
            }
            for quadrant in (
                (min_x, min_y, middle_x, middle_y),
                (middle_x, min_y, max_x, middle_y),
                (min_x, middle_y, middle_x, max_y),
                (middle_x, middle_y, max_x, max_y),
            ):
                part, part_receipt = SourceStockService._fetch_official_objects(
                    product, quadrant, settings, opener, depth + 1
                )
                for item in part:
                    merged.setdefault(item[1], item)
                for key, value in part_receipt.items():
                    receipt[key] = receipt[key] + value
            return list(merged.values()), receipt

        objects: dict[str, StockObject] = {}
        for feature in source_features:
            if not isinstance(feature, dict):
                raise AppError(
                    code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                    message=f"{product.display_name} returned an invalid feature",
                    status_code=502,
                )
            try:
                geometry = shape(feature.get("geometry"))
            except Exception as exc:
                raise AppError(
                    code="OFFICIAL_VECTOR_PROVIDER_INVALID_GEOMETRY",
                    message=f"{product.display_name} returned invalid geometry",
                    status_code=502,
                ) from exc
            feature_id = Official.source_feature_id(product, feature)
            objects.setdefault(
                feature_id,
                StockObject(product.collection, feature_id, dict(feature.get("properties") or {}), geometry),
            )
        checks = Official.checked_geometries(product, [item.geometry for item in objects.values()])
        return [item._replace(checked=check) for item, check in zip(objects.values(), checks, strict=True)], {
            # The pages behind an OBJECTID list repeat that list in their
            # URLs; the list request and the hash of every page are kept.
            "request_urls": [url for url in transfer["request_urls"] if "objectIds=" not in url],
            "response_sha256": transfer["response_sha256"],
            "response_size_bytes": transfer["response_size_bytes"],
            "page_count": transfer["page_count"],
        }

    @staticmethod
    def _fetch_cell(
        product: StockProduct,
        cell_id: str,
        size_m: int,
        settings: Settings,
        opener: Callable[..., Any] | None,
    ) -> tuple[list[StockObject], dict[str, Any]]:
        ix, iy = SourceStockService.parse_cell_id(cell_id)
        if product.provider == GRB:
            from app.services.grb_acquisition_service import GrbAcquisitionService

            return SourceStockService._fetch_grb_objects(
                GrbAcquisitionService._product(product.product_key),
                SourceStockService.cell_request_bbox(ix, iy, size_m),
                settings,
                opener,
            )
        from app.services.official_vector_acquisition_service import OfficialVectorAcquisitionService

        return SourceStockService._fetch_official_objects(
            OfficialVectorAcquisitionService._product(product.product_key),
            SourceStockService.cell_box_metric(ix, iy, size_m).bounds,
            settings,
            opener,
        )

    @staticmethod
    def _tile_filter(product: StockProduct) -> tuple[Any, Any]:
        return (
            SourceStockTile.provider == product.provider,
            SourceStockTile.product_key == product.product_key,
        )

    @staticmethod
    def fetch_tile(
        db,
        product: StockProduct,
        cell_id: str,
        *,
        settings: Settings | None = None,
        opener: Callable[..., Any] | None = None,
    ) -> SourceStockTile:
        """Fetch one cell in full and store it as a tile in its own transaction.

        The old objects stay in place until the new ones replace them in one
        statement, so an interrupted fetch leaves the previous tile. A
        failure is recorded on the tile and re-raised.
        """

        resolved = settings or get_settings()
        size_m = int(resolved.source_stock_cell_size_m)
        ix, iy = SourceStockService.parse_cell_id(cell_id)
        started_at = datetime.now(UTC)
        error: AppError | None = None
        payload = b""
        objects: list[StockObject] = []
        receipt: dict[str, Any] = {}
        try:
            objects, receipt = SourceStockService._fetch_cell(product, cell_id, size_m, resolved, opener)
            payload = source_stock_codec.encode(objects)
        except AppError as exc:
            error = exc
        except source_stock_codec.StockPayloadError as exc:
            error = AppError(code="SOURCE_STOCK_TILE_NOT_LOSSLESS", message=str(exc), status_code=500)

        with Session(bind=db.get_bind(), expire_on_commit=False) as writer:
            writer.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                {"key": f"geointel:source-stock:{product.ref}:{cell_id}"},
            )
            tile = writer.execute(
                select(SourceStockTile)
                .where(*SourceStockService._tile_filter(product), SourceStockTile.cell_id == cell_id)
                .with_for_update()
            ).scalar_one_or_none()
            if (
                error is None
                and tile is not None
                and tile.status == "ready"
                and tile.fetched_at is not None
                and SourceStockService._aware(tile.fetched_at) >= started_at
            ):
                # A concurrent fetch stored this cell while ours ran.
                writer.commit()
                return tile
            if tile is None:
                tile = SourceStockTile(
                    provider=product.provider,
                    product_key=product.product_key,
                    cell_id=cell_id,
                    cell_size_m=size_m,
                    status="failed",
                    feature_count=0,
                    page_count=0,
                    response_size_bytes=0,
                    attempt_count=0,
                )
                writer.add(tile)
                writer.flush()
            tile.attempt_count = int(tile.attempt_count or 0) + 1
            tile.last_attempt_at = datetime.now(UTC)
            if error is not None:
                tile.error_code = error.code
                tile.error_message = error.message
                if tile.status != "ready":
                    tile.status = "failed"
                writer.commit()
                raise error
            fetched_at = datetime.now(UTC)
            tile.status = "ready"
            tile.cell_size_m = size_m
            tile.payload = payload
            tile.fetched_at = fetched_at
            tile.source_version = fetched_at.date().isoformat()
            tile.feature_count = len(objects)
            tile.page_count = int(receipt["page_count"])
            tile.response_size_bytes = int(receipt["response_size_bytes"])
            tile.request_bbox_epsg4326 = [
                round(value, 8) for value in SourceStockService.cell_request_bbox(ix, iy, size_m)
            ]
            tile.request_urls = receipt["request_urls"]
            tile.response_sha256 = receipt["response_sha256"]
            tile.error_code = None
            tile.error_message = None
            writer.commit()
            return tile

    # -- the selection path ---------------------------------------------------

    @staticmethod
    def _tiles(db, product: StockProduct, cell_ids: list[str]) -> dict[str, Any]:
        rows = db.execute(
            select(SourceStockTile.cell_id, SourceStockTile.status, SourceStockTile.fetched_at).where(
                *SourceStockService._tile_filter(product), SourceStockTile.cell_id.in_(cell_ids)
            )
        ).all()
        return {row.cell_id: row for row in rows}

    @staticmethod
    def _tile_objects(
        db, tile_id, payload: bytes | None, bounds: tuple[float, float, float, float] | None
    ) -> list[StockObject]:
        if payload is not None:
            return source_stock_codec.decode(payload, bounds)
        # A tile stored before payloads existed still has one row per object.
        rows = db.execute(
            text(
                """
                SELECT collection, feature_id, properties_json, ST_AsBinary(geometry) AS wkb
                FROM source_stock_features
                WHERE tile_id = :tile_id
                """
                + (
                    "AND geometry && ST_MakeEnvelope(:min_x, :min_y, :max_x, :max_y, 4326)"
                    if bounds is not None
                    else ""
                )
            ),
            {
                "tile_id": tile_id,
                **(dict(zip(("min_x", "min_y", "max_x", "max_y"), bounds, strict=True)) if bounds is not None else {}),
            },
        ).all()
        geometries = shapely.from_wkb([bytes(row.wkb) for row in rows])
        return [
            StockObject(row.collection, row.feature_id, dict(row.properties_json or {}), geometry)
            for row, geometry in zip(rows, geometries, strict=True)
        ]

    @staticmethod
    def selection(
        db,
        product: StockProduct | None,
        scope_geometry,
        *,
        settings: Settings | None = None,
        opener: Callable[..., Any] | None = None,
        force_refresh: bool = False,
    ) -> StockSelection | None:
        """Stored objects for a selection, or ``None`` to use the live path.

        Missing or stale cells are fetched into the stock first when the
        product allows it. A small selection over missing cells takes the
        live path instead: fetching whole cells would cost more than the
        selection itself.
        """

        resolved = settings or get_settings()
        if product is None or not SourceStockService.usable(db) or not product.enabled(resolved):
            return None
        size_m = int(resolved.source_stock_cell_size_m)
        cells = SourceStockService.cells_for_geometry(scope_geometry, size_m)
        if not cells or len(cells) > resolved.source_stock_max_cells_per_selection:
            return None
        cell_ids = [SourceStockService.cell_id(ix, iy) for ix, iy in cells]
        tiles = SourceStockService._tiles(db, product, cell_ids)
        now = datetime.now(UTC)
        needed = [
            cell_id
            for cell_id in cell_ids
            if force_refresh or not SourceStockService.is_fresh(product, tiles.get(cell_id), resolved, now)
        ]
        fetched = 0
        if needed:
            if not product.fetch_missing:
                return None
            metric_bounds = project_selection(_TO_METRIC.transform, scope_geometry).bounds
            bbox_area_km2 = (metric_bounds[2] - metric_bounds[0]) * (metric_bounds[3] - metric_bounds[1]) / 1e6
            if bbox_area_km2 < resolved.source_stock_live_max_area_km2:
                return None
            for cell_id in needed:
                try:
                    SourceStockService.fetch_tile(db, product, cell_id, settings=resolved, opener=opener)
                except AppError as exc:
                    if exc.code in _TOO_LARGE_CODES:
                        logger.warning("Stock cell %s/%s too large; using the live path", product.ref, cell_id)
                        return None
                    raise
                fetched += 1

        objects: dict[str, StockObject] = {}
        receipts: list[tuple[datetime, dict[str, Any], list[StockObject]]] = []
        for cell_id in cell_ids:
            # One statement per tile: its objects and receipt belong together,
            # also when a refresh replaces the tile meanwhile.
            tile = db.execute(
                select(
                    SourceStockTile.id,
                    SourceStockTile.cell_id,
                    SourceStockTile.status,
                    SourceStockTile.fetched_at,
                    SourceStockTile.feature_count,
                    SourceStockTile.page_count,
                    SourceStockTile.request_urls,
                    SourceStockTile.response_sha256,
                    SourceStockTile.response_size_bytes,
                    SourceStockTile.payload,
                ).where(*SourceStockService._tile_filter(product), SourceStockTile.cell_id == cell_id)
            ).one_or_none()
            if not SourceStockService.is_fresh(product, tile, resolved):
                return None
            fetched_at = SourceStockService._aware(tile.fetched_at)
            receipts.append(
                (
                    fetched_at,
                    {
                        "cell_id": tile.cell_id,
                        "fetched_at": fetched_at.isoformat(),
                        "feature_count": int(tile.feature_count),
                        "page_count": int(tile.page_count),
                        "request_urls": list(tile.request_urls or []),
                        "response_sha256": list(tile.response_sha256 or []),
                        "response_size_bytes": int(tile.response_size_bytes),
                    },
                    SourceStockService._tile_objects(db, tile.id, tile.payload, scope_geometry.bounds),
                )
            )
        # An object on a cell edge is in several tiles: the newest one counts.
        for _, _, items in sorted(receipts, key=lambda entry: entry[0], reverse=True):
            for item in items:
                objects.setdefault(item[1], item)
        return StockSelection(
            objects=[objects[feature_id] for feature_id in sorted(objects)],
            tiles=[receipt for _, receipt, _ in receipts],
            fetched_tile_count=fetched,
            cell_size_m=size_m,
        )

    # -- background fill and refresh -----------------------------------------

    @staticmethod
    def zone_cells(db, zone: str, settings: Settings) -> list[str]:
        """Grid cells over the canonical boundary of a zone, cached per boundary."""

        from app.services.aoi_operation_service import AoiOperationService

        boundary = AoiOperationService._canonical_boundary(db, zone)
        size_m = int(settings.source_stock_cell_size_m)
        key = (str(boundary.id), str(getattr(boundary, "updated_at", "")), size_m)
        cached = SourceStockService._zone_cells_cache.get(zone)
        if cached is None or cached[0] != key:
            cells = SourceStockService.cells_for_geometry(to_shape(boundary.geometry), size_m)
            cached = (key, [SourceStockService.cell_id(ix, iy) for ix, iy in cells])
            SourceStockService._zone_cells_cache[zone] = cached
        return list(cached[1])

    @staticmethod
    def _cells_by_zone(db, products: Collection[StockProduct], settings: Settings) -> dict[str, list[str]]:
        """Cells per zone; a zone without a canonical boundary is left out."""

        found = {}
        for zone in dict.fromkeys(product.zone for product in products):
            try:
                found[zone] = SourceStockService.zone_cells(db, zone, settings)
            except AppError:
                logger.warning("No canonical boundary for stock zone %s", zone)
        return found

    @staticmethod
    def in_window(settings: Settings, now: datetime | None = None) -> bool:
        local = (now or datetime.now(UTC)).astimezone(ZoneInfo(settings.source_stock_timezone))
        start, end = settings.source_stock_window_start_hour, settings.source_stock_window_end_hour
        if start == end:
            return True
        if start < end:
            return start <= local.hour < end
        return local.hour >= start or local.hour < end

    @staticmethod
    def free_disk_gb(settings: Settings) -> float:
        return shutil.disk_usage(settings.storage_root).free / 1e9

    @staticmethod
    def next_target(
        db,
        settings: Settings,
        now: datetime | None = None,
        products: Collection[StockProduct] | None = None,
    ) -> tuple[StockProduct, str] | None:
        """The next (product, cell) to fetch: missing first, then failed, then oldest."""

        now = now or datetime.now(UTC)
        chosen = [item for item in (products or STOCK_PRODUCTS) if item.enabled(settings)]
        zones = SourceStockService._cells_by_zone(db, chosen, settings)
        if not zones:
            raise AppError(
                code="SOURCE_STOCK_NO_BOUNDARY",
                message="The stock needs a canonical regional boundary in the national workbench.",
                status_code=409,
            )
        existing = {
            (row.provider, row.product_key, row.cell_id): row
            for row in db.execute(
                select(
                    SourceStockTile.provider,
                    SourceStockTile.product_key,
                    SourceStockTile.cell_id,
                    SourceStockTile.status,
                    SourceStockTile.fetched_at,
                    SourceStockTile.last_attempt_at,
                )
            )
        }
        retry_before = now - timedelta(hours=settings.source_stock_retry_hours)
        failed: list[tuple[datetime, int, StockProduct, str]] = []
        aging: list[tuple[datetime, int, StockProduct, str]] = []
        for zone, cells in zones.items():
            in_zone = [item for item in chosen if item.zone == zone]
            for cell_id in cells:
                for product in in_zone:
                    tile = existing.get((product.provider, product.product_key, cell_id))
                    if tile is None:
                        return product, cell_id
                    fetched_at = SourceStockService._aware(tile.fetched_at)
                    last_attempt_at = SourceStockService._aware(tile.last_attempt_at)
                    recently_tried = last_attempt_at is not None and last_attempt_at > retry_before
                    order = len(failed) + len(aging)
                    if tile.status != "ready":
                        if not recently_tried:
                            failed.append((last_attempt_at or now, order, product, cell_id))
                        continue
                    # Refresh a day before a tile goes stale, so selections
                    # keep finding fresh tiles.
                    refresh_before = now - timedelta(days=max(product.max_age_days(settings) - 1, 0.5))
                    if fetched_at is None or fetched_at < refresh_before:
                        # Skip an aging tile whose refresh just failed; retry it later.
                        failed_refresh = recently_tried and (fetched_at is None or last_attempt_at > fetched_at)
                        if not failed_refresh:
                            aging.append((fetched_at or now, order, product, cell_id))
        for bucket in (failed, aging):
            if bucket:
                _, _, product, cell_id = min(bucket, key=lambda entry: entry[:2])
                return product, cell_id
        return None

    @staticmethod
    def compact_once(db) -> str | None:
        """Turn one tile stored as rows into a payload; the rows go when none is left.

        Local work only: nothing is fetched. Returns the tile, or ``None``
        when every tile has a payload.
        """

        with Session(bind=db.get_bind(), expire_on_commit=False) as writer:
            tile = writer.execute(
                select(SourceStockTile)
                .where(SourceStockTile.status == "ready", SourceStockTile.payload.is_(None))
                .order_by(SourceStockTile.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            ).scalar_one_or_none()
            if tile is not None:
                objects = SourceStockService._tile_objects(writer, tile.id, None, None)
                if len(objects) == int(tile.feature_count):
                    tile.payload = source_stock_codec.encode(objects)
                else:
                    # An incomplete tile must never look complete: fetch it again.
                    tile.status = "failed"
                    tile.last_attempt_at = None
                    tile.error_code = "SOURCE_STOCK_TILE_INCOMPLETE"
                    tile.error_message = "The stored rows did not match the tile's object count."
                writer.commit()
                return f"{tile.provider}/{tile.product_key}/{tile.cell_id}"
            open_tiles = writer.execute(
                select(func.count())
                .select_from(SourceStockTile)
                .where(SourceStockTile.status == "ready", SourceStockTile.payload.is_(None))
            ).scalar_one()
            if not open_tiles and writer.execute(text("SELECT EXISTS (SELECT 1 FROM source_stock_features)")).scalar():
                try:
                    # Waiting for the lock would hold up every later reader.
                    writer.execute(text("LOCK TABLE source_stock_features IN ACCESS EXCLUSIVE MODE NOWAIT"))
                except OperationalError:
                    writer.rollback()
                    logger.info("The old stock rows are being read; they are removed on a later run")
                    return None
                writer.execute(text("TRUNCATE source_stock_features"))
                logger.info("Every stock tile has a payload; the old rows were removed")
            writer.commit()
            return None

    @staticmethod
    def run_once(
        db=None,
        *,
        settings: Settings | None = None,
        ignore_window: bool = False,
        products: Collection[StockProduct] | None = None,
        opener: Callable[..., Any] | None = None,
        now: datetime | None = None,
        report: Callable[[str, str | None], None] | None = None,
    ) -> int:
        """Convert or fetch at most one tile. Returns 1 when a tile was handled."""

        from app.db.session import SessionLocal

        resolved = settings or get_settings()
        service = SourceStockService
        if not (resolved.source_stock_enabled and resolved.source_stock_fill_enabled):
            service._paused_reason = "disabled"
            return 0
        owns = db is None
        session = db if db is not None else SessionLocal()
        try:
            # Converting needs no source and frees disk, so it ignores the
            # window and the disk guard.
            converted = service.compact_once(session)
            if converted is not None:
                if report is not None:
                    report(converted, None)
                return 1
            if not ignore_window and not service.in_window(resolved, now):
                service._paused_reason = "outside_window"
                return 0
            if service.free_disk_gb(resolved) < resolved.source_stock_min_free_gb:
                service._paused_reason = "disk_guard"
                return 0
            try:
                target = service.next_target(session, resolved, now, products)
            except AppError:
                service._paused_reason = "no_boundary"
                return 0
            finally:
                if owns:
                    session.rollback()
            if target is None:
                service._paused_reason = "complete"
                return 0
            product, cell_id = target
            service._paused_reason = None
            failure: str | None = None
            try:
                service.fetch_tile(session, product, cell_id, settings=resolved, opener=opener)
            except AppError as exc:
                failure = exc.code
                logger.warning("Stock tile %s/%s failed: %s", product.ref, cell_id, exc.code)
            if report is not None:
                report(f"{product.ref}/{cell_id}", failure)
            return 1
        finally:
            if owns:
                session.close()

    @staticmethod
    async def run(stop_event, poll_seconds: float) -> None:
        from app.services.worker_supervision import run_polling_loop

        await run_polling_loop("source_stock", SourceStockService.run_once, stop_event, max(poll_seconds, 30.0))

    # -- status ---------------------------------------------------------------

    @staticmethod
    def status(db, settings: Settings | None = None) -> dict[str, Any]:
        """Progress per product, read from the tiles: it also shows a fill in another process."""

        resolved = settings or get_settings()
        now = datetime.now(UTC)
        zones = SourceStockService._cells_by_zone(db, STOCK_PRODUCTS, resolved)
        rows = db.execute(
            select(
                SourceStockTile.provider,
                SourceStockTile.product_key,
                SourceStockTile.cell_id,
                SourceStockTile.status,
                SourceStockTile.fetched_at,
                SourceStockTile.last_attempt_at,
                SourceStockTile.feature_count,
                SourceStockTile.error_code,
                func.octet_length(SourceStockTile.payload).label("stored_bytes"),
            )
        ).all()
        products = []
        for product in STOCK_PRODUCTS:
            cells = set(zones.get(product.zone, []))
            item: dict[str, Any] = {
                "provider": product.provider,
                "product_key": product.product_key,
                "zone": product.zone,
                "enabled": product.enabled(resolved),
                "max_age_days": product.max_age_days(resolved),
                "cell_count": len(cells),
                "ready": 0,
                "stale": 0,
                "failed": 0,
                "missing": 0,
                "feature_count": 0,
                "stored_bytes": 0,
                "oldest_fetched_at": None,
                "newest_fetched_at": None,
            }
            # Tiles outside the zone serve selections across its edge, but do
            # not count towards the progress of the zone.
            mine = [
                row
                for row in rows
                if (row.provider, row.product_key) == (product.provider, product.product_key) and row.cell_id in cells
            ]
            item["missing"] = len(cells) - len(mine)
            fetched = []
            for row in mine:
                item["stored_bytes"] += int(row.stored_bytes or 0)
                if row.status != "ready" or row.fetched_at is None:
                    item["failed"] += 1
                    continue
                item["ready" if SourceStockService.is_fresh(product, row, resolved, now) else "stale"] += 1
                item["feature_count"] += int(row.feature_count or 0)
                fetched.append(SourceStockService._aware(row.fetched_at))
            if fetched:
                item["oldest_fetched_at"] = min(fetched).isoformat()
                item["newest_fetched_at"] = max(fetched).isoformat()
            products.append(item)
        last = max((row for row in rows if row.last_attempt_at), key=lambda row: row.last_attempt_at, default=None)
        last_at = SourceStockService._aware(last.last_attempt_at) if last is not None else None
        try:
            free_gb: float | None = round(SourceStockService.free_disk_gb(resolved), 1)
        except OSError:
            free_gb = None
        return {
            "enabled": bool(resolved.source_stock_enabled),
            "fill_enabled": bool(resolved.source_stock_fill_enabled),
            "cell_size_m": int(resolved.source_stock_cell_size_m),
            "window": {
                "start_hour": resolved.source_stock_window_start_hour,
                "end_hour": resolved.source_stock_window_end_hour,
                "timezone": resolved.source_stock_timezone,
                "open": SourceStockService.in_window(resolved, now),
            },
            "products": products,
            "disk_free_gb": free_gb,
            "min_free_gb": resolved.source_stock_min_free_gb,
            "active": last_at is not None and last_at >= now - SourceStockService.ACTIVE_WITHIN,
            "paused_reason": SourceStockService._paused_reason,
            "last_tile": f"{last.provider}/{last.product_key}/{last.cell_id}" if last is not None else None,
            "last_tile_at": last_at.isoformat() if last_at is not None else None,
            "last_error": last.error_code if last is not None else None,
        }


def main(argv: list[str] | None = None) -> int:
    """Operator command: fill or convert the stock now, outside the night window.

    ``python -m app.services.source_stock_service fill --product grb/buildings``
    The disk guard still applies to fetching.
    """

    refs = {product.ref: product for product in STOCK_PRODUCTS}
    parser = argparse.ArgumentParser(prog="source_stock_service")
    sub = parser.add_subparsers(dest="command", required=True)
    fill = sub.add_parser("fill", help="fetch missing, failed and aging tiles now")
    fill.add_argument("--max-tiles", type=int, default=0, help="stop after this many tiles (0: no limit)")
    fill.add_argument("--product", action="append", choices=sorted(refs), help="only this product (repeatable)")
    compact = sub.add_parser("compact", help="turn tiles stored as rows into payloads")
    compact.add_argument("--max-tiles", type=int, default=0, help="stop after this many tiles (0: no limit)")
    sub.add_parser("status", help="print the stock status as JSON")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    from app.db.session import SessionLocal

    if args.command == "status":
        import json

        with SessionLocal() as db:
            print(json.dumps(SourceStockService.status(db), indent=2))
        return 0

    started = time.monotonic()
    done = 0

    def report(tile: str, failure: str | None) -> None:
        nonlocal started
        print(f"{done + 1} {tile} {time.monotonic() - started:.1f}s error={failure}", flush=True)
        started = time.monotonic()

    while not args.max_tiles or done < args.max_tiles:
        if args.command == "compact":
            with SessionLocal() as db:
                tile = SourceStockService.compact_once(db)
            if tile is None:
                print("stopped: every tile has a payload", flush=True)
                break
            report(tile, None)
        elif not SourceStockService.run_once(
            ignore_window=True, products=[refs[ref] for ref in args.product or refs], report=report
        ):
            print(f"stopped: {SourceStockService._paused_reason}", flush=True)
            break
        done += 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
