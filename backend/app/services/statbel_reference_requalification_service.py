"""Requalify the five archived national Statbel layers without reimporting them."""
from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from hashlib import sha256

from app.db.session import SessionLocal
from app.models import Area, Dataset, DatasetVersion, Project
from app.services.coverage_boundary_service import NATIONAL_COVERAGE_PROJECT
from app.services.dataset_consumption_gate_service import DatasetConsumptionGate
from app.services.national_reference_requalification_service import (
    _file_sha256,
    _require,
    _validate_existing_features,
    bind_validated_reference,
)
from app.services.storage_service import StorageService
from app.services.vector_feature_service import VectorFeatureService
from shapely import total_bounds
from shapely.geometry import shape
from sqlalchemy.orm import Session

_RECEIPT = "statbel_reference_requalification"
_SERIES = "statbel:population-statistical-sector:belgium"
_RELEASES = {
    "2021": "757322f1fafe21c14c27e9b3f2f066432e48260f3db13ae5dfbb7be1db15eff7",
    "2022": "1f8e4c520382cfd3fd67b4cc8c3cb99f061b7498cd19431e146fd22c2ac5128a",
    "2023": "88435a7febf668f5f82c5f52705a0f7a59556644d8d6ac68e4d1c0e2a18b6cd4",
    "2024": "292a996a736e0341f5015b92a820ddc383c6bc946b5943db92dcad99c6ff9e2c",
    "2025": "5c90a1067e34353a8366a0758778e367e1f0261d0bee8bb468a1a407165b3959",
}


def _read_approved_release(provenance: dict, year: str, manifest_hash: str) -> dict:
    path = StorageService.assert_within_storage_root(
        provenance["preflight_manifest_path"], label="Statbel preflight manifest",
    )
    content = path.read_bytes()
    _require(
        sha256(content).hexdigest() == provenance.get("preflight_manifest_sha256") == manifest_hash,
        f"Statbel {year} preflight manifest does not match the approved release.",
    )
    manifest = json.loads(content)
    _require(
        manifest["status"] == "passed" and manifest["import_eligible"] is True
        and str(manifest["release"]["year"]) == year and manifest["scope_accounting"]["scope_key"] == "belgium",
        f"Statbel {year} has no approved national preflight.",
    )
    artifacts = manifest["artifacts"]
    for kind, url_key, hash_key in (
        ("population", "population_url", "population_archive_sha256"),
        ("geometry", "sector_geometry_url", "sector_archive_sha256"),
    ):
        artifact = artifacts[kind]
        archive = StorageService.assert_within_storage_root(artifact["retained_path"], label="Statbel raw archive")
        _require(
            artifact["source_url"] == provenance.get(url_key)
            and artifact["archive_size_bytes"] == archive.stat().st_size
            and _file_sha256(archive) == artifact["archive_sha256"] == provenance.get(hash_key),
            f"Statbel {year} {kind} archive differs from the preflight.",
        )
    return artifacts["derived_snapshot"]


