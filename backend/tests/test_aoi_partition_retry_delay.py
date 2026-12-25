from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import MultiPolygon, box

from app.services.aoi_operation_service import AoiOperationService


def test_retry_delay_doubles_from_the_base_and_is_capped() -> None:
    delay = AoiOperationService.partition_retry_delay_seconds
    assert delay(0) == 0
    assert delay(1) == AoiOperationService.PARTITION_RETRY_BASE_SECONDS
    assert delay(2) == 2 * AoiOperationService.PARTITION_RETRY_BASE_SECONDS
    assert delay(3) == 4 * AoiOperationService.PARTITION_RETRY_BASE_SECONDS
    assert delay(40) == AoiOperationService.PARTITION_RETRY_MAX_SECONDS


def test_due_clause_covers_every_attempt_count_up_to_the_cap() -> None:
    steps = AoiOperationService._retry_delay_steps()
    assert AoiOperationService.partition_retry_delay_seconds(steps) == AoiOperationService.PARTITION_RETRY_MAX_SECONDS
    assert AoiOperationService.partition_retry_delay_seconds(steps - 1) < AoiOperationService.PARTITION_RETRY_MAX_SECONDS


POSTGIS_URL = os.environ.get("GEOINTEL_TEST_POSTGIS_URL")


@pytest.mark.skipif(not POSTGIS_URL, reason="set GEOINTEL_TEST_POSTGIS_URL to an empty PostGIS database")
def test_worker_claims_skip_partitions_waiting_out_their_retry_delay() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.db.base import Base
    import app.models  # noqa: F401  registers every table on Base.metadata
    from app.models import AoiOperation, AoiOperationPartition, Project

    engine = create_engine(POSTGIS_URL)
    Base.metadata.create_all(engine)
    try:
        now = datetime.now(timezone.utc)
        geometry = from_shape(MultiPolygon([box(5.0, 51.0, 5.1, 51.1)]), srid=4326)
        with Session(engine) as db:
            project = Project(id=uuid4(), name="retry-delay")
            operation = AoiOperation(
                id=uuid4(),
                project_id=project.id,
                operation_type="analyze",
                status="running",
                geometry=geometry,
                request_json={},
                plan_json={},
            )
            waiting = AoiOperationPartition(
                id=uuid4(), operation_id=operation.id, partition_key="a", provider_key="p",
                product_key="x", ordinal=0, status="queued", geometry=geometry,
                attempt_count=1, updated_at=now - timedelta(seconds=10),
            )
            fresh = AoiOperationPartition(
                id=uuid4(), operation_id=operation.id, partition_key="b", provider_key="p",
                product_key="x", ordinal=1, status="queued", geometry=geometry, attempt_count=0,
            )
            # The models declare foreign keys without relationships, so the
            # unit of work does not order the inserts: flush parents first.
            db.add(project)
            db.flush()
            db.add(operation)
            db.flush()
            db.add_all([waiting, fresh])
            db.commit()

            # The worker passes over the waiting partition and takes the fresh one.
            assert AoiOperationService.has_work_due(db, operation.id, now) is True
            claimed = AoiOperationService.claim_next(
                db, project.id, operation.id, respect_retry_delay=True
            )
            assert claimed.id == fresh.id

            # With only the waiting partition pending, the worker has nothing to do.
            claimed.status = "success"
            db.commit()
            assert AoiOperationService.has_work_due(db, operation.id, datetime.now(timezone.utc)) is False
            assert (
                AoiOperationService.claim_next(db, project.id, operation.id, respect_retry_delay=True)
                is None
            )

            # Once the delay has elapsed the partition is due again.
            later = datetime.now(timezone.utc) + timedelta(
                seconds=AoiOperationService.partition_retry_delay_seconds(1) + 1
            )
            assert AoiOperationService.has_work_due(db, operation.id, later) is True

            # An operator request ignores the delay.
            manual = AoiOperationService.claim_next(db, project.id, operation.id)
            assert manual.id == waiting.id
            assert manual.attempt_count == 2

            # A retryable failure requeues it with a fresh, longer delay.
            AoiOperationService.fail(
                db, project.id, operation.id, manual.id, "upstream unavailable", True, {}
            )
            db.refresh(manual)
            assert manual.status == "queued"
            assert AoiOperationService.has_work_due(db, operation.id, datetime.now(timezone.utc)) is False
            assert AoiOperationService.has_work_due(
                db,
                operation.id,
                datetime.now(timezone.utc)
                + timedelta(seconds=AoiOperationService.partition_retry_delay_seconds(2) + 1),
            ) is True
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
