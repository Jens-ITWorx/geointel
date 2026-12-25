"""Partitioned selection statistics run as a queued background job.

A province-sized terrain or flood-hazard selection walks hundreds of stored
raster partitions. The operator queues the analysis and polls the job; the
job stores the same response body the synchronous endpoint returns.
"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest

from app.core.errors import AppError
from app.models import Job, Project
from app.schemas.dhmv import TerrainPartitionSelectionRequest
from app.schemas.flood_hazard import FloodHazardPartitionSelectionRequest
from app.schemas.job import JobCreate
from app.services import selection_statistics_job_service as module
from app.services.flood_hazard_analysis_service import FloodHazardAnalysisService
from app.services.job_service import JobService
from app.services.selection_statistics_job_service import JOB_TYPE, SelectionStatisticsJobService
from app.services.terrain_analysis_service import TerrainAnalysisService
from tests.frontend_contract import read_feature

ROOT = Path(__file__).resolve().parents[2]
BBOX = {"min_x": 4.3, "min_y": 50.4, "max_x": 4.9, "max_y": 50.7}


class FakeQuery:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, *_criteria):
        return self

    def order_by(self, *_args):
        return self

    def first(self):
        queued = [row for row in self.rows if row.status == "queued"]
        return queued[0] if queued else None

    def update(self, values, **_kwargs) -> int:
        claimed = 0
        for row in self.rows:
            if row.status == "queued":
                for column, value in values.items():
                    setattr(row, column.key, value)
                claimed += 1
        return claimed


class FakeSession:
    def __init__(self, project_id=None, jobs=None):
        self.project_id = project_id
        self.jobs = list(jobs or [])
        self.commits = 0
        self.rollbacks = 0

    def get(self, model, item_id):
        if model is Project and item_id == self.project_id:
            return object()
        return None

    def query(self, model):
        assert model is Job
        return FakeQuery(self.jobs)

    def add(self, item):
        if isinstance(item, Job) and item not in self.jobs:
            if item.id is None:
                item.id = uuid4()
            self.jobs.append(item)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def refresh(self, _item):
        return None


def _queued(project_id, kind="terrain", request=None) -> Job:
    return Job(
        id=uuid4(),
        job_type=JOB_TYPE,
        status="queued",
        project_id=project_id,
        parameters_json={"kind": kind, "request": request or {"bbox": BBOX, "product_key": "dtm_1m"}},
    )


def test_enqueue_stores_the_validated_request_and_queues_the_job() -> None:
    project_id = uuid4()
    db = FakeSession(project_id)
    dataset_ids = [uuid4(), uuid4()]
    payload = TerrainPartitionSelectionRequest(bbox=BBOX, product_key="spw_mnt_1m_2021_2022", dataset_ids=dataset_ids)

    job = SelectionStatisticsJobService.enqueue(db, project_id, "terrain", payload)

    assert job.job_type == JOB_TYPE
    assert job.status == "queued"
    assert job.project_id == project_id
    stored = db.jobs[0].parameters_json
    assert stored["kind"] == "terrain"
    assert stored["request"]["product_key"] == "spw_mnt_1m_2021_2022"
    assert stored["request"]["dataset_ids"] == [str(item) for item in dataset_ids]
    assert stored["request"]["bbox"]["min_x"] == pytest.approx(4.3)


def test_enqueue_refuses_an_unknown_project() -> None:
    payload = TerrainPartitionSelectionRequest(bbox=BBOX)
    with pytest.raises(AppError) as error:
        SelectionStatisticsJobService.enqueue(FakeSession(uuid4()), uuid4(), "terrain", payload)
    assert error.value.code == "PROJECT_NOT_FOUND"


def test_the_generic_jobs_endpoint_cannot_queue_selection_statistics() -> None:
    with pytest.raises(AppError) as error:
        JobService.create_job(
            FakeSession(),
            JobCreate(job_type=JOB_TYPE, project_id=uuid4(), parameters_json={"kind": "terrain"}),
        )
    assert error.value.code == "RESERVED_JOB"


def test_worker_runs_the_partitioned_analysis_and_stores_its_response(monkeypatch) -> None:
    project_id = uuid4()
    job = _queued(project_id)
    db = FakeSession(project_id, [job])
    seen = {}

    def analyze(session, project, payload):
        seen.update(session=session, project=project, payload=payload)
        return {"dataset_id": uuid4(), "summary": {"metric_value": 12.5}}

    monkeypatch.setattr(TerrainAnalysisService, "analyze_partitions", staticmethod(analyze))

    assert SelectionStatisticsJobService.run_once(db) == 1

    assert seen["session"] is db
    assert seen["project"] == project_id
    assert isinstance(seen["payload"], TerrainPartitionSelectionRequest)
    assert job.status == "success"
    assert job.started_at is not None and job.finished_at is not None
    assert job.result_json["summary"] == {"metric_value": 12.5}
    assert isinstance(job.result_json["dataset_id"], str)
    assert job.error_message is None
    assert SelectionStatisticsJobService.run_once(db) == 0


def test_worker_dispatches_flood_hazard_statistics(monkeypatch) -> None:
    project_id = uuid4()
    job = _queued(project_id, "flood_hazard", {"bbox": BBOX, "product_key": "pluviaal_current_t100"})
    seen = []
    monkeypatch.setattr(
        FloodHazardAnalysisService,
        "analyze_partitions",
        staticmethod(lambda _db, _project, payload: seen.append(payload) or {"ok": True}),
    )

    SelectionStatisticsJobService.run_once(FakeSession(project_id, [job]))

    assert isinstance(seen[0], FloodHazardPartitionSelectionRequest)
    assert job.status == "success" and job.result_json == {"ok": True}


def test_a_domain_error_fails_the_job_with_its_code_and_message(monkeypatch) -> None:
    project_id = uuid4()
    job = _queued(project_id)
    db = FakeSession(project_id, [job])

    def analyze(*_args):
        raise AppError(
            code="TERRAIN_NO_VALID_DATA",
            message="No valid terrain height cells occur in this selection",
            details={"product_key": "dtm_1m"},
            status_code=422,
        )

    monkeypatch.setattr(TerrainAnalysisService, "analyze_partitions", staticmethod(analyze))

    SelectionStatisticsJobService.run_once(db)

    assert job.status == "failed"
    assert job.error_message == "No valid terrain height cells occur in this selection"
    assert job.result_json == {"error_code": "TERRAIN_NO_VALID_DATA", "details": {"product_key": "dtm_1m"}}
    assert job.finished_at is not None
    assert db.rollbacks == 1


def test_an_unexpected_error_fails_the_job_without_leaking_internals(monkeypatch) -> None:
    project_id = uuid4()
    job = _queued(project_id)

    def analyze(*_args):
        raise RuntimeError("/data/secret/path.tif exploded")

    monkeypatch.setattr(TerrainAnalysisService, "analyze_partitions", staticmethod(analyze))

    SelectionStatisticsJobService.run_once(FakeSession(project_id, [job]))

    assert job.status == "failed"
    assert job.result_json == {"error_code": "SELECTION_STATISTICS_INTERNAL_ERROR"}
    assert "secret" not in (job.error_message or "")


@pytest.mark.parametrize(
    ("kind", "request_body", "code"),
    [
        ("volume", {"bbox": BBOX}, "SELECTION_STATISTICS_KIND_UNKNOWN"),
        ("terrain", {"bbox": "everywhere"}, "SELECTION_STATISTICS_REQUEST_INVALID"),
    ],
)
def test_a_malformed_queued_job_fails_cleanly(kind, request_body, code) -> None:
    project_id = uuid4()
    job = _queued(project_id, kind, request_body)

    SelectionStatisticsJobService.run_once(FakeSession(project_id, [job]))

    assert job.status == "failed"
    assert job.result_json["error_code"] == code


def test_a_job_claimed_elsewhere_is_not_run_twice(monkeypatch) -> None:
    project_id = uuid4()
    job = _queued(project_id)
    calls = []
    monkeypatch.setattr(
        TerrainAnalysisService, "analyze_partitions", staticmethod(lambda *_args: calls.append(1) or {})
    )
    monkeypatch.setattr(SelectionStatisticsJobService, "claim", staticmethod(lambda *_args: False))

    assert SelectionStatisticsJobService.run_once(FakeSession(project_id, [job])) == 0
    assert calls == []


def test_routes_worker_guest_access_contract_and_client_are_wired() -> None:
    routes = (ROOT / "backend/app/api/routes/datasets.py").read_text(encoding="utf-8")
    main = (ROOT / "backend/app/main.py").read_text(encoding="utf-8")
    contracts = (ROOT / "docs/API_CONTRACTS.md").read_text(encoding="utf-8")
    client = read_feature("datasets")
    hook = read_feature("map_workspace")

    for path in ("/datasets/raster/terrain/select/jobs", "/datasets/raster/flood-hazard/select/jobs"):
        assert f'"{path}",' in routes
        assert path in contracts
        assert path.removeprefix("/datasets") in main
        assert path in client
    assert "SelectionStatisticsJobService.run(" in main
    assert "queueTerrainPartitions" in hook and "queueFloodHazardPartitions" in hook
    assert module.JOB_TYPE == "selection.statistics"
