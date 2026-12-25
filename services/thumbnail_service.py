import os
import urllib.request
import urllib.error
from pathlib import Path
from PySide6.QtCore import QThread, Signal

CACHE_DIR = Path("data/cache/thumbnails")

class ThumbnailThread(QThread):
    # Emits (success: bool, data_or_error_msg: bytes | str)
    finished_signal = Signal(bool, object)
    
    def __init__(self, media_id: str, url: str):
        super().__init__()
        self.media_id = media_id
        self.url = url
        
    def run(self):
        if not self.url or not self.media_id:
            self.finished_signal.emit(False, "Invalid URL or Media ID")
            return
            
        # Determine extension from URL heuristically, fallback to jpg
        ext = ".jpg"
        if ".webp" in self.url.lower(): ext = ".webp"
        elif ".png" in self.url.lower(): ext = ".png"
        
        # We need a safe filename
        safe_id = "".join(c for c in self.media_id if c.isalnum() or c in "_-")
        if not safe_id:
            safe_id = "unknown"
            
        cache_file = CACHE_DIR / f"{safe_id}{ext}"
        
        # Check cache
        if cache_file.exists():
            try:
                with open(cache_file, "rb") as f:
                    data = f.read()
                self.finished_signal.emit(True, data)
                return
            except Exception as e:
                pass # Fallback to download if cache read fails
                
        # Ensure cache dir exists
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        
        # Download
        try:
            req = urllib.request.Request(self.url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'})
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = resp.read()
                
                # Try to save to cache
                try:
                    with open(cache_file, "wb") as f:
                        f.write(data)
                except Exception:
                    pass # Don't fail if we can't write to cache
                    
                self.finished_signal.emit(True, data)
        except urllib.error.HTTPError as e:
            self.finished_signal.emit(False, f"HTTP Error {e.code}: {e.reason}")
        except urllib.error.URLError as e:
            self.finished_signal.emit(False, f"URL Error: {e.reason}")
        except Exception as e:
            self.finished_signal.emit(False, f"Error: {str(e)}")
