from dataclasses import dataclass
from typing import Optional
from datetime import datetime

@dataclass
class DownloadRecord:
    id: str  # QueueItem UUID
    media_id: str
    source_url: str
    title: str
    uploader: str
    channel: str
    artist: str
    album: str
    playlist_id: str
    playlist_title: str
    playlist_index: int
    media_type: str  # Audio / Video
    format_id: str
    audio_format: str
    profile_name: str
    file_path: str
    file_size: int
    duration: int
    status: str
    error_message: str
    attempt_count: int
    created_at: str  # ISO Format
    storage_mode: str = "Single Folder"
    root_folder: str = ""
    folder_template: str = ""
    filename_template: str = ""
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    updated_at: str = ""
    file_status: str = "Unknown" # Available, Missing, Unknown
