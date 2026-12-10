"""Backups with the legacy TIGER geocoder must restore on the PostGIS 3.7 image.

On 2026-11-19 a production rollback drill failed: the retained dumps contain
``postgis_tiger_geocoder`` (from the former postgis/postgis base image) and the
current image no longer ships it, so every restore stopped at CREATE EXTENSION
and the rollback left GeoIntel down.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

_spec = importlib.util.spec_from_file_location("restore_toc_filter", ROOT / "scripts" / "restore_toc_filter.py")
assert _spec and _spec.loader
restore_toc_filter = importlib.util.module_from_spec(_spec)
sys.modules["restore_toc_filter"] = restore_toc_filter
_spec.loader.exec_module(restore_toc_filter)

LEGACY_TOC = [
    "11; 2615 2346560 SCHEMA - tiger geointel",
    "12; 2615 2346561 SCHEMA - tiger_data geointel",
    "2; 3079 2346563 EXTENSION - fuzzystrmatch ",
    "5113; 0 0 COMMENT - EXTENSION fuzzystrmatch ",
    "3; 3079 2346575 EXTENSION - postgis ",
    "4; 3079 2347656 EXTENSION - postgis_tiger_geocoder ",
    "5115; 0 0 COMMENT - EXTENSION postgis_tiger_geocoder ",
    "6; 3079 2348202 EXTENSION - uuid-ossp ",
    '5117; 0 0 COMMENT - EXTENSION "uuid-ossp" ',
    "4568; 0 2347662 TABLE DATA tiger geocode_settings geointel",
    "4569; 0 2347967 TABLE DATA tiger pagc_gaz geointel",
    "4600; 0 2349000 TABLE DATA public projects geointel",
]
CURRENT_IMAGE = {"plpgsql", "postgis", "postgis_topology", "fuzzystrmatch", "uuid-ossp"}


def test_legacy_tiger_entries_are_skipped_when_the_server_lacks_them() -> None:
    filtered, skipped = restore_toc_filter.filter_toc(LEGACY_TOC, CURRENT_IMAGE)

    assert len(filtered) == len(LEGACY_TOC)
    assert [line for line in filtered if line.startswith(";")] == [";" + line for line in skipped]
    assert {line.split(" ", 3)[3] for line in skipped} == {
        "EXTENSION - postgis_tiger_geocoder ",
        "COMMENT - EXTENSION postgis_tiger_geocoder ",
        "TABLE DATA tiger geocode_settings geointel",
        "TABLE DATA tiger pagc_gaz geointel",
    }
    # Schemas, other extensions and application data stay in the restore.
    kept = [line for line in filtered if not line.startswith(";")]
    assert "11; 2615 2346560 SCHEMA - tiger geointel" in kept
    assert "4600; 0 2349000 TABLE DATA public projects geointel" in kept
    assert '5117; 0 0 COMMENT - EXTENSION "uuid-ossp" ' in kept


def test_nothing_is_skipped_when_the_server_still_provides_the_extension() -> None:
    filtered, skipped = restore_toc_filter.filter_toc(LEGACY_TOC, CURRENT_IMAGE | {"postgis_tiger_geocoder"})

    assert skipped == []
    assert filtered == LEGACY_TOC


def test_an_unknown_missing_extension_fails_closed() -> None:
    with pytest.raises(SystemExit) as excinfo:
        restore_toc_filter.filter_toc(LEGACY_TOC, CURRENT_IMAGE - {"uuid-ossp"})

    assert excinfo.value.code == 3


def test_cli_writes_a_use_list_and_rejects_an_empty_extension_list(tmp_path: Path) -> None:
    toc = tmp_path / "database.list"
    toc.write_text("\n".join(LEGACY_TOC) + "\n", encoding="utf-8")
    available = tmp_path / "available.txt"
    available.write_text("\n".join(sorted(CURRENT_IMAGE)) + "\n", encoding="utf-8")
    output = tmp_path / "filtered.list"

    assert restore_toc_filter.main(["--list", str(toc), "--available", str(available), "--output", str(output)]) == 0
    assert ";4; 3079 2347656 EXTENSION - postgis_tiger_geocoder " in output.read_text(encoding="utf-8")

    available.write_text("", encoding="utf-8")
    assert restore_toc_filter.main(["--list", str(toc), "--available", str(available), "--output", str(output)]) == 2


@pytest.mark.parametrize(
    "script",
    ["deploy/unraid/restore-predeploy-database.sh", "scripts/restore_release_backup_smoke.sh"],
)
def test_every_restore_path_uses_the_filtered_list(script: str) -> None:
    text = (ROOT / script).read_text(encoding="utf-8")

    assert "restore_toc_filter.py" in text
    assert "SELECT name FROM pg_available_extensions;" in text
    assert "--use-list" in text
    assert "--exit-on-error" in text


def test_failed_rollback_restore_restarts_the_previous_container() -> None:
    text = (ROOT / "deploy/unraid/rollback-dockerman-container.sh").read_text(encoding="utf-8")

    capture = text.index("PRE_ROLLBACK_IMAGE=\"$(docker inspect --format '{{.Image}}' geointel")
    restore = text.index("bash deploy/unraid/restore-predeploy-database.sh")
    restart = text.index('GEOINTEL_IMAGE="$PRE_ROLLBACK_IMAGE" bash deploy/unraid/run-dockerman-container.sh')
    assert capture < restore < restart


def test_migration_drops_only_the_legacy_extension_without_cascade() -> None:
    migration = (ROOT / "backend/alembic/versions/202611190001_drop_legacy_tiger_geocoder.py").read_text(
        encoding="utf-8"
    )

    assert 'down_revision = "202608230001"' in migration
    assert 'op.execute("DROP EXTENSION IF EXISTS postgis_tiger_geocoder")' in migration
    assert "CASCADE" not in migration.replace("without CASCADE", "")
    assert "RESTRICT" in migration
    assert "fuzzystrmatch" not in migration.split("def upgrade")[1]


def test_image_build_creates_every_extension_backups_need() -> None:
    dockerfile = (ROOT / "deploy/unraid/Dockerfile.all-in-one").read_text(encoding="utf-8")

    for statement in (
        "CREATE EXTENSION postgis;",
        "CREATE EXTENSION postgis_topology;",
        'CREATE EXTENSION \\"uuid-ossp\\";',
        "CREATE EXTENSION fuzzystrmatch;",
    ):
        assert statement in dockerfile
