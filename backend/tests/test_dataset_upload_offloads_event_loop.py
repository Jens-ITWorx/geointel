"""Dataset upload parsing and persistence must not block the event loop.

The API process runs the AOI and analysis workers as tasks on the same event
loop, so a multi-second GeoJSON parse inside ``async def upload_dataset``
froze every other request and worker until it finished.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from uuid import uuid4

from app.models import Project, VectorFeature
from app.services.dataset_service import DatasetService
from app.services.vector_feature_service import VectorFeatureService
from tests.test_sprint7a_persistence_foundation import FakeSession

BLOCKING_SECONDS = 0.4


def test_upload_geometry_work_runs_off_the_event_loop(monkeypatch, tmp_path) -> None:
    project_id = uuid4()
    db = FakeSession(objects={(Project, project_id): Project(id=project_id, name="Mol")})
    payload = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"class": "building"},
                "geometry": {"type": "Point", "coordinates": [5.11, 51.19]},
            }
        ],
    }
    storage_path = tmp_path / "buildings.geojson"
    storage_path.write_text(json.dumps(payload), encoding="utf-8")

    class Upload:
        filename = "buildings.geojson"
        content_type = "application/geo+json"

        async def read(self, _size: int) -> bytes:
            return b""

    async def persist_upload_file(**_kwargs):
        return {
            "storage_path": str(storage_path),
            "original_filename": "buildings.geojson",
            "stored_filename": "buildings.geojson",
            "content_type": "application/geo+json",
            "size_bytes": storage_path.stat().st_size,
            "checksum_sha256": "0" * 64,
        }

    monkeypatch.setattr("app.services.dataset_service.StorageService.persist_upload_file", persist_upload_file)

    original_persist = VectorFeatureService.persist_geojson_features
    work_threads: list[int] = []

    def slow_persist(**kwargs):
        # Stand-in for a large synchronous parse/validate/insert.
        work_threads.append(threading.get_ident())
        time.sleep(BLOCKING_SECONDS)
        return original_persist(**kwargs)

    monkeypatch.setattr(VectorFeatureService, "persist_geojson_features", slow_persist)

    async def scenario() -> tuple[object, int, int]:
        loop_thread = threading.get_ident()
        ticks = 0
        stop = asyncio.Event()

        async def heartbeat() -> None:
            nonlocal ticks
            while not stop.is_set():
                ticks += 1
                await asyncio.sleep(0.01)

        beat = asyncio.create_task(heartbeat())
        try:
            result = await DatasetService.upload_dataset(
                db=db,
                project_id=project_id,
                file=Upload(),
                dataset_type="vector",
                source="user_upload",
            )
        finally:
            stop.set()
            await beat
        return result, loop_thread, ticks

    result, loop_thread, ticks = asyncio.run(scenario())

    assert [item for item in db.added if isinstance(item, VectorFeature)]
    assert result.id is not None
    assert work_threads and all(ident != loop_thread for ident in work_threads)
    # 0.4 s of blocking work with a 10 ms heartbeat: a blocked loop would
    # record at most a couple of ticks.
    assert ticks >= 10
