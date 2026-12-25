from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any
from core.playlist_item import PlaylistItem

@dataclass
class FormatInfo:
    format_id: str
    ext: str
    resolution: str
    fps: float
    vcodec: str
    acodec: str
    bitrate: float
    filesize_approx: int
    format_note: str
    type: str # 'video', 'audio', 'video_only', 'audio_only'

@dataclass
class PlaylistMetadata:
    title: str
    uploader: str
    total_items: int
    available_items: int
    unavailable_items: int
    type: str

@dataclass
class MediaInfo:
    id: str
    title: str
    url: str
    uploader: str
    channel: str
    duration: int # in seconds
    thumbnail: str
    extractor: str
    extractor_key: str
    is_live: bool
    is_playlist: bool
    playlist_info: Optional[PlaylistMetadata] = None
    playlist_items: List[PlaylistItem] = field(default_factory=list)
    formats: List[FormatInfo] = field(default_factory=list)
    raw_json: Dict[str, Any] = field(default_factory=dict)

