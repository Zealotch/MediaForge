"""Safe, SHA256-verified in-app yt-dlp release checker and atomic binary updater."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import ssl
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import certifi

logger = logging.getLogger("mediaforge.infrastructure.engine.binary_updater")

GITHUB_RELEASES_API = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
USER_AGENT = "MediaForge/2.0 (https://github.com/yt-dlp/yt-dlp)"
DEFAULT_TIMEOUT_S = 15.0
DOWNLOAD_TIMEOUT_S = 60.0
_CHUNK_SIZE = 64 * 1024
_VERSION_PARTS_RE = re.compile(r"\d+")
_SHA256_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(.+)$")


@dataclass(frozen=True, slots=True)
class UpdateCheckResult:
    """Result of querying GitHub Releases for the latest yt-dlp version."""

    current_version: str
    latest_version: str
    update_available: bool
    release_url: str = ""
    asset_url: str = ""
    checksums_url: str = ""
    asset_name: str = ""
    error: str = ""


@dataclass(frozen=True, slots=True)
class UpdateResult:
    """Result of downloading, SHA256-verifying, and atomically replacing yt-dlp."""

    success: bool
    message: str
    new_version: str = ""
    sha256: str = ""


def parse_version_tuple(version: str) -> tuple[int, ...]:
    """Extract numeric release tuple (e.g. 'stable@2026.12.12' -> (2026, 12, 12))."""
    if not version:
        return ()
    parts = [int(p) for p in _VERSION_PARTS_RE.findall(version)]
    return tuple(parts)


def is_newer_version(current: str, latest: str) -> bool:
    """Return True when `latest` is strictly newer than `current`."""
    cur_t = parse_version_tuple(current)
    lat_t = parse_version_tuple(latest)
    if not lat_t:
        return False
    if not cur_t:
        return True
    return lat_t > cur_t


def parse_sha256sums(sums_text: str, asset_name: str) -> str | None:
    """Extract lowercase 64-char SHA256 hex digest for `asset_name` from SHA2-256SUMS."""
    target = asset_name.strip()
    for raw_line in sums_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = _SHA256_LINE_RE.match(line)
        if not match:
            continue
        digest, fname = match.group(1).lower(), match.group(2).strip()
        if fname == target or fname.endswith(f"/{target}"):
            return digest
    return None


def expected_ytdlp_asset_name(platform: str | None = None) -> str:
    """Return the official yt-dlp release binary asset name for the current OS."""
    plat = platform or sys.platform
    return "yt-dlp.exe" if plat.startswith("win") else "yt-dlp"


class BinaryUpdater:
    """Checks GitHub Releases and performs atomic, SHA256-verified yt-dlp updates."""

    def __init__(
        self,
        *,
        api_url: str = GITHUB_RELEASES_API,
        user_agent: str = USER_AGENT,
    ) -> None:
        self._api_url = api_url
        self._user_agent = user_agent

    def _open_url(
        self, url: str, *, accept: str = "*/*", timeout_s: float = DEFAULT_TIMEOUT_S
    ) -> Any:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": self._user_agent,
                "Accept": accept,
            },
        )
        ctx = ssl.create_default_context(cafile=certifi.where())
        return urllib.request.urlopen(req, timeout=timeout_s, context=ctx)

    def check_ytdlp_update(
        self,
        current_version: str,
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        platform: str | None = None,
    ) -> UpdateCheckResult:
        """Query GitHub latest release and compare with `current_version`."""
        asset_name = expected_ytdlp_asset_name(platform)
        try:
            with self._open_url(
                self._api_url,
                accept="application/vnd.github+json",
                timeout_s=timeout_s,
            ) as resp:
                payload = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429):
                msg = "GitHub API rate limit reached. Please try again later."
            else:
                msg = f"GitHub API returned HTTP {exc.code}."
            logger.warning("yt-dlp update check failed: %s", msg)
            return UpdateCheckResult(
                current_version=current_version,
                latest_version="",
                update_available=False,
                asset_name=asset_name,
                error=msg,
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            msg = f"Network error checking updates: {exc}"
            logger.warning("yt-dlp update check failed: %s", msg)
            return UpdateCheckResult(
                current_version=current_version,
                latest_version="",
                update_available=False,
                asset_name=asset_name,
                error=msg,
            )
        except json.JSONDecodeError as exc:
            msg = f"Invalid response from GitHub API: {exc}"
            logger.warning("yt-dlp update check failed: %s", msg)
            return UpdateCheckResult(
                current_version=current_version,
                latest_version="",
                update_available=False,
                asset_name=asset_name,
                error=msg,
            )

        if not isinstance(payload, dict):
            return UpdateCheckResult(
                current_version=current_version,
                latest_version="",
                update_available=False,
                asset_name=asset_name,
                error="Unexpected GitHub API payload format.",
            )

        latest_version = str(payload.get("tag_name") or "").strip()
        release_url = str(payload.get("html_url") or "").strip()
        asset_url = ""
        checksums_url = ""

        assets = payload.get("assets")
        if isinstance(assets, list):
            for item in assets:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                dl_url = str(item.get("browser_download_url") or "").strip()
                if name == asset_name:
                    asset_url = dl_url
                elif name == "SHA2-256SUMS":
                    checksums_url = dl_url

        if not latest_version:
            return UpdateCheckResult(
                current_version=current_version,
                latest_version="",
                update_available=False,
                release_url=release_url,
                asset_name=asset_name,
                error="Latest release tag missing in GitHub response.",
            )

        return UpdateCheckResult(
            current_version=current_version,
            latest_version=latest_version,
            update_available=is_newer_version(current_version, latest_version),
            release_url=release_url,
            asset_url=asset_url,
            checksums_url=checksums_url,
            asset_name=asset_name,
            error="",
        )

    def update_ytdlp(
        self,
        target_path: Path,
        *,
        check_result: UpdateCheckResult | None = None,
        progress_callback: Callable[[int], None] | None = None,
        timeout_s: float = DOWNLOAD_TIMEOUT_S,
        platform: str | None = None,
    ) -> UpdateResult:
        """Download latest yt-dlp, verify SHA256 against SHA2-256SUMS, and replace atomically."""
        info = check_result
        if info is None or not info.asset_url or not info.checksums_url:
            info = self.check_ytdlp_update(
                info.current_version if info else "",
                timeout_s=DEFAULT_TIMEOUT_S,
                platform=platform,
            )
            if info.error:
                return UpdateResult(success=False, message=info.error)

        if not info.asset_url:
            return UpdateResult(
                success=False,
                message=f"Release {info.latest_version} is missing asset '{info.asset_name}'.",
            )
        if not info.checksums_url:
            return UpdateResult(
                success=False,
                message=f"Release {info.latest_version} is missing SHA2-256SUMS.",
            )

        # 1) Fetch and parse SHA2-256SUMS
        try:
            with self._open_url(info.checksums_url, timeout_s=DEFAULT_TIMEOUT_S) as resp:
                sums_text = resp.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return UpdateResult(success=False, message=f"Failed to fetch SHA2-256SUMS: {exc}")

        expected_sha = parse_sha256sums(
            sums_text, info.asset_name or expected_ytdlp_asset_name(platform)
        )
        if not expected_sha:
            return UpdateResult(
                success=False,
                message=f"Checksum for '{info.asset_name}' not found in SHA2-256SUMS.",
            )

        # 2) Stream binary into same-directory temp file while computing SHA256
        tmp_path: Path | None = None
        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            fd, raw_tmp = tempfile.mkstemp(
                dir=str(target_path.parent),
                prefix=".ytdlp_update_",
                suffix=".tmp",
            )
            tmp_path = Path(raw_tmp)

            hasher = hashlib.sha256()
            downloaded = 0
            last_pct = -1

            with os.fdopen(fd, "wb") as out_fh:
                with self._open_url(info.asset_url, timeout_s=timeout_s) as resp:
                    total_hdr = resp.headers.get("Content-Length") if resp.headers else None
                    total_bytes = int(total_hdr) if total_hdr and total_hdr.isdigit() else 0

                    while True:
                        chunk = resp.read(_CHUNK_SIZE)
                        if not chunk:
                            break
                        out_fh.write(chunk)
                        hasher.update(chunk)
                        downloaded += len(chunk)
                        if progress_callback is not None and total_bytes > 0:
                            pct = min(99, int((downloaded / total_bytes) * 100))
                            if pct != last_pct:
                                last_pct = pct
                                progress_callback(pct)
                out_fh.flush()
                os.fsync(out_fh.fileno())

            actual_sha = hasher.hexdigest().lower()
            if actual_sha != expected_sha.lower():
                logger.error(
                    "yt-dlp SHA256 mismatch: expected %s, got %s", expected_sha, actual_sha
                )
                return UpdateResult(
                    success=False,
                    message="SHA256 checksum verification failed; update aborted.",
                )

            if not (platform or sys.platform).startswith("win"):
                os.chmod(tmp_path, 0o755)

            os.replace(tmp_path, target_path)
            tmp_path = None  # Replaced successfully; do not unlink in finally
            if progress_callback is not None:
                progress_callback(100)

            logger.info(
                "Updated yt-dlp to %s at %s (sha256=%s)",
                info.latest_version,
                target_path,
                actual_sha[:12],
            )
            return UpdateResult(
                success=True,
                message=f"Updated yt-dlp to {info.latest_version}.",
                new_version=info.latest_version,
                sha256=actual_sha,
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.error("yt-dlp update failed: %s", exc)
            return UpdateResult(success=False, message=f"Update failed: {exc}")
        finally:
            if tmp_path is not None and tmp_path.exists():
                with contextlib.suppress(OSError):
                    tmp_path.unlink()
