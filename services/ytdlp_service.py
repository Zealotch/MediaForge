import json
import subprocess
from pathlib import Path
from PySide6.QtCore import QThread, Signal
from core.media_info import MediaInfo, FormatInfo, PlaylistMetadata
from utils.paths import get_ytdlp_path
from utils.config import get_setting

class YTDLPService(QThread):
    finished_signal = Signal(object) # Returns MediaInfo
    error_signal = Signal(str, str) # Returns (short_message, detailed_log)
    
    def __init__(self, url: str, cached_data: dict = None):
        super().__init__()
        self.url = url
        self.cached_data = cached_data
        
    def run(self):
        try:
            if self.cached_data:
                data = self.cached_data
                print(f"\n[DEBUG] Analyze URL from CACHE: {self.url}")
            else:
                custom_path = get_setting("paths", "ytdlp", "")
                ytdlp_exe = Path(custom_path) if custom_path else get_ytdlp_path()
                
                args = [
                    str(ytdlp_exe),
                    "--dump-single-json",
                    "--flat-playlist",
                ]
                
                args.append(self.url)
                
                print(f"\n[ANALYZE]")
                print(f"URL:\n{self.url}")
                print(f"Command:\n{' '.join(args)}")
                print(f"Process started")
                
                # We use subprocess.run, but we need to capture output properly.
                # Using list for args as required for security (no shell=True)
                result = subprocess.run(args, capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW, encoding='utf-8')
                
                print(f"Exit code: {result.returncode}")
                print(f"stdout length: {len(result.stdout)}")
                print(f"stderr length: {len(result.stderr)}")
                
                if result.returncode != 0:
                    short_msg = "Analysis failed. yt-dlp returned an error."
                    
                    # Better error extraction
                    stderr_lower = result.stderr.lower()
                    if "video is unavailable" in stderr_lower or "private video" in stderr_lower:
                        short_msg = "Video Unavailable: The video might be private or deleted."
                    elif "sign in to confirm" in stderr_lower or "login_required" in stderr_lower or "authentication required" in stderr_lower:
                        short_msg = "Authentication Required: YouTube requires authentication for this request. MediaForge does not use browser cookies."
                    elif "http error 403" in stderr_lower or "forbidden" in stderr_lower:
                        short_msg = "HTTP 403 Forbidden: Access to this media is denied."
                    
                    self.error_signal.emit(short_msg, result.stderr)
                    return
                    
                # --dump-single-json outputs a single JSON object to stdout.
                # We find the first valid JSON object in case there's any stray text.
                out_str = result.stdout.strip()
                if not out_str:
                    self.error_signal.emit("No data returned by yt-dlp.", result.stderr if result.stderr else "Stdout was empty.")
                    return
                    
                try:
                    # Find the first {
                    start_idx = out_str.find('{')
                    if start_idx != -1:
                        out_str = out_str[start_idx:]
                    data = json.loads(out_str)
                except json.JSONDecodeError as e:
                    self.error_signal.emit("Failed to parse JSON from yt-dlp.", str(e) + "\nOutput:\n" + out_str)
                    return
            
            if data is None or not isinstance(data, dict):
                self.error_signal.emit("yt-dlp could not retrieve valid media information.", "The parsed output was empty or invalid.\n" + (result.stderr if 'result' in locals() else ""))
                return
            
            _type = data.get("_type", "video")
            is_playlist = (_type == "playlist" or "entries" in data)
            
            print(f"\\n[DEBUG] Analyze URL: {self.url}")
            print(f"[DEBUG] Extractor: {data.get('extractor', 'unknown')}")
            print(f"[DEBUG] Result type: {'playlist' if is_playlist else 'single'}")
            
            if is_playlist:
                entries_count = len(data.get("entries", []))
                print(f"[DEBUG] Playlist title: {data.get('title', 'Unknown Playlist')}")
                print(f"[DEBUG] Playlist entries: {entries_count}")
            else:
                print(f"[DEBUG] Single media detected")
            
            thumbnail_url = data.get("thumbnail")
            if not thumbnail_url and "thumbnails" in data and isinstance(data.get("thumbnails"), list) and len(data["thumbnails"]) > 0:
                last_thumb = data["thumbnails"][-1]
                if last_thumb and isinstance(last_thumb, dict):
                    thumbnail_url = last_thumb.get("url", "")
            media_info = MediaInfo(
                id=data.get("id", ""),
                title=data.get("title", ""),
                url=data.get("webpage_url", self.url),
                uploader=data.get("uploader", ""),
                channel=data.get("channel", ""),
                duration=data.get("duration", 0),
                thumbnail=thumbnail_url or "",
                extractor=data.get("extractor", ""),
                extractor_key=data.get("extractor_key", ""),
                is_live=data.get("is_live", False),
                is_playlist=is_playlist,
                raw_json=data
            )
            
            if is_playlist:
                entries = data.get("entries")
                if entries is None:
                    entries = []
                
                available_count = 0
                unavailable_count = 0
                playlist_items = []
                
                for i, entry in enumerate(entries):
                    if entry is None or not isinstance(entry, dict):
                        continue
                        
                    title = entry.get("title", "")
                    # flat-playlist might not return full URL, but returns id and url
                    item_url = entry.get("url") or entry.get("webpage_url") or f"https://www.youtube.com/watch?v={entry.get('id', '')}"
                    
                    status = "Available"
                    if title in ["[Private video]", "[Deleted video]"] or entry.get("duration") is None:
                        if title in ["[Private video]", "[Deleted video]"]:
                            status = "Unavailable"
                            unavailable_count += 1
                        else:
                            # Heuristic: sometimes valid items lack duration in flat-playlist
                            available_count += 1
                    else:
                        available_count += 1
                        
                    # Some flat-playlists have thumbnails, some don't
                    item_thumb = entry.get("thumbnail")
                    if not item_thumb and "thumbnails" in entry and isinstance(entry.get("thumbnails"), list) and len(entry["thumbnails"]) > 0:
                        item_thumb = entry["thumbnails"][-1].get("url", "")
                        
                    from core.playlist_item import PlaylistItem
                    p_item = PlaylistItem(
                        index=i + 1,
                        id=entry.get("id", ""),
                        title=title,
                        url=item_url,
                        duration=entry.get("duration") or 0,
                        uploader=entry.get("uploader", ""),
                        channel=entry.get("channel", ""),
                        thumbnail=item_thumb or "",
                        status=status
                    )
                    playlist_items.append(p_item)
                
                total_items = data.get("playlist_count") or len(entries)
                if not entries and total_items > 0:
                    available_count = total_items
                    
                media_info.playlist_info = PlaylistMetadata(
                    title=data.get("title", "Unknown Playlist"),
                    uploader=data.get("uploader", "Unknown Uploader"),
                    total_items=total_items,
                    available_items=available_count,
                    unavailable_items=unavailable_count,
                    type=data.get("extractor", "Playlist")
                )
                media_info.playlist_items = playlist_items
            else:
                # Parse formats for single media
                formats = []
                raw_formats = data.get("formats")
                if raw_formats is None:
                    raw_formats = []
                    
                for f in raw_formats:
                    if f is None or not isinstance(f, dict):
                        continue
                        
                    vcodec = f.get("vcodec")
                    if vcodec is None: vcodec = "none"
                    acodec = f.get("acodec")
                    if acodec is None: acodec = "none"
                    
                    ext = f.get("ext")
                    if ext is None: ext = "unknown"
                    
                    res = f.get("resolution")
                    if not res:
                        w = f.get("width") or ""
                        h = f.get("height") or ""
                        res = f"{w}x{h}".strip("x")
                        if not res: res = "unknown"
                    
                    f_type = "unknown"
                    if vcodec != "none" and acodec != "none":
                        f_type = "video"
                    elif vcodec != "none" and acodec == "none":
                        f_type = "video_only"
                    elif vcodec == "none" and acodec != "none":
                        f_type = "audio_only"
                        
                    # Skip unknown or format-less items if they are just streaming protocols without clear definitions
                    
                    fmt = FormatInfo(
                        format_id=f.get("format_id") or "",
                        ext=ext,
                        resolution=res,
                        fps=f.get("fps") or 0.0,
                        vcodec=vcodec,
                        acodec=acodec,
                        bitrate=f.get("tbr") or f.get("abr") or f.get("vbr") or 0.0,
                        filesize_approx=f.get("filesize_approx") or f.get("filesize") or 0,
                        format_note=f.get("format_note") or "",
                        type=f_type
                    )
                    formats.append(fmt)
                media_info.formats = formats
            
            self.finished_signal.emit(media_info)
            
        except Exception as e:
            self.error_signal.emit("An unexpected error occurred during analysis.", str(e))
