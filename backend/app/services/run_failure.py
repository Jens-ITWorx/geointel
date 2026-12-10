"""Record a failed analysis run after an unexpected exception.

The previous handlers swallowed every error raised while recording the
failure, so a broken session left the run in ``running`` with nothing in the
logs. This helper logs each step and falls back to a fresh session when the
request session can no longer commit.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any, Callable

from app.models import AnalysisRun, Job


def _default_session_factory():
    from app.db.session import SessionLocal

    return SessionLocal()


def _instance_id(instance: Any) -> Any:
    # Read the primary key before rollback expires the instance; afterwards an
    # attribute access may need a database round trip that can fail too.
    try:
        return instance.id
    except Exception:
        return None


def mark_failed_in_fresh_session(
    analysis_run_id: Any,
    job_id: Any,
    *,
    code: str,
    message: str,
    result: dict[str, Any],
    session_factory: Callable[[], Any] | None = None,
) -> None:
    session = (session_factory or _default_session_factory)()
    try:
        finished_at = datetime.now(UTC)
        for model, row_id in ((AnalysisRun, analysis_run_id), (Job, job_id)):
            if row_id is None:
                continue
            row = session.get(model, row_id)
            if row is None:
                continue
            row.status = "failed"
            row.finished_at = finished_at
            row.error_message = message
            row.result_json = result
            session.add(row)
        session.commit()
    finally:
        session.close()


def fail_run_after_exception(
    db: Any,
    analysis_run: AnalysisRun,
    job: Job,
    exc: Exception,
    *,
    fallback_code: str,
    mark_failed: Callable[..., None],
    logger: logging.Logger,
    count_key: str,
    session_factory: Callable[[], Any] | None = None,
) -> bool:
    """Persist ``failed`` for the run and job; return whether that succeeded."""

    analysis_run_id = _instance_id(analysis_run)
    job_id = _instance_id(job)
    code = str(getattr(exc, "code", None) or fallback_code)
    message = str(getattr(exc, "message", None) or "Unexpected internal error during analysis run")
    logger.error(
        "analysis_run_failed analysis_run_id=%s job_id=%s code=%s",
        analysis_run_id,
        job_id,
        code,
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    try:
        db.rollback()
    except Exception:
        logger.warning("analysis_run_rollback_failed analysis_run_id=%s", analysis_run_id, exc_info=True)
    try:
        mark_failed(db, analysis_run, job, code=code, message=message)
        return True
    except Exception:
        logger.exception(
            "analysis_run_mark_failed_error analysis_run_id=%s job_id=%s; retrying in a fresh session",
            analysis_run_id,
            job_id,
        )
    try:
        mark_failed_in_fresh_session(
            analysis_run_id,
            job_id,
            code=code,
            message=message,
            result={"error_code": code, "message": message, count_key: 0},
            session_factory=session_factory,
        )
        return True
    except Exception:
        logger.critical(
            "analysis_run_stuck_running analysis_run_id=%s job_id=%s: the failed state could not be "
            "persisted; startup runtime reconciliation will mark it interrupted",
            analysis_run_id,
            job_id,
            exc_info=True,
        )
        return False
