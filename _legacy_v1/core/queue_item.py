from dataclasses import dataclass
from typing import Optional

@dataclass
class QueueItem:
    queue_id: str
    playlist_index: int
    media_id: str
    title: str
    source_url: str
    # Download settings
    mode: str          # "Audio" or "Video"
    format_id: str
    audio_format: str  # For extract-audio
    playlist_title: str = ""
    
    # Missing MediaInfo fields for DB snapshot
    uploader: str = ""
    channel: str = ""
    duration: int = 0
    
    # State
    status: str = "Waiting" # Waiting, Downloading, Processing, Completed, Failed, Skipped, Cancelled
    output_path: str = ""
    error_message: str = ""
    error_detail: str = ""
    attempt_count: int = 0
    
    # Profile & Location Snapshots
    profile_name: str = "Custom"
    output_dir: str = ""
    storage_mode: str = "Single Folder"
    root_folder: str = ""
    folder_template: str = ""
    filename_template: str = ""
    
    # Advanced Audio Snapshots
    audio_quality: str = "Best Available"
    audio_bitrate: str = "320"
    audio_normalization: bool = False
    audio_channels: str = "Original"
    
    # Advanced Video Snapshots
    video_container: str = "mp4"
    video_codec: str = "Auto"
    audio_codec: str = "Auto"
    fps: str = "Source"
    prefer_remux: bool = True
    
    # Advanced Settings Snapshots
    save_thumbnail_separately: bool = False
    ytdlp_advanced: dict = None
    ffmpeg_advanced: dict = None
    
    # Progress
    progress: float = 0.0
    speed: str = ""
    eta: str = ""
    size: str = ""
    
    # Metadata Snapshots
    metadata_enabled: bool = True
    cover_enabled: bool = True
    use_playlist_as_album: bool = True
    # Extraction/Format Snapshots
