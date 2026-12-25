"""Selection statistics over stored raster partitions, as a background job.

Terrain and flood-hazard statistics for a province walk hundreds of stored
raster partitions. Answering that inside the HTTP request held a request
thread for minutes, and a proxy timeout or a deploy restart lost the work
while the operator saw only a spinner. The operator now queues a
``selection.statistics`` job and polls it; the result is the same response
body the synchronous endpoint returns, stored on the job.

The jobs run in their own polling lane, one at a time: a partitioned analysis
holds up to one raster mosaic in memory, and the GPU analysis lane beside it
must not wait behind a statistics run, nor the other way round.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ValidationError

from app.core.errors import AppError
from app.db.session import SessionLocal
from app.models import Job, Project
from app.schemas.dhmv import TerrainPartitionSelectionRequest
from app.schemas.flood_hazard import FloodHazardPartitionSelectionRequest
from app.schemas.job import JobRead
from app.services.worker_supervision import run_polling_loop

logger = logging.getLogger("geointel.selection_statistics")

JOB_TYPE = "selection.statistics"

_REQUESTS: dict[str, type[BaseModel]] = {
    "terrain": TerrainPartitionSelectionRequest,
    "flood_hazard": FloodHazardPartitionSelectionRequest,
}


class SelectionStatisticsJobService:
    """Queue, run and report partitioned selection statistics."""

    @staticmethod
    def enqueue(db, project_id: UUID, kind: str, payload: BaseModel) -> JobRead:
        if kind not in _REQUESTS:
            raise AppError(
                code="SELECTION_STATISTICS_KIND_UNKNOWN",
                message="Unknown selection statistics kind",
                details={"kind": kind},
                status_code=400,
            )
        if db.get(Project, project_id) is None:
            raise AppError(code="PROJECT_NOT_FOUND", message="Project not found", status_code=404)
        job = Job(
            job_type=JOB_TYPE,
            status="queued",
            project_id=project_id,
            parameters_json={
                "kind": kind,
                "request": jsonable_encoder(payload.model_dump(mode="json")),
            },
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        return JobRead.model_validate(job)

    @staticmethod
    def _analyze(db, job: Job) -> dict[str, Any]:
        # Imported lazily: the analysis services pull in rasterio and the
        # acquisition services, which the worker module must not load at import.
        from app.services.flood_hazard_analysis_service import FloodHazardAnalysisService
        from app.services.terrain_analysis_service import TerrainAnalysisService

        parameters = job.parameters_json if isinstance(job.parameters_json, dict) else {}
        kind = str(parameters.get("kind") or "")
        request_type = _REQUESTS.get(kind)
        if request_type is None or job.project_id is None:
            raise AppError(
                code="SELECTION_STATISTICS_KIND_UNKNOWN",
                message="Unknown selection statistics kind",
                details={"kind": kind},
                status_code=400,
            )
        try:
            payload = request_type.model_validate(parameters.get("request") or {})
        except ValidationError as exc:
            raise AppError(
                code="SELECTION_STATISTICS_REQUEST_INVALID",
                message="The queued selection statistics request is invalid",
                details={"errors": exc.errors(include_url=False, include_context=False)},
                status_code=422,
            ) from exc
        service = TerrainAnalysisService if kind == "terrain" else FloodHazardAnalysisService
        return jsonable_encoder(service.analyze_partitions(db, job.project_id, payload))

    @staticmethod
    def claim(db, job: Job) -> bool:
        claimed = (
            db.query(Job)
            .filter(Job.id == job.id, Job.status == "queued")
            .update(
                {Job.status: "running", Job.started_at: datetime.now(timezone.utc)},
                synchronize_session=False,
            )
        )
        db.commit()
        if not claimed:
            return False
        db.refresh(job)
        return True

    @staticmethod
    def _finish(db, job: Job, *, status: str, result: dict | None, error: str | None) -> None:
        job.status = status
        job.result_json = result
        job.error_message = error
        job.finished_at = datetime.now(timezone.utc)
        db.add(job)
        db.commit()

    @staticmethod
    def run_job(db, job: Job) -> None:
        try:
            result = SelectionStatisticsJobService._analyze(db, job)
        except AppError as exc:
            db.rollback()
            SelectionStatisticsJobService._finish(
                db,
                job,
                status="failed",
                result={"error_code": exc.code, "details": jsonable_encoder(exc.details or {})},
                error=exc.message,
            )
            return
        except Exception:
            logger.exception("Selection statistics job failed job_id=%s", job.id)
            db.rollback()
            SelectionStatisticsJobService._finish(
                db,
                job,
                status="failed",
                result={"error_code": "SELECTION_STATISTICS_INTERNAL_ERROR"},
                error="Unexpected selection statistics failure",
            )
            return
        SelectionStatisticsJobService._finish(db, job, status="success", result=result, error=None)

    @staticmethod
    def run_once(db=None) -> int:
        """Run the oldest queued statistics job, if any. Returns 0 or 1."""

        owns_session = db is None
        session = db if db is not None else SessionLocal()
        try:
            job = (
                session.query(Job)
                .filter(Job.status == "queued", Job.job_type == JOB_TYPE)
                .order_by(Job.created_at)
                .first()
            )
            if job is None or not SelectionStatisticsJobService.claim(session, job):
                return 0
            SelectionStatisticsJobService.run_job(session, job)
            return 1
        finally:
            if owns_session:
                session.close()

    @staticmethod
    async def run(stop_event: asyncio.Event, poll_seconds: float) -> None:
        await run_polling_loop(
            "selection_statistics", SelectionStatisticsJobService.run_once, stop_event, poll_seconds
        )
