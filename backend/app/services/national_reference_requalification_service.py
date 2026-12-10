from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from hashlib import file_digest, sha256
from pathlib import Path
from typing import Any

from app.core.errors import AppError
from app.db.session import SessionLocal
from app.models import (
    Area,
    Dataset,
    DatasetVersion,
    Project,
    SourceRegistry,
    VectorFeature,
)
from app.services.coverage_boundary_service import NATIONAL_COVERAGE_PROJECT
from app.services.data_contract_validation import (
    ValidationStatus,
    build_vector_ingest_input,
    validate_registered_asset,
)
from app.services.data_quarantine_service import DataQuarantineService
from app.services.dataset_consumption_gate_service import DatasetConsumptionGate
from app.services.dataset_service import DatasetService
from app.services.geojson_service import parse_geojson_payload
from app.services.source_registry_service import SourceRegistryService
from app.services.storage_service import StorageService
from app.services.vector_feature_service import VectorFeatureService
from geoalchemy2.shape import to_shape
from shapely import normalize, to_wkb
from sqlalchemy.orm import Session

_MANIFEST_SHA256 = "4c4dc3f8731b37a96600ad372f886d8673102defbbc68019d3ddc33e094f37b6"
_OPERATOR_TOOL = "provision_belgium_north_sea_scope.py"
_RECEIPT = "national_reference_requalification"
_NGI_URL = "https://www.geo.be/catalog/details/fb1e2993-2020-428c-9188-eb5f75e284b9"
_MRU_URL = "https://metadata.naturalsciences.be/geonetwork/srv/api/records/29f40b0d-2a3e-49a8-870a-e9b4acd4d1e3"
_MSP_URL = "https://www.health.belgium.be/en/themes/environment/marine-environment/marine-spatial-plan"
_MARINE_ZONES = ("belgian_north_sea", "territorial_sea", "exclusive_economic_zone", "continental_shelf")
_REFERENCES = {
    "belgium_land_boundary": ("ngi_adminvector", _NGI_URL, ("belgium",)),
    "belgium_regions": ("ngi_adminvector", _NGI_URL, ("belgium", "flanders", "wallonia", "brussels")),
    "belgium_provinces": ("ngi_adminvector", _NGI_URL, ("belgium", "flanders", "wallonia")),
    "belgium_municipalities": ("ngi_adminvector", _NGI_URL, ("belgium", "flanders", "wallonia", "brussels")),
    "marine_legal_scopes": ("rbins_marine_reporting_units", _MRU_URL, _MARINE_ZONES),
    "marine_spatial_plan_2026": ("rbins_msp_2026", _MSP_URL, _MARINE_ZONES),
}


def _require(condition: Any, message: str, *, layer: str | None = None) -> None:
    if not condition:
        raise AppError(
            code="NATIONAL_REFERENCE_REQUALIFICATION_REJECTED", message=message,
            details={"reference_layer": layer} if layer else None, status_code=409,
        )


def _file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _read_manifest(directory: Path) -> dict:
    content = (directory / "manifest.json").read_bytes()
    _require(sha256(content).hexdigest() == _MANIFEST_SHA256, "The original national operator manifest checksum changed.")
    manifest = json.loads(content)
    _require(
        manifest["project_name"] == NATIONAL_COVERAGE_PROJECT
        and manifest["status"] == "complete"
        and manifest["schema_version"] == 1,
        "The manifest does not describe the canonical national reference release.",
    )
    _require(
        _file_sha256(directory / "adminvector_4326.zip") == manifest["ngi_archive_sha256"],
        "The archived NGI source ZIP checksum changed.",
    )
    return manifest


def _expected_temporal(layer: str, manifest: dict) -> tuple:
    if layer == "marine_spatial_plan_2026":
        beginning = datetime.fromisoformat(manifest["msp_valid_from"])
        return beginning, beginning, datetime(2034, 12, 31, 23, 59, 59, tzinfo=UTC), "2026-2034"
    key = "marine_observed_at" if layer == "marine_legal_scopes" else "admin_observed_at"
    observed = datetime.fromisoformat(manifest[key])
    return observed, observed, None, observed.date().isoformat()


