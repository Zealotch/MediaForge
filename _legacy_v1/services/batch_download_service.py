import os
import re
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from PySide6.QtCore import QThread, Signal
from core.media_info import MediaInfo
from core.queue_item import QueueItem
from services.metadata_service import MetadataService
from utils.paths import get_ytdlp_path, get_ffmpeg_path
from utils.config import get_setting


class BatchDownloadService(QThread):
    """
    Downloads multiple QueueItems in a single yt-dlp process using --batch-file.
    All items MUST share the same mode, format_id, audio_format, and auth settings.
    """
    
    # Per-item signals
    # item_progress: queue_id, status, filename, percent, speed, eta, size
    item_progress = Signal(str, str, str, float, str, str, str)
    # item_state: queue_id, state
    item_state = Signal(str, str)
    # item_finished: queue_id, final_path
    item_finished = Signal(str, str)
    # item_error: queue_id, short_msg, detail
    item_error = Signal(str, str, str)
    # batch_completed
    batch_completed = Signal()
    
    def __init__(self, items: list[QueueItem]):
        super().__init__()
        self.items = items
        self.process = None
        self.is_cancelled = False
        self.batch_file_path = ""
        
        # Build URL -> QueueItem mapping
        self.url_to_item: dict[str, QueueItem] = {}
        for item in items:
            self.url_to_item[item.source_url] = item
            
        # Current active item tracking
        self.current_item: QueueItem | None = None
        self.current_destination = ""
        
        # Timing
        self.batch_start_time = 0.0
        
    def cancel(self):
        self.is_cancelled = True
        if self.process:
            try:
                import ctypes
                ctypes.windll.kernel32.GenerateConsoleCtrlEvent(1, self.process.pid)
            except Exception:
                self.process.terminate()
                
    def run(self):
        self.batch_start_time = time.time()
        
        # Use first item as reference for shared settings
        ref = self.items[0]
        
        custom_ytdlp = get_setting("paths", "ytdlp", "")
        ytdlp_exe = custom_ytdlp if custom_ytdlp else str(get_ytdlp_path())
        
        custom_ffmpeg = get_setting("paths", "ffmpeg", "")
        ffmpeg_exe = custom_ffmpeg if custom_ffmpeg else str(get_ffmpeg_path())
        
        dl_folder = ref.output_dir if ref.output_dir else get_setting("general", "download_folder", str(Path.home() / "Downloads" / "Media"))
        try:
            Path(dl_folder).mkdir(parents=True, exist_ok=True)
            
            # Disk Space Check
            try:
                import shutil
                from utils.format_utils import format_size
                total, used, free = shutil.disk_usage(dl_folder)
                
                # Estimate total required size if known
                total_req = sum(item.file_size for item in self.items if item.file_size)
                if total_req > 0 and (total_req + 1024*1024*200) > free:
                    err_msg = f"Insufficient disk space. Available: {format_size(free)}\nRequired: {format_size(total_req)}"
                    for item in self.items:
                        self.item_error.emit(item.queue_id, "Insufficient space", err_msg)
                    self.batch_completed.emit()
                    return
            except Exception:
                pass
                
        except OSError as e:
            err_msg = f"Failed to access or create output folder: {dl_folder}. Check if the drive is disconnected or path is invalid."
            for item in self.items:
                self.item_error.emit(item.queue_id, "Storage Error", err_msg)
            self.batch_completed.emit()
            return
        
        from utils.path_resolver import translate_template_to_ytdlp, strip_playlist_index_from_template
        
        # Output template
        prepend_index = get_setting("general", "prepend_playlist_index", True)
        
        if getattr(ref, "storage_mode", "Single Folder") == "Organize Automatically":
            folder_tmpl = translate_template_to_ytdlp(getattr(ref, "folder_template", ""))
            
            # Since yt-dlp doesn't know playlist_index in batch mode (for individual URLs),
            # we strip it from the yt-dlp template and handle prefixing in _finalize_item_by_path
            fname_tmpl = strip_playlist_index_from_template(getattr(ref, "filename_template", ""))
            
            if not fname_tmpl:
                fname_tmpl = "%(title)s.%(ext)s"
                
            out_tmpl = os.path.join(dl_folder, folder_tmpl, fname_tmpl)
            
            # Since we modify out_tmpl to include folders, if the user still wants index prepend
            # and they originally used %(playlist_index)s in their template, our _finalize_item_by_path 
            # will prefix the basename with "001 - " automatically. This is desired.
        else:
            # Single Folder
            out_tmpl = os.path.join(dl_folder, "%(title)s.%(ext)s")
            
        args = [
            ytdlp_exe,
            "--encoding", "utf-8",
            "--newline",
            "--no-quiet",
            "--print", "after_move:FINAL_PATH::%(id)s::%(filepath)s",
            "--trim-filenames", "150",
            "-o", out_tmpl,
        ]
        
        # Existing file behavior
        exist_behavior = get_setting("general", "existing_file_behavior", "Skip")
        if exist_behavior == "Overwrite":
            args.append("--force-overwrites")
        else:
            args.append("--no-overwrites")
            
        if ffmpeg_exe and Path(ffmpeg_exe).exists():
            args.extend(["--ffmpeg-location", ffmpeg_exe])
            
        # Audio/Video settings (shared across all items in batch)
        if ref.mode == "Audio":
            args.extend(["--extract-audio"])
            if ref.audio_format:
                args.extend(["--audio-format", ref.audio_format])
            if ref.format_id:
                args.extend(["-f", ref.format_id])
        else:
            if ref.format_id:
                args.extend(["-f", f"{ref.format_id}+bestaudio/best"])
                
        # Advanced Options logic based on reference QueueItem
        # Re-encode & Remux preferences
        if not getattr(ref, "prefer_remux", True):
            args.extend(["--remux-video", getattr(ref, "video_container", "mp4")])
            args.extend(["--recode-video", getattr(ref, "video_container", "mp4")])
        else:
            args.extend(["--remux-video", getattr(ref, "video_container", "mp4")])
            
        # Embed metadata & cover art
        if ref.metadata_enabled:
            args.extend(["--embed-metadata", "--write-info-json"])
        if ref.cover_enabled:
            args.append("--embed-thumbnail")
        if getattr(ref, "save_thumbnail_separately", False):
            args.append("--write-thumbnail")
            
        # yt-dlp advanced
        adv_ytdlp = getattr(ref, "ytdlp_advanced", {})
        if adv_ytdlp:
            retry_count = adv_ytdlp.get("retry_count", "3")
            if retry_count.isdigit():
                args.extend(["--retries", retry_count, "--fragment-retries", retry_count])
            
            concurrent = adv_ytdlp.get("concurrent_fragments", "1")
            if concurrent.isdigit() and int(concurrent) > 1:
                args.extend(["--concurrent-fragments", concurrent])
                
        # Post-processor args for FFmpeg (Audio/Video bitrates, channels, fps)
        ffmpeg_args = []
        
        if ref.mode == "Audio":
            ab = getattr(ref, "audio_bitrate", "320")
            if ab != "Custom" and ab.isdigit():
                ffmpeg_args.extend(["-b:a", f"{ab}k"])
                
            ac = getattr(ref, "audio_channels", "Original")
            if ac == "Stereo":
                ffmpeg_args.extend(["-ac", "2"])
            elif ac == "Mono":
                ffmpeg_args.extend(["-ac", "1"])
                
            if getattr(ref, "audio_normalization", False):
                ffmpeg_args.extend(["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"])
        else:
            fps = getattr(ref, "fps", "Source")
            if fps != "Source" and fps.isdigit():
                ffmpeg_args.extend(["-r", fps])
                
        if ffmpeg_args:
            pp_args = " ".join(ffmpeg_args)
            args.extend(["--postprocessor-args", pp_args])
            
        # (Auth logic removed in Phase 13.2)
        # Create batch file
        try:
            batch_fd, self.batch_file_path = tempfile.mkstemp(suffix=".txt", prefix="mf_batch_")
            with os.fdopen(batch_fd, "w", encoding="utf-8") as f:
                for item in self.items:
                    f.write(item.source_url + "\n")
                    
            args.extend(["-a", self.batch_file_path])
        except Exception as e:
            for item in self.items:
                self.item_error.emit(item.queue_id, "Failed to create batch file.", str(e))
            self.batch_completed.emit()
            return
            
        print(f"[BATCH] Starting batch download: {len(self.items)} items")
        print(f"[BATCH] Args: {' '.join(args[:6])}...")
        
        # Regex patterns
        progress_rx = re.compile(r'\[download\]\s+([\d\.]+)\%\s+of\s+([~]?[\d\.]+[a-zA-Z]+)\s+at\s+([\d\.]+[a-zA-Z]+/s)\s+ETA\s+([\d:]+)')
        already_rx = re.compile(r'\[download\]\s+(.+)\s+has already been downloaded')
        # Detect which URL yt-dlp is currently processing
        extracting_rx = re.compile(r'\[(?:youtube|.*?)\]\s+([a-zA-Z0-9_-]+):\s+Downloading')
        
        error_lines_current = []
        
        try:
            self.process = subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding='utf-8',
                errors='replace',
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            )
            
            for line in iter(self.process.stdout.readline, ''):
                if self.is_cancelled:
                    break
                    
                line = line.strip()
                if not line:
                    continue
                    
                # Detect new item starting: [youtube] <id>: Downloading ...
                m_extract = extracting_rx.match(line)
                if m_extract:
                    media_id = m_extract.group(1)
                    # Find QueueItem by media_id
                    new_item = self._find_item_by_media_id(media_id)
                    if new_item and new_item != self.current_item:
                        error_lines_current = []
                        self.current_item = new_item
                        self.current_destination = ""
                        self.current_item.status = "Downloading"
                        self.item_state.emit(self.current_item.queue_id, "Downloading")
                        item_start = time.time()
                        print(f"[BATCH] Now processing: {self.current_item.title}")
                        
                # Final output file tracking from yt-dlp source of truth
                if line.startswith("FINAL_PATH::"):
                    parts = line.split("::", 2)
                    if len(parts) == 3:
                        media_id = parts[1]
                        final_path = parts[2].strip()
                        fin_item = self._find_item_by_media_id(media_id)
                        if fin_item:
                            self._finalize_item_by_path(fin_item, final_path, prepend_index)
                    continue
                
                # Error lines
                if "ERROR:" in line:
                    error_lines_current.append(line)
                    if self.current_item:
                        # Check if this is a per-item error
                        err_lower = line.lower()
                        if "could not copy" in err_lower and "cookie" in err_lower:
                            err_msg = "Could not read browser cookies. Please close the browser."
                        elif "is unavailable" in err_lower or "video unavailable" in err_lower:
                            err_msg = "Video is unavailable or deleted."
                        else:
                            err_msg = line.replace("ERROR:", "").strip()
                        self.current_item.status = "Failed"
                        self.current_item.error_message = err_msg
                        self.current_item.error_detail = "\n".join(error_lines_current)
                        self.item_error.emit(self.current_item.queue_id, err_msg, "\n".join(error_lines_current))
                        self.current_item = None
                        self.current_destination = ""
                    continue
                    
                # Processing state
                if "[Merger]" in line or "[ExtractAudio]" in line or "[VideoConvertor]" in line:
                    if self.current_item:
                        self.item_state.emit(self.current_item.queue_id, "Processing")
                
                # Destination tracking
                if "Destination:" in line:
                    m = re.search(r'Destination:\s+(.+)', line)
                    if m:
                        self.current_destination = m.group(1).strip()
                elif "Merging formats into" in line:
                    m = re.search(r'Merging formats into "([^"]+)"', line)
                    if m:
                        self.current_destination = m.group(1).strip()
                        
                # Already downloaded
                m_already = already_rx.search(line)
                if m_already:
                    if self.current_item:
                        self.current_item.status = "Skipped"
                        fname = os.path.basename(m_already.group(1).strip())
                        self.item_progress.emit(self.current_item.queue_id, "Skipped", fname, 100.0, "0", "0", "0")
                        self.item_state.emit(self.current_item.queue_id, "Skipped")
                
                # Progress
                m_prog = progress_rx.search(line)
                if m_prog and self.current_item:
                    pct = float(m_prog.group(1))
                    size = m_prog.group(2)
                    speed = m_prog.group(3)
                    eta = m_prog.group(4)
                    fname = os.path.basename(self.current_destination) if self.current_destination else self.current_item.title
                    self.item_progress.emit(self.current_item.queue_id, "Downloading", fname, pct, speed, eta, size)
                    
            self.process.stdout.close()
            self.process.wait()
            
            # Final items are finalized as FINAL_PATH arrives.
            # If any item was stuck in "Downloading" and never got FINAL_PATH, it means it failed abruptly.
            if not self.is_cancelled:
                for item in self.items:
                    if item.status == "Downloading":
                        item.status = "Failed"
                        item.error_message = "Process exited before finalizing output path."
                        self.item_error.emit(item.queue_id, item.error_message, "")
                
            if self.is_cancelled:
                # Mark remaining as appropriate
                if self.current_item:
                    self.current_item.status = "Cancelled"
                    self.item_state.emit(self.current_item.queue_id, "Cancelled")
                    
        except Exception as e:
            if self.current_item:
                self.item_error.emit(self.current_item.queue_id, "Unexpected error.", str(e))
        finally:
            # Cleanup batch file
            try:
                if self.batch_file_path and os.path.exists(self.batch_file_path):
                    os.remove(self.batch_file_path)
            except Exception:
                pass
                
            elapsed = time.time() - self.batch_start_time
            print(f"[BATCH TIMING] Total batch time: {elapsed:.1f}s for {len(self.items)} items ({elapsed/max(len(self.items),1):.1f}s/item avg)")
            
            self.batch_completed.emit()
    
    def _find_item_by_media_id(self, media_id: str) -> QueueItem | None:
        """Find a QueueItem by media_id or by checking if the ID is in the source URL."""
        for item in self.items:
            if item.media_id == media_id:
                return item
            if media_id in item.source_url:
                return item
        return None
        
    def _finalize_item_by_path(self, item: QueueItem, actual_file: str, prepend_index: bool):
        """Finalize an item using the exact path provided by yt-dlp FINAL_PATH."""
        if not item or item.status in ["Failed", "Cancelled"]:
            return
            
        if not actual_file or not os.path.exists(actual_file):
            item.status = "Failed"
            item.error_message = "Output file was not created correctly."
            self.item_error.emit(item.queue_id, "Output file was not created correctly.", f"Expected: {actual_file or 'Unknown'}")
            return
            
        if os.path.getsize(actual_file) == 0:
            item.status = "Failed"
            item.error_message = "Output file is 0 bytes."
            self.item_error.emit(item.queue_id, "Output file is 0 bytes.", f"Path: {actual_file}")
            return
            
        # Rename to add playlist index prefix if needed
        if prepend_index and item.playlist_index > 0:
            dir_name = os.path.dirname(actual_file)
            base_name = os.path.basename(actual_file)
            prefix = f"{item.playlist_index:03d} - "
            if not base_name.startswith(prefix):
                new_path = os.path.join(dir_name, f"{prefix}{base_name}")
                try:
                    if not os.path.exists(new_path):
                        os.rename(actual_file, new_path)
                        actual_file = new_path
                except Exception as e:
                    print(f"[BATCH] Could not rename {actual_file}: {e}")
                    
        # Metadata embedding (skip if it was already downloaded and we didn't just download it)
        if (item.metadata_enabled or item.cover_enabled) and item.status != "Skipped":
            self.item_state.emit(item.queue_id, "Processing")
            print(f"[METADATA] Starting embedding for: {actual_file}")
            success, msg = MetadataService.process_metadata(actual_file, item)
            if not success:
                print(f"[METADATA WARNING] {msg}")
            else:
                print(f"[METADATA] Successfully embedded.")
                
        # Only mark completed if it wasn't marked Skipped
        if item.status != "Skipped":
            item.status = "Completed"
            self.item_state.emit(item.queue_id, "Completed")
            
        item.output_path = actual_file
        self.item_finished.emit(item.queue_id, actual_file)

