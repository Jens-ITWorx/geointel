from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from app.models import AnalysisRun, AoiOperation, AoiOperationPartition, Job
from sqlalchemy import or_, select
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class ReconciliationResult:
    interrupted_jobs: int
    interrupted_analysis_runs: int
    resumed_aoi_partitions: int
    exhausted_aoi_partitions: int
    requeued_statistics_jobs: int = 0


class RuntimeReconciliationService:
    ERROR_MESSAGE = (
        "PROCESS_INTERRUPTED: the GeoIntel process restarted before this work "
        "reached a terminal state"
    )

    @staticmethod
    def reconcile(
        db: Session,
        *,
        finished_at: datetime | None = None,
    ) -> ReconciliationResult:
        resolved_finished_at = finished_at or datetime.now(timezone.utc)
        # The managed executor owns these claims. Its operation lock is
        # released by a dead process, so it can resume the exact running
        # attempt and reconcile any provider output that was already committed.
        publishes_vector_layer = AoiOperation.plan_json["publish_vector_layer"].as_boolean()
        acquisition_resume_key = AoiOperation.plan_json["acquisition_resume_key"].as_string()
        managed_operations = select(AoiOperation.id).where(
            AoiOperation.status.in_(("queued", "running")),
            or_(publishes_vector_layer.is_(True), acquisition_resume_key.is_not(None)),
        )
        managed_jobs = select(AoiOperationPartition.child_job_id).where(
            AoiOperationPartition.operation_id.in_(managed_operations),
            AoiOperationPartition.child_job_id.is_not(None),
        )
        # Selection statistics only read stored partitions: an interrupted run
        # is simply queued again instead of failing the operator's request.
        requeued_statistics_jobs = db.query(Job).filter(
            Job.status == "running", Job.job_type == "selection.statistics"
        ).update(
            {Job.status: "queued", Job.started_at: None},
            synchronize_session=False,
        )
        interrupted_jobs = (
            db.query(Job)
            .filter(Job.status == "running", Job.id.not_in(managed_jobs))
            .update(
                {
                    Job.status: "failed",
                    Job.finished_at: resolved_finished_at,
                    Job.error_message: RuntimeReconciliationService.ERROR_MESSAGE,
                },
                synchronize_session=False,
            )
        )
        interrupted_analysis_runs = (
            db.query(AnalysisRun)
            .filter(AnalysisRun.status == "running")
            .update(
                {
                    AnalysisRun.status: "failed",
                    AnalysisRun.finished_at: resolved_finished_at,
                    AnalysisRun.error_message: RuntimeReconciliationService.ERROR_MESSAGE,
                },
                synchronize_session=False,
            )
        )
        resumed_aoi_partitions = (
            db.query(AoiOperationPartition)
            .filter(
                AoiOperationPartition.status == "running",
                AoiOperationPartition.operation_id.not_in(managed_operations),
                AoiOperationPartition.attempt_count < AoiOperationPartition.max_attempts,
            )
            .update(
                {
                    AoiOperationPartition.status: "queued",
                    AoiOperationPartition.error_message: RuntimeReconciliationService.ERROR_MESSAGE,
                    AoiOperationPartition.started_at: None,
                },
                synchronize_session=False,
            )
        )
        exhausted_aoi_partitions = (
            db.query(AoiOperationPartition)
            .filter(
                AoiOperationPartition.status == "running",
                AoiOperationPartition.operation_id.not_in(managed_operations),
                AoiOperationPartition.attempt_count >= AoiOperationPartition.max_attempts,
            )
            .update(
                {
                    AoiOperationPartition.status: "failed",
                    AoiOperationPartition.finished_at: resolved_finished_at,
                    AoiOperationPartition.error_message: RuntimeReconciliationService.ERROR_MESSAGE,
                },
                synchronize_session=False,
            )
        )
        db.query(AoiOperation).filter(
            AoiOperation.status == "running", AoiOperation.id.not_in(managed_operations)
        ).update(
            {AoiOperation.status: "queued"}, synchronize_session=False
        )
        db.commit()
        return ReconciliationResult(
            interrupted_jobs=interrupted_jobs,
            interrupted_analysis_runs=interrupted_analysis_runs,
            resumed_aoi_partitions=resumed_aoi_partitions,
            exhausted_aoi_partitions=exhausted_aoi_partitions,
            requeued_statistics_jobs=requeued_statistics_jobs,
        )