def _assert_legacy_identity(db: Session, project: Project, dataset: Dataset, version: DatasetVersion, manifest: dict) -> None:
    layer = dataset.reference_layer_name
    source_key, source_url, zones = _REFERENCES[layer]
    metadata = dataset.source_metadata or {}
    provenance = dataset.provenance_metadata or {}
    artifact = manifest["artifacts"][layer]
    area = db.get(Area, dataset.area_id) if dataset.area_id else None
    expected_area = "Belgium land" if source_key == "ngi_adminvector" else "Belgian part of the North Sea"
    _require(
        dataset.project_id == project.id
        and dataset.name == artifact["filename"] == f"{layer}.geojson"
        and dataset.dataset_type == "vector"
        and dataset.dataset_role == "reference"
        and dataset.source == "operator_official_import"
        and dataset.status == "ready"
        and dataset.quarantine_status == "not_quarantined"
        and dataset.crs == DatasetService.CANONICAL_VECTOR_CRS
        and dataset.source_name == source_key
        and area is not None and area.project_id == project.id and area.name == expected_area,
        "The retained dataset does not match the approved national reference identity.",
        layer=layer,
    )
    _require(
        provenance.get("operator_tool") == _OPERATOR_TOOL
        and provenance.get("operator_explicit_fetch") is True
        and provenance.get("direct_vector_feature_write") is False
        and provenance.get("source_url") == metadata.get("source_url") == source_url
        and provenance.get("artifact_sha256") == dataset.checksum_sha256 == artifact["sha256"]
        and metadata.get("provider") == source_key
        and metadata.get("authority_level") == "authoritative"
        and tuple(metadata.get("coverage_zones") or ()) == zones
        and metadata.get("reference_layer_name") == layer
        and bool(metadata.get("attribution")) and bool(metadata.get("license_note")),
        "The retained acquisition provenance differs from the approved source contract.",
        layer=layer,
    )
    _require(
        (dataset.observed_at, dataset.valid_from, dataset.valid_to, dataset.source_version)
        == _expected_temporal(layer, manifest)
        and (version.observed_at, version.valid_from, version.valid_to, version.source_version)
        == _expected_temporal(layer, manifest)
        and version.version == 1 and version.storage_path == dataset.storage_path
        and version.checksum_sha256 == dataset.checksum_sha256
        and (version.source_metadata or {}) == metadata
        and (version.provenance_metadata or {}) == provenance,
        "The existing version and temporal evidence do not bind to the source artifact.",
        layer=layer,
    )


def _fingerprint(row: VectorFeature) -> tuple[str | None, str | None, str, str]:
    _require(row.geometry.srid == 4326, "An existing reference feature does not use EPSG:4326.")
    geometry = to_shape(row.geometry)
    _require(geometry.is_valid and not geometry.is_empty and not geometry.has_z, "A retained reference geometry is not valid 2D.")
    properties = json.dumps(row.properties_json or {}, sort_keys=True, separators=(",", ":"), allow_nan=False)
    geometry_digest = sha256(to_wkb(normalize(geometry), byte_order=1)).hexdigest()
    return row.source_feature_id, row.feature_class, sha256(properties.encode()).hexdigest(), geometry_digest


def _validate_existing_features(db: Session, dataset: Dataset, payload: dict, expected_count: int) -> None:
    layer = dataset.reference_layer_name
    _require(len(payload["features"]) == expected_count, "The canonical source feature count changed.", layer=layer)
    expected: Counter = Counter()
    for index, feature in enumerate(payload["features"]):
        row = VectorFeatureService._feature_row(dataset.id, feature, index, layer)
        _require(row is not None, "A source feature has no materializable geometry.", layer=layer)
        expected[_fingerprint(row)] += 1
    rows = db.query(VectorFeature).filter(VectorFeature.dataset_id == dataset.id).with_for_update(read=True).yield_per(32)
    actual = Counter(_fingerprint(row) for row in rows)
    _require(actual == expected, "Persisted feature identities, attributes or geometries do not match the source.", layer=layer)


