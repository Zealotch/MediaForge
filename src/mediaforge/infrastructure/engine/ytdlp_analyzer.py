"""Cancellable yt-dlp metadata analyzer with canonical URL caching."""

from __future__ import annotations

import json
import logging
from typing import Any

from mediaforge.domain.models.enums import ErrorCategory
from mediaforge.domain.models.media import (
    FormatSpec,
    MediaInfo,
    PlaylistItem,
    PlaylistMetadata,
)
from mediaforge.domain.reliability.error_classifier import ErrorClassifier
from mediaforge.infrastructure.engine.command_builder import ResolvedBinaries, YtDlpCommandBuilder
from mediaforge.infrastructure.process.process_runner import ProcessHandle, ProcessRunner
from mediaforge.infrastructure.storage.cache_store import CacheStore, canonicalize_url

logger = logging.getLogger("mediaforge.infrastructure.engine.ytdlp_analyzer")


class AnalysisCancelledError(Exception):
    """Raised when an in-flight metadata analysis is cancelled."""


class AnalysisError(Exception):
    """Structured error raised when yt-dlp metadata extraction fails."""

    def __init__(self, short_message: str, detail: str, category: ErrorCategory) -> None:
        super().__init__(short_message)
        self.short_message = short_message
        self.detail = detail
        self.category = category


