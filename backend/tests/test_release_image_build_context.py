import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BUILD_SCRIPT = Path("deploy/unraid/build-release-image.sh")


@pytest.mark.parametrize("mode", ["clean", "dirty", "exported"])
def test_native_image_build_context(tmp_path: Path, mode: str) -> None:
    git = shutil.which("git")
    bash = shutil.which("bash")
    if os.name == "nt" and git:
        git_bash = Path(git).resolve().parents[1] / "bin" / "bash.exe"
        bash = str(git_bash) if git_bash.is_file() else None
    if not bash or not git:
        pytest.skip("Bash and Git are required to exercise the image build script")

    checkout = tmp_path / "checkout"
    (checkout / BUILD_SCRIPT.parent).mkdir(parents=True)
    shutil.copyfile(ROOT / BUILD_SCRIPT, checkout / BUILD_SCRIPT)
    (checkout / ".gitignore").write_text(".env\n", encoding="utf-8")
    (checkout / "VERSION").write_text("1.2.3\n", encoding="utf-8")
    revision = "a" * 40
    if mode != "exported":
        subprocess.run([git, "init", "-q"], cwd=checkout, check=True)
        subprocess.run([git, "add", "."], cwd=checkout, check=True)
        subprocess.run(
            [git, "-c", "user.name=test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false",
             "commit", "-qm", "Test checkout"],
            cwd=checkout,
            check=True,
        )
        revision = subprocess.check_output([git, "rev-parse", "HEAD"], cwd=checkout, text=True).strip()
    if mode == "dirty":
        (checkout / "VERSION").write_text("1.2.4\n", encoding="utf-8")
    (checkout / ".env").write_text("TEST_SENTINEL=ignored\n", encoding="utf-8")

    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    docker = stub_bin / "docker"
    docker.write_text(
        '#!/usr/bin/env bash\nset -euo pipefail\nprintf "%s\\n" "$@" > "$BUILD_ARGS"\n'
        'if [ "${@: -1}" = "-" ]; then cat > "$BUILD_ARCHIVE"; fi\n',
        encoding="utf-8",
        newline="\n",
    )
    docker.chmod(0o755)
    args = tmp_path / "args.txt"
    archive = tmp_path / "context.tar.gz"
    subprocess.run(
        [bash, BUILD_SCRIPT.as_posix(), revision, "--build-arg", f"GEOINTEL_BUILD_SHA={revision}", "-t", "geointel:test"],
        cwd=checkout,
        env={
            **os.environ,
            "PATH": f"{stub_bin}{os.pathsep}{os.environ['PATH']}",
            "BUILD_ARGS": args.as_posix(),
            "BUILD_ARCHIVE": archive.as_posix(),
        },
        check=True,
    )
    build_args = args.read_text(encoding="utf-8").splitlines()
    assert build_args[0] == "build"
    assert f"GEOINTEL_BUILD_SHA={revision}" in build_args
    assert "geointel:test" in build_args
    assert build_args[-1] == ("-" if mode == "clean" else ".")
    if mode == "clean":
        version_blob = subprocess.check_output([git, "show", "HEAD:VERSION"], cwd=checkout)
        with tarfile.open(archive, "r:gz") as context:
            assert context.extractfile("VERSION").read() == version_blob
            assert ".env" not in context.getnames()
    else:
        assert not archive.exists()
