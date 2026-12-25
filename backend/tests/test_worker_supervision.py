from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.api.routes import health
from app.main import app
from app.services import worker_supervision
from app.services.worker_supervision import (
    MAX_ERROR_BACKOFF_SECONDS,
    error_backoff_seconds,
    run_polling_loop,
    worker_readiness,
)

READY_DATABASE = {
    "database": "ok",
    "postgis": "ok:3.4",
    "migration": "ok:202612020001",
}


@pytest.fixture(autouse=True)
def _clean_registry():
    worker_supervision.reset_worker_states()
    yield
    worker_supervision.reset_worker_states()


def test_backoff_grows_and_is_capped() -> None:
    assert error_backoff_seconds(2.0, 1) == 2.0
    assert error_backoff_seconds(2.0, 2) == 4.0
    assert error_backoff_seconds(2.0, 3) == 8.0
    assert error_backoff_seconds(2.0, 50) == MAX_ERROR_BACKOFF_SECONDS
    assert error_backoff_seconds(0.0, 1) == 1.0


def test_worker_survives_a_failed_poll_and_recovers(monkeypatch) -> None:
    monkeypatch.setattr(worker_supervision, "error_backoff_seconds", lambda *_: 0.01)
    calls = []
    readiness_during_failure = []

    async def scenario() -> None:
        stop = asyncio.Event()

        def run_once() -> int:
            calls.append(len(calls))
            if len(calls) <= 2:
                raise RuntimeError("database restarted")
            if len(calls) == 3:
                readiness_during_failure.append(worker_readiness())
            if len(calls) >= 4:
                stop.set()
            return 0

        await asyncio.wait_for(run_polling_loop("test", run_once, stop, 0.01), timeout=5)

    asyncio.run(scenario())

    assert len(calls) == 4
    assert readiness_during_failure == ["ok:retrying:test"]
    state = worker_supervision.worker_states()["test"]
    assert state.consecutive_failures == 0
    assert state.last_error_type == "RuntimeError"
    assert state.stop_requested is True
    assert worker_readiness() == "ok"


class _Fatal(BaseException):
    """Not an ``Exception``: escapes the loop like a cancellation would."""


def test_worker_that_ends_without_stop_request_degrades_readiness() -> None:
    async def scenario() -> None:
        stop = asyncio.Event()

        def run_once() -> int:
            raise _Fatal()

        with pytest.raises(_Fatal):
            await run_polling_loop("dead", run_once, stop, 0.01)

    asyncio.run(scenario())

    assert worker_readiness() == "degraded"


def test_readiness_reports_a_dead_worker(monkeypatch) -> None:
    monkeypatch.setattr(health, "_database_checks", lambda: READY_DATABASE.copy())
    monkeypatch.setattr(health, "_storage_check", lambda _: "ok")
    monkeypatch.setattr(health, "worker_readiness", lambda: "degraded")

    response = TestClient(app).get("/health/ready")

    assert response.status_code == 503
    assert response.json()["checks"]["workers"] == "degraded"


def test_readiness_stays_ok_while_a_worker_retries(monkeypatch) -> None:
    monkeypatch.setattr(health, "_database_checks", lambda: READY_DATABASE.copy())
    monkeypatch.setattr(health, "_storage_check", lambda _: "ok")
    monkeypatch.setattr(health, "worker_readiness", lambda: "ok:retrying:aoi")

    response = TestClient(app).get("/health/ready")

    assert response.status_code == 200
    assert response.json()["checks"]["workers"] == "ok:retrying:aoi"
