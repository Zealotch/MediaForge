"""Authenticated loopback HTTP bridge for the MediaForge browser companion."""

from __future__ import annotations

import hmac
import json
import logging
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

logger = logging.getLogger("mediaforge.infrastructure.bridge.local_server")

_ALLOWED_ORIGIN_PREFIXES = ("chrome-extension://", "moz-extension://")
_MAX_BODY_BYTES = 65536
_VALID_MEDIA_TYPES = frozenset({"audio", "video"})


class _BridgeHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer carrying typed bridge callbacks."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        *,
        token_provider: Callable[[], str],
        profiles_provider: Callable[[], list[dict[str, str]]],
        on_enqueue: Callable[[str, str | None, str | None, bool], None],
        on_open: Callable[[str], None],
        app_version: str,
    ) -> None:
        self.token_provider = token_provider
        self.profiles_provider = profiles_provider
        self.on_enqueue = on_enqueue
        self.on_open = on_open
        self.app_version = app_version
        super().__init__(server_address, handler_cls)


class _BridgeRequestHandler(BaseHTTPRequestHandler):
    """Handles CORS, token auth, and `/api/v1/*` JSON endpoints."""

    server: _BridgeHTTPServer

    def log_message(self, format: str, *args: Any) -> None:
        logger.debug("Bridge HTTP: " + format, *args)

    def _check_origin(self) -> tuple[bool, str | None]:
        origin = self.headers.get("Origin")
        if origin is None or not origin.strip():
            return True, None
        origin = origin.strip()
        if origin.startswith(_ALLOWED_ORIGIN_PREFIXES):
            return True, origin
        return False, origin

    def _send_cors_headers(self, origin: str | None) -> None:
        if origin is not None:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header(
                "Access-Control-Allow-Headers", "Content-Type, X-MediaForge-Token"
            )
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Vary", "Origin")

    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
        origin: str | None = None,
    ) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._send_cors_headers(origin)
        self.end_headers()
        self.wfile.write(body)

    def _authenticate(self, origin: str | None) -> bool:
        expected = self.server.token_provider()
        provided = self.headers.get("X-MediaForge-Token", "")
        if not expected or not hmac.compare_digest(provided, expected):
            self._send_json(401, {"error": "unauthorized"}, origin=origin)
            return False
        return True

    def _read_json_body(self, origin: str | None) -> dict[str, Any] | None:
        raw_len = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_len)
        except ValueError:
            self._send_json(400, {"error": "invalid_content_length"}, origin=origin)
            return None
        if length < 0 or length > _MAX_BODY_BYTES:
            self._send_json(400, {"error": "body_too_large"}, origin=origin)
            return None
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(400, {"error": "invalid_json"}, origin=origin)
            return None
        if not isinstance(parsed, dict):
            self._send_json(400, {"error": "json_object_required"}, origin=origin)
            return None
        return parsed

    def do_OPTIONS(self) -> None:
        allowed, origin = self._check_origin()
        if not allowed:
            self._send_json(403, {"error": "forbidden_origin"})
            return
        self.send_response(204)
        self._send_cors_headers(origin)
        self.end_headers()

    def do_GET(self) -> None:
        allowed, origin = self._check_origin()
        if not allowed:
            self._send_json(403, {"error": "forbidden_origin"})
            return
        if not self._authenticate(origin):
            return

        path = self.path.split("?", 1)[0]
        if path == "/api/v1/health":
            self._send_json(
                200,
                {
                    "app": "MediaForge",
                    "version": self.server.app_version,
                    "status": "ok",
                    "profiles": self.server.profiles_provider(),
                },
                origin=origin,
            )
            return

        self._send_json(404, {"error": "not_found"}, origin=origin)

    def do_POST(self) -> None:
        allowed, origin = self._check_origin()
        if not allowed:
            self._send_json(403, {"error": "forbidden_origin"})
            return
        if not self._authenticate(origin):
            return

        path = self.path.split("?", 1)[0]
        if path == "/api/v1/enqueue":
            self._handle_enqueue(origin)
            return
        if path == "/api/v1/open":
            self._handle_open(origin)
            return

        self._send_json(404, {"error": "not_found"}, origin=origin)

    def _handle_enqueue(self, origin: str | None) -> None:
        data = self._read_json_body(origin)
        if data is None:
            return
        url = data.get("url")
        if not isinstance(url, str) or not url.strip().startswith(("http://", "https://")):
            self._send_json(400, {"error": "invalid_url"}, origin=origin)
            return
        clean_url = url.strip()

        profile_raw = data.get("profile_name")
        profile_name: str | None = None
        if profile_raw is not None:
            if not isinstance(profile_raw, str):
                self._send_json(400, {"error": "invalid_profile_name"}, origin=origin)
                return
            profile_name = profile_raw.strip() or None

        media_type_raw = data.get("media_type")
        media_type: str | None = None
        if media_type_raw is not None:
            if (
                not isinstance(media_type_raw, str)
                or media_type_raw.strip().lower() not in _VALID_MEDIA_TYPES
            ):
                self._send_json(400, {"error": "invalid_media_type"}, origin=origin)
                return
            media_type = media_type_raw.strip().lower()

        auto_start_raw = data.get("auto_start", True)
        if not isinstance(auto_start_raw, bool):
            self._send_json(400, {"error": "invalid_auto_start"}, origin=origin)
            return

        self.server.on_enqueue(clean_url, profile_name, media_type, auto_start_raw)
        self._send_json(202, {"queued": True, "url": clean_url}, origin=origin)

    def _handle_open(self, origin: str | None) -> None:
        data = self._read_json_body(origin)
        if data is None:
            return
        url = data.get("url")
        if not isinstance(url, str) or not url.strip().startswith(("http://", "https://")):
            self._send_json(400, {"error": "invalid_url"}, origin=origin)
            return
        clean_url = url.strip()
        self.server.on_open(clean_url)
        self._send_json(200, {"opened": True, "url": clean_url}, origin=origin)


