"""Structured parser for yt-dlp JSON progress templates and after_move metadata prints."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from mediaforge.domain.models.job import DownloadProgress
from mediaforge.infrastructure.engine.command_builder import (
    META_PREFIX,
    POSTPROCESS_PREFIX,
    PROGRESS_PREFIX,
)

_ALREADY_DOWNLOADED_RE = re.compile(r"\[download\]\s+(.+?)\s+has already been downloaded")
_DESTINATION_RE = re.compile(r"\[download\]\s+Destination:\s+(.+)")
_THUMBNAIL_WRITTEN_RE = re.compile(r"\[info\]\s+Writing video thumbnail\s+\S+\s+to:\s+(.+)")
_FALLBACK_PROGRESS_RE = re.compile(
    r"\[download\]\s+([\d.]+)%\s+of\s+~?([\d.]+)([KMGTP]?i?B)\s+at\s+([\d.]+[KMGTP]?i?B/s|Unknown\s+\S+)\s+ETA\s+([\d:]+|Unknown)"
)


@dataclass(frozen=True, slots=True)
class CompletedMediaMeta:
    """Verified metadata printed by yt-dlp via `after_move:MF_META::...`."""

    media_id: str
    file_path: str
    title: str
    artist: str
    album: str
    uploader: str
    channel: str
    duration: int
    ext: str


@dataclass(frozen=True, slots=True)
class AlreadyDownloadedNotice:
    """Emitted when yt-dlp skips an existing destination file."""

    file_path: str


@dataclass(frozen=True, slots=True)
class DestinationNotice:
    """Emitted when yt-dlp announces its intermediate destination path."""

    file_path: str


@dataclass(frozen=True, slots=True)
class ThumbnailWrittenNotice:
    """Emitted when yt-dlp writes a temporary thumbnail file to disk."""

    file_path: str


ParsedLine = (
    DownloadProgress
    | CompletedMediaMeta
    | AlreadyDownloadedNotice
    | DestinationNotice
    | ThumbnailWrittenNotice
)


def _safe_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return None


def _safe_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _decode_json_field(raw: str) -> Any:
    raw = raw.strip()
    if not raw or raw == "NA":
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


class ProgressParser:
    """Parses structured `MF_PROGRESS::`, `MF_PP::`, and `MF_META::` output lines."""

    @classmethod
    def parse_line(cls, raw_line: str) -> ParsedLine | None:
        """Parse a single stdout/stderr line from yt-dlp, or return None if informational."""
        line = raw_line.strip()
        if not line:
            return None

        if line.startswith(PROGRESS_PREFIX):
            return cls._parse_progress_json(line[len(PROGRESS_PREFIX) :])

        if line.startswith(POSTPROCESS_PREFIX):
            return cls._parse_postprocess_json(line[len(POSTPROCESS_PREFIX) :])

        if line.startswith(META_PREFIX):
            return cls._parse_meta_line(line[len(META_PREFIX) :])

        m_already = _ALREADY_DOWNLOADED_RE.search(line)
        if m_already:
            return AlreadyDownloadedNotice(file_path=m_already.group(1).strip())

        m_dest = _DESTINATION_RE.search(line)
        if m_dest:
            return DestinationNotice(file_path=m_dest.group(1).strip())

        m_thumb = _THUMBNAIL_WRITTEN_RE.search(line)
        if m_thumb:
            return ThumbnailWrittenNotice(file_path=m_thumb.group(1).strip())

        # Graceful fallback if a custom yt-dlp build emits classic human progress lines
        m_fb = _FALLBACK_PROGRESS_RE.search(line)
        if m_fb:
            pct = max(0.0, min(100.0, float(m_fb.group(1))))
            return DownloadProgress(percent=pct, phase="downloading")

        return None

    @classmethod
    def _parse_progress_json(cls, payload_str: str) -> DownloadProgress | None:
        try:
            data = json.loads(payload_str)
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict):
            return None

        downloaded = _safe_int(data.get("downloaded_bytes")) or 0
        total = _safe_int(data.get("total_bytes"))
        if total is None:
            total = _safe_int(data.get("total_bytes_estimate"))

        speed = _safe_float(data.get("speed"))
        eta = _safe_int(data.get("eta"))
        frag_idx = _safe_int(data.get("fragment_index"))
        frag_cnt = _safe_int(data.get("fragment_count"))
        status = str(data.get("status") or "downloading").lower()

        percent = 0.0
        if status == "finished":
            percent = 100.0
        elif total and total > 0:
            percent = max(0.0, min(100.0, (downloaded / total) * 100.0))
        elif frag_idx is not None and frag_cnt and frag_cnt > 0:
            percent = max(0.0, min(100.0, (frag_idx / frag_cnt) * 100.0))

        return DownloadProgress(
            percent=round(percent, 2),
            downloaded_bytes=max(0, downloaded),
            total_bytes=total,
            speed_bps=speed,
            eta_seconds=eta,
            fragment_index=frag_idx,
            fragment_count=frag_cnt,
            phase=status,
        )

    @classmethod
    def _parse_postprocess_json(cls, payload_str: str) -> DownloadProgress | None:
        try:
            data = json.loads(payload_str)
        except json.JSONDecodeError:
            return DownloadProgress(percent=100.0, phase="postprocess")
        if not isinstance(data, dict):
            return DownloadProgress(percent=100.0, phase="postprocess")
        pp_name = str(data.get("postprocessor") or "").strip()
        phase = f"postprocess:{pp_name}" if pp_name else "postprocess"
        return DownloadProgress(percent=100.0, phase=phase)

    @classmethod
    def _parse_meta_line(cls, payload_str: str) -> CompletedMediaMeta | None:
        parts = payload_str.split("\t")
        if len(parts) < 9:
            return None

        decoded = [_decode_json_field(part) for part in parts[:9]]

        def _as_str(val: Any) -> str:
            if val is None:
                return ""
            return str(val).strip()

        duration = _safe_int(decoded[7]) or 0
        file_path = _as_str(decoded[1])
        ext = _as_str(decoded[8]).lower().lstrip(".")
        if not ext and file_path and "." in file_path:
            ext = file_path.rsplit(".", 1)[-1].lower()

        return CompletedMediaMeta(
            media_id=_as_str(decoded[0]),
            file_path=file_path,
            title=_as_str(decoded[2]),
            artist=_as_str(decoded[3]),
            album=_as_str(decoded[4]),
            uploader=_as_str(decoded[5]),
            channel=_as_str(decoded[6]),
            duration=max(0, duration),
            ext=ext,
        )
