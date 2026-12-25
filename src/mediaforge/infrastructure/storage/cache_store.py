"""URL-normalized metadata cache, URL history, and thumbnail cache path store."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from mediaforge.infrastructure.storage.app_paths import AppPaths
from mediaforge.infrastructure.storage.atomic_io import atomic_write_json

logger = logging.getLogger("mediaforge.infrastructure.storage.cache_store")

_YOUTUBE_HOSTS: frozenset[str] = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
    }
)
_YOUTUBE_STRIP_PARAMS: frozenset[str] = frozenset(
    {"si", "pp", "feature", "t", "index", "ab_channel", "utm_source", "utm_medium", "utm_campaign"}
)


def canonicalize_url(raw_url: str) -> str:
    """Normalize URLs so equivalent YouTube links resolve to the same cache key."""
    url = raw_url.strip()
    if not url:
        return ""
    parsed = urlsplit(url)
    host = parsed.netloc.lower()
    if host.startswith("www.") and host in _YOUTUBE_HOSTS:
        norm_host = "www.youtube.com"
    elif host in _YOUTUBE_HOSTS:
        norm_host = host
    else:
        return url

    query_items = dict(parse_qsl(parsed.query, keep_blank_values=False))

    # youtu.be/<video_id> -> https://www.youtube.com/watch?v=<video_id>
    if host == "youtu.be":
        video_id = parsed.path.strip("/").split("/")[0]
        if video_id:
            kept: list[tuple[str, str]] = [("v", video_id)]
            if "list" in query_items:
                kept.append(("list", query_items["list"]))
            return urlunsplit(("https", "www.youtube.com", "/watch", urlencode(kept), ""))

    # Normalize mobile/music/bare youtube watch & playlist URLs
    if norm_host in ("youtube.com", "m.youtube.com", "music.youtube.com", "www.youtube.com"):
        filtered = [
            (k, v) for k, v in sorted(query_items.items()) if k.lower() not in _YOUTUBE_STRIP_PARAMS
        ]
        path = parsed.path.rstrip("/") or "/"
        return urlunsplit(("https", "www.youtube.com", path, urlencode(filtered), ""))

    return url


class CacheStore:
    """Thread-safe JSON analysis cache, URL history, and thumbnail path manager."""

    def __init__(
        self,
        paths: AppPaths,
        *,
        ttl_seconds: int = 1800,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._paths = paths
        self._ttl_seconds = max(60, ttl_seconds)
        self._clock = clock
        self._lock = threading.RLock()

    @staticmethod
    def _url_hash(url: str) -> str:
        canonical = canonicalize_url(url)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]

    def _analysis_path(self, url: str) -> Path:
        return self._paths.cache_dir / f"{self._url_hash(url)}.json"

    def get_analysis(self, url: str) -> dict[str, Any] | None:
        """Return cached yt-dlp JSON dict if present and within TTL, else None."""
        cache_path = self._analysis_path(url)
        with self._lock:
            if not cache_path.exists():
                return None
            try:
                mtime = cache_path.stat().st_mtime
            except OSError:
                return None

            if (self._clock() - mtime) > self._ttl_seconds:
                with contextlib.suppress(OSError):
                    cache_path.unlink()
                return None

            try:
                data = json.loads(cache_path.read_text(encoding="utf-8"))
                return data if isinstance(data, dict) else None
            except (OSError, json.JSONDecodeError) as exc:
                logger.debug("Corrupt analysis cache %s: %s", cache_path, exc)
                return None

    def set_analysis(self, url: str, payload: dict[str, Any]) -> None:
        """Persist raw yt-dlp JSON dictionary atomically under normalized URL key."""
        if not url or not payload:
            return
        cache_path = self._analysis_path(url)
        with self._lock:
            try:
                atomic_write_json(cache_path, payload, indent=0)
            except OSError as exc:
                logger.warning("Failed to write analysis cache %s: %s", cache_path, exc)

    def get_url_history(self) -> list[str]:
        """Return most-recent-first URL history."""
        with self._lock:
            if not self._paths.history_path.exists():
                return []
            try:
                raw = json.loads(self._paths.history_path.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    return [str(u) for u in raw if isinstance(u, str) and u.strip()]
            except (OSError, json.JSONDecodeError) as exc:
                logger.debug("Failed to read URL history: %s", exc)
            return []

    def add_url_history(self, url: str, *, max_items: int = 50) -> list[str]:
        """Prepend `url` uniquely to URL history and persist atomically."""
        cleaned = url.strip()
        if not cleaned:
            return self.get_url_history()
        with self._lock:
            history = self.get_url_history()
            if cleaned in history:
                history.remove(cleaned)
            history.insert(0, cleaned)
            history = history[: max(1, max_items)]
            try:
                atomic_write_json(self._paths.history_path, history)
            except OSError as exc:
                logger.warning("Failed to write URL history: %s", exc)
            return history

    def thumbnail_path(self, media_id: str, ext: str = ".jpg") -> Path:
        """Return deterministic thumbnail file path inside `AppPaths.thumbnails_dir`."""
        safe_id = "".join(c for c in media_id if c.isalnum() or c in "_-") or "unknown"
        norm_ext = ext if ext.startswith(".") else f".{ext}"
        return self._paths.thumbnails_dir / f"{safe_id}{norm_ext.lower()}"

    def find_cached_thumbnail(self, media_id: str) -> Path | None:
        """Find an already-cached thumbnail for `media_id` across common extensions."""
        for ext in (".jpg", ".webp", ".png"):
            candidate = self.thumbnail_path(media_id, ext)
            if candidate.exists():
                return candidate
        return None

    def clear_thumbnails(self) -> int:
        """Delete only cached thumbnail files (preserving JSON analysis caches)."""
        removed = 0
        with self._lock:
            if not self._paths.thumbnails_dir.exists():
                return 0
            for item in self._paths.thumbnails_dir.iterdir():
                if item.is_file():
                    try:
                        item.unlink()
                        removed += 1
                    except OSError as exc:
                        logger.debug("Could not remove thumbnail %s: %s", item, exc)
        return removed
