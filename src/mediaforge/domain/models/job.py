"""Download job, immutable configuration snapshot, progress, and precheck models."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from mediaforge.domain.models.enums import (
    DownloadStatus,
    ErrorCategory,
    FileStatus,
    MediaType,
    PrecheckState,
    StorageMode,
)
from mediaforge.domain.models.profile import DownloadProfile


@dataclass(frozen=True, slots=True)
class JobConfig:
    """Self-contained download/storage/metadata snapshot persisted in `job_config_json`."""

    profile_name: str = "Custom"
    media_type: MediaType = MediaType.AUDIO
    format_selector: str = "bestaudio[ext=m4a]/bestaudio"
    audio_format: str = "m4a"
    audio_bitrate: str = "320"
    audio_channels: str = "Original"
    audio_normalization: bool = False

    video_quality: str = "1080p"
    video_container: str = "mp4"
    fps: str = "Source"
    prefer_remux: bool = True

    metadata_enabled: bool = True
    cover_enabled: bool = True
    use_playlist_as_album: bool = True
    save_thumbnail_separately: bool = False
    write_info_json: bool = False

    clip_start: str = ""
    clip_end: str = ""
    sponsorblock_remove: bool = False
    embed_chapters: bool = False
    download_subtitles: bool = False

    storage_mode: StorageMode = StorageMode.SINGLE_FOLDER
    output_dir: str = ""
    folder_template: str = ""
    filename_template: str = ""
    prepend_playlist_index: bool = True
    existing_file_behavior: str = "Skip"  # Skip, Overwrite, Rename

    retry_count: int = 3
    concurrent_fragments: int = 1

    def expected_extension(self) -> str:
        """Return expected final extension (lowercase, no leading dot) or empty if open."""
        if self.media_type == MediaType.AUDIO:
            fmt = self.audio_format.strip().lower()
            return "" if fmt in ("", "best") else fmt
        return self.video_container.strip().lower() or "mp4"

    @classmethod
    def from_profile(
        cls,
        profile: DownloadProfile,
        *,
        format_selector: str,
        output_dir_override: str = "",
        prepend_playlist_index: bool = True,
        existing_file_behavior: str = "Skip",
    ) -> JobConfig:
        """Create a frozen job config snapshot from a DownloadProfile."""
        return cls(
            profile_name=profile.name,
            media_type=profile.media_type,
            format_selector=format_selector,
            audio_format=profile.audio_format,
            audio_bitrate=profile.audio_bitrate,
            audio_channels=profile.audio_channels,
            audio_normalization=profile.audio_normalization,
            video_quality=profile.video_quality,
            video_container=profile.video_container,
            fps=profile.fps,
            prefer_remux=profile.prefer_remux,
            metadata_enabled=profile.metadata_enabled,
            cover_enabled=profile.cover_enabled,
            use_playlist_as_album=profile.use_playlist_as_album,
            save_thumbnail_separately=profile.save_thumbnail_separately,
            write_info_json=profile.write_info_json,
            sponsorblock_remove=profile.sponsorblock_remove,
            embed_chapters=profile.embed_chapters,
            download_subtitles=profile.download_subtitles,
            storage_mode=profile.storage_mode,
            output_dir=output_dir_override.strip() or profile.output_dir,
            folder_template=profile.folder_template,
            filename_template=profile.filename_template,
            prepend_playlist_index=prepend_playlist_index,
            existing_file_behavior=existing_file_behavior,
            retry_count=profile.retry_count,
            concurrent_fragments=profile.concurrent_fragments,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_name": self.profile_name,
            "media_type": self.media_type.value,
            "format_selector": self.format_selector,
            "audio_format": self.audio_format,
            "audio_bitrate": self.audio_bitrate,
            "audio_channels": self.audio_channels,
            "audio_normalization": self.audio_normalization,
            "video_quality": self.video_quality,
            "video_container": self.video_container,
            "fps": self.fps,
            "prefer_remux": self.prefer_remux,
            "metadata_enabled": self.metadata_enabled,
            "cover_enabled": self.cover_enabled,
            "use_playlist_as_album": self.use_playlist_as_album,
            "save_thumbnail_separately": self.save_thumbnail_separately,
            "write_info_json": self.write_info_json,
            "clip_start": self.clip_start,
            "clip_end": self.clip_end,
            "sponsorblock_remove": self.sponsorblock_remove,
            "embed_chapters": self.embed_chapters,
            "download_subtitles": self.download_subtitles,
            "storage_mode": self.storage_mode.value,
            "output_dir": self.output_dir,
            "folder_template": self.folder_template,
            "filename_template": self.filename_template,
            "prepend_playlist_index": self.prepend_playlist_index,
            "existing_file_behavior": self.existing_file_behavior,
            "retry_count": self.retry_count,
            "concurrent_fragments": self.concurrent_fragments,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> JobConfig:
        raw_mode = data.get("media_type", data.get("mode", "Audio"))
        fmt_selector = str(data.get("format_selector", data.get("format_id", ""))).strip()
        try:
            retry_count = max(0, int(data.get("retry_count", 3)))
        except (TypeError, ValueError):
            retry_count = 3
        try:
            concurrent_fragments = max(1, int(data.get("concurrent_fragments", 1)))
        except (TypeError, ValueError):
            concurrent_fragments = 1

        return cls(
            profile_name=str(data.get("profile_name", "Custom")) or "Custom",
            media_type=MediaType.from_raw(str(raw_mode)),
            format_selector=fmt_selector,
            audio_format=str(data.get("audio_format", "m4a")).strip().lower(),
            audio_bitrate=str(data.get("audio_bitrate", "320")).strip() or "320",
            audio_channels=str(data.get("audio_channels", "Original")).strip() or "Original",
            audio_normalization=bool(data.get("audio_normalization", False)),
            video_quality=str(data.get("video_quality", "1080p")).strip() or "1080p",
            video_container=str(data.get("video_container", "mp4")).strip().lower() or "mp4",
            fps=str(data.get("fps", "Source")).strip() or "Source",
            prefer_remux=bool(data.get("prefer_remux", True)),
            metadata_enabled=bool(data.get("metadata_enabled", True)),
            cover_enabled=bool(data.get("cover_enabled", True)),
            use_playlist_as_album=bool(data.get("use_playlist_as_album", True)),
            save_thumbnail_separately=bool(data.get("save_thumbnail_separately", False)),
            write_info_json=bool(data.get("write_info_json", False)),
            clip_start=str(data.get("clip_start", "")).strip(),
            clip_end=str(data.get("clip_end", "")).strip(),
            sponsorblock_remove=bool(data.get("sponsorblock_remove", False)),
            embed_chapters=bool(data.get("embed_chapters", False)),
            download_subtitles=bool(data.get("download_subtitles", False)),
            storage_mode=StorageMode.from_raw(str(data.get("storage_mode", "Single Folder"))),
            output_dir=str(data.get("output_dir", "")),
            folder_template=str(data.get("folder_template", "")),
            filename_template=str(data.get("filename_template", "")),
            prepend_playlist_index=bool(data.get("prepend_playlist_index", True)),
            existing_file_behavior=str(data.get("existing_file_behavior", "Skip")) or "Skip",
            retry_count=retry_count,
            concurrent_fragments=concurrent_fragments,
        )

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":"))

    @classmethod
    def from_json(cls, raw: str | None) -> JobConfig:
        if not raw:
            return cls()
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return cls()
        if not isinstance(parsed, dict):
            return cls()
        return cls.from_dict(parsed)


@dataclass(slots=True)
class DownloadProgress:
    """Real-time progress snapshot emitted by the download engine."""

    percent: float = 0.0
    downloaded_bytes: int = 0
    total_bytes: int | None = None
    speed_bps: float | None = None
    eta_seconds: int | None = None
    fragment_index: int | None = None
    fragment_count: int | None = None
    phase: str = ""


@dataclass(slots=True)
class DownloadJob:
    """Persistent + in-memory representation of a single download job."""

    job_id: str
    media_id: str
    source_url: str
    title: str
    config: JobConfig = field(default_factory=JobConfig)

    uploader: str = ""
    channel: str = ""
    artist: str = ""
    album: str = ""
    playlist_id: str = ""
    playlist_title: str = ""
    playlist_index: int = 0
    duration: int = 0

    status: DownloadStatus = DownloadStatus.QUEUED
    file_path: str = ""
    file_size: int = 0
    file_status: FileStatus = FileStatus.UNKNOWN

    error_category: ErrorCategory | None = None
    error_message: str = ""
    error_detail: str = ""

    attempt_count: int = 0
    total_attempts: int = 0
    next_retry_at: str | None = None
    queue_position: int = 0

    created_at: str = ""
    started_at: str | None = None
    completed_at: str | None = None
    updated_at: str = ""

    progress: DownloadProgress = field(default_factory=DownloadProgress)


@dataclass(frozen=True, slots=True)
class PrecheckResult:
    """Outcome of duplicate/history precheck for a media item."""

    state: PrecheckState
    media_id: str
    message: str
    file_path: str | None = None
    history_job_id: str | None = None
