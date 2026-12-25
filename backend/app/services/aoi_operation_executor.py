from __future__ import annotations

import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.core.errors import AppError
from app.models import AoiOperation, AoiOperationPartition, Dataset, Job
from app.schemas.bathymetry import (
    BathymetryProfileAcquireRequest,
    MdkBathymetryAcquireRequest,
)
from app.schemas.dhmv import DhmvAcquireRequest
from app.schemas.flood_hazard import FloodHazardAcquireRequest
from app.schemas.grb import GrbAcquireRequest
from app.schemas.job import JobCreate
from app.schemas.official_vector import OfficialVectorAcquireRequest
from app.schemas.operations import VectorSelectionBBox
from app.schemas.orthophoto import OrthophotoAcquireRequest
from app.schemas.spw_terrain import SpwTerrainAcquireRequest
from app.schemas.thematic_raster import ThematicRasterAcquireRequest
from app.services.aoi_operation_service import AoiOperationService
from app.services.bathymetry_profile_acquisition_service import (
    BathymetryProfileAcquisitionService,
)
from app.services.brussels_terrain_service import BrusselsTerrainService
from app.services.dhmv_acquisition_service import DhmvAcquisitionService
from app.services.flood_hazard_acquisition_service import FloodHazardAcquisitionService
from app.services.grb_acquisition_service import GrbAcquisitionService
from app.services.job_service import JobService
from app.services.mdk_bathymetry_acquisition_service import (
    MdkBathymetryAcquisitionService,
)
from app.services.official_vector_acquisition_service import (
    OfficialVectorAcquisitionService,
)
from app.services.orthophoto_acquisition_service import OrthophotoAcquisitionService
from app.services.spw_terrain_service import SpwTerrainService
from app.services.thematic_raster_acquisition_service import (
    ThematicRasterAcquisitionService,
)
from app.services.walous_land_cover_service import WalousLandCoverService
from app.services.flanders_land_cover_service import FlandersLandCoverService
from geoalchemy2.shape import to_shape
from sqlalchemy import text as sql_text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.orm import Session

logger = logging.getLogger("geointel.aoi_executor")


