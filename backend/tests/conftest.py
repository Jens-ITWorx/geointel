"""Canonical backend-test import boundary.

Pytest is intentionally runnable from ``backend/`` because that is the CI
entrypoint.  Some contract tests exercise repository-level deterministic
scripts; put the canonical repository root ahead of the legacy
``backend/scripts`` helper directory so those imports resolve to the code that
is actually shipped by the root Docker build.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
repository_root_text = str(REPOSITORY_ROOT)
if repository_root_text not in sys.path:
    sys.path.insert(0, repository_root_text)

# The explicit fixture detector/segmenter are disabled by default at runtime.
# Most behaviour tests drive them deliberately, so the test process opts in;
# tests that need the production default override it per test.
os.environ.setdefault("GEOINTEL_FIXTURE_MODELS_ENABLED", "true")

from app.core.config import get_settings  # noqa: E402


def _clear_settings_cache_after(method_name: str) -> None:
    original = getattr(pytest.MonkeyPatch, method_name)
    if getattr(original, "_geointel_clears_settings", False):
        return

    def wrapper(self, *args, **kwargs):
        try:
            return original(self, *args, **kwargs)
        finally:
            get_settings.cache_clear()

    wrapper._geointel_clears_settings = True  # type: ignore[attr-defined]
    setattr(pytest.MonkeyPatch, method_name, wrapper)


# ``get_settings`` is cached per process. A test that changes the environment
# through monkeypatch must see the new values on its next call, and must not
# leak them into later tests once monkeypatch restores the environment.
for _method_name in ("setenv", "delenv", "undo"):
    _clear_settings_cache_after(_method_name)


@pytest.fixture(autouse=True)
def _reset_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _reset_resolution_cache():
    from app.services.outbound_request_guard import clear_resolution_cache

    clear_resolution_cache()
    yield
    clear_resolution_cache()
