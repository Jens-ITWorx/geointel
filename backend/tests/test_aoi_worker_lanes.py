from concurrent.futures import Future
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.services import aoi_operation_worker as worker_module
from app.services.aoi_operation_worker import AoiOperationWorker


@pytest.fixture(autouse=True)
def clean_lanes():
    AoiOperationWorker._lanes.clear()
    AoiOperationWorker._stop.clear()
    yield
    AoiOperationWorker._lanes.clear()
    AoiOperationWorker._stop.clear()


def test_each_provider_with_due_work_gets_one_lane(monkeypatch):
    due = ["grb", "flanders_land_cover", "official_vector"]
    monkeypatch.setattr(AoiOperationWorker, "due_providers", staticmethod(lambda: list(due)))
    started: list[str] = []
    futures: dict[str, Future] = {}

    def submit(provider):
        started.append(provider)
        futures[provider] = Future()
        return futures[provider]

    assert AoiOperationWorker.run_once(submit) == 3
    assert started == due
    # A busy lane is never doubled: the slow provider keeps one lane.
    assert AoiOperationWorker.run_once(submit) == 0
    futures["flanders_land_cover"].set_result(None)
    assert AoiOperationWorker.run_once(submit) == 1
    assert started[-1] == "flanders_land_cover"


def test_lane_count_is_bounded(monkeypatch):
    providers = [f"provider-{index}" for index in range(AoiOperationWorker.MAX_LANES + 2)]
    monkeypatch.setattr(AoiOperationWorker, "due_providers", staticmethod(lambda: list(providers)))

    assert AoiOperationWorker.run_once(lambda _provider: Future()) == AoiOperationWorker.MAX_LANES
    assert AoiOperationWorker.run_once(lambda _provider: Future()) == 0


def test_stopped_worker_starts_no_lane(monkeypatch):
    monkeypatch.setattr(AoiOperationWorker, "due_providers", staticmethod(lambda: ["grb"]))
    AoiOperationWorker._stop.set()

    assert AoiOperationWorker.run_once(lambda _provider: Future()) == 0


class _Query:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, *_args):
        return self

    def order_by(self, *_args):
        return self

    def limit(self, _count):
        return self

    def all(self):
        return self.rows


def test_provider_round_advances_only_its_own_due_operations(monkeypatch):
    def operation(provider):
        return SimpleNamespace(id=uuid4(), project_id=uuid4(), request_json={"provider_key": provider})

    grb, waiting, land_cover = operation("grb"), operation("grb"), operation("flanders_land_cover")
    session = SimpleNamespace(
        query=lambda _model: _Query([grb, waiting, land_cover]),
        rollback=lambda: None,
        close=lambda: None,
    )
    monkeypatch.setattr(worker_module, "SessionLocal", lambda: session)
    monkeypatch.setattr(
        worker_module.AoiOperationService, "has_work_due",
        staticmethod(lambda _db, operation_id, _now: operation_id != waiting.id),
    )
    executed = []
    monkeypatch.setattr(
        worker_module.AoiOperationExecutor, "execute_next",
        staticmethod(lambda _db, _project, operation_id, **_kwargs: executed.append(operation_id)),
    )

    assert AoiOperationWorker.run_provider_once("grb") == 1
    assert executed == [grb.id]
    assert AoiOperationWorker.due_providers() == ["grb", "flanders_land_cover"]


def test_lanes_run_on_daemon_threads_so_shutdown_never_waits_for_a_partition(monkeypatch):
    import threading

    release = threading.Event()
    seen = {}

    def lane(provider):
        seen["daemon"] = threading.current_thread().daemon
        release.wait(5)

    monkeypatch.setattr(AoiOperationWorker, "_run_lane", staticmethod(lane))
    future = AoiOperationWorker._start_lane("grb")
    assert not future.done()
    release.set()
    future.result(timeout=5)
    assert seen["daemon"] is True


def test_stopping_the_worker_does_not_wait_for_running_lanes(monkeypatch):
    import asyncio

    blocked = Future()
    AoiOperationWorker._lanes["grb"] = blocked

    async def loop(_name, _run_once, stop_event, _poll):
        await stop_event.wait()

    monkeypatch.setattr(worker_module, "run_polling_loop", loop)

    async def scenario():
        stop = asyncio.Event()
        task = asyncio.create_task(AoiOperationWorker.run(stop, 1.0))
        await asyncio.sleep(0)
        stop.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(scenario())
    assert not blocked.done()
    assert AoiOperationWorker._stop.is_set()
    assert AoiOperationWorker._lanes == {}


def test_official_vector_products_share_a_lane_only_per_upstream_service():
    def lane(provider, product):
        return AoiOperationWorker._provider(
            SimpleNamespace(request_json={"provider_key": provider, "product_key": product})
        )

    assert lane("official_vector", "spw_picc_buildings") == lane("official_vector", "spw_picc_roads")
    assert lane("official_vector", "spw_picc_buildings") != lane("official_vector", "spw_sigec_agricultural_parcels_2025")
    assert lane("official_vector", "aapd_cadastral_parcels") != lane("official_vector", "spw_cnsw")
    assert lane("grb", "buildings") == lane("grb", "parcels") == "grb"
    assert lane("official_vector", "unknown_product") == "official_vector"
