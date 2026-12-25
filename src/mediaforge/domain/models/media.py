"""Media metadata domain models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from mediaforge.domain.models.enums import PrecheckState


@dataclass(frozen=True, slots=True)
class FormatSpec:
    """Represents a single downloadable media stream reported by yt-dlp."""

    format_id: str
    ext: str
    resolution: str = "unknown"
    fps: float = 0.0
    vcodec: str = "none"
    acodec: str = "none"
    bitrate: float = 0.0
    filesize_approx: int = 0
    format_note: str = ""
    stream_type: str = "unknown"  # "video", "video_only", "audio_only", "unknown"


@dataclass(slots=True)
class PlaylistItem:
    """Single track or video entry inside an analyzed playlist."""

    index: int
    media_id: str
    title: str
    url: str
    duration: int = 0
    uploader: str = ""
    channel: str = ""
    thumbnail: str = ""
    available: bool = True
    precheck_state: PrecheckState | None = None
    precheck_message: str = ""

    @property
    def formatted_duration(self) -> str:
        """Format duration in seconds as MM:SS or H:MM:SS."""
        if self.duration <= 0:
            return "N/A"
        hrs = self.duration // 3600
        mins = (self.duration % 3600) // 60
        secs = self.duration % 60
        if hrs > 0:
            return f"{hrs}:{mins:02d}:{secs:02d}"
        return f"{mins:02d}:{secs:02d}"


@dataclass(frozen=True, slots=True)
class PlaylistMetadata:
    """Aggregate metadata for an analyzed playlist."""

    title: str
    uploader: str
    total_items: int
    available_items: int
    unavailable_items: int
    extractor_type: str
    playlist_id: str = ""


@dataclass(slots=True)
class MediaInfo:
    """Normalized metadata for a single media item or playlist."""

    media_id: str
    title: str
    url: str
    uploader: str = ""
    channel: str = ""
    artist: str = ""
    album: str = ""
    duration: int = 0
    thumbnail: str = ""
    extractor: str = ""
    extractor_key: str = ""
    is_live: bool = False
    is_playlist: bool = False
    playlist_info: PlaylistMetadata | None = None
    playlist_items: list[PlaylistItem] = field(default_factory=list)
    formats: list[FormatSpec] = field(default_factory=list)
    raw_json: dict[str, Any] = field(default_factory=dict)
