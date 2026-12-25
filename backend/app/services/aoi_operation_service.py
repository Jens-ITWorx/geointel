from __future__ import annotations

import json
import math
from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

from app.core.config import get_settings
from app.core.errors import AppError
from app.models import AoiOperation, AoiOperationPartition, Area, Dataset, Project
from app.schemas.aoi_operation import AoiOperationCreate
from app.services.coverage_boundary_service import (
    NATIONAL_COVERAGE_PROJECT,
    SCOPE_AREA_NAMES,
    CoverageBoundaryService,
)
from app.utils.geometry import project_selection
from geoalchemy2.shape import from_shape, to_shape
from pyproj import Transformer
from shapely import to_wkb
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.ops import transform
from sqlalchemy import and_, or_, text


class AoiOperationService:
    MAX_PARTITIONS = 4096
    # A retryable partition failure usually means an upstream service is
    # unavailable. Waiting before the next attempt keeps the attempt budget
    # from being spent within seconds against the same outage.
    PARTITION_RETRY_BASE_SECONDS = 30
    PARTITION_RETRY_MAX_SECONDS = 600
    NATIONAL_COVERAGE_PROJECT = NATIONAL_COVERAGE_PROJECT
    VECTOR_COVERAGE_BOUNDARY_TOLERANCE_M = 0.25
    VECTOR_LAYER_PRODUCTS = frozenset({
        ("grb", "buildings"),
        ("grb", "roads"),
        ("grb", "water"),
        ("grb", "parcels"),
        ("official_vector", "bwk_natura2000_2025"),
        ("official_vector", "dov_soil_types"),
    })
    SCOPED_VECTOR_LAYER_PRODUCTS = frozenset({
        ("flanders", "grb", "roads"),
        ("flanders", "grb", "buildings"),
        ("wallonia", "official_vector", "spw_picc_roads"),
        ("wallonia", "official_vector", "spw_picc_buildings"),
    })
    # A vector partition whose source content exceeds the per-request
    # feature or byte budget is replaced by its quadrants instead of failing
    # the selection. Density, not area, decides where that happens.
    SPLITTABLE_FAILURE_CODES = frozenset({
        "GRB_SELECTION_TOO_LARGE",
        "GRB_PROVIDER_RESPONSE_TOO_LARGE",
        "OFFICIAL_VECTOR_SELECTION_TOO_LARGE",
        "OFFICIAL_VECTOR_PROVIDER_RESPONSE_TOO_LARGE",
    })
    MAX_SPLIT_DEPTH = 3
    _to_metric = Transformer.from_crs("EPSG:4326", "EPSG:31370", always_xy=True)
    _to_wgs84 = Transformer.from_crs("EPSG:31370", "EPSG:4326", always_xy=True)

    @staticmethod
    def create(db, project_id: UUID, payload: AoiOperationCreate) -> dict:
        if db.get(Project, project_id) is None:
            raise AppError(
                code="PROJECT_NOT_FOUND", message="Project niet gevonden.", status_code=404
            )
        if payload.coverage_zone is None:
            supported_vector_product = (payload.provider_key, payload.product_key) in AoiOperationService.VECTOR_LAYER_PRODUCTS
        else:
            supported_vector_product = (
                payload.coverage_zone, payload.provider_key, payload.product_key
            ) in AoiOperationService.SCOPED_VECTOR_LAYER_PRODUCTS
        if payload.publish_vector_layer and (
            payload.operation_type != "acquire"
            or not supported_vector_product
            or payload.area_id is None
            or payload.bbox is not None
        ):
            raise AppError(
                code="AOI_VECTOR_PUBLICATION_UNSUPPORTED",
                message="Vector publication requires a saved area and a supported product for its requested coverage.",
                status_code=422,
            )
        coverage_scope = None
        acquisition_scope = None
        replayable = (
            payload.operation_type == "acquire"
            and not payload.publish_vector_layer
            and payload.parameters_json.get("force_refresh") is False
        )
        if payload.publish_vector_layer and payload.coverage_zone is not None:
            geometry, coverage_scope = AoiOperationService.scoped_vector_geometry(
                db, project_id, payload.area_id, payload.coverage_zone
            )
        else:
            geometry = AoiOperationService._resolve_geometry(db, project_id, payload)
            if payload.coverage_zone:
                if replayable:
                    AoiOperationService._validate_acquisition_provider_zone(payload)
                geometry, acquisition_scope = AoiOperationService._clip_to_zone(db, geometry, payload.coverage_zone)
            geometry = AoiOperationService._as_multipolygon(geometry)
            if payload.publish_vector_layer:
                AoiOperationService.validate_vector_coverage(db, geometry)
        metric_geometry = project_selection(AoiOperationService._to_metric.transform, geometry)
        partition_side_m = AoiOperationService._partition_side(
            payload.provider_key, payload.max_partition_side_m
        )
        bound_vector_tiles = payload.publish_vector_layer or (
            replayable and payload.provider_key in {"grb", "official_vector"}
        )
        if bound_vector_tiles and payload.provider_key == "official_vector":
            partition_side_m = min(partition_side_m, get_settings().official_vector_max_side_m)
        if bound_vector_tiles or replayable:
            # A WGS84 request envelope around a Lambert72 cell expands when
            # projected back to Lambert72 for provider size validation.
            partition_side_m *= 0.85
        request = payload.model_dump(
            mode="json",
            exclude_none=True,
            exclude=None if payload.publish_vector_layer else {"publish_vector_layer"},
        )
        resume_key = None
        if replayable:
            resume_key = sha256(json.dumps([
                request, AoiOperationService._geometry_sha256(geometry), acquisition_scope, partition_side_m,
            ], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            reusable = AoiOperationService._reusable_operation(db, project_id, payload.provider_key, resume_key)
            if reusable is not None:
                # Release the plan-creation lock before reading the operation and its children.
                operation_id = reusable.id
                db.commit()
                return AoiOperationService.read(db, project_id, operation_id)
        cells = AoiOperationService._partition(metric_geometry, partition_side_m)
        operation_id = uuid4()
        now = datetime.now(timezone.utc)
        operation = AoiOperation(
            id=operation_id,
            project_id=project_id,
            area_id=payload.area_id,
            operation_type=payload.operation_type,
            status="queued",
            geometry=from_shape(geometry, srid=4326),
            request_json=request,
            plan_json={
                "partition_strategy": "epsg31370_square_grid_intersection_v1",
                "max_partition_side_m": partition_side_m,
                "budget_source": "governed_provider_registry"
                if payload.max_partition_side_m is None
                else "stricter_operator_override",
                "partition_count": len(cells),
                "provider_key": payload.provider_key,
                "product_key": payload.product_key,
                **({"publish_vector_layer": True} if payload.publish_vector_layer else {}),
                **({"vector_coverage_scope": coverage_scope} if coverage_scope is not None else {}),
                **({"acquisition_coverage_scope": acquisition_scope} if acquisition_scope is not None else {}),
                **({"acquisition_resume_key": resume_key} if resume_key is not None else {}),
            },
            created_at=now,
        )
        db.add(operation)
        for ordinal, cell in enumerate(cells):
            wgs84 = transform(AoiOperationService._to_wgs84.transform, cell)
            wgs84 = AoiOperationService._as_multipolygon(wgs84)
            digest = sha256(wgs84.wkb).hexdigest()[:20]
            db.add(
                AoiOperationPartition(
                    id=uuid4(),
                    operation_id=operation_id,
                    partition_key=f"{payload.provider_key}:{payload.product_key}:{ordinal:05d}:{digest}",
                    provider_key=payload.provider_key,
                    product_key=payload.product_key,
                    ordinal=ordinal,
                    status="queued",
                    geometry=from_shape(wgs84, srid=4326),
                    checkpoint_json={
                        "request_bbox_epsg4326": AoiOperationService.vector_request_bounds(wgs84, payload.provider_key),
                    } if bound_vector_tiles else None,
                    attempt_count=0,
                    max_attempts=payload.max_attempts,
                    created_at=now,
                )
            )
        db.commit()
        return AoiOperationService.read(db, project_id, operation_id)

    @staticmethod
    def validate_vector_coverage(db, geometry) -> None:
        if geometry.is_empty or not geometry.is_valid:
            raise AppError(
                code="AOI_VECTOR_GEOMETRY_INVALID",
                message="Vector publication requires a valid, nonempty area geometry.",
                status_code=422,
            )
        boundary = AoiOperationService._canonical_boundary(db, "flanders")
        to_metric = AoiOperationService._to_metric.transform
        flanders = transform(to_metric, to_shape(boundary.geometry))
        if flanders.is_empty or not flanders.is_valid:
            raise AppError(
                code="AOI_VECTOR_AUTHORITY_UNAVAILABLE",
                message="The canonical Flanders boundary is invalid.",
                status_code=409,
            )
        # Allow only the sub-meter seam introduced by separately retained
        # coverage and Area geometries.
        tolerated_boundary = flanders.buffer(AoiOperationService.VECTOR_COVERAGE_BOUNDARY_TOLERANCE_M)
        metric_area = transform(to_metric, geometry)
        if not metric_area.is_valid or not tolerated_boundary.covers(metric_area):
            raise AppError(
                code="AOI_VECTOR_OUTSIDE_FLANDERS",
                message="Managed vector publication requires an area within the Flemish source authority.",
                status_code=422,
            )

    @staticmethod
    def _canonical_boundary(db, zone: str, *, lock: bool = False):
        projects = db.query(Project).filter(
            Project.name == AoiOperationService.NATIONAL_COVERAGE_PROJECT,
            Project.status == "active",
        ).limit(2)
        if lock:
            projects = projects.with_for_update(read=True).populate_existing()
        projects = projects.all()
        if len(projects) == 1:
            boundaries = db.query(Area).filter(
                Area.project_id == projects[0].id,
                Area.name == SCOPE_AREA_NAMES[zone],
            ).limit(2)
            if lock:
                boundaries = boundaries.with_for_update(read=True).populate_existing()
            boundaries = boundaries.all()
            if len(boundaries) == 1:
                return boundaries[0]
        raise AppError(
            code="AOI_VECTOR_AUTHORITY_UNAVAILABLE",
            message="Vector publication needs one canonical authority boundary in the active national workbench.",
            details={"coverage_zone": zone},
            status_code=409,
        )

    @staticmethod
    def _geometry_sha256(geometry) -> str:
        return sha256(to_wkb(geometry.normalize(), byte_order=1)).hexdigest()

    @staticmethod
    def _managed_area(db, project_id, area_id, *, lock: bool = False):
        kwargs = {"with_for_update": {"read": True}, "populate_existing": True} if lock else {}
        area = db.get(Area, area_id, **kwargs) if area_id else None
        if area is None or area.project_id != project_id:
            raise AppError(
                code="AOI_VECTOR_AREA_CHANGED",
                message="The saved area is unavailable or changed after this operation was planned.",
                status_code=409,
            )
        return AoiOperationService._as_multipolygon(to_shape(area.geometry))

    @staticmethod
    def scoped_vector_geometry(db, project_id, area_id, zone, *, lock=False, expected=None):
        """Resolve one saved Area's exact canonical authority intersection."""
        if zone not in {"flanders", "wallonia"}:
            raise AppError(
                code="AOI_VECTOR_PUBLICATION_UNSUPPORTED",
                message="Scoped vector publication supports the Flemish and Walloon vector authorities.",
                status_code=422,
            )
        area = AoiOperationService._managed_area(db, project_id, area_id, lock=lock)
        area_digest = AoiOperationService._geometry_sha256(area)
        if expected is not None and expected.get("area_geometry_sha256") != area_digest:
            raise AppError(
                code="AOI_VECTOR_AREA_CHANGED",
                message="The saved area changed after this operation was planned.",
                status_code=409,
            )
        boundary = AoiOperationService._canonical_boundary(db, zone, lock=lock)
        boundary_geometry = to_shape(boundary.geometry)
        evidence = {
            "coverage_zone": zone,
            "area_geometry_sha256": area_digest,
            "boundary_area_id": str(boundary.id),
            "boundary_geometry_sha256": AoiOperationService._geometry_sha256(boundary_geometry),
        }
        if expected is not None and any(expected.get(key) != value for key, value in evidence.items()):
            raise AppError(
                code="AOI_VECTOR_BOUNDARY_CHANGED",
                message="The canonical authority boundary changed after this operation was planned.",
                status_code=409,
            )
        if area.is_empty or not area.is_valid or boundary_geometry.is_empty or not boundary_geometry.is_valid:
            raise AppError(
                code="AOI_VECTOR_GEOMETRY_INVALID",
                message="Scoped vector publication requires valid area and authority geometries.",
                status_code=422,
            )
        clipped = area.intersection(boundary_geometry)
        if clipped.is_empty or clipped.area <= 0:
            raise AppError(
                code="AOI_OUTSIDE_PROVIDER_ZONE",
                message="The saved area does not overlap the official product coverage.",
                details={"coverage_zone": zone},
                status_code=422,
            )
        geometry = AoiOperationService._as_multipolygon(clipped)
        evidence["scope_geometry_sha256"] = AoiOperationService._geometry_sha256(geometry)
        return geometry, evidence

    @staticmethod
    def managed_scope_evidence(operation) -> dict:
        request = operation.request_json or {}
        evidence = (getattr(operation, "plan_json", None) or {}).get("vector_coverage_scope")
        zone = request.get("coverage_zone")
        if evidence is None and zone is None:
            return {}
        if (
            not isinstance(evidence, dict)
            or evidence.get("coverage_zone") != zone
            or (zone, request.get("provider_key"), request.get("product_key"))
            not in AoiOperationService.SCOPED_VECTOR_LAYER_PRODUCTS
        ):
            raise AppError(
                code="AOI_VECTOR_SCOPE_INVALID",
                message="The saved vector authority scope does not match the source request.",
                status_code=409,
            )
        return evidence

    @staticmethod
    def managed_scope_fields(operation) -> dict[str, str]:
        evidence = AoiOperationService.managed_scope_evidence(operation)
        if not evidence:
            return {}
        digest = sha256(json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        return {
            "aoi_vector_coverage_zone": evidence["coverage_zone"],
            "aoi_vector_scope_sha256": digest,
        }

    @staticmethod
    def validate_managed_vector_scope(db, operation, *, lock: bool = False):
        geometry = to_shape(operation.geometry)
        evidence = AoiOperationService.managed_scope_evidence(operation)
        if evidence:
            _, current = AoiOperationService.scoped_vector_geometry(
                db, operation.project_id, operation.area_id, evidence["coverage_zone"], lock=lock, expected=evidence
            )
            if current != evidence or AoiOperationService._geometry_sha256(geometry) != evidence["scope_geometry_sha256"]:
                raise AppError(
                    code="AOI_VECTOR_SCOPE_INVALID",
                    message="The retained coverage geometry does not match the scoped vector plan.",
                    status_code=409,
                )
        else:
            area_geometry = AoiOperationService._managed_area(db, operation.project_id, operation.area_id, lock=lock)
            if not geometry.equals(area_geometry):
                raise AppError(
                    code="AOI_VECTOR_AREA_CHANGED",
                    message="The saved area's geometry changed after this operation was planned.",
                    status_code=409,
                )
        return geometry

    @staticmethod
    def _clip_to_zone(db, geometry, zone: str):
        if zone not in SCOPE_AREA_NAMES:
            raise AppError(
                code="AOI_COVERAGE_ZONE_UNSUPPORTED",
                message="Unknown governed coverage zone",
                details={"coverage_zone": zone},
                status_code=422,
            )
        scope = CoverageBoundaryService.canonical_areas(db, [zone]).get(zone)
        if scope is None:
            raise AppError(
                code="AOI_COVERAGE_ZONE_NOT_MATERIALIZED",
                message="The canonical coverage-zone geometry is unavailable",
                details={"coverage_zone": zone},
                status_code=409,
            )
        boundary = CoverageBoundaryService.geometry(scope)
        clipped = geometry.intersection(boundary)
        if clipped.is_empty or clipped.area <= 0:
            raise AppError(
                code="AOI_OUTSIDE_PROVIDER_ZONE",
                message="The AOI does not intersect the provider coverage zone",
                details={"coverage_zone": zone},
                status_code=422,
            )
        clipped = AoiOperationService._as_multipolygon(clipped)
        return clipped, {
            "coverage_zone": zone,
            "boundary_area_id": str(scope.id),
            "boundary_geometry_sha256": AoiOperationService._geometry_sha256(boundary),
            "selection_geometry_sha256": AoiOperationService._geometry_sha256(geometry),
            "scope_geometry_sha256": AoiOperationService._geometry_sha256(clipped),
        }

    @staticmethod
    def replays_acquisition(operation: AoiOperation) -> bool:
        return bool((operation.plan_json or {}).get("acquisition_resume_key"))

    @staticmethod
    def binds_acquisition_vector_tiles(operation: AoiOperation) -> bool:
        return (
            AoiOperationService.replays_acquisition(operation)
            and bool(operation.plan_json.get("acquisition_coverage_scope"))
            and operation.request_json.get("provider_key") in {"grb", "official_vector"}
        )

    @staticmethod
    def _validate_acquisition_provider_zone(payload: AoiOperationCreate) -> None:
        if payload.provider_key == "grb":
            zones = ("flanders",)
        elif payload.provider_key == "official_vector":
            from app.services.official_vector_acquisition_service import (
                OfficialVectorAcquisitionService,
            )

            zones = OfficialVectorAcquisitionService._product(payload.product_key).coverage_zones
        else:
            return
        if payload.coverage_zone not in zones:
            raise AppError(
                code="AOI_PROVIDER_ZONE_UNSUPPORTED",
                message="The official product does not cover this jurisdiction.",
                status_code=422,
            )

    @staticmethod
    def validate_acquisition_scope(db, operation: AoiOperation):
        stored = (operation.plan_json or {}).get("acquisition_coverage_scope")
        geometry = to_shape(operation.geometry)
        request = AoiOperationCreate.model_validate(operation.request_json)
        selection = AoiOperationService._resolve_geometry(db, operation.project_id, request)
        if request.coverage_zone is None:
            scope_matches = not stored and geometry.equals(selection)
        else:
            _, current = AoiOperationService._clip_to_zone(db, selection, request.coverage_zone)
            scope_matches = (
                current == stored
                and AoiOperationService._geometry_sha256(geometry) == current["scope_geometry_sha256"]
            )
        if not scope_matches:
            raise AppError(
                code="AOI_ACQUISITION_SCOPE_CHANGED",
                message="The selection or its authoritative boundary changed after the AOI plan was created.",
                status_code=409,
            )
        return geometry

    @staticmethod
    def _reusable_operation(db, project_id: UUID, provider_key: str, resume_key: str):
        # Serialize only equivalent create requests, including on separate workers.
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"geointel:aoi-acquire:{project_id}:{resume_key}"},
        )
        settings = get_settings()
        ttl_hours = {
            "grb": settings.grb_cache_ttl_hours,
            "official_vector": settings.official_vector_cache_ttl_hours,
            "orthophoto": settings.orthophoto_cache_ttl_hours,
        }.get(provider_key, 24)
        cutoff = datetime.now(timezone.utc) - timedelta(hours=ttl_hours)
        candidate = db.query(AoiOperation).filter(
            AoiOperation.project_id == project_id,
            AoiOperation.plan_json["acquisition_resume_key"].as_string() == resume_key,
            or_(
                AoiOperation.status.in_(("queued", "running")),
                (AoiOperation.status == "success") & (AoiOperation.finished_at >= cutoff),
            ),
        ).order_by(AoiOperation.created_at.desc(), AoiOperation.id.desc()).first()
        if candidate is None or candidate.status != "success":
            return candidate
        result = candidate.result_json or {}
        output_ids = result.get("output_dataset_ids") or []
        if not result.get("complete_coverage") or not (output_ids or result.get("verified_empty_partitions")):
            return None
        for output_id in output_ids:
            dataset = db.get(Dataset, UUID(output_id))
            if (
                dataset is None or dataset.project_id != project_id or dataset.status != "ready"
                or not dataset.storage_path or not Path(dataset.storage_path).is_file()
            ):
                return None
        return candidate

    @staticmethod
    def _as_multipolygon(geometry) -> MultiPolygon:
        if isinstance(geometry, Polygon):
            return MultiPolygon([geometry])
        if isinstance(geometry, MultiPolygon):
            return geometry
        polygons = [
            part for part in getattr(geometry, "geoms", []) if isinstance(part, Polygon)
        ]
        if not polygons:
            raise AppError(
                code="AOI_GEOMETRY_EMPTY",
                message="AOI contains no polygonal area after clipping",
                status_code=422,
            )
        return MultiPolygon(polygons)

    @staticmethod
    def _partition_side(provider_key: str, requested: float | None) -> float:
        settings = get_settings()

        def raster_side(
            max_side_m: float, max_pixels: int, resolution_m: float
        ) -> float:
            # Keep every square grid cell within both the provider's spatial
            # extent limit and its decoded-pixel budget.  The small safety
            # margin absorbs ceil/edge rounding in the acquisition services.
            pixel_limited_side = (
                math.sqrt(float(max_pixels)) * float(resolution_m) * 0.99
            )
            return min(float(max_side_m), pixel_limited_side)

        budgets = {
            "orthophoto": float(settings.orthophoto_max_side_m),
            "grb": float(settings.grb_max_side_m),
            "dhmv": raster_side(
                settings.dhmv_max_side_m,
                settings.dhmv_max_pixels,
                settings.dhmv_resolution_m,
            ),
            "spw_terrain": raster_side(
                settings.spw_terrain_max_side_m,
                settings.spw_terrain_max_pixels,
                settings.spw_terrain_analysis_resolution_m,
            ),
            "official_vector": 20_000.0,
            "brussels_terrain": 1900.0,
            "flood_hazard": raster_side(
                settings.flood_hazard_max_side_m,
                settings.flood_hazard_max_pixels,
                settings.flood_hazard_resolution_m,
            ),
            "thematic_raster": raster_side(
                settings.thematic_raster_max_side_m,
                settings.thematic_raster_max_pixels,
                10.0,
            ),
            "walous": raster_side(
                settings.walous_max_side_m,
                settings.walous_max_pixels,
                settings.walous_analysis_resolution_m,
            ),
            "flanders_land_cover": raster_side(
                settings.flanders_land_cover_max_side_m,
                settings.flanders_land_cover_max_pixels,
                settings.flanders_land_cover_analysis_resolution_m,
            ),
            "bathymetry_profiles": 20_000.0,
            "mdk_bathymetry": 20_000.0,
        }
        if provider_key not in budgets:
            raise AppError(
                code="AOI_PROVIDER_UNSUPPORTED",
                message="No governed partition budget is registered for this provider",
                details={"provider_key": provider_key},
                status_code=422,
            )
        governed = budgets[provider_key]
        return min(governed, float(requested)) if requested is not None else governed

    @staticmethod
    def _resolve_geometry(db, project_id: UUID, payload: AoiOperationCreate):
        if (payload.area_id is None) == (payload.bbox is None):
            raise AppError(
                code="AOI_SELECTION_REQUIRED",
                message="Provide exactly one area_id or bbox",
                status_code=422,
            )
        if payload.area_id is not None:
            area = db.get(Area, payload.area_id)
            if area is None or area.project_id != project_id:
                raise AppError(
                    code="AREA_NOT_FOUND", message="Gebied niet gevonden.", status_code=404
                )
            geometry = to_shape(area.geometry)
            if geometry.is_empty or not geometry.is_valid:
                raise AppError(
                    code="AOI_GEOMETRY_INVALID", message="The selected area has no valid geometry.", status_code=422,
                )
            return geometry
        bbox = payload.bbox
        if bbox is None or bbox.crs != "EPSG:4326":
            raise AppError(
                code="INVALID_AOI_CRS",
                message="AOI bbox must use EPSG:4326",
                status_code=422,
            )
        if not (-180 <= bbox.min_x < bbox.max_x <= 180 and -90 <= bbox.min_y < bbox.max_y <= 90):
            raise AppError(
                code="AOI_GEOMETRY_INVALID", message="The AOI bounding box must have valid WGS84 bounds.", status_code=422,
            )
        return box(bbox.min_x, bbox.min_y, bbox.max_x, bbox.max_y)

    @staticmethod
    def vector_request_bounds(geometry, provider_key: str) -> tuple[float, float, float, float]:
        # Leave a millimetre-scale guard around the inverse projection of
        # boundary vertices. Slivers still need the provider minimum size.
        padding_degrees = 1e-8
        min_x, min_y, max_x, max_y = geometry.bounds
        bounds = min_x - padding_degrees, min_y - padding_degrees, max_x + padding_degrees, max_y + padding_degrees
        settings = get_settings()
        minimum = settings.grb_min_side_m if provider_key == "grb" else settings.official_vector_min_side_m
        left, bottom, right, top = AoiOperationService._to_metric.transform_bounds(*bounds)
        if right - left >= minimum and top - bottom >= minimum:
            return bounds
        expand_x = max(0.0, minimum + 1.0 - (right - left)) / 2
        expand_y = max(0.0, minimum + 1.0 - (top - bottom)) / 2
        x1, y1, x2, y2 = AoiOperationService._to_wgs84.transform_bounds(
            left - expand_x, bottom - expand_y, right + expand_x, top + expand_y
        )
        return min(bounds[0], x1), min(bounds[1], y1), max(bounds[2], x2), max(bounds[3], y2)

    @staticmethod
    def _partition(geometry, side_m: float) -> list:
        min_x, min_y, max_x, max_y = geometry.bounds
        columns = max(1, math.ceil((max_x - min_x) / side_m))
        rows = max(1, math.ceil((max_y - min_y) / side_m))
        if columns * rows > AoiOperationService.MAX_PARTITIONS:
            raise AppError(
                code="AOI_PARTITION_LIMIT_EXCEEDED",
                message="AOI requires too many bounded partitions",
                details={
                    "candidate_count": columns * rows,
                    "max_partitions": AoiOperationService.MAX_PARTITIONS,
                },
                status_code=422,
            )
        partitions = []
        for row in range(rows):
            for column in range(columns):
                clipped = geometry.intersection(
                    box(
                        min_x + column * side_m,
                        min_y + row * side_m,
                        min(min_x + (column + 1) * side_m, max_x),
                        min(min_y + (row + 1) * side_m, max_y),
                    )
                )
                if not clipped.is_empty and clipped.area > 0:
                    partitions.append(clipped)
        return partitions

    @staticmethod
    def read(db, project_id: UUID, operation_id: UUID) -> dict:
        operation = db.get(AoiOperation, operation_id)
        if operation is None or operation.project_id != project_id:
            raise AppError(
                code="AOI_OPERATION_NOT_FOUND",
                message="Gebiedsbewerking niet gevonden.",
                status_code=404,
            )
        partitions = (
            db.query(AoiOperationPartition)
            .filter(AoiOperationPartition.operation_id == operation_id)
            .order_by(AoiOperationPartition.ordinal)
            .all()
        )
        counts = Counter(partition.status for partition in partitions)
        complete = counts["success"] + counts["skipped"]
        return {
            "id": operation.id,
            "project_id": operation.project_id,
            "area_id": operation.area_id,
            "parent_job_id": operation.parent_job_id,
            "operation_type": operation.operation_type,
            "status": operation.status,
            "request_json": operation.request_json,
            "plan_json": operation.plan_json,
            "result_json": operation.result_json,
            "error_message": operation.error_message,
            "progress": round(complete / len(partitions), 6) if partitions else 0.0,
            "partition_counts": dict(counts),
            "partitions": partitions,
            "created_at": operation.created_at,
            "started_at": operation.started_at,
            "finished_at": operation.finished_at,
        }

    @staticmethod
    def list(db, project_id: UUID, limit: int = 50) -> dict:
        rows = (
            db.query(AoiOperation)
            .filter(AoiOperation.project_id == project_id)
            .order_by(AoiOperation.created_at.desc())
            .limit(limit)
            .all()
        )
        return {
            "items": [AoiOperationService.read(db, project_id, row.id) for row in rows],
            "total": len(rows),
        }

    @staticmethod
    def partition_retry_delay_seconds(attempt_count: int) -> int:
        """Wait before attempt ``attempt_count + 1``; zero for a first attempt."""

        if attempt_count <= 0:
            return 0
        delay = AoiOperationService.PARTITION_RETRY_BASE_SECONDS * (2 ** min(attempt_count - 1, 16))
        return min(AoiOperationService.PARTITION_RETRY_MAX_SECONDS, delay)

    @staticmethod
    def _retry_delay_steps() -> int:
        steps = 1
        while (
            AoiOperationService.partition_retry_delay_seconds(steps)
            < AoiOperationService.PARTITION_RETRY_MAX_SECONDS
        ):
            steps += 1
        return steps

    @staticmethod
    def queued_partition_due_clause(now: datetime):
        """SQL condition: a queued partition whose retry delay has elapsed.

        The delay grows with ``attempt_count`` and is measured from
        ``updated_at``, which ``fail`` sets when it requeues a partition.
        The condition is spelled out per attempt count so it stays portable.
        """

        model = AoiOperationPartition
        steps = AoiOperationService._retry_delay_steps()
        conditions = [model.attempt_count <= 0, model.updated_at.is_(None)]
        for attempt in range(1, steps):
            conditions.append(
                and_(
                    model.attempt_count == attempt,
                    model.updated_at
                    <= now - timedelta(seconds=AoiOperationService.partition_retry_delay_seconds(attempt)),
                )
            )
        conditions.append(
            and_(
                model.attempt_count >= steps,
                model.updated_at <= now - timedelta(seconds=AoiOperationService.PARTITION_RETRY_MAX_SECONDS),
            )
        )
        return and_(model.status == "queued", or_(*conditions))

    @staticmethod
    def has_work_due(db, operation_id: UUID, now: datetime) -> bool:
        """Whether a worker pass over the operation can make progress now.

        True when a partition is running (to resume), a queued partition is
        due, or no partition is pending (the parent still needs its final
        update or publication). False only while every pending partition is
        waiting out its retry delay.
        """

        pending = db.query(AoiOperationPartition).filter(
            AoiOperationPartition.operation_id == operation_id,
            AoiOperationPartition.status.in_(("queued", "running")),
        )
        if pending.first() is None:
            return True
        due = pending.filter(
            or_(
                AoiOperationPartition.status == "running",
                AoiOperationService.queued_partition_due_clause(now),
            )
        )
        return due.first() is not None

    @staticmethod
    def claim_next(
        db,
        project_id: UUID,
        operation_id: UUID,
        *,
        managed: bool = False,
        respect_retry_delay: bool = False,
    ):
        operation = db.get(AoiOperation, operation_id)
        if operation is None or operation.project_id != project_id:
            raise AppError(
                code="AOI_OPERATION_NOT_FOUND",
                message="Gebiedsbewerking niet gevonden.",
                status_code=404,
            )
        AoiOperationService._authorize_partition_mutation(operation, managed)
        statuses = ("running", "queued") if managed else ("queued",)
        query = db.query(AoiOperationPartition).filter(
            AoiOperationPartition.operation_id == operation_id,
            AoiOperationPartition.status.in_(statuses),
        )
        if respect_retry_delay:
            # The background worker waits out retry delays; an operator who
            # asks for the next partition explicitly does not.
            query = query.filter(
                or_(
                    AoiOperationPartition.status == "running",
                    AoiOperationService.queued_partition_due_clause(datetime.now(timezone.utc)),
                )
            )
        if managed:
            # The managed executor holds the operation lock. An existing
            # running claim belongs to the interrupted execution it resumes.
            query = query.order_by((AoiOperationPartition.status == "running").desc())
        partition = (
            query.order_by(AoiOperationPartition.ordinal)
            .with_for_update(skip_locked=True)
            .first()
        )
        if partition is None or partition.status == "running":
            return partition
        now = datetime.now(timezone.utc)
        partition.status = "running"
        partition.started_at = now
        partition.attempt_count += 1
        partition.error_message = None
        operation.status = "running"
        operation.started_at = operation.started_at or now
        db.add(partition)
        db.add(operation)
        db.commit()
        db.refresh(partition)
        return partition

    @staticmethod
    def checkpoint(
        db, project_id: UUID, operation_id: UUID, partition_id: UUID, checkpoint: dict
    ):
        partition = AoiOperationService._partition_row(
            db, project_id, operation_id, partition_id
        )
        if partition.status != "running":
            raise AppError(
                code="AOI_PARTITION_NOT_RUNNING",
                message="Only a running partition can be checkpointed",
                status_code=409,
            )
        partition.checkpoint_json = checkpoint
        db.add(partition)
        db.commit()
        db.refresh(partition)
        return partition

    @staticmethod
    def complete(
        db,
        project_id: UUID,
        operation_id: UUID,
        partition_id: UUID,
        result: dict,
        skipped: bool = False,
        *,
        managed: bool = False,
    ):
        partition = AoiOperationService._partition_row(
            db, project_id, operation_id, partition_id, managed=managed
        )
        if partition.status == "success" or partition.status == "skipped":
            return AoiOperationService.read(db, project_id, operation_id)
        if partition.status != "running":
            raise AppError(
                code="AOI_PARTITION_NOT_RUNNING",
                message="Only a running partition can complete",
                status_code=409,
            )
        partition.status = "skipped" if skipped else "success"
        partition.result_json = result
        partition.finished_at = datetime.now(timezone.utc)
        db.add(partition)
        db.commit()
        AoiOperationService._refresh_parent(db, operation_id)
        return AoiOperationService.read(db, project_id, operation_id)

    @staticmethod
    def fail(
        db,
        project_id: UUID,
        operation_id: UUID,
        partition_id: UUID,
        message: str,
        retryable: bool,
        details: dict,
        *,
        managed: bool = False,
    ):
        partition = AoiOperationService._partition_row(
            db, project_id, operation_id, partition_id, managed=managed
        )
        if managed and partition.status != "running":
            raise AppError(
                code="AOI_PARTITION_NOT_RUNNING",
                message="Only a running managed partition can fail",
                status_code=409,
            )
        if AoiOperationService._split_oversized(db, operation_id, partition, message, details):
            AoiOperationService._refresh_parent(db, operation_id)
            return AoiOperationService.read(db, project_id, operation_id)
        partition.error_message = message
        partition.result_json = {"details": details}
        partition.status = (
            "queued"
            if retryable and partition.attempt_count < partition.max_attempts
            else "failed"
        )
        now = datetime.now(timezone.utc)
        partition.finished_at = None if partition.status == "queued" else now
        # The retry delay of a requeued partition is measured from here.
        partition.updated_at = now
        db.add(partition)
        db.commit()
        AoiOperationService._refresh_parent(db, operation_id)
        return AoiOperationService.read(db, project_id, operation_id)

    @staticmethod
    def _split_oversized(db, operation_id, partition, message: str, details: dict) -> bool:
        """Replace an oversized vector partition by its quadrants.

        The parent is retained as ``skipped`` with the failure evidence and
        the keys of the partitions that now cover its geometry, so the union
        of completed partitions still covers the whole selection.
        """

        operation = db.get(AoiOperation, operation_id)
        if (
            operation is None
            or partition.status != "running"
            or AoiOperationService.manages_vector_layer(operation)
            or partition.provider_key not in {"grb", "official_vector"}
            or (details or {}).get("code") not in AoiOperationService.SPLITTABLE_FAILURE_CODES
        ):
            return False
        checkpoint = dict(partition.checkpoint_json or {})
        depth = int(checkpoint.get("split_depth", 0))
        if depth >= AoiOperationService.MAX_SPLIT_DEPTH:
            return False
        settings = get_settings()
        minimum = settings.grb_min_side_m if partition.provider_key == "grb" else settings.official_vector_min_side_m
        # Cut in the stored WGS84 geometry itself so the quadrants cover the
        # parent exactly; reprojected metric edges would leave slivers.
        geometry = to_shape(partition.geometry)
        west, south, east, north = geometry.bounds
        left, bottom, right, top = AoiOperationService._to_metric.transform_bounds(west, south, east, north)
        if min(right - left, top - bottom) / 2 < minimum:
            return False
        middle_x, middle_y = (west + east) / 2, (south + north) / 2
        cells = []
        for quadrant in (
            box(west, south, middle_x, middle_y),
            box(middle_x, south, east, middle_y),
            box(west, middle_y, middle_x, north),
            box(middle_x, middle_y, east, north),
        ):
            clipped = geometry.intersection(quadrant)
            polygons = [
                part for part in getattr(clipped, "geoms", [clipped])
                if isinstance(part, Polygon) and not part.is_empty and part.area > 0
            ]
            if polygons:
                cells.append(MultiPolygon(polygons))
        if len(cells) < 2:
            return False
        siblings = [
            row for row in db.query(AoiOperationPartition)
            .filter(AoiOperationPartition.operation_id == operation_id)
            .all()
            if row.operation_id == operation_id
        ]
        next_ordinal = max((row.ordinal for row in siblings), default=-1) + 1
        now = datetime.now(timezone.utc)
        child_keys = []
        for offset, cell in enumerate(cells):
            ordinal = next_ordinal + offset
            wgs84 = cell
            digest = sha256(wgs84.wkb).hexdigest()[:20]
            key = f"{partition.provider_key}:{partition.product_key}:{ordinal:05d}:{digest}"
            child_checkpoint = {"split_from": partition.partition_key, "split_depth": depth + 1}
            if "request_bbox_epsg4326" in checkpoint:
                child_checkpoint["request_bbox_epsg4326"] = AoiOperationService.vector_request_bounds(
                    wgs84, partition.provider_key
                )
            db.add(
                AoiOperationPartition(
                    id=uuid4(),
                    operation_id=operation_id,
                    partition_key=key,
                    provider_key=partition.provider_key,
                    product_key=partition.product_key,
                    ordinal=ordinal,
                    status="queued",
                    geometry=from_shape(wgs84, srid=4326),
                    checkpoint_json=child_checkpoint,
                    attempt_count=0,
                    max_attempts=partition.max_attempts,
                    created_at=now,
                )
            )
            child_keys.append(key)
        partition.status = "skipped"
        partition.error_message = None
        partition.result_json = {
            "split_into": child_keys,
            "split_reason": message,
            "details": details,
        }
        partition.finished_at = now
        partition.updated_at = now
        db.add(partition)
        db.commit()
        return True

    @staticmethod
    def _partition_row(db, project_id, operation_id, partition_id, *, managed: bool = False):
        operation = db.get(AoiOperation, operation_id)
        partition = db.get(AoiOperationPartition, partition_id)
        if (
            operation is None
            or operation.project_id != project_id
            or partition is None
            or partition.operation_id != operation_id
        ):
            raise AppError(
                code="AOI_PARTITION_NOT_FOUND",
                message="Gebiedsdeel niet gevonden.",
                status_code=404,
            )
        AoiOperationService._authorize_partition_mutation(operation, managed)
        return partition

    @staticmethod
    def manages_vector_layer(operation: AoiOperation) -> bool:
        return (operation.plan_json or {}).get("publish_vector_layer") is True

    @staticmethod
    def _authorize_partition_mutation(operation: AoiOperation, managed: bool) -> None:
        if AoiOperationService.manages_vector_layer(operation) and not managed:
            raise AppError(
                code="AOI_MANAGED_VECTOR_PARTITION",
                message="Managed vector partitions can only be updated by the AOI executor.",
                status_code=409,
            )
        if AoiOperationService.replays_acquisition(operation) and not managed:
            raise AppError(
                code="AOI_EXECUTOR_OWNS_PARTITION",
                message="Resumable acquisition partitions can only be updated by the AOI executor.",
                status_code=409,
            )

    @staticmethod
    def find_partition_output(
        db,
        project_id: UUID,
        *,
        source_name: str,
        request_hash: str,
        partition_identity: dict[str, str],
    ) -> Dataset | None:
        provenance = Dataset.provenance_metadata
        dataset = db.query(Dataset).filter(
            Dataset.project_id == project_id,
            provenance["aoi_operation_id"].as_string() == partition_identity["aoi_operation_id"],
            provenance["aoi_partition_key"].as_string() == partition_identity["aoi_partition_key"],
        ).one_or_none()
        if dataset is not None and (
            dataset.source_name != source_name
            or (dataset.provenance_metadata or {}).get("request_hash") != request_hash
            or dataset.status != "ready"
            or dataset.provenance_status != "complete"
            or not dataset.storage_path
            or not Path(dataset.storage_path).is_file()
        ):
            raise AppError(
                code="AOI_PARTITION_OUTPUT_UNAVAILABLE",
                message="The exact output of this vector partition is no longer consumable.",
                status_code=409,
            )
        return dataset

    @staticmethod
    def _refresh_parent(db, operation_id):
        operation = db.get(AoiOperation, operation_id)
        partitions = (
            db.query(AoiOperationPartition)
            .filter(AoiOperationPartition.operation_id == operation_id)
            .order_by(AoiOperationPartition.ordinal)
            .all()
        )
        statuses = [partition.status for partition in partitions]
        output_dataset_ids = []
        empty_partitions = []
        replayable = AoiOperationService.replays_acquisition(operation)
        for partition in partitions:
            if (
                replayable and partition.status == "success"
                and (partition.result_json or {}).get("verified_empty") is True
            ):
                empty_partitions.append(partition.result_json)
            output_id = (
                (partition.result_json or {}).get("output_dataset_id")
                if isinstance(partition.result_json, dict)
                else None
            )
            if output_id and str(output_id) not in output_dataset_ids:
                output_dataset_ids.append(str(output_id))
        managed = AoiOperationService.manages_vector_layer(operation)
        if managed and operation.status in {"success", "failed", "partial", "cancelled"}:
            return
        operation.result_json = {
            "partition_count": len(partitions),
            "completed_partition_count": sum(
                status in {"success", "skipped"} for status in statuses
            ),
            "failed_partition_count": statuses.count("failed"),
            "output_dataset_ids": output_dataset_ids,
            "merge_contract": "source_aware_spatial_union",
            "vector_deduplication": "source_feature_id_then_geometry",
            "raster_deduplication": "governed_mosaic_grid",
            "complete_coverage": not managed and bool(statuses)
            and all(status in {"success", "skipped"} for status in statuses),
            **({"verified_empty_partitions": empty_partitions} if replayable else {}),
        }
        now = datetime.now(timezone.utc)
        if statuses and all(status in {"success", "skipped"} for status in statuses):
            operation.status = "running" if managed else "success"
            operation.finished_at = None if managed else now
            operation.error_message = None
        elif "failed" in statuses and not any(
            status in {"queued", "running"} for status in statuses
        ):
            operation.status = (
                "partial"
                if any(status in {"success", "skipped"} for status in statuses)
                else "failed"
            )
            operation.finished_at = now
            operation.error_message = "One or more bounded source partitions failed; inspect partition evidence."
        db.add(operation)
        db.commit()
