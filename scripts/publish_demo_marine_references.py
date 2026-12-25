"""Publish the two approved RBINS references to the reserved guest project.

Run with PYTHONPATH pointing at the backend. Default is a read-only audit.
--apply creates missing demo datasets through the governed ingest service.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json

APPROVED = {
    "marine_legal_scopes": "e1514e88517a9a30698c7fbe55639110c8b5ae298e785dbc28466b93c51deb9e",
    "marine_spatial_plan_2026": "84db97f939a415f82da7d5dae5ea926398bf43b27bb8bb5fa30c44cfaf3a61a5",
}
TEMPORAL = ("temporal_series_key", "observed_at", "valid_from", "valid_to", "temporal_granularity", "source_version")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def verify_artifact(row, owner, root, path):
    layer = row.reference_layer_name
    require(layer in APPROVED and row.project_id == owner, "Unapproved layer or wrong owner")
    require(path.parent == root and path.is_file(), "Artifact outside dataset directory")
    content = path.read_bytes()
    require(len(content) == row.size_bytes and
            hashlib.sha256(content).hexdigest() == row.checksum_sha256 == APPROVED[layer],
            "Unexpected marine edition or damaged artifact")
    return content


def verify(db, row, owner):
    from app.models import DatasetVersion, VectorFeature
    from app.services.dataset_consumption_gate_service import DatasetConsumptionGate
    from app.services.national_reference_requalification_service import _REFERENCES, _fingerprint
    from app.services.storage_service import StorageService
    from app.services.vector_feature_service import VectorFeatureService

    layer = row.reference_layer_name
    provider, url, zones = _REFERENCES[layer]
    metadata = row.source_metadata or {}
    require(row.source_name == provider == metadata.get("provider")
            and metadata.get("source_url") == url and tuple(metadata.get("coverage_zones", ())) == zones
            and row.dataset_type == "vector" and row.dataset_role == "reference" and row.crs == "EPSG:4326"
            and DatasetConsumptionGate.eligible_for_authoritative_coverage(row),
            f"Missing authoritative coverage evidence for {layer}")
    version = db.query(DatasetVersion).filter_by(dataset_id=row.id).one()
    require(version.storage_path == row.storage_path and version.checksum_sha256 == row.checksum_sha256
            and version.source_snapshot_id == row.source_snapshot_id
            and version.source_registry_id == row.source_registry_id
            and version.validation_status == "passed" and version.provenance_status == "complete",
            f"Unbound dataset version for {layer}")
    root = StorageService.dataset_root(str(owner), str(row.id), "vector").resolve()
    path = StorageService.assert_within_storage_root(row.storage_path, label="marine reference")
    content = verify_artifact(row, owner, root, path)
    canonical = VectorFeatureService.canonicalize_geojson_payload(json.loads(content), source_crs=row.crs)
    expected = Counter(_fingerprint(VectorFeatureService._feature_row(row.id, feature, index, layer))
                       for index, feature in enumerate(canonical["features"]))
    actual = Counter(_fingerprint(item) for item in db.query(VectorFeature).filter_by(dataset_id=row.id))
    require(expected and actual == expected, f"Incorrect features for {layer}")
    return content


def materialize(db, owner, origin, content):
    from app.services.national_reference_requalification_service import _MANIFEST_SHA256

    layer = origin.reference_layer_name
    source = {key: origin.source_metadata[key] for key in (
        "provider", "authority_level", "coverage_zones", "reference_layer_name",
        "source_url", "attribution", "license_note")}
    provenance = {"source_url": source["source_url"], "artifact_sha256": APPROVED[layer],
                  "manifest_sha256": _MANIFEST_SHA256, "direct_vector_feature_write": False,
                  "operator_tool": "publish_demo_marine_references.py"}
    return bind_public_copy(db, owner, origin, content, source, provenance)


def bind_public_copy(db, owner, origin, content, source, provenance):
    from datetime import datetime, timezone
    from uuid import uuid4
    from app.models import Dataset
    from app.services.dataset_service import DatasetService
    from app.services.geojson_service import parse_geojson_payload
    from app.services.national_reference_requalification_service import (
        _validate_existing_features, bind_validated_reference,
    )
    from app.services.storage_service import StorageService
    from app.services.vector_feature_service import VectorFeatureService

    layer = origin.reference_layer_name
    digest = provenance["artifact_sha256"]
    require(digest == hashlib.sha256(content).hexdigest() == origin.checksum_sha256,
            "Published bytes must match the source artifact")
    payload = json.loads(content)
    metadata = parse_geojson_payload(payload)
    canonical = VectorFeatureService.canonicalize_geojson_payload(payload, source_crs=origin.crs)
    feature_count = len(payload["features"])
    del payload
    # Keep the original snapshot evidence exact. Publication-specific details
    # belong to the derivative dataset, never to the shared source snapshot.
    require(source == origin.source_snapshot.snapshot_metadata_json["source_metadata"],
            "Source metadata differs from national snapshot")
    key = DatasetService._ingest_key(
        project_id=owner, source_key=origin.source_name, checksum_sha256=digest,
        dataset_type="vector", dataset_role="reference", area_id=None,
        reference_layer_name=layer, source_version=origin.source_version,
    )
    uid = uuid4()
    storage = StorageService.persist_dataset_file(
        project_id=str(owner), dataset_id=str(uid), dataset_type="vector",
        original_filename=f"{layer}.geojson", content=content, content_type="application/geo+json",
    )
    target = Dataset(
        id=uid, project_id=owner, area_id=None, name=f"{layer}.geojson", dataset_type="vector",
        source="operator_official_import", source_name=origin.source_name, dataset_role="reference",
        reference_layer_name=layer, source_metadata=source, provenance_metadata=provenance,
        imported_at=datetime.now(timezone.utc), ingest_key=key, crs=origin.crs,
        bounds_json=metadata["bounds_json"], metadata_json=metadata, status="validating",
        **storage, **{field: getattr(origin, field) for field in TEMPORAL},
    )
    version = DatasetService._new_dataset_version(target, ingest_key=key)
    db.add(target)
    db.flush()
    db.add(version)
    db.flush()
    VectorFeatureService.persist_geojson_features(
        db=db, dataset_id=uid, payload=canonical, feature_class=layer,
        source_crs=origin.crs, commit=False,
    )
    db.flush()
    _validate_existing_features(db, target, canonical, feature_count)
    bind_validated_reference(db, target, version, canonical, content, metadata, provenance)
    require(target.source_snapshot_id == origin.source_snapshot_id, "Unexpected new snapshot")
    return target


def publish(db, apply=False):
    from app.models import Dataset, Project
    from app.services.coverage_boundary_service import NATIONAL_COVERAGE_PROJECT
    from app.services.demo_workflow_service import DemoWorkflowService
    from app.services.national_reference_requalification_service import _MANIFEST_SHA256, _RECEIPT

    if apply:
        db.query(Project).filter_by(id=DemoWorkflowService.PROJECT_ID).with_for_update().one()
    demo = DemoWorkflowService._find_existing_project(db)
    require(demo and demo.status == "active", "Reserved demo project must already be active")
    national = db.query(Project).filter_by(name=NATIONAL_COVERAGE_PROJECT, status="active").one()
    require(national.id != demo.id, "Project identity conflict")
    plan = []
    for layer, digest in APPROVED.items():
        rows = db.query(Dataset).filter_by(reference_layer_name=layer)
        origin = rows.filter_by(project_id=national.id).one()
        content = verify(db, origin, national.id)
        receipt = (origin.provenance_metadata or {}).get(_RECEIPT, {})
        require(receipt.get("artifact_sha256") == digest and receipt.get("manifest_sha256") == _MANIFEST_SHA256,
                "Missing national qualification receipt")
        target = rows.filter_by(project_id=demo.id).one_or_none()
        if target:
            verify(db, target, demo.id)
            require(target.area_id is None, "Unexpected demo area binding")
        plan.append((origin, content, target))

    report = []
    for origin, content, target in plan:
        layer = origin.reference_layer_name
        status = "already_published" if target else "would_publish"
        if apply and not target:
            target = materialize(db, demo.id, origin, content)
            verify(db, target, demo.id)
            require(target.area_id is None, "Unexpected demo area binding")
            status = "published"
        if target:
            require(all(getattr(target, field) == getattr(origin, field) for field in TEMPORAL),
                    f"Unexpected observation date or edition for {layer}")
        report.append({"layer": layer, "sha256": APPROVED[layer], "status": status,
                       "dataset_id": str(target.id) if target else None})
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    from sqlalchemy.orm import Session
    from app.db.session import engine

    # Ingest commits release only savepoints. Publish both layers atomically.
    with engine.begin() as conn:
        if not args.apply:
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        with Session(bind=conn, join_transaction_mode="create_savepoint") as db:
            report = publish(db, args.apply)
            if args.apply:
                db.commit()  # Release the session savepoint before closing it.
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
