from __future__ import annotations

import os
import stat
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.models import Job


@dataclass(frozen=True)
class _GuestBudget:
    project_id: UUID
    max_active_jobs: int
    max_bytes: int
    storage_root: Path

    def project_roots(self) -> tuple[Path, ...]:
        project = str(self.project_id)
        return tuple(
            self.storage_root.joinpath(*parent, project)
            for parent in (("uploads",), ("exports",), ("previews",), ("tiles",), ("rasters", "derived"))
        )


_guest_budget: ContextVar[_GuestBudget | None] = ContextVar("demo_guest_budget", default=None)


class DemoQuotaService:
    """Admission control shared by all sessions in the public demo project."""

    @staticmethod
    @contextmanager
    def guest_scope(project_id: UUID, settings: Settings) -> Iterator[None]:
        token = _guest_budget.set(_GuestBudget(
            project_id=project_id,
            max_active_jobs=settings.guest_queue_max_jobs,
            max_bytes=settings.guest_storage_max_mb * 1024 * 1024,
            storage_root=Path(settings.storage_root).resolve(),
        ))
        try:
            yield
        finally:
            _guest_budget.reset(token)

    @staticmethod
    def applies() -> bool:
        return _guest_budget.get() is not None

    @staticmethod
    def admit_analysis_job(db: Session, project_id: UUID) -> None:
        budget = _guest_budget.get()
        if budget is None:
            return
        if project_id != budget.project_id:
            raise AppError(
                code="GUEST_PROJECT_SCOPE_REQUIRED",
                message="Deze gastensessie heeft alleen toegang tot de GeoIntel-demowerkruimte.",
                status_code=403,
            )
        # The job insert and this count run in the same transaction. A second
        # guest must observe the first insert before checking the same quota.
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:quota_key, 0))"),
            {"quota_key": f"geointel:guest-queue:{project_id}"},
        )
        active = db.query(Job).filter(
            Job.project_id == project_id,
            Job.job_type.in_(("detection.run", "segmentation.run")),
            Job.status.in_(("queued", "running")),
        ).count()
        if active >= budget.max_active_jobs:
            raise AppError(
                code="GUEST_QUEUE_QUOTA_EXCEEDED",
                message="De openbare demo heeft te veel actieve analyses. Probeer opnieuw zodra een taak klaar is.",
                details={"max_active_jobs": budget.max_active_jobs, "retry_after_seconds": 10},
                status_code=429,
            )

    @staticmethod
    @contextmanager
    def _storage_lock(path: Path) -> Iterator[None]:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a+b") as lock:
            if os.name == "nt":  # Local Windows development.
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(lock, fcntl.LOCK_UN)

    @staticmethod
    def _project_bytes(roots: tuple[Path, ...]) -> int:
        total = 0
        for root in roots:
            if root.is_symlink():
                continue
            for directory, _, files in os.walk(root, followlinks=False):
                for name in files:
                    try:
                        data = (Path(directory) / name).lstat()
                    except FileNotFoundError:
                        continue  # A concurrent cleanup removed it.
                    if stat.S_ISREG(data.st_mode):
                        total += data.st_size
        return total

    @staticmethod
    def _require_project_target(budget: _GuestBudget, target: Path) -> tuple[Path, ...]:
        roots = budget.project_roots()
        if not any(root in target.resolve().parents for root in roots):
            raise AppError(
                code="GUEST_PROJECT_SCOPE_REQUIRED",
                message="Gastartefacten horen bij de GeoIntel-demowerkruimte.",
                status_code=403,
            )
        return roots

    @staticmethod
    def _lock_path(budget: _GuestBudget) -> Path:
        return budget.storage_root / ".demo-quota" / f"{budget.project_id}.lock"

    @staticmethod
    def _storage_exhausted(budget: _GuestBudget) -> AppError:
        return AppError(
            code="GUEST_STORAGE_QUOTA_EXCEEDED",
            message="De opslaglimiet van de openbare demo is bereikt.",
            details={"max_bytes": budget.max_bytes},
            status_code=507,
        )

    @staticmethod
    @contextmanager
    def reserve_storage(target: Path, size_bytes: int) -> Iterator[None]:
        budget = _guest_budget.get()
        if budget is None:
            yield
            return
        roots = DemoQuotaService._require_project_target(budget, target)
        with DemoQuotaService._storage_lock(DemoQuotaService._lock_path(budget)):
            try:
                retained_bytes = target.stat().st_size
            except FileNotFoundError:
                retained_bytes = 0
            growth = size_bytes - retained_bytes
            if growth > 0 and DemoQuotaService._project_bytes(roots) + growth > budget.max_bytes:
                raise DemoQuotaService._storage_exhausted(budget)
            yield

    @staticmethod
    @contextmanager
    def stage_tile_set(target: Path) -> Iterator[tuple[Path, Callable[[int], None]]]:
        budget = _guest_budget.get()
        if budget is None:
            yield target, lambda size: None
            return
        roots = DemoQuotaService._require_project_target(budget, target)
        with DemoQuotaService._storage_lock(DemoQuotaService._lock_path(budget)):
            remaining = budget.max_bytes - DemoQuotaService._project_bytes(roots)
            if remaining <= 0:
                raise DemoQuotaService._storage_exhausted(budget)

            def account_file(size: int) -> None:
                nonlocal remaining
                remaining -= size
                if remaining < 0:
                    raise DemoQuotaService._storage_exhausted(budget)

            target.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix=".pending-tiles-", dir=target.parent) as temporary:
                staged = Path(temporary) / "tiles"
                yield staged, account_file
                staged.replace(target)

