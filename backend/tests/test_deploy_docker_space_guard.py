"""deploy-release.sh refuses to build or export when Docker storage is short.

On Tower, Docker lives in one shared docker.img; the daemon also stages the
scan's `docker save` there. Filling it breaks every container on the host, so
the release script must stop cleanly before it can happen.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "deploy" / "unraid" / "deploy-release.sh"


def _guard_functions() -> str:
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index('GEOINTEL_DEPLOY_MIN_DOCKER_FREE_GB="${GEOINTEL_DEPLOY_MIN_DOCKER_FREE_GB:-15}"')
    end = text.index("scan_release_image() {")
    return text[start:end]


@pytest.mark.skipif(shutil.which("bash") is None or os.name == "nt", reason="needs Linux bash")
@pytest.mark.parametrize(
    ("free_bytes", "required_bytes", "expected_rc"),
    [(30 * 1024**3, 25 * 1024**3, 0), (8 * 1024**3, 25 * 1024**3, 1), ("", 1, 1)],
)
def test_require_docker_free(tmp_path: Path, free_bytes: object, required_bytes: int, expected_rc: int) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(f"#!/bin/sh\necho {tmp_path}\n", encoding="utf-8")
    (bin_dir / "df").write_text(f"#!/bin/sh\necho Avail\necho {free_bytes}\n", encoding="utf-8")
    for tool in ("docker", "df"):
        (bin_dir / tool).chmod(0o755)
    script = _guard_functions() + f'\nrequire_docker_free {required_bytes} "build the release image"\n'
    result = subprocess.run(
        ["bash", "-c", script],
        env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == expected_rc, result.stderr
    if expected_rc:
        assert "refusing" in result.stderr or "Insufficient free Docker storage" in result.stderr


def test_guards_run_before_build_and_before_the_scan() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    build = text.index("  bash deploy/unraid/build-release-image.sh")
    assert text.rindex('"build the release image"', 0, build) < build

    scan = text.split("scan_release_image() {", 1)[1].split("\n}\n", 1)[0]
    assert scan.index('"scan the release image"') < scan.index("generate_container_sbom.sh")
    # The deploy scans the image filesystem in place: no `docker save` export
    # is staged in Docker's storage.
    assert "export GEOINTEL_SCAN_SOURCE=rootfs" in scan
    assert "GEOINTEL_IMAGE_ARCHIVE" not in scan


def test_latest_tag_moves_only_after_a_successful_deploy() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    latest = 'docker tag "$GEOINTEL_RELEASE_IMAGE" "${GEOINTEL_IMAGE_REPOSITORY}:latest"'
    assert text.count(latest) == 1
    assert text.index(latest) > text.index("scripts/verify_browser_runtime.sh")
    assert '-t "${GEOINTEL_IMAGE_REPOSITORY}:latest"' not in text
