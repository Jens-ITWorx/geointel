"""Keep the in-process polling workers running and observable.

The AOI and analysis workers poll PostgreSQL from an asyncio task. Without
supervision, one exception outside the per-job handler (a database restart
during the poll query or the claim commit) ends the task. Nothing awaited it
until shutdown, so queued work then sat untouched while readiness stayed
green. ``run_polling_loop`` keeps polling with a bounded backoff, and
``worker_readiness`` reports a worker that stopped without being asked to.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

logger = logging.getLogger("geointel.worker_supervision")

MAX_ERROR_BACKOFF_SECONDS = 60.0


@dataclass
class WorkerState:
    name: str
    running: bool = False
    stop_requested: bool = False
    consecutive_failures: int = 0
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    last_error_type: str | None = None


_STATES: dict[str, WorkerState] = {}


def worker_states() -> dict[str, WorkerState]:
    return dict(_STATES)


def reset_worker_states() -> None:
    """Forget every registered worker; used by tests."""

    _STATES.clear()


def error_backoff_seconds(poll_seconds: float, consecutive_failures: int) -> float:
    """Exponential wait after a failed poll, capped so recovery stays prompt."""

    base = max(float(poll_seconds), 1.0)
    exponent = max(consecutive_failures - 1, 0)
    return min(MAX_ERROR_BACKOFF_SECONDS, base * (2 ** min(exponent, 16)))


async def _wait(stop_event: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=seconds)
    except TimeoutError:
        pass


async def run_polling_loop(
    name: str,
    run_once: Callable[[], int],
    stop_event: asyncio.Event,
    poll_seconds: float,
) -> None:
    """Call ``run_once`` in a thread until ``stop_event`` is set.

    ``run_once`` returns the amount of work it did; the loop sleeps
    ``poll_seconds`` when that is zero. An exception from ``run_once`` is
    logged and followed by a bounded exponential backoff instead of ending
    the worker.
    """

    state = WorkerState(name=name, running=True)
    _STATES[name] = state
    try:
        while not stop_event.is_set():
            try:
                processed = await asyncio.to_thread(run_once)
            except Exception as exc:
                state.consecutive_failures += 1
                state.last_failure_at = datetime.now(timezone.utc)
                state.last_error_type = type(exc).__name__
                delay = error_backoff_seconds(poll_seconds, state.consecutive_failures)
                logger.exception(
                    "Worker poll failed worker=%s consecutive_failures=%s retry_in_seconds=%.1f",
                    name,
                    state.consecutive_failures,
                    delay,
                )
                await _wait(stop_event, delay)
                continue
            if state.consecutive_failures:
                logger.info(
                    "Worker recovered worker=%s after_failures=%s",
                    name,
                    state.consecutive_failures,
                )
            state.consecutive_failures = 0
            state.last_success_at = datetime.now(timezone.utc)
            if not processed:
                await _wait(stop_event, poll_seconds)
    finally:
        state.running = False
        state.stop_requested = stop_event.is_set()
        if not state.stop_requested:
            logger.error("Worker stopped without a stop request worker=%s", name)


def worker_readiness() -> str:
    """Readiness value for the registered workers.

    ``degraded`` when a worker ended without a stop request. ``ok:retrying``
    while a worker is backing off after failed polls: the database checks
    report the usual cause, and the worker resumes on its own. The value
    carries only worker names, never error text.
    """

    stopped = sorted(
        state.name
        for state in _STATES.values()
        if not state.running and not state.stop_requested
    )
    if stopped:
        return "degraded"
    retrying = sorted(
        state.name for state in _STATES.values() if state.running and state.consecutive_failures
    )
    if retrying:
        return "ok:retrying:" + ",".join(retrying)
    return "ok"
