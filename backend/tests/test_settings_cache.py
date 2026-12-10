from __future__ import annotations

from app.core.config import get_settings


def test_get_settings_returns_one_cached_instance() -> None:
    first = get_settings()

    assert get_settings() is first


def test_monkeypatched_environment_is_visible_on_next_call(monkeypatch) -> None:
    before = get_settings()

    monkeypatch.setenv("GEOINTEL_API_PREFIX", "/api/v9")
    after = get_settings()

    assert after is not before
    assert after.api_prefix == "/api/v9"


def test_monkeypatched_environment_does_not_leak_between_tests() -> None:
    # Runs after the test above; the autouse fixture and monkeypatch undo
    # must have dropped the cached /api/v9 instance.
    assert get_settings().api_prefix == "/api/v1"


def test_cache_clear_rebuilds_settings(monkeypatch) -> None:
    monkeypatch.setenv("GEOINTEL_APP_VERSION", "9.9.9")
    assert get_settings().app_version == "9.9.9"

    monkeypatch.delenv("GEOINTEL_APP_VERSION")
    assert get_settings().app_version != "9.9.9"
