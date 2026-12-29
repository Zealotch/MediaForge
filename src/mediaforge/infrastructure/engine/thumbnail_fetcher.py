"""Cached, deduplicated, Pillow-validated thumbnail downloader using AppPaths."""

from __future__ import annotations

import contextlib
import io
import logging
import os
import ssl
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

import certifi
from PIL import Image, UnidentifiedImageError

from mediaforge.infrastructure.storage.cache_store import CacheStore

logger = logging.getLogger("mediaforge.infrastructure.engine.thumbnail_fetcher")

_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


class ThumbnailFetcher:
    """Downloads, validates, and caches thumbnails in `AppPaths.thumbnails_dir`."""

    def __init__(self, cache_store: CacheStore, *, timeout_s: float = 15.0) -> None:
        self._cache = cache_store
        self._timeout_s = timeout_s
        self._lock = threading.Lock()
        self._inflight: dict[str, threading.Event] = {}

    def fetch(
        self,
        media_id: str,
        url: str,
        *,
        cancel_event: threading.Event | None = None,
    ) -> bytes | None:
        """Return validated image bytes (normalized to PNG if WebP) or None on failure/cancel."""
        if not media_id or not url:
            return None
        if cancel_event is not None and cancel_event.is_set():
            return None

        # Fast path: cache hit
        cached = self._read_cached(media_id)
        if cached is not None:
            return cached

        # Deduplicate concurrent requests for the same media_id
        wait_event: threading.Event | None = None
        own_event: threading.Event | None = None
        with self._lock:
            existing = self._inflight.get(media_id)
            if existing is not None:
                wait_event = existing
            else:
                own_event = threading.Event()
                self._inflight[media_id] = own_event

        if wait_event is not None:
            wait_event.wait(timeout=self._timeout_s + 2.0)
            if cancel_event is not None and cancel_event.is_set():
                return None
            return self._read_cached(media_id)

        try:
            if cancel_event is not None and cancel_event.is_set():
                return None

            raw_bytes = self._download_bytes(url)
            if raw_bytes is None:
                return None
            if cancel_event is not None and cancel_event.is_set():
                return None

            validated = self._validate_and_normalize(raw_bytes)
            if validated is None:
                return None

            img_bytes, ext = validated
            dest = self._cache.thumbnail_path(media_id, ext)
            self._atomic_write_bytes(dest, img_bytes)
            return img_bytes
        finally:
            with self._lock:
                self._inflight.pop(media_id, None)
            if own_event is not None:
                own_event.set()

    def get_cached_bytes(self, media_id: str) -> bytes | None:
        """Read already-cached thumbnail bytes from disk if present."""
        if not media_id:
            return None
        return self._read_cached(media_id)

    def _read_cached(self, media_id: str) -> bytes | None:
        path = self._cache.find_cached_thumbnail(media_id)
        if path is None:
            return None
        try:
            return path.read_bytes()
        except OSError:
            return None

    def _download_bytes(self, url: str) -> bytes | None:
        req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
        try:
            ctx = ssl.create_default_context(cafile=certifi.where())
            with urllib.request.urlopen(req, timeout=self._timeout_s, context=ctx) as resp:
                data = resp.read()
                return bytes(data) if data else None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.debug("Thumbnail download failed for %s: %s", url, exc)
            return None

    @staticmethod
    def _validate_and_normalize(raw_bytes: bytes) -> tuple[bytes, str] | None:
        """Verify image integrity via Pillow; convert WebP to PNG for universal Qt compatibility."""
        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                fmt = (img.format or "").upper()
                if fmt == "JPEG":
                    img.load()
                    return raw_bytes, ".jpg"
                if fmt == "PNG":
                    img.load()
                    return raw_bytes, ".png"
                # Convert WebP or other formats cleanly to PNG
                converted = img.convert("RGBA")
                buf = io.BytesIO()
                converted.save(buf, format="PNG")
                return buf.getvalue(), ".png"
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            logger.debug("Invalid thumbnail image payload: %s", exc)
            return None

    @staticmethod
    def _atomic_write_bytes(dest: Path, data: bytes) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=dest.parent,
                prefix=f".{dest.name}.",
                suffix=".tmp",
                delete=False,
            ) as tmp:
                tmp_path = Path(tmp.name)
                tmp.write(data)
                tmp.flush()
            os.replace(tmp_path, dest)
        except OSError as exc:
            logger.debug("Could not cache thumbnail %s: %s", dest, exc)
            if tmp_path is not None and tmp_path.exists():
                with contextlib.suppress(OSError):
                    tmp_path.unlink()
