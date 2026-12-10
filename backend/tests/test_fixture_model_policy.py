"""Fixture models are opt-in and their output is labelled wherever it travels."""

from __future__ import annotations

import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import AppError
from app.db.session import get_db
from app.main import create_app
from app.models import AnalysisRun, Dataset, Job
from app.services.detection_service import DetectionService
from app.services.export_service import ExportService
from app.services.fixture_model_policy import FIXTURE_OUTPUT_WARNING, is_fixture_run
from app.services.model_registry_service import ModelRegistryService
from app.services.segmentation_service import SegmentationService
from app.services.storage_service import StorageService
from tests.test_run_state_consistency import _project_and_dataset
from tests.test_sprint17_export_foundation import FakeSession as ExportFakeSession, _govern_fixture_dataset


def _settings(enabled: bool) -> Settings:
    return Settings(_env_file=None, fixture_models_enabled=enabled)


def test_fixture_models_are_disabled_by_default(monkeypatch) -> None:
    monkeypatch.delenv("GEOINTEL_FIXTURE_MODELS_ENABLED", raising=False)

    assert Settings(_env_file=None).fixture_models_enabled is False


@pytest.mark.parametrize(
    ("task_type", "model_id"),
    [("object_detection", "manual-fixture-detector"), ("segmentation", "fixture-segmenter")],
)
def test_registry_reports_fixture_models_not_configured_when_disabled(task_type, model_id) -> None:
    disabled = ModelRegistryService.get_model_capability(model_id, settings=_settings(False), task_type=task_type)
    enabled = ModelRegistryService.get_model_capability(model_id, settings=_settings(True), task_type=task_type)

    assert disabled is not None and disabled.configured is False
    assert disabled.status == "not_configured"
    assert "GEOINTEL_FIXTURE_MODELS_ENABLED" in disabled.limitation_message
    assert enabled is not None and enabled.configured is True
    assert enabled.status == "configured"


def test_disabled_fixture_detection_is_rejected_before_any_run_is_created() -> None:
    db, project_id, dataset_id = _project_and_dataset()

    with pytest.raises(AppError) as exc_info:
        DetectionService.run_detection(
            db=db,
            project_id=project_id,
            dataset_id=dataset_id,
            model_id="manual-fixture-detector",
            confidence_threshold=0.5,
            parameters_json={"fixture_mode": True, "fixture_detections": []},
            settings=_settings(False),
        )

    assert exc_info.value.code == "FIXTURE_MODELS_DISABLED"
    assert exc_info.value.status_code == 403
    assert not [item for item in db.added if isinstance(item, (AnalysisRun, Job))]


def test_fixture_mode_flag_is_rejected_for_any_model_when_disabled() -> None:
    db, project_id, dataset_id = _project_and_dataset()

    with pytest.raises(AppError) as exc_info:
        DetectionService.run_detection(
            db=db,
            project_id=project_id,
            dataset_id=dataset_id,
            model_id="yolo-configured",
            confidence_threshold=0.5,
            parameters_json={"fixture_mode": True},
            settings=_settings(False),
        )

    assert exc_info.value.code == "FIXTURE_MODELS_DISABLED"


def test_disabled_fixture_segmentation_is_rejected() -> None:
    db, project_id, dataset_id = _project_and_dataset()

    with pytest.raises(AppError) as exc_info:
        SegmentationService.run_segmentation(
            db=db,
            project_id=project_id,
            dataset_id=dataset_id,
            model_id="fixture-segmenter",
            confidence_threshold=0.5,
            parameters_json={"fixture_mode": True, "fixture_segmentations": []},
            settings=_settings(False),
        )

    assert exc_info.value.code == "FIXTURE_MODELS_DISABLED"
    assert not [item for item in db.added if isinstance(item, (AnalysisRun, Job))]


def test_disabled_fixture_requests_cannot_be_queued(monkeypatch) -> None:
    monkeypatch.setenv("GEOINTEL_FIXTURE_MODELS_ENABLED", "false")
    db, project_id, dataset_id = _project_and_dataset()

    for enqueue, model_id in (
        (DetectionService.enqueue_detection, "manual-fixture-detector"),
        (SegmentationService.enqueue_segmentation, "fixture-segmenter"),
    ):
        with pytest.raises(AppError) as exc_info:
            enqueue(
                db,
                project_id=project_id,
                dataset_id=dataset_id,
                model_id=model_id,
                confidence_threshold=0.5,
                parameters_json={"fixture_mode": True},
            )
        assert exc_info.value.code == "FIXTURE_MODELS_DISABLED"
    assert not [item for item in db.added if isinstance(item, Job)]


