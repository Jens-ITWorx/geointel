"""Failures while recording a failed run are logged and never leave it running."""

from __future__ import annotations

import logging
from uuid import uuid4

import pytest

from app.core.errors import AppError
from app.models import AnalysisRun, Job
from app.services import run_failure
from app.services.detection_service import DetectionService
from app.services.segmentation_service import SegmentationService


class BrokenSession:
    """A request session whose transaction is unusable."""

    def rollback(self) -> None:
        raise RuntimeError("connection lost during rollback")

    def add(self, _item) -> None:
        pass

    def commit(self) -> None:
        raise RuntimeError("connection lost during commit")

    def refresh(self, _item) -> None:
        pass


class FreshSession:
    def __init__(self, rows: dict) -> None:
        self.rows = rows
        self.commits = 0
        self.closed = False

    def get(self, model, row_id):
        return self.rows.get((model, row_id))

    def add(self, _item) -> None:
        pass

    def commit(self) -> None:
        self.commits += 1

    def close(self) -> None:
        self.closed = True


def _running_pair() -> tuple[AnalysisRun, Job]:
    return AnalysisRun(id=uuid4(), status="running"), Job(id=uuid4(), status="running")


@pytest.mark.parametrize(
    ("service", "count_key"),
    [(DetectionService, "detection_count"), (SegmentationService, "segmentation_count")],
)
def test_broken_session_falls_back_to_a_fresh_session(monkeypatch, caplog, service, count_key) -> None:
    run, job = _running_pair()
    # Separate persisted copies: the fresh session must update by primary key.
    persisted_run = AnalysisRun(id=run.id, status="running")
    persisted_job = Job(id=job.id, status="running")
    fresh = FreshSession({(AnalysisRun, run.id): persisted_run, (Job, job.id): persisted_job})
    monkeypatch.setattr(run_failure, "_default_session_factory", lambda: fresh)

    with caplog.at_level(logging.DEBUG):
        recorded = service._fail_run_after_exception(
            BrokenSession(), run, job, RuntimeError("inference exploded"), fallback_code="INTERNAL_ERROR"
        )

    assert recorded is True
    assert persisted_run.status == "failed" and persisted_job.status == "failed"
    assert persisted_run.result_json == {"error_code": "INTERNAL_ERROR", "message": "Unexpected internal error during analysis run", count_key: 0}
    assert fresh.commits == 1 and fresh.closed
    messages = [record.getMessage() for record in caplog.records]
    original = next(record for record in caplog.records if record.getMessage().startswith("analysis_run_failed"))
    assert original.exc_info is not None and "inference exploded" in str(original.exc_info[1])
    assert any(message.startswith("analysis_run_rollback_failed") for message in messages)
    assert any(message.startswith("analysis_run_mark_failed_error") for message in messages)


def test_unrecoverable_failure_is_logged_critical_and_does_not_raise(monkeypatch, caplog) -> None:
    run, job = _running_pair()

    def no_database():
        raise RuntimeError("database unreachable")

    monkeypatch.setattr(run_failure, "_default_session_factory", no_database)

    with caplog.at_level(logging.DEBUG):
        recorded = DetectionService._fail_run_after_exception(
            BrokenSession(), run, job, AppError(code="X", message="boom", status_code=500), fallback_code="FALLBACK"
        )

    assert recorded is False
    stuck = [record for record in caplog.records if record.levelno == logging.CRITICAL]
    assert stuck and str(run.id) in stuck[0].getMessage()


def test_healthy_session_marks_failed_without_fallback(monkeypatch) -> None:
    run, job = _running_pair()

    class HealthySession:
        def rollback(self) -> None:
            pass

        def add(self, _item) -> None:
            pass

        def commit(self) -> None:
            pass

        def refresh(self, _item) -> None:
            pass

    monkeypatch.setattr(
        run_failure,
        "_default_session_factory",
        lambda: pytest.fail("fresh session must not be opened when the request session works"),
    )

    recorded = DetectionService._fail_run_after_exception(
        HealthySession(), run, job, AppError(code="DOMAIN", message="bounded", status_code=422), fallback_code="X"
    )

    assert recorded is True
    assert run.status == "failed" and job.status == "failed"
    assert run.error_message == "bounded"
