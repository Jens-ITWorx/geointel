"""Bounded land cover for Flanders from the official Bodembedekkingskaart.

Digitaal Vlaanderen publishes the Bodembedekkingskaart (BBK) as a rendered
three-band raster: every class has one fixed colour from the official legend.
GeoIntel requests a bounded window with nearest-neighbour sampling, maps each
colour back to its class value and fails closed on any colour outside the
legend, so a styling change at the provider can never become a wrong class.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import io
import json
import math
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request
from uuid import UUID

from geoalchemy2.shape import to_shape
from pyproj import Transformer
from shapely.geometry import box, mapping

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.models import Area, Dataset, Project
from app.services.raster_partition_stream import (
    RasterPartitionStream,
    extent_coverage_ratio,
    extent_note,
    load_partition_datasets,
)
from app.schemas.thematic_raster import (
    ThematicRasterAcquireRequest,
    ThematicRasterAcquisitionResult,
    ThematicRasterMetric,
    ThematicRasterProductRead,
    ThematicRasterSelectionRequest,
    ThematicRasterSelectionResponse,
    ThematicRasterSelectionSummary,
)
from app.services.dataset_service import DatasetService
from app.services.outbound_request_guard import guarded_opener
from app.utils.geometry import project_selection


@dataclass(frozen=True)
class FlandersLandCoverProduct:
    key: str
    display_name: str
    coverage_id: str
    observation_year: int
    source_version: str
    catalog_url: str


class FlandersLandCoverService:
    PROVIDER = "digitaal_vlaanderen_land_cover"
    SOURCE_CRS = "EPSG:31370"
    SOURCE_RESOLUTION_M = 1.0
    SOURCE_VALUE_UNIT = "bbk_class_code"
    THEME = "land_cover_use"
    METRIC_KIND = "categorical_area"
    NODATA = 255
    WCS_VERSION = "1.0.0"
    WCS_TILE_PIXELS = 2_500
    WCS_FETCH_ATTEMPTS = 3
    ATTRIBUTION = "Bron: Digitaal Vlaanderen, Bodembedekkingskaart"
    LICENSE_NOTE = "Modellicentie Gratis Hergebruik; vermeld Digitaal Vlaanderen als bron."
    LIMITATION = (
        "GeoIntel analyseert een nearest-neighbour afgeleide van de officiële Bodembedekkingskaart van 1 m op de "
        "geconfigureerde analyseresolutie. Oppervlakten zijn celgebaseerde schattingen van wat de bodem bedekt; "
        "dit is geen juridisch landgebruik, geen eigendomsgrens en geen boomtelling."
    )
    # Class values and colours from the official legend of the WCS and the
    # technical report "Bodembedekkingskaart Vlaanderen 2021". WBN and WTZ are
    # the GRB road-surface and watercourse entities the class lies in.
    CLASS_LABELS = {
        1: "Gebouwen",
        2: "Autowegen",
        3: "Overig afgedekt",
        4: "Spoorwegen (afgedekt)",
        5: "Water",
        6: "Overig onafgedekt",
        7: "Akker",
        8: "Gras, struiken",
        9: "Bomen",
        10: "Gras, struiken (landbouwperceel)",
        11: "Gras, struiken (in wegbaan)",
        12: "Bomen (in wegbaan)",
        13: "Onafgedekt (in wegbaan)",
        14: "Spoorwegen (onafgedekt)",
        15: "Gras, struiken (in watergang)",
        16: "Bomen (in watergang)",
    }
    CLASS_COLORS = {
        1: (175, 0, 0),
        2: (100, 100, 100),
        3: (125, 125, 125),
        4: (150, 150, 150),
        5: (0, 175, 255),
        6: (175, 150, 100),
        7: (255, 255, 125),
        8: (150, 255, 0),
        9: (0, 200, 0),
        10: (200, 255, 0),
        11: (150, 200, 0),
        12: (0, 150, 0),
        13: (175, 165, 140),
        14: (195, 180, 155),
        15: (150, 255, 150),
        16: (0, 200, 150),
    }
    # The provider renders cells outside Flanders black.
    OUTSIDE_COLOR = (0, 0, 0)
    # The nine summary classes of the technical report.
    METRIC_SPECS = (
        ("land_cover_observed_area_ha", "Gekarteerde landbedekking", tuple(range(1, 17))),
        ("forest_cover_area_ha", "Boom- en bosbedekking", (9, 12, 16)),
        ("surface_water_area_ha", "Oppervlaktewater", (5,)),
        ("artificial_cover_area_ha", "Kunstmatige bedekking en constructies", (1, 2, 3, 4)),
        ("building_cover_area_ha", "Gebouwen", (1,)),
        ("road_cover_area_ha", "Autowegen", (2,)),
        ("cropland_cover_area_ha", "Akker", (7,)),
        ("grass_shrub_cover_area_ha", "Gras en struiken", (8, 10, 11, 15)),
        ("unsealed_other_cover_area_ha", "Overig onafgedekt", (6, 13, 14)),
    )

    @staticmethod
    def _products() -> dict[str, FlandersLandCoverProduct]:
        products = (
            FlandersLandCoverProduct(
                key="bbk_land_cover_2021",
                display_name="Bodembedekkingskaart Vlaanderen 2021",
                coverage_id="BBK1_21",
                observation_year=2021,
                source_version="BBK 1 m opname 2021",
                catalog_url="https://www.vlaanderen.be/datavindplaats/catalogus/bodembedekkingskaart-bbk-1m-resolutie-opname-2021",
            ),
        )
        return {product.key: product for product in products}

    @staticmethod
    def _product(product_key: str) -> FlandersLandCoverProduct:
        product = FlandersLandCoverService._products().get(product_key.strip().lower())
        if product is None:
            raise AppError(
                code="FLANDERS_LAND_COVER_PRODUCT_NOT_SUPPORTED",
                message="Select a product from the governed land-cover registry for Flanders",
                details={"product_key": product_key},
                status_code=422,
            )
        return product

    @staticmethod
    def list_products(*, settings: Settings | None = None) -> list[dict[str, Any]]:
        resolved = settings or get_settings()
        return [
            ThematicRasterProductRead(
                key=product.key,
                display_name=product.display_name,
                theme=FlandersLandCoverService.THEME,
                metric_kind=FlandersLandCoverService.METRIC_KIND,
                coverage_id=product.coverage_id,
                native_resolution_m=FlandersLandCoverService.SOURCE_RESOLUTION_M,
                analysis_resolution_m=resolved.flanders_land_cover_analysis_resolution_m,
                source_crs=FlandersLandCoverService.SOURCE_CRS,
                source_value_unit=FlandersLandCoverService.SOURCE_VALUE_UNIT,
                observation_year=product.observation_year,
                source_version=product.source_version,
                catalog_url=product.catalog_url,
                attribution=FlandersLandCoverService.ATTRIBUTION,
                license_note=FlandersLandCoverService.LICENSE_NOTE,
                legend_min_label="BBK klasse 1 (gebouwen)",
                legend_max_label="BBK klasse 16 (bomen in watergang)",
                included_source_values=list(FlandersLandCoverService.CLASS_LABELS),
                limitation_message=FlandersLandCoverService.LIMITATION,
                coverage_zones=["flanders"],
                configured=resolved.flanders_land_cover_enabled,
                status="configured" if resolved.flanders_land_cover_enabled else "disabled",
            ).model_dump()
            for product in FlandersLandCoverService._products().values()
        ]

    @staticmethod
    def _scope(db, project_id: UUID, payload: ThematicRasterAcquireRequest):
        if not db.get(Project, project_id):
            raise AppError(code="PROJECT_NOT_FOUND", message="Project niet gevonden.", status_code=404)
        if payload.bbox.crs.upper() != "EPSG:4326":
            raise AppError(code="INVALID_BBOX_CRS", message="Land-cover acquisition requires EPSG:4326", status_code=400)
        values = [payload.bbox.min_x, payload.bbox.min_y, payload.bbox.max_x, payload.bbox.max_y]
        if not all(math.isfinite(value) for value in values) or values[0] >= values[2] or values[1] >= values[3]:
            raise AppError(code="INVALID_BBOX", message="Land-cover selection must be a finite non-empty rectangle", status_code=400)
        selection = box(*values)
        if payload.area_id is not None:
            area = db.get(Area, payload.area_id)
            if area is None or area.project_id != project_id:
                raise AppError(code="AREA_NOT_FOUND", message="Gebied niet gevonden.", status_code=404)
            selection = selection.intersection(to_shape(area.geometry))
            if selection.is_empty or selection.area <= 0:
                raise AppError(
                    code="FLANDERS_LAND_COVER_SELECTION_OUTSIDE_AREA",
                    message="Selection does not overlap the selected work area",
                    status_code=422,
                )
        return selection, values

    @staticmethod
    def _grid(bbox_4326: list[float], settings: Settings) -> dict[str, Any]:
        resolution = float(settings.flanders_land_cover_analysis_resolution_m)
        transformer = Transformer.from_crs("EPSG:4326", FlandersLandCoverService.SOURCE_CRS, always_xy=True)
        raw = transformer.transform_bounds(*bbox_4326, densify_pts=21)
        bounds = (
            math.floor(raw[0] / resolution) * resolution,
            math.floor(raw[1] / resolution) * resolution,
            math.ceil(raw[2] / resolution) * resolution,
            math.ceil(raw[3] / resolution) * resolution,
        )
        width_m, height_m = bounds[2] - bounds[0], bounds[3] - bounds[1]
        side = settings.flanders_land_cover_max_side_m
        if width_m > side or height_m > side:
            raise AppError(
                code="FLANDERS_LAND_COVER_SELECTION_TOO_LARGE",
                message=f"Kies voor deze bron een gebied van hoogstens {side:g} bij {side:g} meter.",
                details={"width_m": width_m, "height_m": height_m},
                status_code=422,
            )
        width, height = max(1, round(width_m / resolution)), max(1, round(height_m / resolution))
        if width * height > settings.flanders_land_cover_max_pixels:
            raise AppError(
                code="FLANDERS_LAND_COVER_SELECTION_TOO_LARGE",
                message="Land-cover selection exceeds the configured cell limit",
                details={"pixel_count": width * height, "max_pixels": settings.flanders_land_cover_max_pixels},
                status_code=422,
            )
        return {"bounds": bounds, "resolution": resolution, "width": width, "height": height}

    @staticmethod
    def _request_url(settings: Settings, product: FlandersLandCoverProduct, bounds, resolution: float) -> str:
        query = {
            "SERVICE": "WCS",
            "VERSION": FlandersLandCoverService.WCS_VERSION,
            "REQUEST": "GetCoverage",
            "COVERAGE": product.coverage_id,
            "CRS": FlandersLandCoverService.SOURCE_CRS,
            "RESPONSE_CRS": FlandersLandCoverService.SOURCE_CRS,
            "BBOX": ",".join(f"{value:.3f}" for value in bounds),
            "RESX": f"{resolution:g}",
            "RESY": f"{resolution:g}",
            "FORMAT": "GeoTIFF",
            "INTERPOLATION": "nearest neighbor",
        }
        return f"{settings.flanders_land_cover_wcs_url}?{urlencode(query)}"

    @staticmethod
    def _fetch(url: str, settings: Settings, opener: Callable[..., Any] | None) -> bytes:
        request = Request(url, headers={"Accept": "image/tiff,*/*", "User-Agent": "GeoIntel/0.1 bounded-land-cover"})
        max_bytes = settings.flanders_land_cover_max_response_mb * 1024 * 1024
        last_error: Exception | None = None
        for attempt in range(1, FlandersLandCoverService.WCS_FETCH_ATTEMPTS + 1):
            try:
                with (opener or guarded_opener(url))(request, timeout=settings.flanders_land_cover_timeout_seconds) as response:
                    content = response.read(max_bytes + 1)
                break
            except HTTPError as exc:
                last_error = exc
                if attempt < FlandersLandCoverService.WCS_FETCH_ATTEMPTS and int(exc.code) in {429, 500, 502, 503, 504}:
                    continue
                raise AppError(
                    code="FLANDERS_LAND_COVER_PROVIDER_UNAVAILABLE",
                    message="De Bodembedekkingskaart van Digitaal Vlaanderen kon de begrensde aanvraag niet afwerken.",
                    details={"provider_status_code": int(exc.code), "attempts": attempt},
                    status_code=502,
                ) from exc
            except (URLError, TimeoutError, OSError) as exc:
                last_error = exc
                if attempt < FlandersLandCoverService.WCS_FETCH_ATTEMPTS:
                    continue
                raise AppError(
                    code="FLANDERS_LAND_COVER_PROVIDER_UNAVAILABLE",
                    message="De Bodembedekkingskaart van Digitaal Vlaanderen is niet bereikbaar.",
                    details={"reason": str(exc), "attempts": attempt},
                    status_code=502,
                ) from exc
        else:  # pragma: no cover - the loop always breaks or raises
            raise AppError(code="FLANDERS_LAND_COVER_PROVIDER_UNAVAILABLE", message=str(last_error), status_code=502)
        if len(content) > max_bytes:
            raise AppError(
                code="FLANDERS_LAND_COVER_RESPONSE_TOO_LARGE",
                message="Official land-cover response exceeds the configured size limit",
                status_code=502,
            )
        if not content.startswith((b"II*\x00", b"MM\x00*")):
            raise AppError(
                code="FLANDERS_LAND_COVER_INVALID_RESPONSE",
                message="The official land-cover service did not return a GeoTIFF coverage",
                details={"response_preview": content[:300].decode("utf-8", errors="replace")},
                status_code=502,
            )
        return content

    @staticmethod
    def _classes_from_rgb(rgb):
        """Map the legend colours back to class values; refuse unknown colours."""
        import numpy as np

        if rgb.ndim != 3 or rgb.shape[0] != 3:
            raise AppError(
                code="FLANDERS_LAND_COVER_INVALID_RESPONSE",
                message="The land-cover coverage must have three colour bands",
                status_code=502,
            )
        packed = (rgb[0].astype("uint32") << 16) | (rgb[1].astype("uint32") << 8) | rgb[2].astype("uint32")
        classes = np.full(packed.shape, FlandersLandCoverService.NODATA, dtype="uint8")
        known = np.zeros(packed.shape, dtype=bool)
        for value, (red, green, blue) in FlandersLandCoverService.CLASS_COLORS.items():
            hit = packed == ((red << 16) | (green << 8) | blue)
            classes[hit] = value
            known |= hit
        red, green, blue = FlandersLandCoverService.OUTSIDE_COLOR
        known |= packed == ((red << 16) | (green << 8) | blue)
        if not bool(known.all()):
            unknown = sorted({int(value) for value in np.unique(packed[~known])[:8]})
            raise AppError(
                code="FLANDERS_LAND_COVER_UNKNOWN_COLOUR",
                message="The land-cover coverage contains colours outside the official legend",
                details={"unknown_rgb": [[value >> 16, (value >> 8) & 255, value & 255] for value in unknown]},
                status_code=502,
            )
        return classes

    @staticmethod
    def _read_window(product, grid: dict[str, Any], scope_4326, settings: Settings, opener) -> tuple[bytes, dict[str, Any]]:
        try:
            import numpy as np
            from rasterio.features import geometry_mask
            from rasterio.io import MemoryFile
            from rasterio.transform import from_origin
        except ImportError as exc:
            raise AppError(
                code="RASTER_PROCESSING_UNAVAILABLE",
                message="Rasterio and numpy are required for land-cover analysis",
                status_code=503,
            ) from exc
        min_x, min_y, max_x, max_y = grid["bounds"]
        resolution = grid["resolution"]
        width, height = grid["width"], grid["height"]
        classes = np.full((height, width), FlandersLandCoverService.NODATA, dtype="uint8")
        tile = FlandersLandCoverService.WCS_TILE_PIXELS
        for row in range(0, height, tile):
            for col in range(0, width, tile):
                rows, cols = min(tile, height - row), min(tile, width - col)
                tile_bounds = (
                    min_x + col * resolution,
                    max_y - (row + rows) * resolution,
                    min_x + (col + cols) * resolution,
                    max_y - row * resolution,
                )
                content = FlandersLandCoverService._fetch(
                    FlandersLandCoverService._request_url(settings, product, tile_bounds, resolution), settings, opener
                )
                try:
                    with MemoryFile(content) as memory, memory.open() as source:
                        if source.crs is None or source.crs.to_epsg() != 31370 or source.count != 3:
                            raise AppError(
                                code="FLANDERS_LAND_COVER_INVALID_RESPONSE",
                                message="The land-cover coverage has an unexpected CRS or band count",
                                status_code=502,
                            )
                        if source.width != cols or source.height != rows:
                            raise AppError(
                                code="FLANDERS_LAND_COVER_INVALID_RESPONSE",
                                message="The land-cover coverage does not match the requested grid",
                                details={"expected": [cols, rows], "received": [source.width, source.height]},
                                status_code=502,
                            )
                        rgb = source.read()
                except AppError:
                    raise
                except Exception as exc:
                    raise AppError(
                        code="FLANDERS_LAND_COVER_INVALID_RESPONSE",
                        message="The land-cover coverage could not be read",
                        details={"reason": str(exc)},
                        status_code=502,
                    ) from exc
                classes[row:row + rows, col:col + cols] = FlandersLandCoverService._classes_from_rgb(rgb)

        transform = from_origin(min_x, max_y, resolution, resolution)
        to_lambert = Transformer.from_crs("EPSG:4326", FlandersLandCoverService.SOURCE_CRS, always_xy=True)
        scope = project_selection(to_lambert.transform, scope_4326)
        inside = geometry_mask([mapping(scope)], out_shape=classes.shape, transform=transform, invert=True)
        classes[~inside] = FlandersLandCoverService.NODATA
        valid = classes[classes != FlandersLandCoverService.NODATA]
        if not valid.size:
            raise AppError(
                code="FLANDERS_LAND_COVER_NO_VALID_DATA",
                message="De Bodembedekkingskaart heeft geen gegevens in deze selectie; ze dekt alleen Vlaanderen.",
                status_code=422,
            )
        profile = {
            "driver": "GTiff",
            "width": width,
            "height": height,
            "count": 1,
            "dtype": "uint8",
            "crs": FlandersLandCoverService.SOURCE_CRS,
            "transform": transform,
            "nodata": FlandersLandCoverService.NODATA,
            "compress": "deflate",
        }
        with MemoryFile() as output_memory:
            with output_memory.open(**profile) as output:
                output.write(classes, 1)
            content = output_memory.read()
        return content, {
            "width": width,
            "height": height,
            "analysis_resolution_m": resolution,
            "valid_pixel_count": int(valid.size),
            "classes_present": sorted(int(value) for value in np.unique(valid)),
            "bbox_epsg31370": [float(value) for value in grid["bounds"]],
            "tile_count": math.ceil(height / tile) * math.ceil(width / tile),
        }

    @staticmethod
    def _cached_dataset(db, project_id: UUID, filename: str) -> Dataset | None:
        candidate = (
            db.query(Dataset)
            .filter(
                Dataset.project_id == project_id,
                Dataset.name == filename,
                Dataset.source_name == FlandersLandCoverService.PROVIDER,
                Dataset.status == "ready",
            )
            .order_by(Dataset.imported_at.desc())
            .first()
        )
        return candidate if candidate and candidate.storage_path and Path(candidate.storage_path).is_file() else None

    @staticmethod
    def _result(dataset_id, product, *, reused: bool, resolution: float, width: int, height: int,
                valid_pixel_count: int, bbox_4326, bbox_31370) -> dict[str, Any]:
        return ThematicRasterAcquisitionResult(
            output_dataset_id=dataset_id,
            reused=reused,
            provider=FlandersLandCoverService.PROVIDER,
            product_key=product.key,
            display_name=product.display_name,
            theme=FlandersLandCoverService.THEME,
            metric_kind=FlandersLandCoverService.METRIC_KIND,
            coverage_id=product.coverage_id,
            resolution_m=resolution,
            width=width,
            height=height,
            valid_pixel_count=valid_pixel_count,
            bbox_epsg4326=bbox_4326,
            bbox_epsg31370=bbox_31370,
            observation_year=product.observation_year,
            source_value_unit=FlandersLandCoverService.SOURCE_VALUE_UNIT,
            attribution=FlandersLandCoverService.ATTRIBUTION,
            limitation_message=FlandersLandCoverService.LIMITATION,
        ).model_dump(mode="json")

    @staticmethod
    def acquire(
        db,
        project_id: UUID,
        payload: ThematicRasterAcquireRequest,
        *,
        settings: Settings | None = None,
        opener: Callable[..., Any] | None = None,
    ) -> dict[str, Any]:
        resolved = settings or get_settings()
        if not resolved.flanders_land_cover_enabled:
            raise AppError(
                code="FLANDERS_LAND_COVER_NOT_CONFIGURED",
                message="Land-cover analysis for Flanders is disabled",
                status_code=503,
            )
        product = FlandersLandCoverService._product(payload.product_key)
        scope, bbox_4326 = FlandersLandCoverService._scope(db, project_id, payload)
        grid = FlandersLandCoverService._grid(bbox_4326, resolved)
        identity = {
            "product_key": product.key,
            "bbox_epsg4326": [round(float(value), 8) for value in bbox_4326],
            "area_id": str(payload.area_id) if payload.area_id else None,
            "analysis_resolution_m": grid["resolution"],
        }
        request_hash = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        filename = f"bbk_{product.observation_year}_{request_hash[:12]}_31370.tif"
        if not payload.force_refresh:
            cached = FlandersLandCoverService._cached_dataset(db, project_id, filename)
            if cached is not None:
                metadata = cached.source_metadata or {}
                return FlandersLandCoverService._result(
                    cached.id,
                    product,
                    reused=True,
                    resolution=float(metadata.get("analysis_resolution_m", grid["resolution"])),
                    width=int((cached.metadata_json or {}).get("width", grid["width"])),
                    height=int((cached.metadata_json or {}).get("height", grid["height"])),
                    valid_pixel_count=int(metadata.get("valid_pixel_count", 0)),
                    bbox_4326=bbox_4326,
                    bbox_31370=list(metadata.get("bbox_epsg31370") or grid["bounds"]),
                )

        content, validation = FlandersLandCoverService._read_window(product, grid, scope, resolved, opener)
        acquired_at = datetime.now(UTC)
        observed_at = datetime(product.observation_year, 12, 31, 23, 59, 59, tzinfo=UTC)
        scope_key = str(payload.area_id) if payload.area_id else request_hash[:24]
        dataset = DatasetService.import_raster_bytes(
            db,
            project_id=project_id,
            area_id=payload.area_id,
            filename=filename,
            content=content,
            source=f"Digitaal Vlaanderen WCS {product.coverage_id}",
            source_name=FlandersLandCoverService.PROVIDER,
            temporal_series_key=f"digitaal-vlaanderen:bbk:{scope_key}",
            observed_at=observed_at,
            valid_from=datetime(product.observation_year, 1, 1, tzinfo=UTC),
            valid_to=observed_at,
            temporal_granularity="year",
            source_version=product.source_version,
            derived_product_key=product.key,
            source_metadata={
                "provider": FlandersLandCoverService.PROVIDER,
                "service": "WCS",
                "service_version": FlandersLandCoverService.WCS_VERSION,
                "product_key": product.key,
                "product_display_name": product.display_name,
                "theme": FlandersLandCoverService.THEME,
                "metric_kind": FlandersLandCoverService.METRIC_KIND,
                "coverage_id": product.coverage_id,
                "source_crs": FlandersLandCoverService.SOURCE_CRS,
                "source_resolution_m": FlandersLandCoverService.SOURCE_RESOLUTION_M,
                "analysis_resolution_m": validation["analysis_resolution_m"],
                "source_value_unit": FlandersLandCoverService.SOURCE_VALUE_UNIT,
                "class_labels": FlandersLandCoverService.CLASS_LABELS,
                "class_colors": {
                    code: "#{:02x}{:02x}{:02x}".format(*rgb)
                    for code, rgb in FlandersLandCoverService.CLASS_COLORS.items()
                },
                "observation_year": product.observation_year,
                "valid_pixel_count": validation["valid_pixel_count"],
                "classes_present": validation["classes_present"],
                "bbox_epsg4326": bbox_4326,
                "bbox_epsg31370": validation["bbox_epsg31370"],
                "coverage_zones": ["flanders"],
                "catalog_url": product.catalog_url,
                "attribution": FlandersLandCoverService.ATTRIBUTION,
                "license_note": FlandersLandCoverService.LICENSE_NOTE,
                "limitation_message": FlandersLandCoverService.LIMITATION,
            },
            provenance_metadata={
                "acquisition": "explicit_bounded_tiled_wcs_coverage",
                "acquired_at": acquired_at.isoformat(),
                "request_hash": request_hash,
                "derived_sha256": hashlib.sha256(content).hexdigest(),
                "resampling": "nearest",
                "colour_to_class": "official_legend_exact_match",
                "validation": validation,
            },
        )
        return FlandersLandCoverService._result(
            dataset.id,
            product,
            reused=False,
            resolution=validation["analysis_resolution_m"],
            width=validation["width"],
            height=validation["height"],
            valid_pixel_count=validation["valid_pixel_count"],
            bbox_4326=bbox_4326,
            bbox_31370=validation["bbox_epsg31370"],
        )

    @staticmethod
    def _load_dataset(db, project_id: UUID, dataset_id: UUID) -> tuple[Dataset, FlandersLandCoverProduct]:
        dataset = db.get(Dataset, dataset_id)
        if not dataset or dataset.project_id != project_id:
            raise AppError(code="DATASET_NOT_FOUND", message="Dataset niet gevonden.", status_code=404)
        if dataset.dataset_type != "raster" or dataset.source_name != FlandersLandCoverService.PROVIDER:
            raise AppError(
                code="INVALID_FLANDERS_LAND_COVER_DATASET",
                message="Land-cover analysis for Flanders requires a governed Bodembedekkingskaart raster",
                status_code=400,
            )
        if dataset.status != "ready" or not dataset.storage_path or not Path(dataset.storage_path).is_file():
            raise AppError(code="DATASET_FILE_MISSING", message="Persisted land-cover raster is unavailable", status_code=404)
        product = FlandersLandCoverService._product(str((dataset.source_metadata or {}).get("product_key") or ""))
        return dataset, product

    @staticmethod
    def analyze(
        db,
        project_id: UUID,
        dataset_id: UUID,
        payload: ThematicRasterSelectionRequest,
        *,
        settings: Settings | None = None,
    ) -> dict[str, Any]:
        resolved_settings = settings or get_settings()
        dataset, product = FlandersLandCoverService._load_dataset(db, project_id, dataset_id)
        selection = box(payload.bbox.min_x, payload.bbox.min_y, payload.bbox.max_x, payload.bbox.max_y)
        if payload.area_id is not None:
            area = db.get(Area, payload.area_id)
            if area is None or area.project_id != project_id:
                raise AppError(code="AREA_NOT_FOUND", message="Gebied niet gevonden.", status_code=404)
            selection = selection.intersection(to_shape(area.geometry))
            if selection.is_empty or selection.area <= 0:
                raise AppError(
                    code="FLANDERS_LAND_COVER_SELECTION_OUTSIDE_AREA",
                    message="Selection does not overlap the selected work area",
                    status_code=422,
                )
        try:
            import numpy as np
            import rasterio
            from rasterio.features import geometry_mask
            from rasterio.mask import mask
        except ImportError as exc:
            raise AppError(
                code="RASTER_PROCESSING_UNAVAILABLE",
                message="Rasterio and numpy are required for land-cover analysis",
                status_code=503,
            ) from exc
        if payload.dataset_ids and set(payload.dataset_ids) != {dataset.id}:
            datasets = load_partition_datasets(
                db,
                project_id,
                payload.dataset_ids,
                source_name=FlandersLandCoverService.PROVIDER,
                product_key=product.key,
            )
            if dataset.id not in {item.id for item in datasets}:
                raise AppError(
                    code="RASTER_PARTITION_SOURCE_MISMATCH",
                    message="The addressed dataset must be one of the requested partitions",
                    status_code=422,
                )
            stream = RasterPartitionStream(
                datasets, selection, max_pixels_per_partition=resolved_settings.flanders_land_cover_max_pixels
            )
            class_counts = np.zeros(256, dtype="int64")
            selected_count = 0
            for window in stream:
                raw = np.asarray(np.ma.getdata(window.band), dtype="uint8")
                valid = window.selected & ~np.ma.getmaskarray(window.band) & (raw != FlandersLandCoverService.NODATA)
                selected_count += int(window.selected.sum())
                class_counts += np.bincount(raw[valid], minlength=256)
            return FlandersLandCoverService._response(
                product,
                payload,
                dataset_ids=[item.id for item in datasets],
                class_counts=class_counts,
                selected_count=selected_count,
                coverage_factor=stream.coverage_ratio,
                cell_area_m2=stream.resolution_x * stream.resolution_y,
                note=stream.limitation_note(),
            )
        try:
            with rasterio.open(dataset.storage_path) as source:
                transformer = Transformer.from_crs("EPSG:4326", source.crs, always_xy=True)
                selection_metric = project_selection(transformer.transform, selection)
                geometry = selection_metric.intersection(box(*source.bounds))
                if geometry.is_empty or geometry.area <= 0:
                    raise AppError(
                        code="FLANDERS_LAND_COVER_SELECTION_OUTSIDE_DATASET",
                        message="Selection does not overlap the persisted land-cover raster",
                        status_code=422,
                    )
                clipped, transform = mask(source, [mapping(geometry)], crop=True, filled=False, indexes=[1])
                band = np.ma.asarray(clipped[0])
                raw = np.asarray(np.ma.getdata(band), dtype="uint8")
                selected = geometry_mask([mapping(geometry)], out_shape=raw.shape, transform=transform, invert=True)
                valid = selected & ~np.ma.getmaskarray(band) & (raw != FlandersLandCoverService.NODATA)
                class_counts = np.bincount(raw[valid], minlength=256)
                cell_area_m2 = abs(float(source.res[0]) * float(source.res[1]))
                extent_ratio = extent_coverage_ratio(selection_metric, geometry)
        except AppError:
            raise
        except Exception as exc:
            raise AppError(
                code="FLANDERS_LAND_COVER_ANALYSIS_FAILED",
                message="The persisted land-cover raster could not be analysed",
                details={"reason": str(exc)},
                status_code=500,
            ) from exc
        return FlandersLandCoverService._response(
            product,
            payload,
            dataset_ids=[dataset.id],
            class_counts=class_counts,
            selected_count=int(selected.sum()),
            coverage_factor=extent_ratio,
            cell_area_m2=cell_area_m2,
            note=extent_note(extent_ratio),
        )

    @staticmethod
    def _response(
        product: FlandersLandCoverProduct,
        payload: ThematicRasterSelectionRequest,
        *,
        dataset_ids: list[UUID],
        class_counts,
        selected_count: int,
        coverage_factor: float,
        cell_area_m2: float,
        note: str | None,
    ) -> dict[str, Any]:
        valid_count = int(class_counts.sum())
        if not valid_count:
            raise AppError(
                code="FLANDERS_LAND_COVER_NO_VALID_DATA",
                message="De Bodembedekkingskaart heeft geen gegevens in deze selectie; ze dekt alleen Vlaanderen.",
                status_code=422,
            )
        metrics = [
            ThematicRasterMetric(
                metric_key=key,
                metric_label=label,
                metric_value=round(float(sum(int(class_counts[value]) for value in classes)) * cell_area_m2 / 10_000.0, 4),
                metric_unit="ha",
                aggregation_method="nearest_resampled_cells_times_cell_area",
                is_estimate=True,
            )
            for key, label, classes in FlandersLandCoverService.METRIC_SPECS
        ]
        primary = metrics[0]
        return ThematicRasterSelectionResponse(
            dataset_id=dataset_ids[0],
            dataset_ids=dataset_ids,
            partition_count=len(dataset_ids),
            product_key=product.key,
            theme=FlandersLandCoverService.THEME,
            metric_kind=FlandersLandCoverService.METRIC_KIND,
            selection_bbox=payload.bbox,
            selection_area_id=payload.area_id,
            selected_cell_count=selected_count,
            valid_cell_count=valid_count,
            coverage_ratio=round(valid_count / max(1, selected_count) * coverage_factor, 6),
            resolution_m=round(math.sqrt(cell_area_m2), 4),
            observation_year=product.observation_year,
            summary=ThematicRasterSelectionSummary(
                metric_label=primary.metric_label,
                metric_value=primary.metric_value,
                metric_unit=primary.metric_unit,
                aggregation_method=primary.aggregation_method,
                primary_metric_key=primary.metric_key,
                metrics=metrics,
            ),
            unsupported_metrics=["legal_land_use", "ownership", "tree_count", "timber_volume"],
            limitation_message=" ".join(part for part in (FlandersLandCoverService.LIMITATION, note) if part),
            generated_at=datetime.now(UTC).isoformat(),
        ).model_dump(mode="json")

    @staticmethod
    def render_png(db, project_id: UUID, dataset_id: UUID, *, max_dimension: int = 1800) -> bytes:
        dataset, _product = FlandersLandCoverService._load_dataset(db, project_id, dataset_id)
        try:
            import numpy as np
            import rasterio
            from PIL import Image
            from rasterio.enums import Resampling
        except ImportError as exc:
            raise AppError(
                code="RASTER_PROCESSING_UNAVAILABLE",
                message="Rasterio, numpy and Pillow are required for land-cover rendering",
                status_code=503,
            ) from exc
        with rasterio.open(dataset.storage_path) as source:
            scale = min(1.0, max_dimension / max(source.width, source.height))
            width, height = max(1, round(source.width * scale)), max(1, round(source.height * scale))
            raw = np.asarray(
                np.ma.getdata(source.read(1, out_shape=(height, width), masked=True, resampling=Resampling.nearest)),
                dtype="uint8",
            )
        rgba = np.zeros((height, width, 4), dtype="uint8")
        for value, color in FlandersLandCoverService.CLASS_COLORS.items():
            selected = raw == value
            rgba[selected, 0], rgba[selected, 1], rgba[selected, 2], rgba[selected, 3] = (*color, 205)
        output = io.BytesIO()
        Image.fromarray(rgba).save(output, format="PNG", optimize=True)
        return output.getvalue()
