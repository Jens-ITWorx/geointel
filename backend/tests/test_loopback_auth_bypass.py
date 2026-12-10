"""A loopback client without proxy headers is not automatically trusted."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app
from app.services.auth_service import AuthService

PROTECTED_PATH = "/api/v1/detection/models"


def _enable_auth(monkeypatch) -> None:
    monkeypatch.setenv("GEOINTEL_AUTH_ENABLED", "true")
    monkeypatch.setenv("GEOINTEL_AUTH_REQUIRE_HTTPS", "false")
    monkeypatch.setenv("GEOINTEL_AUTH_USERNAME", "operator")
    monkeypatch.setenv(
        "GEOINTEL_AUTH_PASSWORD_HASH",
        AuthService.hash_password("correct horse battery staple", salt=b"geointel-test-salt", iterations=100_000),
    )
    monkeypatch.setenv("GEOINTEL_AUTH_SESSION_SECRET", "test-session-secret-that-is-long-enough")


def _loopback_client(host: str = "127.0.0.1") -> TestClient:
    return TestClient(create_app(), client=(host, 50000))


def test_direct_loopback_request_requires_a_session_by_default(monkeypatch) -> None:
    _enable_auth(monkeypatch)
    monkeypatch.delenv("GEOINTEL_LOOPBACK_AUTH_BYPASS_ENABLED", raising=False)

    for host in ("127.0.0.1", "::1"):
        response = _loopback_client(host).get(PROTECTED_PATH)
        assert response.status_code == 401, host
        assert response.json()["error"] == "AUTHENTICATION_REQUIRED"


def test_health_probes_stay_reachable_from_loopback_without_a_session(monkeypatch) -> None:
    _enable_auth(monkeypatch)
    monkeypatch.delenv("GEOINTEL_LOOPBACK_AUTH_BYPASS_ENABLED", raising=False)

    response = _loopback_client().get("/health/live")

    assert response.status_code == 200


def test_explicit_opt_in_allows_direct_loopback_operator_calls(monkeypatch) -> None:
    _enable_auth(monkeypatch)
    monkeypatch.setenv("GEOINTEL_LOOPBACK_AUTH_BYPASS_ENABLED", "true")

    response = _loopback_client().get(PROTECTED_PATH)

    assert response.status_code == 200


def test_opt_in_never_trusts_proxied_or_remote_requests(monkeypatch) -> None:
    _enable_auth(monkeypatch)
    monkeypatch.setenv("GEOINTEL_LOOPBACK_AUTH_BYPASS_ENABLED", "true")

    proxied = _loopback_client().get(PROTECTED_PATH, headers={"x-real-ip": "203.0.113.9"})
    forwarded = _loopback_client().get(PROTECTED_PATH, headers={"x-forwarded-for": "203.0.113.9"})
    remote = _loopback_client("192.0.2.10").get(PROTECTED_PATH)

    assert proxied.status_code == 401
    assert forwarded.status_code == 401
    assert remote.status_code == 401
