"""The capacity check before a pre-deploy backup.

On 24 December 2026 a deploy passed the check with 189 GB free and then ran
out of space: Unraid refuses new files below the pool's minimum free space,
which the check did not know about.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RELEASE_SCRIPT = ROOT / "deploy" / "unraid" / "deploy-release.sh"
BACKUP_SCRIPT = ROOT / "scripts" / "backup_release_state.sh"

spec = importlib.util.spec_from_file_location("unraid_pool_floor", ROOT / "scripts" / "unraid_pool_floor.py")
assert spec and spec.loader
pool_floor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pool_floor)

BACKUPS = Path("/mnt/user/appdata/geointel/backups")


def _config(tmp_path: Path, share: str, pool: str | None) -> Path:
    (tmp_path / "shares").mkdir()
    (tmp_path / "pools").mkdir()
    (tmp_path / "shares" / "appdata.cfg").write_text(share, encoding="utf-8")
    if pool is not None:
        (tmp_path / "pools" / "cache.cfg").write_text(pool, encoding="utf-8")
    return tmp_path


@pytest.mark.skipif(sys.platform == "win32", reason="Unraid share paths are POSIX paths")
@pytest.mark.parametrize(
    ("share", "pool", "expected"),
    [
        ('shareUseCache="only"\nshareCachePool="cache"\nshareFloor="19000000"\n', 'diskShareFloor="100000000"\n', 100_000_000 * 1024),
        ('shareUseCache="only"\nshareCachePool="cache"\nshareFloor="0"\n', 'diskShareFloor="50GB"\n', 50 * 1000**3),
        ('shareUseCache="only"\nshareCachePool="cache"\nshareFloor="19000000"\n', None, 19_000_000 * 1024),
        ('shareUseCache="no"\nshareCachePool="cache"\nshareFloor=""\n', 'diskShareFloor="100000000"\n', 0),
    ],
)
def test_the_floor_is_the_highest_setting_that_applies(tmp_path, share, pool, expected) -> None:
    assert pool_floor.pool_floor_bytes(BACKUPS, _config(tmp_path, share, pool)) == expected


@pytest.mark.skipif(sys.platform == "win32", reason="Unraid share paths are POSIX paths")
def test_no_floor_outside_the_user_shares_and_no_guess_for_an_unreadable_one(tmp_path) -> None:
    config = _config(tmp_path, 'shareFloor="veel"\n', None)
    assert pool_floor.pool_floor_bytes(Path("/srv/backups"), config) == 0
    with pytest.raises(ValueError):
        pool_floor.pool_floor_bytes(BACKUPS, config)


def _capacity_program() -> str:
    script = RELEASE_SCRIPT.read_text(encoding="utf-8")
    body = script.split("preflight_backup_capacity() {", 1)[1]
    match = re.search(r"<<'PY'\n(.*?)\nPY\n", body, re.DOTALL)
    assert match is not None
    return match.group(1)


def _check(tmp_path: Path, *, free: int, database: int, floor: int, dumps: tuple[int, ...] = ()) -> subprocess.CompletedProcess:
    backups, models = tmp_path / "backups", tmp_path / "models"
    backups.mkdir()
    models.mkdir()
    for index, size in enumerate(dumps):
        (backups / f"predeploy-{index}").mkdir()
        with (backups / f"predeploy-{index}" / "database.dump").open("wb") as handle:
            handle.truncate(size)
    # Only the reported free space is replaced; the arithmetic is the script's own.
    program = _capacity_program().replace("shutil.disk_usage(backup_root).free", str(free))
    assert str(free) in program
    return subprocess.run(
        [sys.executable, "-", str(backups), "", str(models), str(database), str(floor)],
        input=program,
        capture_output=True,
        text=True,
    )


MB = 1000**2
GB = 1000**3


def test_space_below_the_pool_floor_does_not_count(tmp_path: Path) -> None:
    result = _check(tmp_path, free=189 * GB, database=60 * GB, floor=102 * GB)
    assert result.returncode != 0
    assert "usable=87000000000" in result.stderr and "pool_floor=102000000000" in result.stderr


def test_the_same_space_without_a_floor_is_enough(tmp_path: Path) -> None:
    assert _check(tmp_path, free=189 * GB, database=60 * GB, floor=0).returncode == 0


def test_earlier_dumps_set_the_budget_for_the_new_one(tmp_path: Path) -> None:
    result = _check(tmp_path, free=100 * GB, database=2 * GB, floor=0, dumps=(3 * MB, 5 * MB))
    assert result.returncode == 0
    assert "dump_budget_bytes=10000000 " in result.stdout


def test_the_dump_budget_never_exceeds_the_database(tmp_path: Path) -> None:
    result = _check(tmp_path, free=100 * GB, database=4 * MB, floor=0, dumps=(5 * MB,))
    assert "dump_budget_bytes=4000000 " in result.stdout


def test_an_unreadable_floor_stops_the_deploy_before_the_backend_does() -> None:
    script = RELEASE_SCRIPT.read_text(encoding="utf-8")
    assert "set -euo pipefail" in script
    # A plain assignment keeps the exit status; "local x=$(...)" would hide it.
    assert '  pool_floor_bytes="$(backup_pool_floor_bytes)"\n' in script
    flow = script.split("create_predeploy_backup() {", 1)[1]
    assert flow.index("preflight_backup_capacity\n") < flow.index("Quiescing the current backend")


def test_the_stock_does_not_count_towards_the_dump_or_the_restore() -> None:
    script = RELEASE_SCRIPT.read_text(encoding="utf-8")
    body = script.split("preflight_backup_capacity() {", 1)[1].split("PY\n", 1)[0]
    for table in ("source_stock_features", "source_stock_tiles"):
        assert f"'{table}'" in body
        assert f"--exclude-table-data={table}" in BACKUP_SCRIPT.read_text(encoding="utf-8")


def test_the_dump_uses_zstd_only_when_pg_dump_supports_it() -> None:
    script = BACKUP_SCRIPT.read_text(encoding="utf-8")
    assert "DUMP_COMPRESSION=()" in script
    assert script.index("DUMP_COMPRESSION=(-Z zstd:3)") < script.index('"${DUMP_COMPRESSION[@]}"')
