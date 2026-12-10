"""Retention of pre-deploy backups: dry run first, explicit confirmation, safe keeps."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("prune_release_backups", ROOT / "scripts" / "prune_release_backups.py")
assert _spec and _spec.loader
prune = importlib.util.module_from_spec(_spec)
sys.modules["prune_release_backups"] = prune
_spec.loader.exec_module(prune)

posix_only = pytest.mark.skipif(os.name != "posix", reason="apply path uses fcntl and a shell stub")


def _backup(root: Path, name: str, created: str, *, storage: bool = False, tag: bool = True) -> Path:
    path = root / name
    path.mkdir(parents=True)
    dump = path / "database.dump"
    dump.write_bytes(name.encode() * 100)
    manifest = {"created_at": created, "release_id": name}
    if tag:
        manifest["rollback_image_tag"] = f"geointel-all-in-one:rollback-{name}"
    (path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if storage:
        (path / "storage-snapshot").mkdir()
        (path / "storage-snapshot" / "file.bin").write_bytes(b"x" * 10)
    lines = [
        f"{hashlib.sha256(item.read_bytes()).hexdigest()}  {item.name}"
        for item in (dump, path / "manifest.json")
    ]
    (path / "CHECKSUMS.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _layout(root: Path) -> None:
    _backup(root, "predeploy-a-20261119T020000Z", "2026-11-19T02:00:00Z")
    _backup(root, "predeploy-b-20261119T140000Z", "2026-11-19T14:00:00Z", storage=True)
    _backup(root, "predeploy-c-20261119T150000Z", "2026-11-19T15:00:00Z", storage=True)
    _backup(root, "predeploy-d-20261119T210000Z", "2026-11-19T21:00:00Z")
    _backup(root, "predeploy-e-20261120T003000Z", "2026-11-20T00:30:00Z")
    _backup(root, "predeploy-f-20261120T005000Z", "2026-11-20T00:50:00Z")
    _backup(root, "v1.0.0", "2026-11-20T01:00:00Z")
    (root / ".predeploy-g.partial").mkdir()
    (root / "predeploy-broken").mkdir()


def test_dry_run_keeps_newest_and_newest_storage_snapshot(tmp_path: Path, capsys) -> None:
    _layout(tmp_path)

    assert prune.main(["--backups-root", str(tmp_path), "--keep", "3"]) == 0
    report = json.loads(capsys.readouterr().out)

    kept = {item["name"] for item in report["kept"]}
    removable = {item["name"] for item in report["removable"]}
    assert kept == {
        "predeploy-f-20261120T005000Z",
        "predeploy-e-20261120T003000Z",
        "predeploy-d-20261119T210000Z",
        "predeploy-c-20261119T150000Z",
    }
    assert removable == {"predeploy-a-20261119T020000Z", "predeploy-b-20261119T140000Z"}
    assert report["mode"] == "dry_run"
    # Nothing is touched, and named or unreadable entries are never candidates.
    assert all((tmp_path / name).is_dir() for name in removable)
    assert any(entry.startswith("v1.0.0") for entry in report["ignored"])
    assert any(entry.startswith("predeploy-broken") for entry in report["ignored"])


def test_keep_below_two_is_refused(tmp_path: Path) -> None:
    _layout(tmp_path)

    with pytest.raises(SystemExit):
        prune.main(["--backups-root", str(tmp_path), "--keep", "1"])


def test_apply_requires_the_exact_planned_count(tmp_path: Path) -> None:
    _layout(tmp_path)

    assert prune.main(["--backups-root", str(tmp_path), "--apply", "--confirm-delete", "5"]) == 2
    assert (tmp_path / "predeploy-a-20261119T020000Z").is_dir()


@posix_only
def test_apply_removes_planned_backups_and_untags_their_rollback_images(tmp_path: Path, capsys) -> None:
    root = tmp_path / "backups"
    _layout(root)
    calls = tmp_path / "docker-calls.txt"
    docker = tmp_path / "docker"
    docker.write_text(f'#!/bin/sh\necho "$@" >> {calls}\nexit 0\n', encoding="utf-8")
    docker.chmod(docker.stat().st_mode | stat.S_IEXEC)

    assert prune.main([
        "--backups-root", str(root), "--apply", "--confirm-delete", "2",
        "--lock-file", str(tmp_path / "deploy.lock"), "--docker-bin", str(docker),
    ]) == 0
    report = json.loads(capsys.readouterr().out)

    assert not (root / "predeploy-a-20261119T020000Z").exists()
    assert not (root / "predeploy-b-20261119T140000Z").exists()
    assert (root / "predeploy-c-20261119T150000Z").is_dir()
    assert (root / "v1.0.0").is_dir()
    assert report["kept_checksums_verified"] is True
    assert "image rm geointel-all-in-one:rollback-predeploy-a-20261119T020000Z" in calls.read_text()


@posix_only
def test_apply_stops_before_deleting_when_a_kept_backup_is_corrupt(tmp_path: Path) -> None:
    _layout(tmp_path)
    (tmp_path / "predeploy-f-20261120T005000Z" / "database.dump").write_bytes(b"corrupt")

    with pytest.raises(RuntimeError, match="checksum mismatch"):
        prune.main([
            "--backups-root", str(tmp_path), "--apply", "--confirm-delete", "2",
            "--lock-file", str(tmp_path / "deploy.lock"), "--docker-bin", "true",
        ])
    assert (tmp_path / "predeploy-a-20261119T020000Z").is_dir()