def _assert_msp_source_schema(db: Session) -> None:
    source_key = "rbins_msp_2026"
    source = db.query(SourceRegistry).filter(SourceRegistry.source_key == source_key).with_for_update().one_or_none()
    if source is None:
        return
    expected_types = SourceRegistryService.definition_for(source_key).expected_geometry_types
    _require(
        source.classification == "authoritative"
        and sorted(source.expected_geometry_types_json) == sorted(expected_types),
        "The persisted marine spatial plan source needs the approved Alembic source-contract correction.",
        layer="marine_spatial_plan_2026",
    )


def bind_validated_reference(
    db: Session,
    dataset: Dataset,
    version: DatasetVersion,
    canonical: dict,
    content: bytes,
    metadata: dict,
    provenance: dict,
) -> None:
    """Bind the existing vector validation and snapshot without committing the caller's transaction.

    The caller must independently verify the archive, source identity and existing feature rows.
    """
    layer = dataset.reference_layer_name
    computed_checksum = sha256(content).hexdigest()
    _require(
        computed_checksum == dataset.checksum_sha256 == version.checksum_sha256,
        "The original bytes and retained dataset version do not share a checksum.",
        layer=layer,
    )
    source_metadata = dict(dataset.source_metadata)
    source, snapshot = DatasetService._record_snapshot(
        db,
        source_key=dataset.source_name,
        checksum_sha256=dataset.checksum_sha256,
        source_version=dataset.source_version,
        observed_at=dataset.observed_at,
        valid_from=dataset.valid_from,
        valid_to=dataset.valid_to,
        source_crs=dataset.crs,
        source_metadata=source_metadata,
        metadata={**metadata, "dataset_type": "vector"},
    )
    _require(
        source is not None and snapshot is not None and source.classification == "authoritative"
        and dataset.source_registry_id in (None, source.id)
        and version.source_registry_id in (None, source.id),
        "The current registry does not authorize the approved source.",
        layer=layer,
    )
    contract_metadata = DatasetService._contract_metadata(
        metadata={**metadata, "dataset_type": "vector"},
        source_metadata=source_metadata,
        provenance_metadata=provenance,
        source=source,
    )
    contract_metadata["source_schema_validation"] = DatasetService._validate_vector_source_schema(source, canonical)
    report = validate_registered_asset(build_vector_ingest_input(
        asset_id=str(dataset.id),
        source_crs=dataset.crs,
        storage_crs=dataset.crs,
        feature_collection=canonical,
        checksum_sha256=dataset.checksum_sha256,
        computed_checksum_sha256=computed_checksum,
        content=content,
        source_registry_id=str(source.id),
        source_snapshot_id=str(snapshot.id),
        imported_at=dataset.imported_at,
        metadata=contract_metadata,
        observed_at=dataset.observed_at,
        valid_from=dataset.valid_from,
        valid_to=dataset.valid_to,
        source_version=dataset.source_version,
    ))
    _require(
        report.validation_status == ValidationStatus.PASSED and DataQuarantineService.decide(report).eligible_for_use,
        f"The existing vector validation rejected the reference: {report.to_dict()}.",
        layer=layer,
    )
    dataset.provenance_metadata = version.provenance_metadata = provenance
    DatasetService._apply_validation_report(
        db, dataset=dataset, dataset_version=version, report=report, source=source, snapshot=snapshot,
        artifact_path=dataset.storage_path,
    )
    db.flush()
    db.expire(dataset, ["source_registry", "source_snapshot"])
    _require(
        DatasetConsumptionGate.eligible_for_authoritative_coverage(dataset),
        "The qualified dataset did not pass the existing authoritative coverage gate.",
        layer=layer,
    )