class YtDlpAnalyzer:
    """Extracts single media or playlist metadata via yt-dlp with canonical cache lookup."""

    def __init__(self, cache_store: CacheStore) -> None:
        self._cache = cache_store

    def analyze(
        self,
        raw_url: str,
        binaries: ResolvedBinaries,
        *,
        use_cache: bool = True,
        handle: ProcessHandle | None = None,
        timeout_s: float = 60.0,
    ) -> MediaInfo:
        """Analyze `raw_url` into a normalized `MediaInfo` (using canonical cache key)."""
        url = raw_url.strip().replace("\n", "").replace("\r", "")
        if not url:
            raise AnalysisError("Please enter a valid URL.", "Empty URL", ErrorCategory.PERMANENT)

        canonical = canonicalize_url(url)
        data: dict[str, Any] | None = None

        if use_cache:
            data = self._cache.get_analysis(canonical)
            if data is not None:
                logger.info("Analysis cache hit for %s", canonical)

        if data is None:
            args = YtDlpCommandBuilder.build_analyze_command(url, binaries)
            logger.info("Analyzing URL via yt-dlp: %s", url)
            res = ProcessRunner.run_capture(args, timeout_s=timeout_s, handle=handle)

            if res.cancelled:
                raise AnalysisCancelledError("Metadata analysis cancelled")

            if res.timed_out:
                raise AnalysisError(
                    "Analysis timed out",
                    f"yt-dlp did not finish within {timeout_s:.0f}s",
                    ErrorCategory.TRANSIENT,
                )

            stderr_text = "\n".join(res.stderr_lines)
            if res.returncode != 0:
                classified = ErrorClassifier.classify(stderr_text, exit_code=res.returncode)
                raise AnalysisError(classified.short_reason, stderr_text, classified.category)

            stdout_text = "\n".join(res.stdout_lines).strip()
            if not stdout_text:
                raise AnalysisError(
                    "No metadata returned by yt-dlp",
                    stderr_text or "Empty stdout",
                    ErrorCategory.UNKNOWN,
                )

            brace_idx = stdout_text.find("{")
            if brace_idx > 0:
                stdout_text = stdout_text[brace_idx:]

            try:
                parsed = json.loads(stdout_text)
            except json.JSONDecodeError as exc:
                raise AnalysisError(
                    "Failed to parse yt-dlp metadata JSON",
                    f"{exc}\n{stdout_text[:1000]}",
                    ErrorCategory.PROCESS,
                ) from exc

            if not isinstance(parsed, dict):
                raise AnalysisError(
                    "Invalid metadata payload from yt-dlp",
                    "Parsed JSON root was not an object",
                    ErrorCategory.PROCESS,
                )
            data = parsed
            # Save under the SAME canonical URL key checked on lookup
            self._cache.set_analysis(canonical, data)
            webpage_url = str(data.get("webpage_url") or "")
            if webpage_url and canonicalize_url(webpage_url) != canonical:
                self._cache.set_analysis(canonicalize_url(webpage_url), data)

        self._cache.add_url_history(url)
        return self._parse_media_info(data, original_url=url)

    @classmethod
    def _parse_media_info(cls, data: dict[str, Any], *, original_url: str) -> MediaInfo:
        raw_type = str(data.get("_type") or "video")
        is_playlist = raw_type == "playlist" or "entries" in data

        thumbnail_url = cls._extract_thumbnail(data)
        duration = cls._to_int(data.get("duration"))

        info = MediaInfo(
            media_id=str(data.get("id") or ""),
            title=str(data.get("title") or "Untitled"),
            url=str(data.get("webpage_url") or original_url),
            uploader=str(data.get("uploader") or ""),
            channel=str(data.get("channel") or ""),
            artist=str(data.get("artist") or data.get("creator") or ""),
            album=str(data.get("album") or ""),
            duration=duration,
            thumbnail=thumbnail_url,
            extractor=str(data.get("extractor") or ""),
            extractor_key=str(data.get("extractor_key") or ""),
            is_live=bool(data.get("is_live", False)),
            is_playlist=is_playlist,
            raw_json=data,
        )

        if is_playlist:
            cls._populate_playlist(info, data)
        else:
            info.formats = cls._parse_formats(data.get("formats"))

        return info

    @classmethod
    def _populate_playlist(cls, info: MediaInfo, data: dict[str, Any]) -> None:
        raw_entries = data.get("entries")
        entries = raw_entries if isinstance(raw_entries, list) else []

        available_count = 0
        unavailable_count = 0
        items: list[PlaylistItem] = []

        for idx, entry in enumerate(entries, start=1):
            if not isinstance(entry, dict):
                continue
            title = str(entry.get("title") or "")
            entry_id = str(entry.get("id") or "")
            item_url = str(entry.get("webpage_url") or entry.get("url") or "").strip() or (
                f"https://www.youtube.com/watch?v={entry_id}" if entry_id else ""
            )
            is_unavailable = title in ("[Private video]", "[Deleted video]")
            if is_unavailable:
                unavailable_count += 1
            else:
                available_count += 1

            items.append(
                PlaylistItem(
                    index=idx,
                    media_id=entry_id,
                    title=title or f"Item {idx}",
                    url=item_url,
                    duration=cls._to_int(entry.get("duration")),
                    uploader=str(entry.get("uploader") or ""),
                    channel=str(entry.get("channel") or ""),
                    thumbnail=cls._extract_thumbnail(entry),
                    available=not is_unavailable,
                )
            )

        total_items = cls._to_int(data.get("playlist_count")) or len(items)
        info.playlist_info = PlaylistMetadata(
            playlist_id=str(data.get("id") or ""),
            title=str(data.get("title") or "Unknown Playlist"),
            uploader=str(data.get("uploader") or "Unknown Uploader"),
            total_items=total_items,
            available_items=available_count,
            unavailable_items=unavailable_count,
            extractor_type=str(data.get("extractor") or "Playlist"),
        )
        info.playlist_items = items

    @classmethod
    def _parse_formats(cls, raw_formats: Any) -> list[FormatSpec]:
        if not isinstance(raw_formats, list):
            return []
        specs: list[FormatSpec] = []
        for f in raw_formats:
            if not isinstance(f, dict):
                continue
            vcodec = str(f.get("vcodec") or "none")
            acodec = str(f.get("acodec") or "none")
            ext = str(f.get("ext") or "unknown")

            resolution = str(f.get("resolution") or "")
            if not resolution:
                w = f.get("width")
                h = f.get("height")
                resolution = f"{w}x{h}" if w and h else "unknown"

            if vcodec != "none" and acodec != "none":
                stream_type = "video"
            elif vcodec != "none" and acodec == "none":
                stream_type = "video_only"
            elif vcodec == "none" and acodec != "none":
                stream_type = "audio_only"
            else:
                stream_type = "unknown"

            bitrate = cls._to_float(f.get("tbr") or f.get("abr") or f.get("vbr"))
            filesize = cls._to_int(f.get("filesize_approx") or f.get("filesize"))

            specs.append(
                FormatSpec(
                    format_id=str(f.get("format_id") or ""),
                    ext=ext,
                    resolution=resolution,
                    fps=cls._to_float(f.get("fps")),
                    vcodec=vcodec,
                    acodec=acodec,
                    bitrate=bitrate,
                    filesize_approx=filesize,
                    format_note=str(f.get("format_note") or ""),
                    stream_type=stream_type,
                )
            )
        return specs

    @staticmethod
    def _extract_thumbnail(data: dict[str, Any]) -> str:
        direct = data.get("thumbnail")
        if isinstance(direct, str) and direct.strip():
            return direct.strip()
        thumbs = data.get("thumbnails")
        if isinstance(thumbs, list) and thumbs:
            last = thumbs[-1]
            if isinstance(last, dict) and isinstance(last.get("url"), str):
                return str(last["url"]).strip()
        return ""

    @staticmethod
    def _to_int(val: Any) -> int:
        if val is None or isinstance(val, bool):
            return 0
        try:
            return max(0, int(float(val)))
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _to_float(val: Any) -> float:
        if val is None or isinstance(val, bool):
            return 0.0
        try:
            return max(0.0, float(val))
        except (TypeError, ValueError):
            return 0.0
