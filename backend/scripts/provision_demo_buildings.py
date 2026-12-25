"""Check or populate the public Geel map independently of its offline QA fixtures."""

import argparse
import hashlib
import json
from pathlib import Path
from uuid import UUID

from app.db.session import SessionLocal
from app.models import Area, Dataset, VectorFeature
from app.schemas.grb import GrbAcquireRequest
from app.schemas.orthophoto import OrthophotoAcquireRequest
from app.services.demo_workflow_service import DemoWorkflowService
from app.services.grb_acquisition_service import GrbAcquisitionService
from app.services.orthophoto_acquisition_service import OrthophotoAcquisitionService
from geoalchemy2.shape import to_shape
from shapely.geometry import shape


def _verify_asset(dataset, area, provider):
    if (
        dataset is None
        or dataset.project_id != DemoWorkflowService.PROJECT_ID
        or dataset.area_id != area.id
        or dataset.source_name != provider
        or dataset.status != "ready"
        or dataset.validation_status != "passed"
        or dataset.quarantine_status != "not_quarantined"
        or dataset.provenance_status != "complete"
    ):
        raise RuntimeError(f"Expected a governed {provider} dataset for this demo area.")
    if not dataset.storage_path or not Path(dataset.storage_path).is_file():
        raise RuntimeError(f"Missing file for {dataset.id}.")
    with Path(dataset.storage_path).open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != dataset.checksum_sha256:
            raise RuntimeError(f"Checksum mismatch for {dataset.id}.")


def _buildings(db, area, request, apply):
    scope = to_shape(area.geometry)
    candidates = db.query(Dataset).filter(
        Dataset.project_id == area.project_id,
        Dataset.area_id == area.id,
        Dataset.source_name == "grb",
        Dataset.reference_layer_name == "buildings",
        Dataset.dataset_role == "reference",
        Dataset.status == "ready",
    ).order_by(Dataset.observed_at.desc(), Dataset.imported_at.desc())
    for dataset in candidates:
        metadata = dataset.source_metadata or {}
        if (
            metadata.get("geometry_clipped_to_area") is True
            and metadata.get("bbox_epsg4326") == list(scope.bounds)
            and not metadata.get("aoi_vector_partition")
            and not metadata.get("aoi_vector_area_changed")
        ):
            result = {
                "output_dataset_id": str(dataset.id),
                "feature_count": metadata.get("feature_count"),
                "source_version": dataset.source_version,
                "reused": True,
            }
            break
    else:
        if not apply:
            return {"status": "missing"}
        result = GrbAcquisitionService.acquire(db, area.project_id, request)
        dataset = db.get(Dataset, UUID(result["output_dataset_id"]))

    _verify_asset(dataset, area, "grb")
    rows = db.query(VectorFeature).filter(VectorFeature.dataset_id == dataset.id).all()
    identities = {row.source_feature_id for row in rows}
    if not rows or len(rows) != result["feature_count"] or len(identities) != len(rows) or not all(identities):
        raise RuntimeError("Unexpected number or identity of stored GRB buildings.")
    for row in rows:
        geom = to_shape(row.geometry)
        if geom.geom_type not in {"Polygon", "MultiPolygon"} or not geom.is_valid or not scope.covers(geom):
            raise RuntimeError("Invalid or out-of-area GRB geometry.")
    return {**result, "status": "verified", "attribution": GrbAcquisitionService.ATTRIBUTION}


def _imagery(db, area, bbox, apply):
    images = []
    series = set()
    for year in ("2024", "2025"):
        request = OrthophotoAcquireRequest(
            area_id=area.id, product_key=year, bbox=bbox, resolution_m=0.15,
        )
        if not apply:
            images.append({"product_key": year, "resolution_m": request.resolution_m, "status": "planned"})
            continue
        result = OrthophotoAcquisitionService.acquire(db, area.project_id, request)
        dataset = db.get(Dataset, UUID(result["output_dataset_id"]))
        _verify_asset(dataset, area, "digitaal_vlaanderen_orthophoto")
        if not dataset.temporal_series_key or dataset.source_version != year:
            raise RuntimeError(f"Unexpected orthophoto version for {year}.")
        series.add(dataset.temporal_series_key)
        images.append({**result, "status": "verified", "series": dataset.temporal_series_key})
    if apply and len(series) != 1:
        raise RuntimeError("The winter images do not share a comparison series.")
    return images


def provision(db, *, apply=False, imagery=False):
    project = DemoWorkflowService._find_existing_project(db)
    if project is None or project.status != "active":
        raise RuntimeError("Seed the public demo workflow first.")
    area = db.query(Area).filter(
        Area.project_id == project.id, Area.name == DemoWorkflowService.AREA_NAME
    ).one()
    scope = shape(DemoWorkflowService._demo_area_geometry())
    if not to_shape(area.geometry).equals(scope):
        raise RuntimeError("The public area differs from the canonical Geel boundary.")
    west, south, east, north = scope.bounds
    request = GrbAcquireRequest(
        area_id=area.id,
        product_key="buildings",
        bbox={
            "min_x": west, "min_y": south, "max_x": east, "max_y": north,
            "crs": "EPSG:4326",
        },
    )
    report = {
        "apply": apply,
        "project_id": str(project.id),
        "area_id": str(area.id),
        "bbox": list(scope.bounds),
        "buildings": _buildings(db, area, request, apply),
    }
    if imagery:
        report["imagery"] = _imagery(db, area, request.bbox, apply)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Acquire and persist missing data.")
    parser.add_argument("--imagery", action="store_true", help="Include winter orthophotos for 2024 and 2025.")
    args = parser.parse_args()
    with SessionLocal() as session:
        print(json.dumps(provision(session, apply=args.apply, imagery=args.imagery), ensure_ascii=False))
