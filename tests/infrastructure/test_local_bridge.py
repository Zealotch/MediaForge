"""Unit tests for the authenticated loopback HTTP bridge server."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Generator
from dataclasses import dataclass, field
from typing import Any

import pytest

from mediaforge.infrastructure.bridge.local_server import LocalBridgeServer

_TOKEN = "a" * 32


@dataclass
class _BridgeHarness:
    port: int
    enqueued: list[tuple[str, str | None, str | None, bool]] = field(default_factory=list)
    opened: list[str] = field(default_factory=list)

    def request(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        token: str | None = _TOKEN,
        origin: str | None = None,
    ) -> tuple[int, dict[str, str], dict[str, Any] | None]:
        url = f"http://127.0.0.1:{self.port}{path}"
        headers: dict[str, str] = {}
        if token is not None:
            headers["X-MediaForge-Token"] = token
        if origin is not None:
            headers["Origin"] = origin
        data: bytes | None = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                raw = resp.read()
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                parsed = json.loads(raw.decode("utf-8")) if raw else None
                return resp.status, resp_headers, parsed
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            resp_headers = {k.lower(): v for k, v in exc.headers.items()}
            parsed = json.loads(raw.decode("utf-8")) if raw else None
            return exc.code, resp_headers, parsed


@pytest.fixture
def bridge() -> Generator[_BridgeHarness, None, None]:
    harness = _BridgeHarness(port=0)
    server = LocalBridgeServer(
        token_provider=lambda: _TOKEN,
        profiles_provider=lambda: [{"name": "Music M4A", "media_type": "audio"}],
        on_enqueue=lambda u, p, m, a: harness.enqueued.append((u, p, m, a)),
        on_open=lambda u: harness.opened.append(u),
        app_version="2.1.0",
    )
    harness.port = server.start(port=0)
    try:
        yield harness
    finally:
        server.stop()


def test_health_requires_valid_token(bridge: _BridgeHarness) -> None:
    status_missing, _, _ = bridge.request("GET", "/api/v1/health", token=None)
    assert status_missing == 401

    status_wrong, _, _ = bridge.request("GET", "/api/v1/health", token="wrong")
    assert status_wrong == 401

    status_ok, _, payload = bridge.request("GET", "/api/v1/health")
    assert status_ok == 200
    assert payload == {
        "app": "MediaForge",
        "version": "2.1.0",
        "status": "ok",
        "profiles": [{"name": "Music M4A", "media_type": "audio"}],
    }


def test_origin_enforcement_and_preflight(bridge: _BridgeHarness) -> None:
    status_evil, _, _ = bridge.request(
        "GET", "/api/v1/health", origin="https://evil.example"
    )
    assert status_evil == 403

    ext_origin = "chrome-extension://abcdefghijklmnop"
    status_ext, headers_ext, _ = bridge.request(
        "GET", "/api/v1/health", origin=ext_origin
    )
    assert status_ext == 200
    assert headers_ext.get("access-control-allow-origin") == ext_origin

    status_opt_ok, headers_opt, _ = bridge.request(
        "OPTIONS", "/api/v1/enqueue", token=None, origin=ext_origin
    )
    assert status_opt_ok == 204
    assert headers_opt.get("access-control-allow-origin") == ext_origin

    status_opt_bad, _, _ = bridge.request(
        "OPTIONS", "/api/v1/enqueue", token=None, origin="https://evil.example"
    )
    assert status_opt_bad == 403


def test_enqueue_endpoint_validation_and_dispatch(bridge: _BridgeHarness) -> None:
    status_unauth, _, _ = bridge.request(
        "POST",
        "/api/v1/enqueue",
        body={"url": "https://music.youtube.com/watch?v=abc123"},
        token="bad",
    )
    assert status_unauth == 401

    status_bad_url, _, _ = bridge.request(
        "POST", "/api/v1/enqueue", body={"url": "ftp://example.com/file"}
    )
    assert status_bad_url == 400

    status_bad_type, _, _ = bridge.request(
        "POST",
        "/api/v1/enqueue",
        body={"url": "https://example.com/watch", "media_type": "image"},
    )
    assert status_bad_type == 400

    url = "https://music.youtube.com/watch?v=HszXyiAtBwo"
    status_ok, _, payload = bridge.request(
        "POST",
        "/api/v1/enqueue",
        body={
            "url": url,
            "profile_name": "Music M4A",
            "media_type": "audio",
            "auto_start": False,
        },
    )
    assert status_ok == 202
    assert payload == {"queued": True, "url": url}
    assert bridge.enqueued == [(url, "Music M4A", "audio", False)]


def test_open_endpoint_validation_and_dispatch(bridge: _BridgeHarness) -> None:
    status_bad, _, _ = bridge.request("POST", "/api/v1/open", body={"url": ""})
    assert status_bad == 400

    url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    status_ok, _, payload = bridge.request("POST", "/api/v1/open", body={"url": url})
    assert status_ok == 200
    assert payload == {"opened": True, "url": url}
    assert bridge.opened == [url]