class AoiOperationExecutor:
    """Execute one bounded partition through an existing governed provider."""

    @staticmethod
    def execute_next(
        db, project_id: UUID, operation_id: UUID, *, respect_retry_delay: bool = False
    ) -> dict:
        operation = db.get(AoiOperation, operation_id)
        if operation is not None and operation.project_id == project_id and (
            AoiOperationService.manages_vector_layer(operation) or AoiOperationService.replays_acquisition(operation)
        ):
            return AoiOperationExecutor._execute_locked(
                db, project_id, operation_id, respect_retry_delay=respect_retry_delay
            )
        return AoiOperationExecutor._execute_unmanaged(
            db, project_id, operation_id, respect_retry_delay=respect_retry_delay
        )

    @staticmethod
    def _execute_unmanaged(
        db, project_id: UUID, operation_id: UUID, *, respect_retry_delay: bool = False
    ) -> dict:
        partition = AoiOperationService.claim_next(
            db, project_id, operation_id, respect_retry_delay=respect_retry_delay
        )
        if partition is None:
            AoiOperationService._refresh_parent(db, operation_id)
            return AoiOperationService.read(db, project_id, operation_id)
        operation = db.get(AoiOperation, operation_id)
        child = JobService.create_job(
            db,
            JobCreate(
                job_type=f"aoi.{operation.operation_type}.partition",
                project_id=project_id,
                parameters_json={
                    "aoi_operation_id": str(operation_id),
                    "partition_id": str(partition.id),
                    "partition_key": partition.partition_key,
                    "provider_key": partition.provider_key,
                    "product_key": partition.product_key,
                },
            ),
        )
        partition = db.get(AoiOperationPartition, partition.id)
        partition.child_job_id = child.id
        db.add(partition)
        db.commit()
        JobService.mark_running(db, child.id)
        try:
            result = AoiOperationExecutor._dispatch(
                db, project_id, operation, partition
            )
            output_id = (
                result.get("output_dataset_id") if isinstance(result, dict) else None
            )
            JobService.mark_success(
                db,
                child.id,
                result=result,
                output_dataset_id=UUID(str(output_id)) if output_id else None,
            )
            return AoiOperationService.complete(
                db, project_id, operation_id, partition.id, result
            )
        except AppError as exc:
            JobService.mark_failed(
                db, child.id, exc.message, {"code": exc.code, "details": exc.details}
            )
            return AoiOperationService.fail(
                db,
                project_id,
                operation_id,
                partition.id,
                exc.message,
                AoiOperationExecutor._retryable(exc),
                {"code": exc.code, "details": exc.details},
            )
        except Exception:
            try:
                db.rollback()
                JobService.mark_failed(
                    db,
                    child.id,
                    "Unexpected partition execution error",
                    {"code": "AOI_PARTITION_INTERNAL_ERROR"},
                )
            finally:
                AoiOperationService.fail(
                    db,
                    project_id,
                    operation_id,
                    partition.id,
                    "Unexpected partition execution error",
                    True,
                    {"code": "AOI_PARTITION_INTERNAL_ERROR"},
                )
            raise

    @staticmethod
    def _execute_locked(
        db, project_id: UUID, operation_id: UUID, *, respect_retry_delay: bool = False
    ) -> dict:
        key = {"operation_id": f"geointel:aoi-vector:{operation_id}"}
        engine = db.get_bind()
        # The API and worker only read before calling this method. Release
        # their first checkout before acquiring the lock connection.
        db.rollback()
        with engine.connect() as connection:
            acquired = connection.execute(
                sql_text("SELECT pg_try_advisory_lock(hashtextextended(:operation_id, 0))"), key
            ).scalar_one()
            try:
                connection.commit()
                if acquired:
                    # Keep writes on the connection that owns the lock.
                    with Session(bind=connection, autoflush=False) as managed_db:
                        return AoiOperationExecutor._execute_managed(
                            managed_db, project_id, operation_id, respect_retry_delay=respect_retry_delay
                        )
            finally:
                if acquired and not connection.invalidated:
                    try:
                        if connection.in_transaction():
                            connection.rollback()
                        connection.execute(
                            sql_text("SELECT pg_advisory_unlock(hashtextextended(:operation_id, 0))"), key
                        )
                        connection.commit()
                    except SQLAlchemyError:
                        # A pooled connection must never retain a session lock.
                        connection.invalidate()
        return AoiOperationService.read(db, project_id, operation_id)

    @staticmethod
    def _execute_managed(
        db, project_id: UUID, operation_id: UUID, *, respect_retry_delay: bool = False
    ) -> dict:
        operation = db.get(AoiOperation, operation_id)
        if operation is None or operation.project_id != project_id:
            return AoiOperationService.read(db, project_id, operation_id)
        if operation.status not in {"queued", "running"}:
            return AoiOperationService.read(db, project_id, operation_id)

        publishes_vector = AoiOperationService.manages_vector_layer(operation)
        try:
            if publishes_vector:
                AoiOperationService.validate_managed_vector_scope(db, operation)
            else:
                AoiOperationService.validate_acquisition_scope(db, operation)
        except AppError as error:
            return AoiOperationExecutor._publication_failed(db, operation, error)

        partition = AoiOperationService.claim_next(
            db, project_id, operation_id, managed=True, respect_retry_delay=respect_retry_delay
        )
        if partition is None:
            # Recover a crash between the last partition commit and the parent update.
            AoiOperationService._refresh_parent(db, operation_id)
            progress = AoiOperationService.read(db, project_id, operation_id)
        else:
            progress = AoiOperationExecutor._execute_managed_partition(db, operation, partition)

        counts = progress["partition_counts"]
        if (
            publishes_vector
            and progress["status"] == "running"
            and counts.get("success", 0) > 0
            and counts["success"] == len(progress["partitions"])
        ):
            return AoiOperationExecutor._publish_vector_layer(db, operation)
        return progress

    @staticmethod
    def _execute_managed_partition(db, operation, partition) -> dict:
        project_id = operation.project_id
        operation_id = operation.id
        partition_id = partition.id
        child = db.get(Job, partition.child_job_id) if partition.child_job_id else None
        if child is None or child.status == "failed":
            child = Job(
                id=uuid4(),
                job_type=f"aoi.{operation.operation_type}.partition",
                status="running",
                project_id=project_id,
                parameters_json={
                    "aoi_operation_id": str(operation_id),
                    "partition_id": str(partition_id),
                    "partition_key": partition.partition_key,
                    "provider_key": partition.provider_key,
                    "product_key": partition.product_key,
                },
                started_at=datetime.now(UTC),
            )
            db.add(child)
            db.flush()
            partition.child_job_id = child.id
            db.add(partition)
            db.commit()

        try:
            result = AoiOperationExecutor._dispatch(db, project_id, operation, partition)
            if AoiOperationService.manages_vector_layer(operation) or AoiOperationService.binds_acquisition_vector_tiles(operation):
                result = AoiOperationExecutor._managed_result(db, operation, partition, result)
            if AoiOperationService.replays_acquisition(operation):
                result = AoiOperationExecutor._acquisition_result(db, operation, partition, result)
        except Exception as error:
            if AoiOperationExecutor._connection_lost(db, error):
                raise
            db.rollback()
            if isinstance(error, AppError):
                failure = error
                retryable = AoiOperationExecutor._retryable(error)
            else:
                logger.exception(
                    "%s partition failed operation_id=%s partition_id=%s",
                    "Managed vector" if AoiOperationService.manages_vector_layer(operation) else "AOI acquisition",
                    operation_id,
                    partition_id,
                )
                failure = AppError(
                    code="AOI_PARTITION_INTERNAL_ERROR",
                    message="Unexpected AOI partition error.",
                    status_code=500,
                )
                # A replayed acquisition retries within its attempt budget, as
                # an unmanaged partition does; a strict vector layer stops.
                retryable = not AoiOperationService.manages_vector_layer(operation)
            details = {"code": failure.code, "details": failure.details}
            child.status = "failed"
            child.finished_at = datetime.now(UTC)
            child.result_json = details
            child.error_message = failure.message
            db.add(child)
            return AoiOperationService.fail(
                db, project_id, operation_id, partition_id, failure.message,
                retryable, details, managed=True,
            )

        child.status = "success"
        child.finished_at = datetime.now(UTC)
        child.result_json = result
        child.error_message = None
        output_id = result.get("output_dataset_id")
        child.output_dataset_id = UUID(output_id) if output_id else None
        db.add(child)
        # Job evidence and the partition result commit atomically. For an
        # empty provider result the receipt is the successful output.
        return AoiOperationService.complete(
            db, project_id, operation_id, partition_id, result, managed=True,
        )

    @staticmethod
    def _partition_identity(operation, partition) -> dict[str, str]:
        if AoiOperationService.manages_vector_layer(operation):
            scope_fields = AoiOperationService.managed_scope_fields(operation)
        else:
            evidence = operation.plan_json["acquisition_coverage_scope"]
            scope_fields = {
                "aoi_vector_coverage_zone": evidence["coverage_zone"],
                "aoi_vector_scope_sha256": evidence["scope_geometry_sha256"],
            }
        return {
            "aoi_operation_id": str(operation.id),
            "aoi_partition_key": partition.partition_key,
            **scope_fields,
        }

    @staticmethod
    def _acquisition_result(db, operation, partition, result: dict) -> dict:
        output_id = result.get("output_dataset_id")
        if output_id:
            dataset = db.get(Dataset, UUID(str(output_id)))
            if (
                dataset is not None
                and dataset.project_id == operation.project_id
                and dataset.area_id == operation.area_id
                and dataset.status == "ready"
            ):
                return {**result, "output_dataset_id": str(dataset.id)}
        hashes = result.get("response_sha256")
        evidence = result.get("evidence_kind") or result.get("empty_evidence_kind")
        if (
            not output_id
            and (result.get("empty") is True or result.get("verified_empty") is True)
            and type(result.get("candidate_feature_count")) is int
            and (
                (
                    result["candidate_feature_count"] == 0
                    and evidence in {
                        "arcgis_object_ids", "arcgis_count", "wfs_hits", "wfs_matched_count",
                        "ogc_feature_pages", "gpkg_spatial_index", "grb_stock_tiles", "source_stock_tiles",
                    }
                )
                # Every returned candidate was a valid geometry outside the
                # exact selection: proof of zero with candidates.
                or (result["candidate_feature_count"] >= 0 and evidence == "candidates_outside_selection")
            )
            and isinstance(hashes, list)
            and bool(hashes)
            and all(
                isinstance(item, str) and len(item) == 64 and not set(item).difference("0123456789abcdef")
                for item in hashes
            )
        ):
            effective = to_shape(partition.geometry).intersection(to_shape(operation.geometry))
            return {
                **result,
                "verified_empty": True,
                "feature_count": 0,
                "evidence_kind": evidence,
                "partition_key": partition.partition_key,
                "product_key": partition.product_key,
                "area_id": str(operation.area_id) if operation.area_id else None,
                "scope_bbox_epsg4326": list(effective.bounds),
            }
        raise AppError(
            code="AOI_ACQUISITION_OUTPUT_UNAVAILABLE",
            message="The source returned neither a usable dataset nor a verified empty selection for this partition.",
            status_code=409,
        )

    @staticmethod
    def _managed_result(db, operation, partition, result: dict) -> dict:
        identity = AoiOperationExecutor._partition_identity(operation, partition)
        if result.get("empty") is True and all(result.get(key) == value for key, value in identity.items()):
            return result

        try:
            dataset_id = UUID(str(result.get("output_dataset_id")))
        except (TypeError, ValueError):
            dataset_id = None
        dataset = db.get(Dataset, dataset_id) if dataset_id else None
        provenance = (dataset.provenance_metadata or {}) if dataset is not None else {}
        if (
            dataset is None
            or dataset.project_id != operation.project_id
            or dataset.area_id != operation.area_id
            or dataset.status != "ready"
            or dataset.provenance_status != "complete"
            or not dataset.checksum_sha256
            or not provenance.get("request_hash")
            or any(provenance.get(key) != value for key, value in identity.items())
        ):
            raise AppError(
                code="AOI_PARTITION_OUTPUT_UNAVAILABLE",
                message="The vector provider did not persist a usable output for this exact partition.",
                status_code=409,
            )
        return {
            **result,
            **identity,
            "output_dataset_id": str(dataset.id),
            "output_checksum_sha256": dataset.checksum_sha256,
            "request_hash": provenance["request_hash"],
        }

    @staticmethod
    def _publish_vector_layer(db, operation) -> dict:
        from app.services.aoi_vector_layer_service import AoiVectorLayerService

        try:
            publication = AoiVectorLayerService.publish(db, operation)
        except Exception as error:
            if AoiOperationExecutor._connection_lost(db, error):
                raise
            db.rollback()
            if isinstance(error, AppError):
                failure = error
            else:
                logger.exception("Managed vector publication failed operation_id=%s", operation.id)
                failure = AppError(
                    code="AOI_VECTOR_PUBLICATION_INTERNAL_ERROR",
                    message="Unexpected vector layer publication error.",
                    status_code=500,
                )
            return AoiOperationExecutor._publication_failed(db, operation, failure)

        operation.status = "success"
        operation.finished_at = datetime.now(UTC)
        operation.error_message = None
        operation.result_json = {
            **(operation.result_json or {}),
            **publication,
            "complete_coverage": True,
        }
        db.add(operation)
        db.commit()
        return AoiOperationService.read(db, operation.project_id, operation.id)

    @staticmethod
    def _publication_failed(db, operation, error: AppError) -> dict:
        finished_at = datetime.now(UTC)
        details = {"code": error.code, "details": error.details}
        result = {**(operation.result_json or {}), "complete_coverage": False}
        if AoiOperationService.replays_acquisition(operation):
            partitions = db.query(AoiOperationPartition).filter(
                AoiOperationPartition.operation_id == operation.id,
                AoiOperationPartition.status.in_(("queued", "running")),
            ).all()
            for partition in partitions:
                partition.status = "failed"
                partition.finished_at = finished_at
                partition.error_message = error.message
                partition.result_json = details
                db.add(partition)
                child = db.get(Job, partition.child_job_id) if partition.child_job_id else None
                if child is not None and child.status == "running":
                    child.status = "failed"
                    child.finished_at = finished_at
                    child.error_message = error.message
                    child.result_json = details
                    db.add(child)
            result["failed_partition_count"] = result.get("failed_partition_count", 0) + len(partitions)
            result["acquisition_error"] = details
        else:
            result["publication_error"] = details
        operation.status = "failed"
        operation.finished_at = finished_at
        operation.error_message = error.message
        operation.result_json = result
        db.add(operation)
        db.commit()
        return AoiOperationService.read(db, operation.project_id, operation.id)

    @staticmethod
    def _dispatch(
        db, project_id: UUID, operation: AoiOperation, partition: AoiOperationPartition
    ) -> dict:
        managed_args = {}
        if AoiOperationService.manages_vector_layer(operation):
            min_x, min_y, max_x, max_y = partition.checkpoint_json["request_bbox_epsg4326"]
            managed_args["aoi_partition_identity"] = AoiOperationExecutor._partition_identity(operation, partition)
            if AoiOperationService.managed_scope_evidence(operation):
                managed_args["aoi_scope_geometry"] = AoiOperationService.validate_managed_vector_scope(
                    db, operation, lock=True
                )
        elif AoiOperationService.binds_acquisition_vector_tiles(operation):
            min_x, min_y, max_x, max_y = partition.checkpoint_json["request_bbox_epsg4326"]
            managed_args["aoi_partition_identity"] = AoiOperationExecutor._partition_identity(operation, partition)
            managed_args["aoi_scope_geometry"] = to_shape(partition.geometry).intersection(to_shape(operation.geometry))
        elif AoiOperationService.replays_acquisition(operation) and (
            (partition.checkpoint_json or {}).get("request_bbox_epsg4326")
        ):
            min_x, min_y, max_x, max_y = partition.checkpoint_json["request_bbox_epsg4326"]
        else:
            min_x, min_y, max_x, max_y = to_shape(partition.geometry).bounds
        bbox = VectorSelectionBBox(
            min_x=min_x, min_y=min_y, max_x=max_x, max_y=max_y, crs="EPSG:4326"
        )
        force_refresh = bool(
            (operation.request_json or {})
            .get("parameters_json", {})
            .get("force_refresh", False)
        )
        if partition.provider_key == "grb":
            return GrbAcquisitionService.acquire(
                db,
                project_id,
                GrbAcquireRequest(
                    bbox=bbox,
                    area_id=operation.area_id,
                    product_key=partition.product_key,
                    force_refresh=force_refresh,
                ),
                **managed_args,
            )
        if partition.provider_key == "orthophoto":
            return OrthophotoAcquisitionService.acquire(
                db,
                project_id,
                OrthophotoAcquireRequest(
                    bbox=bbox,
                    area_id=operation.area_id,
                    product_key=partition.product_key,
                    force_refresh=force_refresh,
                ),
            )
        if partition.provider_key == "dhmv":
            return DhmvAcquisitionService.acquire(
                db,
                project_id,
                DhmvAcquireRequest(
                    bbox=bbox,
                    area_id=operation.area_id,
                    product_key=partition.product_key,
                    force_refresh=force_refresh,
                ),
            )
        if partition.provider_key == "spw_terrain":
            return SpwTerrainService.acquire(
                db,
                project_id,
                SpwTerrainAcquireRequest(
                    bbox=bbox,
                    area_id=operation.area_id,
                    product_key=partition.product_key,
                    force_refresh=force_refresh,
                ),
            )
        if partition.provider_key == "brussels_terrain":
            return BrusselsTerrainService.acquire(
                db,
                project_id,
                SpwTerrainAcquireRequest(
                    bbox=bbox,
                    area_id=operation.area_id,
                    product_key=partition.product_key,
                    force_refresh=force_refresh,
                ),
            )
        if partition.provider_key == "official_vector":
            return OfficialVectorAcquisitionService.acquire(
                db,
                project_id,
                OfficialVectorAcquireRequest(
                    bbox=bbox,
                    area_id=operation.area_id,
                    product_key=partition.product_key,
                    force_refresh=force_refresh,
                ),
                **managed_args,
            )
        if partition.provider_key == "flood_hazard":
            return FloodHazardAcquisitionService.acquire(
                db,
                project_id,
                FloodHazardAcquireRequest(
                    bbox=bbox,
                    area_id=operation.area_id,
                    product_key=partition.product_key,
                    force_refresh=force_refresh,
                ),
            )
        if partition.provider_key == "thematic_raster":
            return ThematicRasterAcquisitionService.acquire(
                db,
                project_id,
                ThematicRasterAcquireRequest(
                    bbox=bbox,
                    area_id=operation.area_id,
                    product_key=partition.product_key,
                    force_refresh=force_refresh,
                ),
            )
        if partition.provider_key == "walous":
            return WalousLandCoverService.acquire(
                db,
                project_id,
                ThematicRasterAcquireRequest(
                    bbox=bbox,
                    area_id=operation.area_id,
                    product_key=partition.product_key,
                    force_refresh=force_refresh,
                ),
            )
        if partition.provider_key == "flanders_land_cover":
            return FlandersLandCoverService.acquire(
                db,
                project_id,
                ThematicRasterAcquireRequest(
                    bbox=bbox,
                    area_id=operation.area_id,
                    product_key=partition.product_key,
                    force_refresh=force_refresh,
                ),
            )
        if partition.provider_key == "bathymetry_profiles":
            return BathymetryProfileAcquisitionService.acquire(
                db,
                project_id,
                BathymetryProfileAcquireRequest(
                    bbox=bbox, area_id=operation.area_id, force_refresh=force_refresh
                ),
            )
        if partition.provider_key == "mdk_bathymetry":
            return MdkBathymetryAcquisitionService.acquire(
                db,
                project_id,
                MdkBathymetryAcquireRequest(
                    bbox=bbox, area_id=operation.area_id, force_refresh=force_refresh
                ),
            )
        raise AppError(
            code="AOI_PROVIDER_UNSUPPORTED",
            message="No governed AOI executor is registered for this provider",
            details={"provider_key": partition.provider_key},
            status_code=422,
        )

    @staticmethod
    def _connection_lost(db, error: Exception) -> bool:
        return db.get_bind().invalidated or (
            isinstance(error, DBAPIError) and error.connection_invalidated
        )

    @staticmethod
    def _retryable(error: AppError) -> bool:
        return error.status_code >= 500 or error.code.endswith(
            ("TIMEOUT", "UNAVAILABLE", "TLS_ERROR")
        )
