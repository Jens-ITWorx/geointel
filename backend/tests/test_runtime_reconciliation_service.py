from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from app.models import AnalysisRun, AoiOperation, AoiOperationPartition, Job
from app.services.runtime_reconciliation_service import RuntimeReconciliationService


def test_reconciliation_terminalizes_only_running_work() -> None:
    db = MagicMock()
    requeued_statistics = MagicMock()
    jobs = MagicMock()
    runs = MagicMock()
    resumable_partitions = MagicMock()
    exhausted_partitions = MagicMock()
    operations = MagicMock()
    requeued_statistics.filter.return_value.update.return_value = 4
    jobs.filter.return_value.update.return_value = 5
    runs.filter.return_value.update.return_value = 2
    resumable_partitions.filter.return_value.update.return_value = 3
    exhausted_partitions.filter.return_value.update.return_value = 1
    operations.filter.return_value.update.return_value = 2
    db.query.side_effect = [requeued_statistics, jobs, runs, resumable_partitions, exhausted_partitions, operations]
    finished_at = datetime(2026, 7, 17, 20, 0, tzinfo=timezone.utc)

    result = RuntimeReconciliationService.reconcile(
        db,
        finished_at=finished_at,
    )

    assert result.interrupted_jobs == 5
    assert result.requeued_statistics_jobs == 4
    assert result.interrupted_analysis_runs == 2
    assert result.resumed_aoi_partitions == 3
    assert result.exhausted_aoi_partitions == 1
    jobs.filter.assert_called_once()
    runs.filter.assert_called_once()
    resumable_partitions.filter.assert_called_once()
    exhausted_partitions.filter.assert_called_once()
    operations.filter.assert_called_once()
    job_values = jobs.filter.return_value.update.call_args.args[0]
    run_values = runs.filter.return_value.update.call_args.args[0]
    assert job_values[Job.status] == "failed"
    assert job_values[Job.finished_at] == finished_at
    assert "PROCESS_INTERRUPTED" in job_values[Job.error_message]
    statistics_values = requeued_statistics.filter.return_value.update.call_args.args[0]
    assert statistics_values == {Job.status: "queued", Job.started_at: None}
    assert run_values[AnalysisRun.status] == "failed"
    assert run_values[AnalysisRun.finished_at] == finished_at
    assert "PROCESS_INTERRUPTED" in run_values[AnalysisRun.error_message]
    resumed_values = resumable_partitions.filter.return_value.update.call_args.args[0]
    exhausted_values = exhausted_partitions.filter.return_value.update.call_args.args[0]
    operation_values = operations.filter.return_value.update.call_args.args[0]
    assert resumed_values[AoiOperationPartition.status] == "queued"
    assert exhausted_values[AoiOperationPartition.status] == "failed"
    assert operation_values[AoiOperation.status] == "queued"
    db.commit.assert_called_once_with()


def test_startup_reconciliation_is_enabled_only_in_all_in_one_runtime() -> None:
    start_script = (
        __import__("pathlib").Path(__file__).resolve().parents[2]
        / "deploy"
        / "unraid"
        / "all-in-one-start.sh"
    ).read_text(encoding="utf-8")

    assert (
        'GEOINTEL_RECONCILE_INTERRUPTED_RUNS_ON_STARTUP:-true'
        in start_script
    )


def test_reconciliation_preserves_managed_aoi_attempts_and_linked_jobs() -> None:
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session

    with Session(create_engine("sqlite://")) as db:
        for statement in (
            "CREATE TABLE jobs (id TEXT PRIMARY KEY, job_type TEXT, status TEXT, started_at TEXT, finished_at TEXT, error_message TEXT)",
            "CREATE TABLE analysis_runs (id TEXT PRIMARY KEY, status TEXT, finished_at TEXT, error_message TEXT)",
            "CREATE TABLE aoi_operations (id TEXT PRIMARY KEY, status TEXT, plan_json JSON, updated_at TEXT)",
            (
                "CREATE TABLE aoi_operation_partitions (id TEXT PRIMARY KEY, operation_id TEXT, child_job_id TEXT, "
                "status TEXT, attempt_count INT, max_attempts INT, started_at TEXT, finished_at TEXT, "
                "error_message TEXT, updated_at TEXT)"
            ),
        ):
            db.execute(text(statement))
        db.execute(text("INSERT INTO aoi_operations (id, status, plan_json) VALUES (:id, :status, :plan)"), [
            {"id": "managed", "status": "running", "plan": '{"publish_vector_layer": true}'},
            {"id": "replayable", "status": "running", "plan": '{"acquisition_resume_key": "key"}'},
            {"id": "ordinary", "status": "running", "plan": "{}"},
        ])
        for table, identifiers in (
            ("jobs", ("managed-job", "replayable-job", "ordinary-job", "independent-job", "statistics-job")),
            ("analysis_runs", ("analysis",)),
        ):
            db.execute(text(f"INSERT INTO {table} (id, status) VALUES (:id, 'running')"), [
                {"id": identifier} for identifier in identifiers
            ])
        db.execute(text(
            "INSERT INTO aoi_operation_partitions (id, operation_id, child_job_id, status, attempt_count, max_attempts) "
            "VALUES (:id, :operation, :job, :status, :attempts, 2)"
        ), [
            {"id": "managed-running", "operation": "managed", "job": "managed-job", "status": "running", "attempts": 2},
            {"id": "replayable-running", "operation": "replayable", "job": "replayable-job", "status": "running", "attempts": 2},
            {"id": "managed-queued", "operation": "managed", "job": None, "status": "queued", "attempts": 0},
            {"id": "ordinary-running", "operation": "ordinary", "job": "ordinary-job", "status": "running", "attempts": 1},
            {"id": "ordinary-exhausted", "operation": "ordinary", "job": None, "status": "running", "attempts": 2},
        ])
        db.execute(text(
            "UPDATE jobs SET job_type = 'selection.statistics', started_at = '2026-12-23' WHERE id = 'statistics-job'"
        ))
        db.commit()
        result = RuntimeReconciliationService.reconcile(db)

        assert result.interrupted_jobs == 2
        assert result.requeued_statistics_jobs == 1
        assert db.execute(text(
            "SELECT status, started_at, finished_at FROM jobs WHERE id = 'statistics-job'"
        )).one() == ("queued", None, None)
        assert result.interrupted_analysis_runs == 1
        assert result.resumed_aoi_partitions == 1
        assert result.exhausted_aoi_partitions == 1
        assert db.execute(text(
            "SELECT status, finished_at, error_message FROM jobs WHERE id = 'managed-job'"
        )).one() == ("running", None, None)
        assert dict(db.execute(text("SELECT id, status FROM aoi_operations")).all()) == {
            "managed": "running", "replayable": "running", "ordinary": "queued",
        }
        assert db.execute(text(
            "SELECT status, attempt_count, error_message FROM aoi_operation_partitions WHERE id = 'managed-running'"
        )).one() == ("running", 2, None)
        assert db.execute(text(
            "SELECT status, attempt_count, error_message FROM aoi_operation_partitions WHERE id = 'replayable-running'"
        )).one() == ("running", 2, None)
        assert db.execute(text(
            "SELECT status, finished_at, error_message FROM jobs WHERE id = 'replayable-job'"
        )).one() == ("running", None, None)