class LocalBridgeServer:
    """Thread-managed loopback HTTP server bound strictly to 127.0.0.1."""

    def __init__(
        self,
        *,
        token_provider: Callable[[], str],
        profiles_provider: Callable[[], list[dict[str, str]]],
        on_enqueue: Callable[[str, str | None, str | None, bool], None],
        on_open: Callable[[str], None],
        app_version: str,
    ) -> None:
        self._token_provider = token_provider
        self._profiles_provider = profiles_provider
        self._on_enqueue = on_enqueue
        self._on_open = on_open
        self._app_version = app_version
        self._httpd: _BridgeHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._port = 0

    @property
    def is_running(self) -> bool:
        return self._httpd is not None and self._thread is not None and self._thread.is_alive()

    @property
    def port(self) -> int:
        return self._port

    def start(self, port: int = 47821) -> int:
        """Bind to 127.0.0.1:`port` and start serving in a daemon thread."""
        if self.is_running:
            self.stop()
        httpd = _BridgeHTTPServer(
            ("127.0.0.1", port),
            _BridgeRequestHandler,
            token_provider=self._token_provider,
            profiles_provider=self._profiles_provider,
            on_enqueue=self._on_enqueue,
            on_open=self._on_open,
            app_version=self._app_version,
        )
        bound_port = int(httpd.server_address[1])
        thread = threading.Thread(
            target=httpd.serve_forever,
            name="MediaForgeLocalBridge",
            daemon=True,
        )
        self._httpd = httpd
        self._thread = thread
        self._port = bound_port
        thread.start()
        logger.info("Local bridge listening on http://127.0.0.1:%d", bound_port)
        return bound_port

    def stop(self) -> None:
        """Shut down the HTTP server and release its socket."""
        httpd = self._httpd
        thread = self._thread
        self._httpd = None
        self._thread = None
        self._port = 0
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        logger.info("Local bridge stopped")
