import socket

import pytest

from app.services import outbound_request_guard as guard


def _fake_resolver(addresses, calls):
    def resolve(host, port, family=0, type=0, proto=0, flags=0):  # noqa: A002, ARG001
        calls.append(host)
        return [
            (socket.AF_INET6 if ":" in address else socket.AF_INET, socket.SOCK_STREAM, 6, "",
             (address, 0, 0, 0) if ":" in address else (address, 0))
            for address in addresses[host.casefold()]
        ]

    return resolve


def test_a_host_is_resolved_once_for_the_check_and_the_connection(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(socket, "getaddrinfo", _fake_resolver({"example.test": ["93.184.215.14"]}, calls))
    connected: list[tuple] = []

    class FakeSocket:
        def __init__(self, family, socktype, proto):
            self.family = family

        def settimeout(self, timeout):
            pass

        def connect(self, address):
            connected.append(address)

        def close(self):
            pass

    monkeypatch.setattr(socket, "socket", FakeSocket)
    guard.assert_public_http_url("https://example.test/a")
    guard.assert_public_http_url("https://example.test/b")
    guard._pinned_create_connection(("example.test", 443), 5)
    assert calls == ["example.test"]
    assert connected == [("93.184.215.14", 443)]


def test_the_connection_never_uses_a_private_address(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(socket, "getaddrinfo", _fake_resolver({"rebind.test": ["10.0.0.5"]}, calls))
    with pytest.raises(OSError):
        guard._pinned_create_connection(("rebind.test", 443), 5)


def test_a_resolution_expires(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(socket, "getaddrinfo", _fake_resolver({"example.test": ["93.184.215.14"]}, calls))
    clock = [1000.0]
    monkeypatch.setattr(guard.time, "monotonic", lambda: clock[0])
    guard._resolve("example.test")
    clock[0] += guard.RESOLUTION_TTL_SECONDS - 1
    guard._resolve("example.test")
    clock[0] += 2
    guard._resolve("EXAMPLE.test")
    assert calls == ["example.test", "EXAMPLE.test"]


def test_a_failed_resolution_is_not_cached(monkeypatch):
    calls: list[str] = []

    def failing(host, *args, **kwargs):
        calls.append(host)
        raise socket.gaierror("temporary failure")

    monkeypatch.setattr(socket, "getaddrinfo", failing)
    assert guard._resolved_addresses("down.test") == []
    assert guard._resolved_addresses("down.test") == []
    assert calls == ["down.test", "down.test"]


def test_the_openers_use_the_pinned_connections():
    for opener in (guard.no_redirect_opener(), guard.validated_redirect_opener("https://example.test/")):
        handlers = {type(handler) for handler in opener.handlers}
        assert guard._PinnedHTTPSHandler in handlers and guard._PinnedHTTPHandler in handlers
