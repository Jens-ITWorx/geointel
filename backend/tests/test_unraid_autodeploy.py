"""Behaviour of deploy/unraid/geointel-autodeploy.sh, Tower's self-contained deploy.

The real release script and Docker are replaced by stubs: the stub
deploy-release.sh records the commit it was asked to deploy as the running
container's revision label, which the stub `docker inspect` then reports.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "deploy" / "unraid" / "geointel-autodeploy.sh"

pytestmark = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("bash", "git", "flock")),
    reason="needs bash, git and flock (Linux)",
)

FAKE_RELEASE = """#!/usr/bin/env bash
set -euo pipefail
test -L .env
test -z "$(git status --porcelain)"
test "$(git rev-parse HEAD)" = "$GITEA_COMMIT_SHA"
echo "deploy $GITEA_COMMIT_SHA" >> "$FAKE_DEPLOY_CALLS"
if [ -f "$FAKE_DEPLOY_FAIL" ]; then
  echo "simulated release failure" >&2
  exit 9
fi
printf '%s' "$GITEA_COMMIT_SHA" > "$FAKE_RUNNING_REVISION"
"""

FAKE_DOCKER = """#!/usr/bin/env bash
if [ "$1" = inspect ] && [ -f "$FAKE_RUNNING_REVISION" ]; then
  cat "$FAKE_RUNNING_REVISION"; echo
  exit 0
fi
exit 1
"""


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def _commit(repo: Path, message: str) -> str:
    (repo / "VERSION").write_text(message + "\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", message)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture()
def env(tmp_path: Path) -> dict[str, object]:
    remote = tmp_path / "remote"
    (remote / "deploy" / "unraid").mkdir(parents=True)
    _git(remote, "init", "-q", "-b", "main")
    (remote / ".gitignore").write_text(".env\n", encoding="utf-8")
    release = remote / "deploy" / "unraid" / "deploy-release.sh"
    release.write_text(FAKE_RELEASE, encoding="utf-8")
    first = _commit(remote, "first")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(FAKE_DOCKER, encoding="utf-8")
    docker.chmod(0o755)

    env_file = tmp_path / "geointel.env"
    env_file.write_text("GEOINTEL_FRONTEND_PORT=1202\n", encoding="utf-8")

    process_env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GEOINTEL_DEPLOY_HOME": str(tmp_path / "deploy-home"),
        "GEOINTEL_DEPLOY_REMOTE": str(remote),
        "GEOINTEL_DEPLOY_ENV_FILE": str(env_file),
        "FAKE_RUNNING_REVISION": str(tmp_path / "running"),
        "FAKE_DEPLOY_CALLS": str(tmp_path / "calls"),
        "FAKE_DEPLOY_FAIL": str(tmp_path / "fail"),
    }
    return {"tmp": tmp_path, "remote": remote, "first": first, "env": process_env}


def _run(env: dict[str, object], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        env=env["env"],  # type: ignore[arg-type]
        capture_output=True,
        text=True,
    )


def _calls(env: dict[str, object]) -> list[str]:
    path = Path(env["tmp"]) / "calls"  # type: ignore[arg-type]
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def test_deploys_the_branch_tip_once_and_then_reports_up_to_date(env: dict[str, object]) -> None:
    first = _run(env)
    assert first.returncode == 0, first.stderr
    assert _calls(env) == [f"deploy {env['first']}"]

    second = _run(env)
    assert second.returncode == 0, second.stderr
    assert "Up to date" in second.stdout
    assert len(_calls(env)) == 1


def test_a_new_commit_on_main_is_deployed(env: dict[str, object]) -> None:
    assert _run(env).returncode == 0
    newer = _commit(Path(env["remote"]), "second")  # type: ignore[arg-type]

    result = _run(env)
    assert result.returncode == 0, result.stderr
    assert _calls(env)[-1] == f"deploy {newer}"


def test_a_failed_commit_is_not_retried_until_forced_or_superseded(env: dict[str, object]) -> None:
    fail = Path(env["tmp"]) / "fail"  # type: ignore[arg-type]
    fail.touch()

    failed = _run(env)
    assert failed.returncode == 9
    assert "FAILED" in failed.stdout

    skipped = _run(env)
    assert skipped.returncode == 0
    assert "last deploy failed" in skipped.stdout
    assert len(_calls(env)) == 1

    fail.unlink()
    forced = _run(env, "--force")
    assert forced.returncode == 0, forced.stderr
    assert len(_calls(env)) == 2


def test_dry_run_changes_nothing(env: dict[str, object]) -> None:
    result = _run(env, "--dry-run")
    assert result.returncode == 0, result.stderr
    assert "would deploy" in result.stdout
    assert _calls(env) == []


def test_missing_env_file_refuses_to_deploy(env: dict[str, object]) -> None:
    env["env"]["GEOINTEL_DEPLOY_ENV_FILE"] = str(Path(env["tmp"]) / "absent.env")  # type: ignore[index]
    result = _run(env)
    assert result.returncode == 2
    assert "is missing" in result.stderr
    assert _calls(env) == []


def _commit_file(repo: Path, relative: str, message: str) -> str:
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(message + "\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", message)
    return _git(repo, "rev-parse", "HEAD")


def test_documentation_only_changes_do_not_trigger_a_deploy(env: dict[str, object]) -> None:
    assert _run(env).returncode == 0
    remote = Path(env["remote"])  # type: ignore[arg-type]
    _commit_file(remote, "docs/STATUS.md", "status update")
    _commit_file(remote, "deploy/unraid/README.md", "readme update")

    skipped = _run(env)
    assert skipped.returncode == 0, skipped.stderr
    assert "Only documentation changed" in skipped.stdout
    assert len(_calls(env)) == 1

    code = _commit_file(remote, "backend/app/x.py", "code change")
    deployed = _run(env)
    assert deployed.returncode == 0, deployed.stderr
    assert _calls(env)[-1] == f"deploy {code}"


def test_force_deploys_even_a_documentation_only_change(env: dict[str, object]) -> None:
    assert _run(env).returncode == 0
    docs = _commit_file(Path(env["remote"]), "docs/notes.md", "notes")  # type: ignore[arg-type]
    forced = _run(env, "--force")
    assert forced.returncode == 0, forced.stderr
    assert _calls(env)[-1] == f"deploy {docs}"


FAKE_PRUNE = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_PRUNE_CALLS"], "a") as calls:
    calls.write(" ".join(sys.argv[1:]) + "\\n")
if os.path.exists(os.environ["FAKE_PRUNE_FAIL"]):
    sys.exit(1)
print(json.dumps({"removable": [{"name": "predeploy-a"}, {"name": "predeploy-b"}]}))
"""


