"""Audit the two CC BY 4.0 land references. Use --apply only for approved demo publication.

Run in the backend environment with PYTHONPATH=/app. No network acquisition,
upload-limit override, cross-project area or change to the guest access policy.
"""
import argparse
import hashlib
import json

if __package__:
    from .publish_demo_marine_references import TEMPORAL, bind_public_copy, require
else:
    from publish_demo_marine_references import TEMPORAL, bind_public_copy, require


# Edition, publisher, bytes, features, approved artifact and public metadata.
RELEASES = {
    "belgium_municipalities": (
        "2026-04-20", "ngi_adminvector", 58951902, 565,
        "afba81a530c56b4da9c62973f256b1ff35f8f626eb1226d09a4db0859da7f985",
        "89bda2fe6a5aad319dee3a7d37f12309a6736f8c34a436fa503d6285f64613c9",
    ),
    "population": (
        "2026", "statbel", 198238743, 20781,
        "08ce8f4aa8f9d3a78034863689ff2ea02f87ed8d6703046c5949aa8a76d4a4e4",
        "e019cfb06790d5f388375a2aeba93d0f8e360daff702fce1b767b6767dd7ebdf",
    ),
}


def validate_identity(row, owner, layer):
    edition, provider, size, _, digest, metadata_digest = RELEASES[layer]
    metadata = row.source_metadata
    require(row.project_id == owner and row.source_name == provider and row.reference_layer_name == layer
            and row.source_version == edition and row.size_bytes == size and row.checksum_sha256 == digest
            and row.dataset_role == "reference" and row.dataset_type == "vector" and row.crs == "EPSG:4326",
            f"Wrong owner, type or edition for {layer}")
    require(hashlib.sha256(json.dumps(metadata, sort_keys=True).encode()).hexdigest() == metadata_digest
            and metadata.get("license", metadata.get("license_note")) == "CC BY 4.0",
            f"Unapproved public metadata for {layer}")


def verify(db, row, owner, layer):
    from app.models import DatasetVersion, VectorFeature
    from app.services.dataset_consumption_gate_service import DatasetConsumptionGate
    from app.services.storage_service import StorageService

    validate_identity(row, owner, layer)
    require(DatasetConsumptionGate.eligible_for_authoritative_coverage(row)
            and row.source_snapshot.snapshot_metadata_json["source_metadata"] == row.source_metadata,
            f"Missing immutable evidence for {layer}")
    version = db.query(DatasetVersion).filter_by(dataset_id=row.id).one()
    require(version.storage_path == row.storage_path and version.checksum_sha256 == row.checksum_sha256
            and version.source_snapshot_id == row.source_snapshot_id
            and version.source_registry_id == row.source_registry_id
            and version.validation_status == "passed" and version.provenance_status == "complete",
            f"Unbound dataset version for {layer}")
    path = StorageService.assert_within_storage_root(row.storage_path, label="land reference")
    root = StorageService.dataset_root(str(owner), str(row.id), "vector").resolve()
    require(path.parent == root and path.stat().st_size == row.size_bytes, "Wrong dataset directory or size")
    with path.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == row.checksum_sha256, "Damaged artifact")
    require(db.query(VectorFeature).filter_by(dataset_id=row.id).count() == RELEASES[layer][3],
            f"Unexpected feature count for {layer}")
    return path


def remaining_bytes(limit, used, missing):
    free = limit - used - sum(RELEASES[layer][2] for layer in missing)
    require(free >= 0, "Insufficient guest storage")
    return free


def publish(db, demo, apply):
    from app.models import Dataset, Project
    from app.services.coverage_boundary_service import NATIONAL_COVERAGE_PROJECT
    from app.services.demo_quota_service import DemoQuotaService, _guest_budget

    national = db.query(Project).filter_by(name=NATIONAL_COVERAGE_PROJECT, status="active").one()
    require(national.id != demo.id, "Project identity conflict")
    plan = {}
    for layer, (edition, provider, *_) in RELEASES.items():
        rows = db.query(Dataset).filter_by(reference_layer_name=layer)
        origin = rows.filter_by(project_id=national.id, source_name=provider, source_version=edition).one()
        path = verify(db, origin, national.id, layer)
        if layer == "population":
            latest = rows.filter_by(project_id=national.id, source_name=provider, status="ready").order_by(
                Dataset.observed_at.desc().nullslast()).first()
            require(latest.id == origin.id and origin.provenance_metadata.get("derived_snapshot_sha256")
                    == origin.checksum_sha256, "Review latest Statbel release before publication")
        target = rows.filter_by(project_id=demo.id).one_or_none()
        if target:
            verify(db, target, demo.id, layer)
        plan[layer] = (origin, path, target)

    budget = _guest_budget.get()
    require(budget and budget.project_id == demo.id, "Missing guest quota scope")
    used = DemoQuotaService._project_bytes(budget.project_roots())
    free = remaining_bytes(budget.max_bytes, used, [k for k, (_, _, d) in plan.items() if not d])
    report = {"used_bytes": used, "remaining_bytes_after_publication": free}
    for layer, (origin, path, target) in plan.items():
        status = "already_published" if target else "would_publish"
        if apply and not target:
            provenance = {"artifact_sha256": origin.checksum_sha256,
                          "direct_vector_feature_write": False, "operator_tool": "publish_demo_land_references.py"}
            if layer == "population":
                provenance.update({key: origin.provenance_metadata[key] for key in (
                    "population_archive_sha256", "sector_archive_sha256", "derived_snapshot_sha256")})
            else:
                provenance["source_url"] = origin.source_metadata["source_url"]
            target = bind_public_copy(db, demo.id, origin, path.read_bytes(), origin.source_metadata, provenance)
            verify(db, target, demo.id, layer)
            status = "published"
        if target:
            require(target.area_id is None and target.source_snapshot_id == origin.source_snapshot_id
                    and all(getattr(target, f) == getattr(origin, f) for f in TEMPORAL),
                    f"Unexpected reference binding for {layer}")
        report[layer] = status
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    from sqlalchemy import text
    from app.core.config import get_settings
    from app.db.session import SessionLocal
    from app.models import Project
    from app.services.demo_quota_service import DemoQuotaService
    from app.services.demo_workflow_service import DemoWorkflowService

    with SessionLocal.begin() as db:
        if args.apply:
            db.query(Project).filter_by(id=DemoWorkflowService.PROJECT_ID).with_for_update().one()
        else:
            db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        demo = DemoWorkflowService._find_existing_project(db)
        require(demo and demo.status == "active", "Reserved demo project must already be active")
        with DemoQuotaService.guest_scope(demo.id, get_settings()):
            report = publish(db, demo, args.apply)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
