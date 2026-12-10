from __future__ import annotations

import hashlib
import json
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from geoalchemy2.shape import to_shape
from pyproj import Transformer
from shapely import get_dimensions, union_all
from shapely.errors import GEOSException
from shapely.geometry import box, mapping
from shapely.ops import transform

from app.core.errors import AppError
from app.models import AoiOperation, AoiOperationPartition, Dataset, Job, VectorFeature
from app.services.aoi_operation_service import AoiOperationService
from app.services.dataset_consumption_gate_service import DatasetConsumptionGate
from app.services.dataset_service import DatasetService


class AoiVectorLayerService:
    """Materialize one validated vector layer from a complete AOI acquisition."""

    _BATCH_SIZE = 1000
    _MAX_FEATURES = 1_000_000
    _MAX_ARTIFACT_BYTES = 1_500_000_000
    _TRANSFORMER = Transformer.from_crs("EPSG:4326", "EPSG:31370", always_xy=True)
    _METRIC_SHARES = (
        ("natura2000_area_ha", "natura2000_share_percent"),
        ("regional_biotope_area_ha", "regional_biotope_share_percent"),
        ("uncertain_habitat_area_ha", "uncertain_habitat_share_percent"),
    )

    @staticmethod
    def _fail(code: str, message: str) -> AppError:
        return AppError(code=f"AOI_VECTOR_{code}", message=message, status_code=409)

    @staticmethod
    def _hash(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    @staticmethod
    def _checksum(value) -> bool:
        return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)

    @staticmethod
    def _json(value) -> bytes:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()

    @staticmethod
    def _shape(value):
        return value if hasattr(value, "__geo_interface__") else to_shape(value)

    @classmethod
    def _dimension_parts(cls, geometry, dimension):
        if geometry.is_empty or get_dimensions(geometry) < dimension:
            return []
        if geometry.geom_type == "GeometryCollection":
            return [part for child in geometry.geoms for part in cls._dimension_parts(child, dimension)]
        return [geometry] if get_dimensions(geometry) == dimension else []

    @classmethod
    def _merge_feature(cls, identity, rows, area, tile_geometry):
        if not identity or not identity.strip():
            raise cls._fail("MISSING_SOURCE_ID", "A partition feature has no stable source identity.")
        pieces = []
        dimension = None
        properties = None
        wholly_retained = False
        for row in rows:
            geometry = cls._shape(row.geometry)
            row_dimension = get_dimensions(geometry)
            if dimension is not None and row_dimension != dimension:
                raise cls._fail("IDENTITY_CONFLICT", "One source identity has incompatible geometry dimensions.")
            dimension = row_dimension
            if not geometry.is_valid or geometry.is_empty:
                raise cls._fail("GEOMETRY_INVALID", "A retained partition geometry is invalid or empty.")
            if properties is None:
                properties = dict(row.properties_json or {})
            wholly_retained |= (row.properties_json or {}).get("geometry_clipped_to_selection") is False
            tile = tile_geometry[row.dataset_id]
            clipped = geometry if tile.covers(geometry) else geometry.intersection(tile)
            pieces.extend(cls._dimension_parts(clipped, dimension))
        if not pieces:
            return None
        combined = union_all(pieces)
        if not area.covers(combined):
            combined = union_all(cls._dimension_parts(combined.intersection(area), dimension))
        if combined.is_empty:
            return None
        if not combined.is_valid:
            raise cls._fail("GEOMETRY_INVALID", "The merged feature geometry is invalid.")
        properties["coverage_scope"] = "aoi"
        properties["geometry_clipped_to_selection"] = not wholly_retained
        if "clipped_area_ha" in properties or "clipped_length_km" in properties:
            metric = transform(cls._TRANSFORMER.transform, combined)
            if "clipped_area_ha" in properties:
                area_ha = metric.area / 10_000
                properties["clipped_area_ha"] = round(area_ha, 8)
                for field, share in cls._METRIC_SHARES:
                    if field in properties:
                        properties[field] = round(area_ha * float(properties[share]) / 100, 8)
            if "clipped_length_km" in properties:
                properties["clipped_length_km"] = round(metric.length / 1000, 8)
        return {"type": "Feature", "id": identity, "geometry": mapping(combined), "properties": properties}, combined.bounds

    @classmethod
    def _tile_dataset(cls, db, operation, part, result, scope_binding):
        try:
            dataset_id = UUID(result["output_dataset_id"])
        except (KeyError, TypeError, ValueError) as exc:
            raise cls._fail("EVIDENCE_INVALID", "A successful partition has no valid output dataset.") from exc
        dataset = db.get(Dataset, dataset_id)
        if (
            dataset is None
            or dataset.project_id != operation.project_id
            or dataset.area_id != operation.area_id
            or dataset.status != "ready"
            or dataset.dataset_type != "vector"
            or dataset.dataset_role != "reference"
            or dataset.crs != "EPSG:4326"
            or not cls._checksum(dataset.checksum_sha256)
            or dataset.checksum_sha256 != result.get("output_checksum_sha256")
        ):
            raise cls._fail("EVIDENCE_INVALID", "A partition dataset does not match its acquisition receipt.")
        source = dataset.source_metadata or {}
        provenance = dataset.provenance_metadata or {}
        if (
            source.get("aoi_vector_partition") is not True
            or source.get("identity_stable") is not True
            or source.get("product_key") != part.product_key
            or provenance.get("request_hash") != result["request_hash"]
            or any(
                metadata.get("aoi_operation_id") != str(operation.id)
                or metadata.get("aoi_partition_key") != part.partition_key
                or any(metadata.get(key) != value for key, value in scope_binding.items())
                for metadata in (source, provenance)
            )
        ):
            raise cls._fail("EVIDENCE_INVALID", "Partition metadata does not bind the requested tile.")
        DatasetConsumptionGate.assert_eligible(dataset, purpose="derived_processing")
        try:
            retained = DatasetService._calculate_file_checksum_sha256(dataset.storage_path)
        except (OSError, TypeError) as exc:
            raise cls._fail("ARTIFACT_UNAVAILABLE", "A retained partition artifact is unavailable.") from exc
        if retained != dataset.checksum_sha256:
            raise cls._fail("CHECKSUM_MISMATCH", "A retained partition artifact failed its SHA-256 check.")
        return dataset

    @classmethod
    def _manifest(cls, db, operation, parts):
        entries = []
        datasets = {}
        tiles = {}
        edition = None
        footprints = []
        scope_binding = AoiOperationService.managed_scope_fields(operation)
        timing = (
            {"source_version_basis": "configured_adapter_reference", "observed_at_basis": "acquisition_timestamp"}
            if scope_binding.get("aoi_vector_coverage_zone") == "wallonia"
            else {}
        )
        for ordinal, part in enumerate(parts):
            result = part.result_json or {}
            job = db.get(Job, part.child_job_id) if part.child_job_id else None
            if (
                part.ordinal != ordinal
                or part.status != "success"
                or part.provider_key != operation.request_json["provider_key"]
                or part.product_key != operation.request_json["product_key"]
                or result.get("aoi_operation_id") != str(operation.id)
                or result.get("aoi_partition_key") != part.partition_key
                or any(result.get(key) != value for key, value in scope_binding.items())
                or not cls._checksum(result.get("request_hash"))
                or job is None
                or job.project_id != operation.project_id
                or job.status != "success"
                or job.result_json != result
            ):
                raise cls._fail("EVIDENCE_INCOMPLETE", "Every planned partition must have a matching successful receipt.")
            tile = cls._shape(part.geometry)
            if not tile.is_valid or tile.is_empty:
                raise cls._fail("GEOMETRY_INVALID", "A planned partition geometry is invalid or empty.")
            geometry_digest = cls._hash(tile.wkb)
            if not part.partition_key.endswith(f":{geometry_digest[:20]}"):
                raise cls._fail("COVERAGE_INVALID", "The retained tile geometry differs from the planned tile.")
            entry = {
                "partition_key": part.partition_key,
                "geometry_sha256": geometry_digest,
                "request_sha256": result["request_hash"],
            }
            if result.get("empty") is True:
                checksums = result.get("response_sha256")
                if isinstance(checksums, dict):
                    checksums = list(checksums.values())
                if isinstance(checksums, str):
                    checksums = [checksums]
                if (
                    job.output_dataset_id is not None
                    or not isinstance(checksums, list)
                    or not checksums
                    or not all(cls._checksum(value) for value in checksums)
                ):
                    raise cls._fail("EVIDENCE_INVALID", "An empty partition lacks checksummed provider evidence.")
                candidate_edition = result.get("source_name"), result.get("source_version")
                version_evidence = result
                bounds = result.get("bbox_epsg4326")
                entry.update(empty=True, response_sha256=result["response_sha256"])
            else:
                dataset = cls._tile_dataset(db, operation, part, result, scope_binding)
                if job.output_dataset_id != dataset.id or dataset.id in datasets:
                    raise cls._fail("EVIDENCE_INVALID", "Partition output datasets must be distinct and linked to their jobs.")
                datasets[dataset.id] = dataset
                candidate_edition = dataset.source_name, dataset.source_version
                version_evidence = dataset.source_metadata
                bounds = dataset.source_metadata.get("bbox_epsg4326")
                entry.update(
                    dataset_id=str(dataset.id),
                    checksum_sha256=dataset.checksum_sha256,
                    source_snapshot_id=str(dataset.source_snapshot_id),
                )
            if any(version_evidence.get(key) != value for key, value in timing.items()):
                raise cls._fail("EVIDENCE_INVALID", "PICC receipts must distinguish adapter version and acquisition time.")
            if not isinstance(bounds, list) or len(bounds) != 4:
                raise cls._fail("COVERAGE_INVALID", "Provider receipt has no valid request bounds.")
            if scope_binding and bounds != list((part.checkpoint_json or {}).get("request_bbox_epsg4326", ())):
                raise cls._fail("COVERAGE_INVALID", "The scoped receipt differs from its planned request bounds.")
            footprint = box(*bounds)
            if not footprint.covers(tile):
                raise cls._fail("COVERAGE_INVALID", "The provider request does not cover the planned partition.")
            footprints.append(footprint)
            entry["request_bbox_epsg4326"] = bounds
            if result.get("empty") is not True:
                tiles[dataset.id] = footprint
            if not all(candidate_edition) or (edition is not None and candidate_edition != edition):
                raise cls._fail("MIXED_EDITION", "The partition set contains different source identities or editions.")
            edition = candidate_edition
            entries.append(entry)
        if not datasets:
            raise cls._fail("EMPTY_LAYER", "The provider returned no features for the complete area.")
        # Metric grid edges become curved under reprojection. WGS84
        # request envelopes cover those edges without cutting away slivers
        # along a saved boundary whose vertices have different spacing.
        uncovered = cls._shape(operation.geometry).difference(union_all(footprints))
        if not uncovered.is_empty and transform(cls._TRANSFORMER.transform, uncovered).area > 0.01:
            raise cls._fail("COVERAGE_INVALID", "The actual provider requests leave a gap in the saved area.")
        scope_evidence = AoiOperationService.managed_scope_evidence(operation)
        manifest = {
            "schema": "geointel.aoi-vector-layer@1",
            "operation_id": str(operation.id),
            "area_id": str(operation.area_id),
            "area_geometry_sha256": (
                scope_evidence["area_geometry_sha256"]
                if scope_evidence else cls._hash(cls._shape(operation.geometry).wkb)
            ),
            **({"vector_coverage_scope": scope_evidence, **scope_binding} if scope_evidence else {}),
            "provider_key": operation.request_json["provider_key"],
            "product_key": operation.request_json["product_key"],
            "source_name": edition[0],
            "source_version": edition[1],
            **timing,
            "partitions": entries,
        }
        return manifest, datasets, tiles

    @classmethod
    def _write_layer(cls, db, directory, area, tiles, manifest_sha256):
        path = directory / "layer.geojson"
        rows = (
            db.query(VectorFeature.source_feature_id, VectorFeature.dataset_id, VectorFeature.geometry, VectorFeature.properties_json)
            .filter(VectorFeature.dataset_id.in_(tiles))
            .order_by(VectorFeature.source_feature_id, VectorFeature.dataset_id, VectorFeature.id)
            .yield_per(cls._BATCH_SIZE)
        )
        header = {
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
            "geointel_partition_manifest_sha256": manifest_sha256,
            "geointel_aoi_vector_layer_version": "1.0.0",
        }
        count = 0
        batch = []
        paths = []
        geometry_types = set()
        bounds = None

        def write_batch():
            partition_path = directory / f"chunk-{len(paths)}.geojson"
            partition_path.write_bytes(cls._json({"type": "FeatureCollection", "features": batch}))
            paths.append(partition_path)
            batch.clear()

        with path.open("wb") as artifact:
            artifact.write(cls._json(header)[:-1] + b',"features":[')
            try:
                for identity, group in groupby(rows, key=lambda row: row.source_feature_id):
                    merged = cls._merge_feature(identity, group, area, tiles)
                    if merged is None:
                        continue
                    feature, (min_x, min_y, max_x, max_y) = merged
                    bounds = (min_x, min_y, max_x, max_y) if bounds is None else (
                        min(bounds[0], min_x), min(bounds[1], min_y),
                        max(bounds[2], max_x), max(bounds[3], max_y),
                    )
                    if count:
                        artifact.write(b",")
                    artifact.write(cls._json(feature))
                    count += 1
                    if count > cls._MAX_FEATURES or artifact.tell() > cls._MAX_ARTIFACT_BYTES:
                        raise cls._fail("LAYER_LIMIT", "The complete AOI layer exceeds the regional materialization budget.")
                    geometry_types.add(feature["geometry"]["type"])
                    batch.append(feature)
                    if len(batch) == cls._BATCH_SIZE:
                        write_batch()
            except (GEOSException, ValueError) as exc:
                raise cls._fail("GEOMETRY_INVALID", "Could not reconstruct an AOI source feature.") from exc
            artifact.write(b"]}")
        if batch:
            write_batch()
        if not count:
            raise cls._fail("EMPTY_LAYER", "There are no vector features inside the complete AOI.")
        return path, paths, count, sorted(geometry_types), bounds

    @classmethod
    def publish(cls, db, operation: AoiOperation) -> dict[str, str]:
        geometry = AoiOperationService.validate_managed_vector_scope(db, operation, lock=True)
        scope_binding = AoiOperationService.managed_scope_fields(operation)
        if not scope_binding:
            AoiOperationService.validate_vector_coverage(db, geometry)
        parts = (
            db.query(AoiOperationPartition)
            .filter(AoiOperationPartition.operation_id == operation.id)
            .order_by(AoiOperationPartition.ordinal)
            .all()
        )
        if not parts or len(parts) != operation.plan_json["partition_count"]:
            raise cls._fail("EVIDENCE_INCOMPLETE", "The persisted partition set does not match the operation plan.")
        manifest, datasets, tiles = cls._manifest(db, operation, parts)
        digest = cls._hash(cls._json(manifest))
        representative = next(iter(datasets.values()))
        contract_identity = (representative.source_registry_id, representative.reference_layer_name)
        if any((row.source_registry_id, row.reference_layer_name) != contract_identity for row in datasets.values()):
            raise cls._fail("MIXED_EDITION", "The tiles do not share a common source registry and layer.")
        observed_times = [row.observed_at for row in datasets.values() if row.observed_at is not None]
        if len(observed_times) != len(datasets):
            raise cls._fail("EVIDENCE_INCOMPLETE", "A source tile has no observation time.")
        observed_at = max(observed_times)
        source = dict(representative.source_metadata)
        for key in (
            "aoi_vector_partition", "aoi_partition_key", "bbox_epsg31370",
            "collection_feature_counts", "source_artifact",
        ):
            source.pop(key, None)
        source.update(
            aoi_vector_layer_complete=True,
            partition_manifest_sha256=digest,
            coverage_scope="aoi",
            coverage_zones=[scope_binding.get("aoi_vector_coverage_zone", "flanders")],
            geometry_clipped_to_area=not scope_binding,
            geometry_clipped_to_selection=True,
            bbox_epsg4326=list(geometry.bounds),
            **scope_binding,
        )
        with TemporaryDirectory(prefix="geointel-aoi-vector-") as work:
            artifact, paths, feature_count, geometry_types, bounds = cls._write_layer(
                db, Path(work), geometry, tiles, digest,
            )
            min_x, min_y, max_x, max_y = bounds
            source["feature_count"] = feature_count
            merged = DatasetService.import_partitioned_vector_artifact(
                db,
                project_id=operation.project_id,
                area_id=operation.area_id,
                artifact_path=artifact,
                partition_paths=paths,
                original_filename=f'{manifest["product_key"]}-aoi-{digest[:16]}.geojson',
                source=representative.source,
                dataset_role=representative.dataset_role,
                source_name=representative.source_name,
                reference_layer_name=representative.reference_layer_name,
                metadata_json={
                    "feature_count": feature_count,
                    "geometry_types": geometry_types,
                    "crs": "EPSG:4326",
                    "bounds_json": {"min_x": min_x, "min_y": min_y, "max_x": max_x, "max_y": max_y},
                },
                source_metadata=source,
                provenance_metadata={
                    "aoi_partition_manifest": manifest,
                    "partition_manifest_sha256": digest,
                    **{
                        key: manifest[key]
                        for key in ("source_version_basis", "observed_at_basis")
                        if key in manifest
                    },
                    "artifact_sha256": DatasetService._calculate_file_checksum_sha256(artifact),
                    "partition_checksums": {path.name: DatasetService._calculate_file_checksum_sha256(path) for path in paths},
                },
                temporal_series_key=(
                    f'{representative.source_name}:{manifest["product_key"]}:aoi:{operation.area_id}'
                    + (f':{scope_binding["aoi_vector_coverage_zone"]}' if scope_binding else "")
                ),
                observed_at=observed_at,
                valid_from=representative.valid_from,
                valid_to=representative.valid_to,
                temporal_granularity=representative.temporal_granularity or "snapshot",
                source_version=representative.source_version,
                lineage_inputs=tuple((row.id, row.checksum_sha256) for row in datasets.values()),
            )
        merged_metadata = merged.source_metadata or {}
        if (
            merged.status != "ready"
            or merged_metadata.get("partition_manifest_sha256") != digest
            or merged_metadata.get("aoi_vector_area_changed") is True
            or any(merged_metadata.get(key) != value for key, value in scope_binding.items())
        ):
            issue_codes = [
                issue.get("code") for issue in (merged.validation_report_json or {}).get("issues", [])
                if isinstance(issue, dict) and issue.get("code")
            ]
            raise AppError(
                code="AOI_VECTOR_LAYER_REJECTED",
                message="The governed import rejected the merged AOI layer.",
                details={"validation_issues": issue_codes[:8]},
                status_code=409,
            )
        persisted = db.get(Dataset, merged.id)
        if scope_binding:
            # The import commits its artifact and releases the original shape
            # locks. Check again and hold the locks through parent success.
            try:
                AoiOperationService.validate_managed_vector_scope(db, operation, lock=True)
            except AppError:
                persisted.source_metadata = {**persisted.source_metadata, "aoi_vector_area_changed": True}
                db.add(persisted)
                db.commit()
                raise
        DatasetConsumptionGate.assert_eligible(persisted, purpose="derived_processing")
        try:
            retained_checksum = DatasetService._calculate_file_checksum_sha256(merged.storage_path)
        except (OSError, TypeError) as exc:
            raise cls._fail("ARTIFACT_UNAVAILABLE", "The merged AOI layer artifact is unavailable.") from exc
        if retained_checksum != merged.checksum_sha256:
            raise cls._fail("CHECKSUM_MISMATCH", "The merged layer artifact failed its SHA-256 check.")
        return {
            "merged_dataset_id": str(merged.id),
            "partition_manifest_sha256": digest,
            **scope_binding,
        }
