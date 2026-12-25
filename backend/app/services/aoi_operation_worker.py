from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future
from datetime import datetime, timezone
from typing import ClassVar

from app.db.session import SessionLocal
from app.models import AoiOperation
from app.services.aoi_operation_executor import AoiOperationExecutor
from app.services.aoi_operation_service import AoiOperationService
from app.services.official_vector_acquisition_service import (
    OfficialVectorAcquisitionService,
)
from app.services.worker_supervision import run_polling_loop

logger = logging.getLogger("geointel.aoi_worker")


class AoiOperationWorker:
    """Advance queued AOI operations, one lane per source provider.

    A partition can take minutes when a source pages through a dense area.
    Each upstream service therefore runs in its own lane: a slow building
    download no longer holds back land cover or elevation for the same
    selection, while one service is never asked for two partitions at once.
    """

    MAX_LANES = 6
    ACTIVE_OPERATION_LIMIT = 50

    _lock = threading.Lock()
    _lanes: ClassVar[dict[str, Future]] = {}
    _stop = threading.Event()

    @staticmethod
    def _provider(operation: AoiOperation) -> str:
        """Lane key: the upstream service an operation's partitions call.

        Official vector products come from many independent services (SPW
        ArcGIS, SIGEC, AAPD, NGI, INBO, DOV, Brussels WFS); they share a lane
        only when they share an endpoint kind.
        """

        request = operation.request_json or {}
        provider = str(request.get("provider_key") or "unknown")
        if provider == "official_vector":
            product = OfficialVectorAcquisitionService._products().get(str(request.get("product_key") or ""))
            if product is not None:
                return f"{provider}:{product.endpoint_kind}"
        return provider

    @staticmethod
    def _active_operations(db) -> list[AoiOperation]:
        return (
            db.query(AoiOperation)
            .filter(AoiOperation.status.in_(("queued", "running")))
            .order_by(AoiOperation.created_at)
            .limit(AoiOperationWorker.ACTIVE_OPERATION_LIMIT)
            .all()
        )

    @staticmethod
    def run_provider_once(provider_key: str) -> int:
        """Advance every due operation of one provider by one partition.

        Returns how many operations were advanced. An operation whose only
        remaining partitions are waiting out a retry delay is skipped.
        """

        db = SessionLocal()
        try:
            rows = [
                operation for operation in AoiOperationWorker._active_operations(db)
                if AoiOperationWorker._provider(operation) == provider_key
            ]
            advanced = 0
            now = datetime.now(timezone.utc)
            for operation in rows:
                if AoiOperationWorker._stop.is_set():
                    break
                if not AoiOperationService.has_work_due(db, operation.id, now):
                    continue
                advanced += 1
                try:
                    AoiOperationExecutor.execute_next(
                        db, operation.project_id, operation.id, respect_retry_delay=True
                    )
                except Exception:
                    db.rollback()
                    logger.exception("AOI partition execution failed operation_id=%s", operation.id)
            return advanced
        finally:
            db.close()

    @staticmethod
    def _run_lane(provider_key: str) -> None:
        # Keep the lane while its provider has work due; the polling loop
        # starts a new lane when more work arrives later.
        while not AoiOperationWorker._stop.is_set():
            try:
                if not AoiOperationWorker.run_provider_once(provider_key):
                    return
            except Exception:
                logger.exception("AOI worker lane failed provider=%s", provider_key)
                return

    @staticmethod
    def due_providers() -> list[str]:
        db = SessionLocal()
        try:
            now = datetime.now(timezone.utc)
            providers: list[str] = []
            for operation in AoiOperationWorker._active_operations(db):
                provider = AoiOperationWorker._provider(operation)
                if provider not in providers and AoiOperationService.has_work_due(db, operation.id, now):
                    providers.append(provider)
            return providers
        finally:
            db.close()

    @staticmethod
    def run_once(submit: Callable[[str], Future] | None = None) -> int:
        """Start a lane for each provider with work due and no lane yet.

        Returns how many lanes were started, so the polling loop sleeps
        while the running lanes work through their providers.
        """

        with AoiOperationWorker._lock:
            for provider, future in list(AoiOperationWorker._lanes.items()):
                if future.done():
                    del AoiOperationWorker._lanes[provider]
            free = AoiOperationWorker.MAX_LANES - len(AoiOperationWorker._lanes)
            if free <= 0 or AoiOperationWorker._stop.is_set():
                return 0
            started = 0
            for provider in AoiOperationWorker.due_providers():
                if started >= free:
                    break
                if provider in AoiOperationWorker._lanes:
                    continue
                future = (submit or AoiOperationWorker._start_lane)(provider)
                AoiOperationWorker._lanes[provider] = future
                started += 1
            return started

    @staticmethod
    def _start_lane(provider_key: str) -> Future:
        # Daemon threads: a deploy stops the backend within its quiesce window
        # even while a lane is paging through a dense area. The interrupted
        # partition stays running and is requeued by runtime reconciliation.
        future: Future = Future()

        def lane() -> None:
            try:
                AoiOperationWorker._run_lane(provider_key)
            finally:
                future.set_result(None)

        threading.Thread(target=lane, name=f"geointel-aoi-lane-{provider_key}", daemon=True).start()
        return future

    @staticmethod
    async def run(stop_event: asyncio.Event, poll_seconds: float) -> None:
        AoiOperationWorker._stop.clear()
        try:
            await run_polling_loop("aoi", AoiOperationWorker.run_once, stop_event, poll_seconds)
        finally:
            # Lanes take no further work. A partition still running is not
            # awaited; reconciliation requeues it when the backend starts.
            AoiOperationWorker._stop.set()
            with AoiOperationWorker._lock:
                AoiOperationWorker._lanes.clear()
