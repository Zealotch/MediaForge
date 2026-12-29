"""Unit tests for BinaryUpdater (version comparison, GitHub API handling, SHA256 atomic update)."""

from __future__ import annotations

import hashlib
import io
import json
import urllib.error
from pathlib import Path
from typing import Any
from unittest.mock import patch

from mediaforge.infrastructure.engine import (
    BinaryUpdater,
    UpdateCheckResult,
    is_newer_version,
    parse_sha256sums,
    parse_version_tuple,
)


class _FakeHTTPResponse:
    def __init__(self, body: bytes, headers: dict[str, str] | None = None) -> None:
        self._buf = io.BytesIO(body)
        self.headers = headers or {"Content-Length": str(len(body))}

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        self._buf.close()


def test_version_comparison_and_sha256sums_parser() -> None:
    assert parse_version_tuple("stable@2026.07.04") == (2026, 7, 4)
    assert is_newer_version("2026.07.04", "2026.12.12") is True
    assert is_newer_version("2026.12.12", "2026.12.12") is False
    assert is_newer_version("2026.12.22", "2026.12.12") is False
    assert is_newer_version("", "2026.12.12") is True

    digest = "a" * 64
    sums = f"{'b' * 64}  yt-dlp\n{digest}  yt-dlp.exe\n"
    assert parse_sha256sums(sums, "yt-dlp.exe") == digest
    assert parse_sha256sums(sums, "missing.exe") is None

    from mediaforge.infrastructure.engine.binary_resolver import _clean_version_line

    raw_ff = (
        "ffmpeg version 7.1.1-essentials_build-www.gyan.dev "
        "Copyright (c) 2000-2025 the FFmpeg developers"
    )
    assert _clean_version_line("ffmpeg", raw_ff) == "7.1.1-essentials_build"


def test_check_ytdlp_update_available_equal_and_errors() -> None:
    updater = BinaryUpdater()
    payload = json.dumps(
        {
            "tag_name": "2026.12.12",
            "html_url": "https://github.com/yt-dlp/yt-dlp/releases/tag/2026.12.12",
            "assets": [
                {
                    "name": "yt-dlp.exe",
                    "browser_download_url": "https://example.invalid/yt-dlp.exe",
                },
                {
                    "name": "SHA2-256SUMS",
                    "browser_download_url": "https://example.invalid/SHA2-256SUMS",
                },
            ],
        }
    ).encode("utf-8")

    with patch.object(updater, "_open_url", return_value=_FakeHTTPResponse(payload)):
        older = updater.check_ytdlp_update("2026.07.04", platform="win32")
    assert older.update_available is True
    assert older.latest_version == "2026.12.12"
    assert older.asset_url == "https://example.invalid/yt-dlp.exe"
    assert older.checksums_url == "https://example.invalid/SHA2-256SUMS"
    assert older.error == ""

    with patch.object(updater, "_open_url", return_value=_FakeHTTPResponse(payload)):
        same = updater.check_ytdlp_update("2026.12.12", platform="win32")
    assert same.update_available is False
    assert same.error == ""

    with patch.object(
        updater,
        "_open_url",
        side_effect=urllib.error.URLError("offline"),
    ):
        net_err = updater.check_ytdlp_update("2026.12.12", platform="win32")
    assert net_err.update_available is False
    assert "Network error" in net_err.error

    with patch.object(
        updater,
        "_open_url",
        side_effect=urllib.error.HTTPError("https://api", 403, "Forbidden", None, None),  # type: ignore[arg-type]
    ):
        rate_err = updater.check_ytdlp_update("2026.12.12", platform="win32")
    assert "rate limit" in rate_err.error.lower()


def test_update_ytdlp_verifies_sha256_and_replaces_atomically(tmp_path: Path) -> None:
    target = tmp_path / "bin" / "yt-dlp.exe"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"old-binary")

    new_bytes = b"brand-new-ytdlp-binary-payload"
    good_sha = hashlib.sha256(new_bytes).hexdigest()
    sums_bytes = f"{good_sha}  yt-dlp.exe\n".encode()

    check = UpdateCheckResult(
        current_version="2026.07.04",
        latest_version="2026.12.12",
        update_available=True,
        asset_url="https://example.invalid/yt-dlp.exe",
        checksums_url="https://example.invalid/SHA2-256SUMS",
        asset_name="yt-dlp.exe",
    )

    updater = BinaryUpdater()

    def _fake_open(url: str, **_kwargs: Any) -> _FakeHTTPResponse:
        if url.endswith("SHA2-256SUMS"):
            return _FakeHTTPResponse(sums_bytes)
        return _FakeHTTPResponse(new_bytes)

    progress_ticks: list[int] = []
    with patch.object(updater, "_open_url", side_effect=_fake_open):
        res = updater.update_ytdlp(
            target,
            check_result=check,
            progress_callback=progress_ticks.append,
            platform="win32",
        )

    assert res.success is True
    assert res.new_version == "2026.12.12"
    assert res.sha256 == good_sha
    assert target.read_bytes() == new_bytes
    assert 100 in progress_ticks
    assert list(target.parent.glob("*.tmp")) == []


def test_update_ytdlp_rejects_sha256_mismatch_and_cleans_temp_file(tmp_path: Path) -> None:
    target = tmp_path / "bin" / "yt-dlp.exe"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"safe-original-binary")

    corrupted_bytes = b"tampered-binary"
    wrong_sha = "0" * 64
    sums_bytes = f"{wrong_sha}  yt-dlp.exe\n".encode()

    check = UpdateCheckResult(
        current_version="2026.07.04",
        latest_version="2026.12.12",
        update_available=True,
        asset_url="https://example.invalid/yt-dlp.exe",
        checksums_url="https://example.invalid/SHA2-256SUMS",
        asset_name="yt-dlp.exe",
    )

    updater = BinaryUpdater()

    def _fake_open(url: str, **_kwargs: Any) -> _FakeHTTPResponse:
        if url.endswith("SHA2-256SUMS"):
            return _FakeHTTPResponse(sums_bytes)
        return _FakeHTTPResponse(corrupted_bytes)

    with patch.object(updater, "_open_url", side_effect=_fake_open):
        res = updater.update_ytdlp(target, check_result=check, platform="win32")

    assert res.success is False
    assert "checksum" in res.message.lower()
    assert target.read_bytes() == b"safe-original-binary"
    assert list(target.parent.glob("*.tmp")) == []


def test_open_url_uses_certifi_ssl_context() -> None:
    import ssl

    import certifi

    updater = BinaryUpdater()
    captured: dict[str, Any] = {}

    def _fake_urlopen(req: Any, *, timeout: float, context: ssl.SSLContext) -> _FakeHTTPResponse:
        captured["url"] = req.full_url
        captured["timeout"] = timeout
        captured["context"] = context
        return _FakeHTTPResponse(b"{}")

    where_target = "mediaforge.infrastructure.engine.binary_updater.certifi.where"
    open_target = "mediaforge.infrastructure.engine.binary_updater.urllib.request.urlopen"
    url = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
    with (
        patch(where_target, return_value=certifi.where()) as mock_where,
        patch(open_target, side_effect=_fake_urlopen),
        updater._open_url(url) as resp,
    ):
        assert resp.read() == b"{}"

    mock_where.assert_called_once()
    assert isinstance(captured["context"], ssl.SSLContext)