def _requalify_release(db: Session, dataset: Dataset, version: DatasetVersion) -> str:
    year = dataset.source_version
    provenance = dataset.provenance_metadata or {}
    source_metadata = dataset.source_metadata or {}
    start = datetime(int(year), 1, 1, tzinfo=UTC)
    end = datetime(int(year), 12, 31, 23, 59, 59, tzinfo=UTC)
    area = db.get(Area, dataset.area_id)
    _require(
        dataset.name == f"belgium_statbel_population_{year}.geojson"
        and dataset.source == "operator_official_import" and dataset.dataset_role == "reference"
        and dataset.dataset_type == "vector" and dataset.crs == "EPSG:4326"
        and dataset.status == "ready" and dataset.quarantine_status == "not_quarantined"
        and dataset.temporal_series_key == _SERIES
        and (dataset.observed_at, dataset.valid_from, dataset.valid_to) == (start, start, end)
        and (version.observed_at, version.valid_from, version.valid_to, version.source_version)
        == (start, start, end, year)
        and area is not None and area.name == "Belgium land" and area.project_id == dataset.project_id
        and provenance.get("operator_tool") == "provision_mol_population_history.py"
        and provenance.get("operator_explicit_fetch") is True
        and provenance.get("scope_key") == source_metadata.get("coverage_scope") == "belgium"
        and source_metadata.get("authority_level") == "authoritative"
        and source_metadata.get("coverage_zones") == ["belgium", "flanders", "wallonia", "brussels"]
        and version.version == 1 and version.storage_path == dataset.storage_path
        and version.checksum_sha256 == dataset.checksum_sha256
        and version.source_metadata == source_metadata and version.provenance_metadata == provenance,
        f"Statbel {year} dataset identity differs from the retained national release.",
    )
    manifest_hash = _RELEASES[year]
    derived = _read_approved_release(provenance, year, manifest_hash)
    archived = StorageService.assert_within_storage_root(derived["retained_path"], label="Statbel preflight snapshot")
    path = StorageService.assert_within_storage_root(dataset.storage_path, label="Statbel dataset artifact")
    content = path.read_bytes()
    _require(
        path.parent == StorageService.dataset_root(str(dataset.project_id), str(dataset.id), "vector").resolve()
        and derived["size_bytes"] == len(content) == dataset.size_bytes
        and sha256(content).hexdigest() == _file_sha256(archived)
        == derived["sha256"] == dataset.checksum_sha256 == provenance.get("derived_snapshot_sha256"),
        f"Statbel {year} artifact differs from the retained preflight snapshot.",
    )
    payload = json.loads(content)
    # The approved converter serializes geographic coordinates as RFC 7946
    # GeoJSON without a legacy crs member. The exact artifact hash and the
    # national bounds independently constrain the interpretation.
    _require(
        "crs" not in payload and payload.get("coverage_scope") == "belgium"
        and str(payload.get("observation_year")) == year,
        f"Statbel {year} artifact is not the expected national WGS84 GeoJSON.",
    )
    canonical = VectorFeatureService.canonicalize_geojson_payload(payload, source_crs=dataset.crs)
    del payload
    geometries = [shape(feature["geometry"]) for feature in canonical["features"]]
    west, south, east, north = map(float, total_bounds(geometries))
    _require(2.3 <= west < east <= 6.5 and 49.4 <= south < north <= 51.6, f"Statbel {year} lies outside Belgian bounds.")
    metadata = {
        "bounds_json": {"min_x": west, "min_y": south, "max_x": east, "max_y": north},
        "geometry_types": sorted({geometry.geom_type for geometry in geometries}),
    }
    del geometries
    _validate_existing_features(db, dataset, canonical, derived["feature_count"])
    receipt = {"preflight_sha256": manifest_hash, "artifact_sha256": derived["sha256"], "feature_count": derived["feature_count"]}
    if _RECEIPT in provenance:
        _require(
            provenance[_RECEIPT] == receipt
            and dataset.validation_report_json == version.validation_report_json
            and dataset.source_snapshot_id == version.source_snapshot_id
            and dataset.source_registry_id == version.source_registry_id
            and version.validation_status == "passed"
            and version.provenance_status == "complete"
            and DatasetConsumptionGate.eligible_for_authoritative_coverage(dataset),
            f"Statbel {year} requalification no longer matches the coverage gate.",
        )
        return "already_qualified"
    _require(
        dataset.source_snapshot_id is None and version.source_snapshot_id is None
        and dataset.validation_status == version.validation_status == "not_validated",
        f"Statbel {year} is outside the approved legacy repair state.",
    )
    bind_validated_reference(db, dataset, version, canonical, content, metadata, {**provenance, _RECEIPT: receipt})
    return "qualified"


def requalify_statbel(db: Session, *, apply: bool = False) -> dict[str, str]:
    try:
        project = db.query(Project).filter_by(
            name=NATIONAL_COVERAGE_PROJECT, status="active",
        ).with_for_update(key_share=True).one()
        datasets = db.query(Dataset).filter_by(
            project_id=project.id, source_name="statbel", reference_layer_name="population",
        ).filter(Dataset.source_version.in_(tuple(_RELEASES))).order_by(Dataset.source_version).with_for_update().all()
        _require([item.source_version for item in datasets] == list(_RELEASES), "Each approved Statbel edition must occur once.")
        results = {}
        for dataset in datasets:
            version = db.query(DatasetVersion).filter_by(dataset_id=dataset.id).with_for_update().one()
            status = _requalify_release(db, dataset, version)
            results[dataset.source_version] = "would_qualify" if status == "qualified" and not apply else status
        if apply:
            db.commit()
        else:
            db.rollback()
    except Exception:
        db.rollback()
        raise
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Commit the verified dataset and snapshot bindings.")
    with SessionLocal() as db:
        print(json.dumps(requalify_statbel(db, apply=parser.parse_args().apply), indent=2))
