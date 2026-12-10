"""A pre-deploy backup without a storage snapshot must not break the next one.

On 2026-11-19 the first deploy with a pending migration failed its mandatory
backup: the newest verified backup had been taken without a storage snapshot
(no migration pending then), was chosen as hard-link source anyway, and the
snapshot tool stopped on the missing ``storage-snapshot`` directory.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RELEASE_SCRIPT = ROOT / "deploy" / "unraid" / "deploy-release.sh"
BACKUP_SCRIPT = ROOT / "scripts" / "backup_release_state.sh"


def _candidate_lister() -> str:
    text = RELEASE_SCRIPT.read_text(encoding="utf-8")
    body = text[text.index("select_verified_link_dest() {") :]
    match = re.search(r"<<'PY'\n(.*?)\nPY\n", body, re.S)
    assert match, "link-dest candidate lister not found"
    return match.group(1)


def _backup(root: Path, name: str, *, storage: bool, mtime: int) -> Path:
    path = root / name
    (path / "models-snapshot").mkdir(parents=True)
    if storage:
        (path / "storage-snapshot").mkdir()
    (path / "manifest.json").write_text("{}", encoding="utf-8")
    os.utime(path, ns=(mtime, mtime))
    return path


def _order(root: Path, storage_path: str) -> list[str]:
    result = subprocess.run(
        [sys.executable, "-", str(root), storage_path],
        input=_candidate_lister(),
        capture_output=True,
        text=True,
        check=True,
    )
    return [Path(line).name for line in result.stdout.splitlines()]


def _layout(tmp_path: Path) -> Path:
    _backup(tmp_path, "old-with-storage", storage=True, mtime=1_000_000_000)
    _backup(tmp_path, "new-without-storage", storage=False, mtime=3_000_000_000)
    _backup(tmp_path, "mid-without-storage", storage=False, mtime=2_000_000_000)
    (tmp_path / ".partial").mkdir()
    return tmp_path


def test_storage_backup_prefers_a_prior_backup_with_a_storage_snapshot(tmp_path: Path) -> None:
    order = _order(_layout(tmp_path), "/srv/appdata/geointel/storage")

    assert order == ["old-with-storage", "new-without-storage", "mid-without-storage"]


def test_backup_without_storage_keeps_newest_first(tmp_path: Path) -> None:
    order = _order(_layout(tmp_path), "")

    assert order == ["new-without-storage", "mid-without-storage", "old-with-storage"]


def test_snapshot_links_only_to_a_label_the_link_dest_actually_has() -> None:
    text = BACKUP_SCRIPT.read_text(encoding="utf-8")

    assert '[ -n "$LINK_DEST_BACKUP" ] && [ -d "$LINK_DEST_BACKUP/${label}-snapshot" ]' in text