def test_detection_run_endpoint_rejects_fixture_mode_when_disabled(monkeypatch) -> None:
    monkeypatch.setenv("GEOINTEL_FIXTURE_MODELS_ENABLED", "false")
    db, project_id, dataset_id = _project_and_dataset()
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db

    response = TestClient(app).post(
        "/api/v1/detection/run",
        json={
            "project_id": str(project_id),
            "dataset_id": str(dataset_id),
            "model_id": "manual-fixture-detector",
            "confidence_threshold": 0.5,
            "parameters_json": {
                "fixture_mode": True,
                "fixture_detections": [
                    {"class_name": "building", "confidence": 0.99, "geometry": {"type": "Point", "coordinates": [5.1, 51.2]}}
                ],
            },
        },
    )

    assert response.status_code == 403
    assert response.json()["error"] == "FIXTURE_MODELS_DISABLED"


def test_fixture_run_is_recognised_from_model_or_parameters() -> None:
    assert is_fixture_run(AnalysisRun(model_name="manual-fixture-detector"))
    assert is_fixture_run(AnalysisRun(model_name="x", parameters_json={"parameters_json": {"fixture_mode": True}}))
    assert not is_fixture_run(AnalysisRun(model_name="yolo-configured", parameters_json={"parameters_json": {}}))


def test_fixture_detection_export_is_marked_and_never_operational(tmp_path, monkeypatch) -> None:
    project_id = uuid4()
    dataset_id = uuid4()
    run_id = uuid4()
    source_dataset = _govern_fixture_dataset(
        Dataset(id=dataset_id, project_id=project_id, name="ortho.tif", dataset_type="raster", source="fixture", status="ready")
    )
    run = AnalysisRun(
        id=run_id,
        project_id=project_id,
        dataset_id=dataset_id,
        analysis_type="detection",
        status="success",
        model_name="manual-fixture-detector",
        parameters_json={"model_id": "manual-fixture-detector", "parameters_json": {"fixture_mode": True}},
    )
    export_path = tmp_path / "fixture-detections.geojson"
    db = ExportFakeSession({(Dataset, dataset_id): source_dataset, (AnalysisRun, run_id): run})
    monkeypatch.setattr(StorageService, "dataset_export_path", lambda *_args: str(export_path))

    response = ExportService.export_detection_run_geojson(db, run_id, intended_use="review")

    content = json.loads(export_path.read_text(encoding="utf-8"))
    provenance = content[ExportService.PROVENANCE_MEMBER]
    assert provenance["fixture_mode"] is True
    assert provenance["result_origin"] == "fixture"
    assert FIXTURE_OUTPUT_WARNING in provenance["warnings"]
    assert "fixture_output_not_model_inference" in content["geointel_result"]["blocking_reasons"]
    assert content["geointel_result"]["operational_use_allowed"] is False
    assert response.metadata_json["fixture_mode"] is True


def test_model_export_provenance_has_no_fixture_marker() -> None:
    member = ExportService.provenance_member(source="detection_run", project_id=uuid4())

    assert "fixture_mode" not in member
    assert "warnings" not in member


@pytest.mark.parametrize("fixture", [True, False])
def test_detection_qa_marks_fixture_runs_in_result_and_persisted_findings(fixture) -> None:
    from geoalchemy2.shape import from_shape
    from shapely.geometry import box

    from app.models import Detection, QualityCheck, VectorFeature
    from tests.test_sprint8c_detection_visualization_qa import (
        FakeSession as QaFakeSession,
        _authoritative_reference,
        _detection,
        _source_dataset,
    )

    project_id, dataset_id, reference_dataset_id, analysis_run_id = uuid4(), uuid4(), uuid4(), uuid4()
    run = AnalysisRun(
        id=analysis_run_id,
        project_id=project_id,
        dataset_id=dataset_id,
        analysis_type="detection",
        status="success",
        model_name="manual-fixture-detector" if fixture else "other-model",
        parameters_json={"parameters_json": {"fixture_mode": True}} if fixture else {},
    )
    reference_dataset = _authoritative_reference(
        Dataset(
            id=reference_dataset_id,
            project_id=project_id,
            name="reference.geojson",
            dataset_type="vector",
            source="test",
            dataset_role="reference",
        )
    )
    reference_feature = VectorFeature(
        id=uuid4(),
        dataset_id=reference_dataset_id,
        feature_class="building",
        geometry=from_shape(box(0, 0, 1, 1), srid=4326),
    )
    db = QaFakeSession(
        objects={
            (AnalysisRun, analysis_run_id): run,
            (Dataset, dataset_id): _source_dataset(project_id, dataset_id),
            (Dataset, reference_dataset_id): reference_dataset,
        },
        query_rows={
            Detection: [_detection(project_id, dataset_id, analysis_run_id, geom=box(0, 0, 1, 1))],
            VectorFeature: [reference_feature],
        },
    )

    result = DetectionService.compare_detections_with_reference(
        db=db,
        analysis_run_id=analysis_run_id,
        reference_dataset_id=reference_dataset_id,
        iou_threshold=0.5,
    )

    check = [item for item in db.added if isinstance(item, QualityCheck)][0]
    assert result["fixture_mode"] is fixture
    assert check.findings_json["fixture_mode"] is fixture
    assert (FIXTURE_OUTPUT_WARNING in result["warnings"]) is fixture
