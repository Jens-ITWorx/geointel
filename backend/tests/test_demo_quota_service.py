from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.services.demo_quota_service import DemoQuotaService
from app.services.detection_service import DetectionService
from app.services.segmentation_service import SegmentationService
from app.services.storage_service import StorageService


@pytest.mark.parametrize("service, enqueue_name", [
    (DetectionService, "enqueue_detection"),
    (SegmentationService, "enqueue_segmentation"),
])
def test_guest_queue_admission_precedes_insert_and_does_not_limit_operator(monkeypatch, service, enqueue_name):
    project_id = uuid4()
    settings = Settings(GEOINTEL_GUEST_QUEUE_MAX_JOBS=1)
    monkeypatch.setattr(service, "_validate_run_request", MagicMock())
    db = MagicMock()
    active_jobs = db.query.return_value.filter.return_value.count
    active_jobs.return_value = 1
    enqueue = getattr(service, enqueue_name)
    request = {"project_id": project_id, "dataset_id": uuid4(), "model_id": "test", "confidence_threshold": 0.5}

    with DemoQuotaService.guest_scope(project_id, settings):
        with pytest.raises(AppError) as exhausted:
            enqueue(db, **request)
        assert exhausted.value.code == "GUEST_QUEUE_QUOTA_EXCEEDED"
        assert exhausted.value.status_code == 429
        db.add.assert_not_called()
        db.commit.assert_not_called()
        assert "pg_advisory_xact_lock" in str(db.execute.call_args.args[0])
        assert db.execute.call_args.args[1] == {"quota_key": f"geointel:guest-queue:{project_id}"}
        assert "'queued', 'running'" in str(
            db.query.return_value.filter.call_args.args[-1].compile(compile_kwargs={"literal_binds": True})
        )

        active_jobs.return_value = 0
        assert enqueue(db, **request).status == "queued"
        db.commit.assert_called_once()

    active_jobs.return_value = 1
    assert enqueue(db, **request).status == "queued"
    assert active_jobs.call_count == 2


def test_storage_quota_serializes_guests_and_preserves_reads_and_operator_writes(tmp_path, monkeypatch):
    settings = Settings(STORAGE_ROOT=str(tmp_path), GEOINTEL_GUEST_STORAGE_MAX_MB=1)
    monkeypatch.setattr(StorageService, "_base_dir", staticmethod(lambda: tmp_path))
    project_id = uuid4()
    existing = StorageService.persist_dataset_file(
        str(project_id), str(uuid4()), "vector", "existing.geojson", b"x" * 128, None,
    )
    start = Barrier(2)

    def guest_write(index):
        target = tmp_path / "exports" / str(project_id) / f"{index}.geojson"
        with DemoQuotaService.guest_scope(project_id, settings):
            start.wait(timeout=5)
            try:
                StorageService.persist_file(str(target), b"x" * (700 * 1024), target.name, None)
            except AppError as exc:
                assert exc.code == "GUEST_STORAGE_QUOTA_EXCEEDED"
                assert exc.status_code == 507
                assert not target.exists()
                return False
            return True

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(guest_write, (1, 2))) == [False, True]

    assert Path(existing["storage_path"]).read_bytes() == b"x" * 128
    operator_target = tmp_path / "exports" / str(project_id) / "operator.json"
    StorageService.persist_file(str(operator_target), b"y" * (700 * 1024), operator_target.name, None)
    assert operator_target.is_file()


def test_tile_set_storage_exhaustion_rolls_back_and_success_publishes(tmp_path):
    settings = Settings(STORAGE_ROOT=str(tmp_path), GEOINTEL_GUEST_STORAGE_MAX_MB=1)
    project_id = uuid4()
    tile_root = tmp_path / "tiles" / str(project_id) / str(uuid4()) / "tile-set"
    with DemoQuotaService.guest_scope(project_id, settings):
        with (
            pytest.raises(AppError, match="opslaglimiet"),
            DemoQuotaService.stage_tile_set(tile_root) as (staged, account_file),
        ):
            staged.mkdir()
            (staged / "tile.tif").write_bytes(b"tiff")
            account_file(4)
            account_file(1024 * 1024)
        assert not list(tile_root.parent.iterdir())

        with DemoQuotaService.stage_tile_set(tile_root) as (staged, account_file):
            staged.mkdir()
            account_file(2)
            (staged / "manifest.json").write_bytes(b"{}")

    assert (tile_root / "manifest.json").read_bytes() == b"{}"
