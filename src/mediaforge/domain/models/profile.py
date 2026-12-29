"""Download profile domain model and built-in presets."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from mediaforge.domain.models.enums import MediaType, StorageMode


def _parse_positive_int(raw: Any, default: int, minimum: int = 1, maximum: int = 32) -> int:
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, val))


@dataclass(slots=True)
class DownloadProfile:
    """Reusable download preset with full JSON round-trip and v1 compatibility."""

    name: str
    is_builtin: bool = False
    media_type: MediaType = MediaType.AUDIO

    # Audio options
    audio_format: str = "m4a"  # m4a, opus, mp3, best
    audio_bitrate: str = "320"  # "320", "256", "192", "128", "source"
    audio_channels: str = "Original"  # Original, Stereo, Mono
    audio_normalization: bool = False

    # Video options
    video_quality: str = "1080p"  # best, 2160p, 1440p, 1080p, 720p, 480p
    video_container: str = "mp4"  # mp4, mkv, webm
    fps: str = "Source"  # Source, 60, 30
    prefer_remux: bool = True

    # Metadata & sidecars (sidecars strictly OFF by default)
    metadata_enabled: bool = True
    cover_enabled: bool = True
    use_playlist_as_album: bool = True
    save_thumbnail_separately: bool = False
    write_info_json: bool = False
    sponsorblock_remove: bool = False
    embed_chapters: bool = False
    download_subtitles: bool = False

    # Output & storage
    storage_mode: StorageMode = StorageMode.SINGLE_FOLDER
    output_dir: str = ""
    folder_template: str = ""
    filename_template: str = ""

    # Engine tuning
    retry_count: int = 3
    concurrent_fragments: int = 1

    def expected_extension(self) -> str:
        """Return the expected final file extension without leading dot."""
        if self.media_type == MediaType.AUDIO:
            fmt = self.audio_format.strip().lower()
            return "" if fmt in ("", "best") else fmt
        return self.video_container.strip().lower() or "mp4"

    def to_dict(self) -> dict[str, Any]:
        """Serialize profile to a clean v2 JSON dictionary."""
        return {
            "name": self.name,
            "is_builtin": self.is_builtin,
            "media_type": self.media_type.value,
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
            "sponsorblock_remove": self.sponsorblock_remove,
            "embed_chapters": self.embed_chapters,
            "download_subtitles": self.download_subtitles,
            "storage_mode": self.storage_mode.value,
            "output_dir": self.output_dir,
            "folder_template": self.folder_template,
            "filename_template": self.filename_template,
            "retry_count": self.retry_count,
            "concurrent_fragments": self.concurrent_fragments,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DownloadProfile:
        """Deserialize from v2 or legacy v1 profile dictionary."""
        raw_mode = data.get("media_type", data.get("mode", "Audio"))
        ytdlp_adv = data.get("ytdlp_advanced")
        adv_dict = ytdlp_adv if isinstance(ytdlp_adv, dict) else {}

        output_dir = str(data.get("output_dir") or data.get("root_folder") or "").strip()
        write_info_json = bool(data.get("write_info_json", adv_dict.get("write_info_json", False)))
        retry_count = _parse_positive_int(
            data.get("retry_count", adv_dict.get("retry_count", 3)),
            default=3,
            minimum=0,
            maximum=20,
        )
        concurrent_fragments = _parse_positive_int(
            data.get("concurrent_fragments", adv_dict.get("concurrent_fragments", 1)),
            default=1,
            minimum=1,
            maximum=16,
        )

        return cls(
            name=str(data.get("name", "Custom")).strip() or "Custom",
            is_builtin=bool(data.get("is_builtin", False)),
            media_type=MediaType.from_raw(str(raw_mode)),
            audio_format=str(data.get("audio_format", "m4a")).strip().lower() or "m4a",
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
            write_info_json=write_info_json,
            sponsorblock_remove=bool(data.get("sponsorblock_remove", False)),
            embed_chapters=bool(data.get("embed_chapters", False)),
            download_subtitles=bool(data.get("download_subtitles", False)),
            storage_mode=StorageMode.from_raw(str(data.get("storage_mode", "Single Folder"))),
            output_dir=output_dir,
            folder_template=str(data.get("folder_template", "")),
            filename_template=str(data.get("filename_template", "")),
            retry_count=retry_count,
            concurrent_fragments=concurrent_fragments,
        )


def builtin_profiles() -> list[DownloadProfile]:
    """Return the canonical immutable built-in profiles."""
    return [
        DownloadProfile(
            name="Music M4A",
            is_builtin=True,
            media_type=MediaType.AUDIO,
            audio_format="m4a",
            metadata_enabled=True,
            cover_enabled=True,
            use_playlist_as_album=True,
        ),
        DownloadProfile(
            name="Music Opus",
            is_builtin=True,
            media_type=MediaType.AUDIO,
            audio_format="opus",
            metadata_enabled=True,
            cover_enabled=True,
            use_playlist_as_album=True,
        ),
        DownloadProfile(
            name="Music MP3",
            is_builtin=True,
            media_type=MediaType.AUDIO,
            audio_format="mp3",
            metadata_enabled=True,
            cover_enabled=True,
            use_playlist_as_album=True,
        ),
        DownloadProfile(
            name="Video 1080p",
            is_builtin=True,
            media_type=MediaType.VIDEO,
            video_quality="1080p",
            video_container="mp4",
            metadata_enabled=True,
            cover_enabled=False,
            use_playlist_as_album=False,
        ),
        DownloadProfile(
            name="Video Best",
            is_builtin=True,
            media_type=MediaType.VIDEO,
            video_quality="best",
            video_container="mp4",
            metadata_enabled=True,
            cover_enabled=False,
            use_playlist_as_album=False,
        ),
    ]
