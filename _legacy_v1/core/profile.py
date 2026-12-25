from dataclasses import dataclass
from typing import Dict, Any

@dataclass
class DownloadProfile:
    name: str
    is_builtin: bool
    mode: str # "Audio" or "Video"
    audio_format: str # m4a, opus, mp3
    video_quality: str # 1080p, best
    metadata_enabled: bool
    cover_enabled: bool
    use_playlist_as_album: bool
    output_dir: str # Empty means global default
    storage_mode: str = "Single Folder"
    root_folder: str = ""
    folder_template: str = ""
    filename_template: str = ""
    
    # Advanced Audio
    audio_quality: str = "Best Available"
    audio_bitrate: str = "320"
    audio_normalization: bool = False
    audio_channels: str = "Original"
    
    # Advanced Video
    video_container: str = "mp4"
    video_codec: str = "Auto"
    audio_codec: str = "Auto"
    fps: str = "Source"
    prefer_remux: bool = True
    
    # Advanced Metadata & Output
    save_thumbnail_separately: bool = False
    ytdlp_advanced: dict = None
    ffmpeg_advanced: dict = None

    def __post_init__(self):
        if self.ytdlp_advanced is None:
            self.ytdlp_advanced = {}
        if self.ffmpeg_advanced is None:
            self.ffmpeg_advanced = {}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "is_builtin": self.is_builtin,
            "mode": self.mode,
            "audio_format": self.audio_format,
            "video_quality": self.video_quality,
            "metadata_enabled": self.metadata_enabled,
            "cover_enabled": self.cover_enabled,
            "use_playlist_as_album": self.use_playlist_as_album,
            "output_dir": self.output_dir,
            "storage_mode": self.storage_mode,
            "root_folder": self.root_folder,
            "folder_template": self.folder_template,
            "filename_template": self.filename_template,
            "audio_quality": self.audio_quality,
            "audio_bitrate": self.audio_bitrate,
            "audio_normalization": self.audio_normalization,
            "audio_channels": self.audio_channels,
            "video_container": self.video_container,
            "video_codec": self.video_codec,
            "audio_codec": self.audio_codec,
            "fps": self.fps,
            "prefer_remux": self.prefer_remux,
            "save_thumbnail_separately": self.save_thumbnail_separately,
            "ytdlp_advanced": self.ytdlp_advanced,
            "ffmpeg_advanced": self.ffmpeg_advanced
        }
        
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'DownloadProfile':
        return cls(
            name=data.get("name", "Custom"),
            is_builtin=data.get("is_builtin", False),
            mode=data.get("mode", "Audio"),
            audio_format=data.get("audio_format", "m4a"),
            video_quality=data.get("video_quality", "1080p"),
            metadata_enabled=data.get("metadata_enabled", True),
            cover_enabled=data.get("cover_enabled", True),
            use_playlist_as_album=data.get("use_playlist_as_album", True),
            output_dir=data.get("output_dir", ""),
            storage_mode=data.get("storage_mode", "Single Folder"),
            root_folder=data.get("root_folder", ""),
            folder_template=data.get("folder_template", ""),
            filename_template=data.get("filename_template", ""),
            audio_quality=data.get("audio_quality", "Best Available"),
            audio_bitrate=data.get("audio_bitrate", "320"),
            audio_normalization=data.get("audio_normalization", False),
            audio_channels=data.get("audio_channels", "Original"),
            video_container=data.get("video_container", "mp4"),
            video_codec=data.get("video_codec", "Auto"),
            audio_codec=data.get("audio_codec", "Auto"),
            fps=data.get("fps", "Source"),
            prefer_remux=data.get("prefer_remux", True),
            save_thumbnail_separately=data.get("save_thumbnail_separately", False),
            ytdlp_advanced=data.get("ytdlp_advanced", {}),
            ffmpeg_advanced=data.get("ffmpeg_advanced", {})
        )
