import os
import re
import signal
import subprocess
from pathlib import Path
from PySide6.QtCore import QThread, Signal
from core.media_info import MediaInfo
from utils.paths import get_ytdlp_path, get_ffmpeg_path
from utils.config import get_setting
import shutil
from utils.format_utils import format_size
import logging

logger = logging.getLogger("MediaForge.DownloadService")

from core.queue_item import QueueItem
from services.metadata_service import MetadataService

class DownloadService(QThread):
    # Signals
    # status: str, filename: str, percent: float, speed: str, eta: str, size: str
    progress_signal = Signal(str, str, float, str, str, str)
    
    # State changes: Ready, Downloading, Processing, Completed, Failed, Cancelled
    state_signal = Signal(str)
    
    # finished: final_file_path: str
    finished_signal = Signal(str)
    
    # error: short_msg, detail
    error_signal = Signal(str, str)
    
    def __init__(self, media_info: MediaInfo, format_id: str, is_audio: bool, audio_format: str = "", playlist_index: int = 0, queue_item: QueueItem = None):
        super().__init__()
        self.media_info = media_info
        self.format_id = format_id
        self.is_audio = is_audio
        self.audio_format = audio_format
        self.playlist_index = playlist_index
        self.queue_item = queue_item
        
        self.process = None
        self.is_cancelled = False
        self.final_destination = ""
        
    def build_args(self) -> list[str]:
        custom_ytdlp = get_setting("paths", "ytdlp", "")
        ytdlp_exe = custom_ytdlp if custom_ytdlp else str(get_ytdlp_path())
        
        custom_ffmpeg = get_setting("paths", "ffmpeg", "")
        ffmpeg_exe = custom_ffmpeg if custom_ffmpeg else str(get_ffmpeg_path())
        
        # Use queue item snapshot if available, else global default
        self.dl_folder = self.queue_item.output_dir if (self.queue_item and self.queue_item.output_dir) else get_setting("general", "download_folder", str(Path.home() / "Downloads" / "Media"))
        try:
            Path(self.dl_folder).mkdir(parents=True, exist_ok=True)
        except OSError:
            raise Exception(f"Failed to access or create output folder: {self.dl_folder}. Check if the drive is disconnected.")
        
        from utils.path_resolver import translate_template_to_ytdlp, strip_playlist_index_from_template
        
        # Determine output template
        prepend_index = get_setting("general", "prepend_playlist_index", True)
        
        if self.queue_item and getattr(self.queue_item, "storage_mode", "Single Folder") == "Organize Automatically":
            folder_tmpl = translate_template_to_ytdlp(getattr(self.queue_item, "folder_template", ""))
            
            # For DownloadService, we could theoretically use yt-dlp's %(playlist_index)s if it's downloading a playlist,
            # but since we pass SINGLE URLs to yt-dlp, it DOES NOT know the playlist index!
            # So we must strip it from the yt-dlp template and handle prefixing in python, just like Batch mode.
            fname_tmpl = strip_playlist_index_from_template(getattr(self.queue_item, "filename_template", ""))
            if not fname_tmpl:
                fname_tmpl = "%(title)s.%(ext)s"
                
            out_tmpl = os.path.join(self.dl_folder, folder_tmpl, fname_tmpl)
            
            # Our existing fallback python logic below handles prepending the index if the user wanted it
            # wait, the existing python logic is inside _finalize_item_by_path in download_service too?
            # No, DownloadService doesn't have _finalize_item_by_path. It just uses out_tmpl directly!
            # Wait, if we use out_tmpl directly, and the user requested index...
            # We can just manually inject the index prefix into the fname_tmpl!
            
            if prepend_index and self.playlist_index > 0:
                prefix = f"{self.playlist_index:03d} - "
                out_tmpl = os.path.join(self.dl_folder, folder_tmpl, f"{prefix}{fname_tmpl}")
        else:
            if prepend_index and self.playlist_index > 0:
                # Pad index to 3 digits e.g. 001 - Title.ext
                prefix = f"{self.playlist_index:03d} - "
                out_tmpl = os.path.join(self.dl_folder, f"{prefix}%(title)s.%(ext)s")
            else:
                out_tmpl = os.path.join(self.dl_folder, "%(title)s.%(ext)s")
            
        args = [
            ytdlp_exe,
            "--encoding", "utf-8",
            "--newline",
            "--no-quiet",
            "--print", "after_move:FINAL_PATH::%(id)s::%(filepath)s",
            "--trim-filenames", "150",
            "-o", out_tmpl
        ]
        
        # Existing file behavior
        exist_behavior = get_setting("general", "existing_file_behavior", "Skip")
        if exist_behavior == "Overwrite":
            args.append("--force-overwrites")
        elif exist_behavior == "Rename":
            # Autonumber postfix handles renaming natively for duplicates 
            # Note: yt-dlp native approach might append to the end. For precise renaming,
            # we can use --auto-number but it's complex. Instead, we let yt-dlp natively skip 
            # unless we force overwrite, OR we can append %(autonumber)s to title if we really want to rename,
            # but yt-dlp has no native "rename if exists".
            # For this MVP, if Rename is requested, we can append (%(autonumber)s) to the template
            # Wait, yt-dlp doesn't support "auto increment IF exists". 
            # We will use python logic to check existence before building args, if needed.
            # For now, let's keep it simple: fallback to --no-overwrites (Skip) if we don't manually rename here.
            # Let's do python manual check:
            base_name = re.sub(r'[<>:"/\\|?*]', '_', self.media_info.title).strip(' .')
            prefix = f"{self.playlist_index:03d} - " if (prepend_index and self.playlist_index > 0) else ""
            
            # Very basic rename logic (only handles 1 extension if we could guess it, but we can't reliably guess it before download)
            # Safe fallback: let yt-dlp skip, we'll log it as Skipped. 
            # If user explicitly wants Rename, we can just append a random uuid or timestamp to out_tmpl
            import time
            out_tmpl = os.path.join(self.dl_folder, f"{prefix}%(title)s_{int(time.time())}.%(ext)s")
            args[-1] = out_tmpl # replace -o
        else:
            args.append("--no-overwrites")
            
        if ffmpeg_exe and Path(ffmpeg_exe).exists():
            args.extend(["--ffmpeg-location", ffmpeg_exe])
            
        if self.is_audio:
            args.extend(["--extract-audio"])
            
            if self.audio_format:
                args.extend(["--audio-format", self.audio_format])
                
            if self.format_id:
                args.extend(["-f", self.format_id])
        else:
            if self.format_id:
                # Merge with best audio if it's a video-only format, otherwise yt-dlp handles it
                # Using format_id+bestaudio/best ensures it has audio
                args.extend(["-f", f"{self.format_id}+bestaudio/best"])
                
        # Advanced Options logic based on QueueItem
        if self.queue_item:
            # Re-encode & Remux preferences
            if not self.is_audio:
                if not getattr(self.queue_item, "prefer_remux", True):
                    args.extend(["--remux-video", getattr(self.queue_item, "video_container", "mp4")])
                    args.extend(["--recode-video", getattr(self.queue_item, "video_container", "mp4")])
                else:
                    args.extend(["--remux-video", getattr(self.queue_item, "video_container", "mp4")])
                
            # Embed metadata & cover art
            if self.queue_item.metadata_enabled:
                args.append("--embed-metadata")
            if self.queue_item.cover_enabled:
                args.append("--embed-thumbnail")
            if getattr(self.queue_item, "save_thumbnail_separately", False):
                args.append("--write-thumbnail")
                
            # yt-dlp advanced
            adv_ytdlp = getattr(self.queue_item, "ytdlp_advanced", {})
            if adv_ytdlp:
                retry_count = adv_ytdlp.get("retry_count", "3")
                if retry_count.isdigit():
                    args.extend(["--retries", retry_count, "--fragment-retries", retry_count])
                
                concurrent = adv_ytdlp.get("concurrent_fragments", "1")
                if concurrent.isdigit() and int(concurrent) > 1:
                    args.extend(["--concurrent-fragments", concurrent])
                    
            # Post-processor args for FFmpeg (Audio/Video bitrates, channels, fps)
            ffmpeg_args = []
            
            if self.is_audio:
                ab = getattr(self.queue_item, "audio_bitrate", "320")
                if ab != "Custom" and ab.isdigit():
                    ffmpeg_args.extend(["-b:a", f"{ab}k"])
                    
                ac = getattr(self.queue_item, "audio_channels", "Original")
                if ac == "Stereo":
                    ffmpeg_args.extend(["-ac", "2"])
                elif ac == "Mono":
                    ffmpeg_args.extend(["-ac", "1"])
                    
                if getattr(self.queue_item, "audio_normalization", False):
                    # dynamic range compression or loudnorm could be used, but loudnorm is standard for EBU R128
                    ffmpeg_args.extend(["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"])
            else:
                fps = getattr(self.queue_item, "fps", "Source")
                if fps != "Source" and fps.isdigit():
                    ffmpeg_args.extend(["-r", fps])
                    
            if ffmpeg_args:
                pp_args = " ".join(ffmpeg_args)
                args.extend(["--postprocessor-args", pp_args])
        else:
            # Fallback legacy behavior if queue_item is missing
            if get_setting("general", "embed_metadata", False):
                args.append("--embed-metadata")
            if get_setting("general", "embed_thumbnail", False):
                args.append("--embed-thumbnail")
            
        # Append flag to write raw json for metadata processing only if requested
        if self.queue_item:
            adv_ytdlp = getattr(self.queue_item, "ytdlp_advanced", {})
            if adv_ytdlp.get("write_info_json", False):
                args.extend(["--write-info-json"])
            
        # (Auth logic removed in Phase 13.2)    
        args.append(self.media_info.url)
        return args

    def cancel(self):
        self.is_cancelled = True
        if self.process:
            try:
                # On Windows, terminating the process group kills child processes (ffmpeg)
                import ctypes
                ctypes.windll.kernel32.GenerateConsoleCtrlEvent(1, self.process.pid) # 1 is CTRL_BREAK_EVENT
            except Exception:
                self.process.terminate()

    def run(self):
        self.state_signal.emit("Downloading")
        
        # Disk Space Check
        try:
            total, used, free = shutil.disk_usage(self.dl_folder)
            # Rough estimate: if filesize is known, check against free space (add 100MB buffer)
            if self.media_info and self.media_info.filesize:
                if (self.media_info.filesize + 1024*1024*100) > free:
                    self.state_signal.emit("Failed")
                    self.error_signal.emit("Insufficient disk space", f"Available: {format_size(free)}\nRequired: {format_size(self.media_info.filesize)}")
                    return
        except Exception:
            pass # Ignore if we can't check
            
        # Regex patterns
        # [download]  82.0% of 9.70MiB at 2.43MiB/s ETA 00:03
        progress_rx = re.compile(r'\[download\]\s+([\d\.]+)\%\s+of\s+([~]?[\d\.]+[a-zA-Z]+)\s+at\s+([\d\.]+[a-zA-Z]+/s)\s+ETA\s+([\d:]+)')
        already_rx = re.compile(r'\[download\]\s+(.+)\s+has already been downloaded')
        
        error_lines = []
        
        try:
            args = self.build_args()
            # CREATE_NEW_PROCESS_GROUP is needed to send Ctrl+Break on Windows to kill children
            self.process = subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, # Merge stderr into stdout for parsing
                text=True,
                encoding='utf-8',
                errors='replace',
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            )
            
            for line in iter(self.process.stdout.readline, ''):
                if self.is_cancelled:
                    break
                    
                line = line.strip()
                if not line: continue
                
                # Check for errors
                if "ERROR:" in line:
                    error_lines.append(line)
                    continue
                    
                # Parse processing state
                if "[Merger]" in line or "[ExtractAudio]" in line or "[VideoConvertor]" in line or "[Metadata]" in line:
                    self.state_signal.emit("Processing")
                    
                # Final output file tracking from yt-dlp source of truth
                if line.startswith("FINAL_PATH::"):
                    parts = line.split("::", 2)
                    if len(parts) == 3:
                        self.final_destination = parts[2].strip()
                        # If we skipped an already existing file, emit 100% progress
                        if "already been downloaded" in "\n".join(error_lines) or getattr(self, "_already_skipped", False):
                            pass # We handle skip emitting elsewhere or below
                    continue
                    
                m_already = already_rx.search(line)
                if m_already:
                    self._already_skipped = True
                    fname = m_already.group(1).strip()
                    self.progress_signal.emit("Skipped (Already exists)", os.path.basename(fname), 100.0, "0", "0", "0")
                
                # Parse progress
                m_prog = progress_rx.search(line)
                if m_prog:
                    pct = float(m_prog.group(1))
                    size = m_prog.group(2)
                    speed = m_prog.group(3)
                    eta = m_prog.group(4)
                    fname = os.path.basename(self.final_destination) if self.final_destination else self.media_info.title
                    self.progress_signal.emit("Downloading", fname, pct, speed, eta, size)
                    
            self.process.stdout.close()
            self.process.wait()
            
            if self.is_cancelled:
                self.state_signal.emit("Cancelled")
                self.error_signal.emit("Download cancelled.", "User requested cancellation.")
                return
                
            if self.process.returncode != 0 and error_lines:
                # Find the best error message
                err_msg = "Unknown Error"
                combined_errors = "\n".join(error_lines).lower()
                
                if "could not copy" in combined_errors and "cookie" in combined_errors:
                    err_msg = "Authentication Required: Could not read browser cookies. Please close the browser."
                elif "database is locked" in combined_errors:
                    err_msg = "Authentication Required: Browser cookie database is locked. Please close the browser."
                elif "sign in to confirm" in combined_errors or "login_required" in combined_errors:
                    err_msg = "Authentication Required: Please enable browser cookies in Settings."
                else:
                    for err in error_lines:
                        if "HTTP Error 403" in err: err_msg = "HTTP 403 Forbidden (Try refreshing cookies/IP)"
                        elif "HTTP Error 404" in err: err_msg = "HTTP 404 Not Found (Media might be deleted)"
                        elif "HTTP Error 429" in err: err_msg = "HTTP 429 Too Many Requests (Rate limited by YouTube)"
                        elif "Video unavailable" in err: err_msg = "Video is unavailable or deleted."
                        elif "Private video" in err: err_msg = "Video is private. Authentication required."
                        elif "has already been downloaded" in err: err_msg = "Already downloaded"
                        elif "Requested format is not available" in err: err_msg = "Requested format is unavailable."
                        else: err_msg = err.replace("ERROR:", "").strip()
                self.state_signal.emit("Failed")
                self.error_signal.emit(err_msg, "\n".join(error_lines))
                return
                
            # Verification using absolute truth from yt-dlp
            actual_file = self.final_destination
            
            if not actual_file or not os.path.exists(actual_file):
                self.state_signal.emit("Failed")
                self.error_signal.emit("Output file was not created correctly.", f"Expected path: {self.final_destination or 'Unknown'}")
                return
                
            if os.path.getsize(actual_file) == 0:
                self.state_signal.emit("Failed")
                self.error_signal.emit("Output file is 0 bytes.", f"Path: {actual_file}")
                return
                
            # Phase 6: Metadata & Cover Art Embedding
            if self.queue_item and (self.queue_item.metadata_enabled or self.queue_item.cover_enabled):
                self.state_signal.emit("Processing") # State for UI
                # Log metadata embedding start
                print(f"[METADATA] Starting embedding for: {actual_file}")
                success, msg = MetadataService.process_metadata(actual_file, self.queue_item)
                if not success:
                    print(f"[METADATA WARNING] {msg}")
                else:
                    print(f"[METADATA] Successfully embedded.")
                
            self.state_signal.emit("Completed")
            self.finished_signal.emit(actual_file)
            
        except Exception as e:
            if not self.is_cancelled:
                self.state_signal.emit("Failed")
                self.error_signal.emit("Unexpected error occurred.", str(e))