def requalify_national_references(db: Session, directory: Path, *, apply: bool = False) -> list[dict[str, Any]]:
    """Verify all six references and apply their validation in one transaction."""
    manifest = _read_manifest(directory)
    results = []
    try:
        projects = db.query(Project).filter(
            Project.name == NATIONAL_COVERAGE_PROJECT, Project.status == "active",
        ).with_for_update(key_share=True).all()
        _require(len(projects) == 1, "Exactly one active canonical national workbench is required.")
        project = projects[0]
        datasets = db.query(Dataset).filter(
            Dataset.project_id == project.id, Dataset.reference_layer_name.in_(tuple(_REFERENCES)),
        ).order_by(Dataset.reference_layer_name).with_for_update().all()
        _require(
            Counter(row.reference_layer_name for row in datasets) == Counter(_REFERENCES.keys()),
            "Each approved national reference must occur exactly once in the canonical workbench.",
        )
        for dataset in datasets:
            layer = dataset.reference_layer_name
            versions = db.query(DatasetVersion).filter(DatasetVersion.dataset_id == dataset.id).with_for_update().all()
            _require(len(versions) == 1, "The retained national reference must have one existing version.", layer=layer)
            version = versions[0]
            _assert_legacy_identity(db, project, dataset, version, manifest)
            artifact = manifest["artifacts"][layer]
            archived = directory / artifact["filename"]
            _require(_file_sha256(archived) == artifact["sha256"], "The archived GeoJSON checksum changed.", layer=layer)
            path = StorageService.assert_within_storage_root(dataset.storage_path, label="national reference artifact")
            expected_root = StorageService.dataset_root(str(project.id), str(dataset.id), "vector").resolve()
            _require(path.parent == expected_root, "The retained artifact is outside its own dataset directory.", layer=layer)
            content = path.read_bytes()
            _require(
                len(content) == dataset.size_bytes and sha256(content).hexdigest() == artifact["sha256"],
                "The stored GeoJSON differs from the original operator artifact.",
                layer=layer,
            )
            payload = json.loads(content)
            metadata = parse_geojson_payload(payload)
            _require(
                metadata.get("crs") == DatasetService.CANONICAL_VECTOR_CRS and not metadata.get("crs_assumed"),
                "The approved source must explicitly declare EPSG:4326.",
                layer=layer,
            )
            canonical = VectorFeatureService.canonicalize_geojson_payload(payload, source_crs=dataset.crs)
            _validate_existing_features(db, dataset, canonical, artifact["feature_count"])
            receipt = {
                "manifest_sha256": _MANIFEST_SHA256,
                "artifact_sha256": artifact["sha256"],
                "feature_count": artifact["feature_count"],
                "existing_version_id": str(version.id),
            }
            existing = (dataset.provenance_metadata or {}).get(_RECEIPT)
            if layer == "marine_spatial_plan_2026":
                _assert_msp_source_schema(db)
            if existing is not None:
                _require(
                    existing == receipt
                    and dataset.validation_report_json == version.validation_report_json
                    and dataset.source_snapshot_id is not None
                    and dataset.source_snapshot_id == version.source_snapshot_id
                    and dataset.source_registry_id == version.source_registry_id
                    and version.validation_status == "passed"
                    and version.provenance_status == "complete"
                    and DatasetConsumptionGate.eligible_for_authoritative_coverage(dataset),
                    "The existing requalification receipt or provenance binding is inconsistent.",
                    layer=layer,
                )
                results.append({
                    "layer": layer,
                    "status": "already_qualified",
                    "dataset_id": str(dataset.id),
                    "source_snapshot_id": str(dataset.source_snapshot_id),
                    **receipt,
                })
                continue
            _require(
                dataset.source_snapshot_id is None and version.source_snapshot_id is None
                and dataset.validation_status == version.validation_status == "not_validated",
                "Only unvalidated references with no source snapshot can be requalified.",
                layer=layer,
            )
            provenance = {**dataset.provenance_metadata, _RECEIPT: receipt}
            bind_validated_reference(db, dataset, version, canonical, content, metadata, provenance)
            results.append({
                "layer": layer,
                "status": "qualified" if apply else "would_qualify",
                "dataset_id": str(dataset.id),
                **({"source_snapshot_id": str(dataset.source_snapshot_id)} if apply else {}),
                **receipt,
            })
        if apply:
            db.commit()
        else:
            db.rollback()
    except Exception:
        db.rollback()
        raise
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify the six archived Belgium and North Sea reference layers.")
    parser.add_argument("--archive-directory", type=Path, required=True)
    parser.add_argument("--apply", action="store_true", help="Commit the verified governance metadata.")
    args = parser.parse_args()
    try:
        with SessionLocal() as db:
            results = requalify_national_references(db, args.archive_directory, apply=args.apply)
    except AppError as exc:
        parser.exit(1, f"{exc.code}: {exc.message} {json.dumps(exc.details)}\n")
    print(json.dumps({"applied": args.apply, "references": results}, indent=2))


if __name__ == "__main__":
    main()
