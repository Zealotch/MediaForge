from dataclasses import dataclass
from typing import Optional

@dataclass
class PlaylistItem:
    index: int
    id: str
    title: str
    url: str
    duration: int
    uploader: str
    thumbnail: str
    channel: str = ""
    status: str = "Available" # Available, Unavailable, Selected, Deselected
    precheck_state: Optional[str] = None
    precheck_message: str = ""
    
    @property
    def formatted_duration(self) -> str:
        if not self.duration:
            return "N/A"
        hrs = self.duration // 3600
        mins = (self.duration % 3600) // 60
        secs = self.duration % 60
        if hrs > 0:
            return f"{hrs}:{mins:02d}:{secs:02d}"
        return f"{mins:02d}:{secs:02d}"
