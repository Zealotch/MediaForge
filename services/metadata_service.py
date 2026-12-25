import os
import json
import subprocess
import shutil
from pathlib import Path
from utils.paths import get_ffmpeg_path
from utils.config import get_setting

class MetadataService:
    @staticmethod
    def process_metadata(media_file: str, queue_item):
        if not os.path.exists(media_file):
            return False, "Media file not found."
            
        json_path = os.path.splitext(media_file)[0] + ".info.json"
        
        # We need raw_json to extract metadata
        raw_json = {}
        if queue_item.metadata_enabled and os.path.exists(json_path):
            try:
                with open(json_path, "r", encoding="utf-8") as f:
                    raw_json = json.load(f)
            except Exception:
                pass
                
        metadata = {}
        if queue_item.metadata_enabled:
            metadata = MetadataService.build_metadata_dict(raw_json, queue_item)
        
        # Get Cover Art
        cover_file = None
        if queue_item.cover_enabled:
            safe_id = "".join(c for c in queue_item.media_id if c.isalnum() or c in "_-")
            if not safe_id:
                safe_id = "unknown"
            
            cache_dir = Path("data/cache/thumbnails")
            for ext in [".jpg", ".webp", ".png"]:
                potential_cover = cache_dir / f"{safe_id}{ext}"
                if potential_cover.exists():
                    cover_file = str(potential_cover)
                    break
                    
        # Embed with FFmpeg
        success, msg = MetadataService.embed_with_ffmpeg(media_file, metadata, cover_file)
        
        # Cleanup JSON
        if os.path.exists(json_path):
            try:
                os.remove(json_path)
            except Exception:
                pass
                
        return success, msg

    @staticmethod
    def build_metadata_dict(raw_json: dict, queue_item) -> dict:
        metadata = {}
        
        # Title (Priority: queue_item.title)
        metadata["title"] = queue_item.title or raw_json.get("title", "")
        
        # Artist
        artist = raw_json.get("artist")
        if not artist:
            artist = raw_json.get("uploader")
        if not artist:
            artist = raw_json.get("channel")
        if artist:
            metadata["artist"] = artist
            
        # Album
        album = raw_json.get("album")
        if not album and queue_item.use_playlist_as_album and queue_item.playlist_title:
            album = queue_item.playlist_title
        if album:
            metadata["album"] = album
            
        # Track
        if queue_item.playlist_index and queue_item.playlist_index > 0:
            metadata["track"] = str(queue_item.playlist_index)
            
        # Date
        release_date = raw_json.get("release_date")
        if release_date:
            # yt-dlp release_date format is typically YYYYMMDD
            if len(release_date) == 8:
                metadata["date"] = release_date[:4] # Just year is safest for general compat
            else:
                metadata["date"] = release_date
                
        return metadata

    @staticmethod
    def embed_with_ffmpeg(input_file: str, metadata: dict, cover_file: str = None) -> tuple[bool, str]:
        if not metadata and not cover_file:
            return True, "Nothing to embed."
            
        ext = os.path.splitext(input_file)[1].lower()
        temp_file = input_file + ".tmp" + ext
        
        custom_ffmpeg = get_setting("paths", "ffmpeg", "")
        ffmpeg_exe = custom_ffmpeg if custom_ffmpeg else str(get_ffmpeg_path())
        
        args = [
            ffmpeg_exe,
            "-y",
            "-i", input_file
        ]
        
        # Handle cover art input
        if cover_file and os.path.exists(cover_file):
            args.extend(["-i", cover_file])
            args.extend(["-map", "0", "-map", "1"])
            args.extend(["-c", "copy"])
            
            # Format-specific cover art embedding rules
            if ext in [".m4a", ".mp4"]:
                args.extend(["-disposition:v:0", "attached_pic"])
            elif ext == ".mp3":
                args.extend(["-id3v2_version", "3"])
                args.extend(["-metadata:s:v", "title=Album cover", "-metadata:s:v", "comment=Cover (front)"])
            elif ext == ".opus":
                # Opus cover art via ffmpeg is limited but possible via METADATA_BLOCK_PICTURE, though ffmpeg 
                # often converts Opus to Ogg when injecting video. Just copy.
                pass
        else:
            args.extend(["-c", "copy"])
            
        # Add metadata
        for key, value in metadata.items():
            args.extend(["-metadata", f"{key}={value}"])
            
        args.append(temp_file)
        
        try:
            result = subprocess.run(args, capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW, encoding='utf-8', errors='replace')
            if result.returncode == 0 and os.path.exists(temp_file) and os.path.getsize(temp_file) > 0:
                shutil.move(temp_file, input_file)
                return True, "Metadata embedded successfully."
            else:
                if os.path.exists(temp_file):
                    os.remove(temp_file)
                return False, f"FFmpeg failed with code {result.returncode}. {result.stderr}"
        except Exception as e:
            if os.path.exists(temp_file):
                os.remove(temp_file)
            return False, str(e)
