"""The pre-deploy backup copies storage only when a migration could change it.

Rollback restores the database dump and the previous image; it never restores
storage. A release whose Alembic head equals the running database's head can
therefore skip the (large) byte-for-byte storage copy. So can a release whose
pending migrations all declare that they only change the database. Anything
uncertain must still copy it.
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RELEASE_SCRIPT = ROOT / "deploy" / "unraid" / "deploy-release.sh"
HELPER = ROOT / "scripts" / "alembic_source_head.py"


def _load_helper():
    spec = importlib.util.spec_from_file_location("alembic_source_head", HELPER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _migration(directory: Path, revision: str, down: str | None, *, annotated: bool = False) -> None:
    down_literal = "None" if down is None else repr(down)
    if annotated:
        body = f"revision: str = {revision!r}\ndown_revision: str | None = {down_literal}\n"
    else:
        body = f"revision = {revision!r}\ndown_revision = {down_literal}\n"
    (directory / f"{revision}_m.py").write_text(body, encoding="utf-8")


def test_repository_migrations_have_one_resolvable_head() -> None:
    head = _load_helper().alembic_head(ROOT / "backend" / "alembic" / "versions")
    newest = sorted(
        path.name.split("_", 1)[0]
        for path in (ROOT / "backend" / "alembic" / "versions").glob("*.py")
    )[-1]
    assert head == newest


def test_linear_chain_resolves_to_its_tip(tmp_path: Path) -> None:
    _migration(tmp_path, "a", None)
    _migration(tmp_path, "b", "a", annotated=True)
    _migration(tmp_path, "c", "b")
    assert _load_helper().alembic_head(tmp_path) == "c"


def test_merge_revision_with_tuple_parents_is_one_head(tmp_path: Path) -> None:
    _migration(tmp_path, "a", None)
    _migration(tmp_path, "b1", "a")
    _migration(tmp_path, "b2", "a")
    (tmp_path / "m_merge.py").write_text(
        "revision = 'm'\ndown_revision = ('b1', 'b2')\n", encoding="utf-8"
    )
    assert _load_helper().alembic_head(tmp_path) == "m"


@pytest.mark.parametrize("layout", ["two_heads", "empty"])
def test_ambiguous_history_fails_so_the_deploy_copies_storage(tmp_path: Path, layout: str) -> None:
    if layout == "two_heads":
        _migration(tmp_path, "a", None)
        _migration(tmp_path, "b1", "a")
        _migration(tmp_path, "b2", "a")
    result = subprocess.run(
        [sys.executable, str(HELPER), str(tmp_path)], capture_output=True, text=True
    )
    assert result.returncode != 0
    assert result.stdout == ""


def _database_only_migration(directory: Path, revision: str, down: str, body: str = "touches_storage = False\n") -> None:
    (directory / f"{revision}_m.py").write_text(
        "import sqlalchemy as sa\nfrom alembic import op\n"
        f"revision = {revision!r}\ndown_revision = {down!r}\n{body}",
        encoding="utf-8",
    )


def _storage_untouched_since(directory: Path, revision: str) -> bool:
    result = subprocess.run(
        [sys.executable, str(HELPER), "--storage-untouched-since", revision, str(directory)],
        capture_output=True,
        text=True,
    )
    assert result.stdout == ""
    return result.returncode == 0


def test_pending_migrations_that_declare_database_only_skip_the_storage_copy(tmp_path: Path) -> None:
    _migration(tmp_path, "a", None)
    _migration(tmp_path, "b", "a")
    _database_only_migration(tmp_path, "c", "b")
    _database_only_migration(tmp_path, "d", "c")
    # Migration b is applied already; only c and d count.
    assert _storage_untouched_since(tmp_path, "b")
    # Migration b is still pending and says nothing.
    assert not _storage_untouched_since(tmp_path, "a")


@pytest.mark.parametrize(
    "body",
    [
        "",
        "touches_storage = True\n",
        "touches_storage = None\n",
        "touches_storage = bool(0)\n",
        "touches_storage = False\nimport shutil\n",
        "touches_storage = False\ndef upgrade():\n    from pathlib import Path\n",
        "touches_storage = False\nfrom app.core import config\n",
        "touches_storage = False\ndef upgrade():\n    open('x', 'w')\n",
        "touches_storage = False\ndef upgrade():\n    __import__('os').remove('x')\n",
    ],
)
def test_a_missing_or_contradicted_declaration_keeps_the_storage_copy(tmp_path: Path, body: str) -> None:
    _migration(tmp_path, "a", None)
    _database_only_migration(tmp_path, "b", "a", body)
    assert not _storage_untouched_since(tmp_path, "a")


def test_an_unknown_database_revision_or_two_heads_keep_the_storage_copy(tmp_path: Path) -> None:
    _migration(tmp_path, "a", None)
    _database_only_migration(tmp_path, "b1", "a")
    assert not _storage_untouched_since(tmp_path, "zzz")
    _database_only_migration(tmp_path, "b2", "a")
    assert not _storage_untouched_since(tmp_path, "a")


def test_every_declaration_in_the_repository_holds() -> None:
    helper = _load_helper()
    versions = ROOT / "backend" / "alembic" / "versions"
    declared = [path for path in versions.glob("*.py") if "touches_storage = False" in path.read_text(encoding="utf-8")]
    assert declared
    assert [path.name for path in declared if not helper.leaves_storage_alone(path)] == []


def test_release_script_decides_before_the_capacity_check_and_fails_safe() -> None:
    script = RELEASE_SCRIPT.read_text(encoding="utf-8")

    assert 'GEOINTEL_PREDEPLOY_STORAGE_SNAPSHOT="${GEOINTEL_PREDEPLOY_STORAGE_SNAPSHOT:-auto}"' in script
    body = script.split("decide_storage_snapshot() {", 1)[1].split("\n}\n", 1)[0]
    # Default is to copy; only a proven equal head or proven database-only
    # migrations clear it.
    assert body.index('GEOINTEL_BACKUP_STORAGE_PATH="$GEOINTEL_STORAGE_PATH"') < body.index(
        'GEOINTEL_BACKUP_STORAGE_PATH=""'
    )
    assert '[ -n "$database_head" ] && [ -n "$tree_head" ] && [ "$database_head" = "$tree_head" ]' in body
    assert "--storage-untouched-since \"$database_head\"" in body

    flow = script.split("create_predeploy_backup() {", 1)[1]
    assert flow.index("decide_storage_snapshot\n") < flow.index("preflight_backup_capacity\n")
    assert '--storage-path "$GEOINTEL_BACKUP_STORAGE_PATH"' in flow
    assert 'for value in sys.argv[2:4] if value' in script


def test_rollback_never_restores_storage() -> None:
    """The premise of skipping the copy: rollback only touches DB and image."""
    for name in ("rollback-dockerman-container.sh", "restore-predeploy-database.sh"):
        text = (ROOT / "deploy" / "unraid" / name).read_text(encoding="utf-8")
        assert "storage-snapshot" not in text
        assert "GEOINTEL_STORAGE_PATH" not in text


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_release_script_rejects_an_unknown_policy(tmp_path: Path) -> None:
    result = subprocess.run(
        ["bash", "-c", 'source <(sed -n "/^GEOINTEL_PREDEPLOY_STORAGE_SNAPSHOT=/,/^esac$/p" "$1")', "_", str(RELEASE_SCRIPT)],
        env={"PATH": "/usr/bin:/bin", "GEOINTEL_PREDEPLOY_STORAGE_SNAPSHOT": "sometimes"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert "must be auto, always or never" in result.stderr
