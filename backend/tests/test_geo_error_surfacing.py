"""Geospatial failures are reported to the caller instead of swallowed."""

from __future__ import annotations

import json
from pathlib import Path

from shapely.geometry import box

from app.models import AnalysisRun, Dataset
from app.services import geojson_service
from app.services.data_contract_validation import (
    GeometryRecord,
    ValidationIssue,
    _geometry_bounds,
    _parse_crs,
    validate_registered_asset,
)
from app.services.detection_service import DetectionService
from tests.test_data_contract_validation import NOW, _issue_codes, _vector_input_from_fixture
from tests.test_sprint8b_yolo_foundation import (
    MockYoloAdapter,
    _manifest,
    _project_and_dataset,
    _settings,
    _write_model_sidecar,
)

LAMBERT_SQUARE = {
    "type": "Polygon",
    "coordinates": [[[200000, 200000], [200100, 200000], [200100, 200100], [200000, 200100], [200000, 200000]]],
}


def _collection(crs: str | None, geometry: dict) -> dict:
    payload: dict = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "properties": {}, "geometry": geometry}],
    }
    if crs is not None:
        payload["crs"] = {"type": "name", "properties": {"name": crs}}
    return payload


# --- data contract validation -------------------------------------------------


def test_unparseable_crs_issue_states_the_parse_error() -> None:
    normalised, error = _parse_crs("EPSG:not-a-code")

    assert normalised is None
    assert error

    report = validate_registered_asset(
        _vector_input_from_fixture("vector-building-valid.geojson", source_crs="EPSG:not-a-code"),
        now=NOW,
    )
    issue = next(item for item in report.issues if item.code == "SOURCE_CRS_INVALID")
    assert "(" in issue.message and issue.message != "Source CRS is not parseable."


def test_bounds_report_geometries_that_could_not_be_parsed() -> None:
    issues: list[ValidationIssue] = []

    bounds = _geometry_bounds(
        [
            GeometryRecord(geometry={"type": "NotAGeometry", "coordinates": []}),
            GeometryRecord(geometry=box(4.0, 51.0, 5.0, 52.0)),
        ],
        issues,
    )

    assert bounds is not None and bounds.to_dict()["min_x"] == 4.0
    incomplete = [issue for issue in issues if issue.code == "BOUNDS_GEOMETRY_INCOMPLETE"]
    assert len(incomplete) == 1
    assert incomplete[0].observed == {"unparseable_geometry_count": 1, "first_indexes": [0]}


def test_bounds_without_unparseable_geometries_add_no_issue() -> None:
    issues: list[ValidationIssue] = []

    _geometry_bounds([GeometryRecord(geometry=box(4.0, 51.0, 5.0, 52.0))], issues)

    assert issues == []


def test_valid_fixture_still_passes_crs_and_bounds_checks() -> None:
    report = validate_registered_asset(_vector_input_from_fixture("vector-building-valid.geojson"), now=NOW)

    assert not {"BOUNDS_GEOMETRY_INCOMPLETE", "CONTRACT_CRS_INVALID"} & _issue_codes(report)


# --- GeoJSON metadata ---------------------------------------------------------


def test_missing_geojson_crs_is_recorded_as_rfc7946_assumption() -> None:
    metadata = geojson_service.parse_geojson_payload(
        _collection(None, {"type": "Polygon", "coordinates": [[[5.1, 51.2], [5.2, 51.2], [5.2, 51.3], [5.1, 51.2]]]})
    )

    assert metadata["crs"] == "EPSG:4326"
    assert metadata["crs_assumed"] is True
    assert "RFC 7946" in metadata["crs_assumption"]
    assert metadata["warnings"] == []
    assert metadata["approximate_area_m2"] > 0


def test_explicit_geojson_crs_has_no_assumption() -> None:
    metadata = geojson_service.parse_geojson_payload(_collection("EPSG:31370", LAMBERT_SQUARE))

    assert metadata["crs_assumed"] is False
    assert metadata["crs_assumption"] is None
    assert abs(metadata["approximate_area_m2"] - 10_000.0) < 1.0


def test_urn_crs_is_resolved_instead_of_treated_as_degrees() -> None:
    metadata = geojson_service.parse_geojson_payload(
        _collection("urn:ogc:def:crs:EPSG::31370", LAMBERT_SQUARE)
    )

    # Previously any non "EPSG:" string fell back to EPSG:4326 and Lambert
    # metres were reprojected as degrees.
    assert abs(metadata["approximate_area_m2"] - 10_000.0) < 1.0
    assert metadata["warnings"] == []


def test_unrecognised_crs_reports_why_area_is_missing() -> None:
    metadata = geojson_service.parse_geojson_payload(_collection("urn:example:not-a-crs", LAMBERT_SQUARE))

    assert metadata["approximate_area_m2"] is None
    assert len(metadata["warnings"]) == 1
    assert "not recognised" in metadata["warnings"][0]


# --- detection tile-edge suppression -----------------------------------------


def _run_yolo_with_manifest_edit(tmp_path: Path, edit) -> AnalysisRun:
    db, project_id, dataset_id = _project_and_dataset()
    model_path = tmp_path / "model.pt"
    model_path.write_bytes(b"local weights")
    settings = _settings(tmp_path, yolo_model_path=str(model_path))
    _write_model_sidecar(model_path, settings, db=db)
    manifest_path = _manifest(tmp_path, tile_count=1, dataset=db.get(Dataset, dataset_id))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    edit(manifest)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = DetectionService.run_detection(
        db=db,
        project_id=project_id,
        dataset_id=dataset_id,
        model_id="yolo-configured",
        confidence_threshold=0.5,
        class_filter=["building"],
        tile_manifest_path=str(manifest_path),
        settings=settings,
        yolo_adapter_class=MockYoloAdapter,
    )
    assert result.status == "success", result
    return [item for item in db.added if isinstance(item, AnalysisRun)][0]


def test_tile_edge_suppression_reports_tiles_without_resolvable_tolerance(tmp_path: Path) -> None:
    def drop_pixel_window(manifest: dict) -> None:
        for tile in manifest["tiles"]:
            tile.pop("pixel_window", None)

    run = _run_yolo_with_manifest_edit(tmp_path, drop_pixel_window)

    warnings = run.result_json["tile_edge_suppression_warnings"]
    assert len(warnings) == 1
    assert "[0]" in warnings[0]


def test_tile_edge_suppression_has_no_warning_for_complete_manifest(tmp_path: Path) -> None:
    run = _run_yolo_with_manifest_edit(tmp_path, lambda _manifest: None)

    assert run.result_json["tile_edge_suppression_warnings"] == []
