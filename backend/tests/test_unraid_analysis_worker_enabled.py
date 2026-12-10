"""The Unraid deployment must run the queued analysis job worker.

Detection Lab queues its tiled GPU runs (``POST /detection/run-async``) for
``AnalysisJobWorker``, which only starts when ``GEOINTEL_ANALYSIS_WORKER_ENABLED``
is true. The Unraid deployment wired the AOI worker but never this one, so on
Tower a detection started from the UI stayed ``queued`` forever. The v1.0.0
release journeys found it on 2026-11-19.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_unraid_run_script_enables_the_analysis_worker_by_default() -> None:
    script = (ROOT / "deploy/unraid/run-dockerman-container.sh").read_text(encoding="utf-8")

    assert 'GEOINTEL_ANALYSIS_WORKER_ENABLED="${GEOINTEL_ANALYSIS_WORKER_ENABLED:-true}"' in script
    assert '-e GEOINTEL_ANALYSIS_WORKER_ENABLED="$GEOINTEL_ANALYSIS_WORKER_ENABLED"' in script
    assert '-e GEOINTEL_ANALYSIS_WORKER_POLL_SECONDS="$GEOINTEL_ANALYSIS_WORKER_POLL_SECONDS"' in script


def test_template_compose_and_env_example_enable_the_analysis_worker() -> None:
    template = (ROOT / "deploy/unraid/geointel-unraid-template.xml").read_text(encoding="utf-8")
    compose = (ROOT / "docker-compose.unraid.yml").read_text(encoding="utf-8")
    env_example = (ROOT / "deploy/unraid/geointel.env.example").read_text(encoding="utf-8")

    assert 'Target="GEOINTEL_ANALYSIS_WORKER_ENABLED" Default="true"' in template
    assert "GEOINTEL_ANALYSIS_WORKER_ENABLED: ${GEOINTEL_ANALYSIS_WORKER_ENABLED:-true}" in compose
    assert "GEOINTEL_ANALYSIS_WORKER_ENABLED=true" in env_example