def _with_backups(env: dict[str, object], *, fail: bool = False) -> Path:
    remote = Path(env["remote"])  # type: ignore[arg-type]
    (remote / "scripts").mkdir(exist_ok=True)
    (remote / "scripts" / "prune_release_backups.py").write_text(FAKE_PRUNE, encoding="utf-8")
    _commit(remote, "add retention tool")
    tmp = Path(env["tmp"])  # type: ignore[arg-type]
    backups = tmp / "backups"
    backups.mkdir()
    process_env = env["env"]  # type: ignore[assignment]
    process_env["GEOINTEL_DEPLOY_BACKUPS_PATH"] = str(backups)  # type: ignore[index]
    process_env["FAKE_PRUNE_CALLS"] = str(tmp / "prune-calls")  # type: ignore[index]
    process_env["FAKE_PRUNE_FAIL"] = str(tmp / "prune-fail")  # type: ignore[index]
    if fail:
        (tmp / "prune-fail").write_text("1", encoding="utf-8")
    return tmp / "prune-calls"


def test_successful_deploy_prunes_backups_beyond_retention(env: dict[str, object]) -> None:
    calls = _with_backups(env)

    result = _run(env)

    assert result.returncode == 0, result.stderr
    lines = calls.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert "--keep 5" in lines[0] and "--apply" not in lines[0]
    assert "--apply --confirm-delete 2" in lines[1]
    assert "Removed 2 pre-deploy backup(s)" in result.stdout


def test_pruning_failure_does_not_fail_the_deploy(env: dict[str, object]) -> None:
    _with_backups(env, fail=True)

    result = _run(env)

    assert result.returncode == 0, result.stderr
    assert "Pruning pre-deploy backups failed" in result.stdout


def test_failed_deploy_does_not_prune(env: dict[str, object]) -> None:
    calls = _with_backups(env)
    Path(env["env"]["FAKE_DEPLOY_FAIL"]).write_text("1", encoding="utf-8")  # type: ignore[index]

    result = _run(env)

    assert result.returncode != 0
    assert not calls.exists()
