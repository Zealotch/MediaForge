import os
import subprocess
import shutil
from pathlib import Path
from utils.paths import get_ytdlp_path, get_ffmpeg_path, get_base_dir
from utils.config import get_setting
from database.db import get_db_path

class DiagnosticsService:
    @staticmethod
    def check_ytdlp() -> dict:
        custom = get_setting("paths", "ytdlp", "")
        exe = custom if custom else str(get_ytdlp_path())
        if not Path(exe).exists():
            return {"status": "Error", "message": "Executable not found."}
        try:
            result = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode == 0:
                return {"status": "OK", "message": f"Version: {result.stdout.strip()}"}
            else:
                return {"status": "Error", "message": "Failed to get version."}
        except Exception as e:
            return {"status": "Error", "message": str(e)}
            
    @staticmethod
    def check_ffmpeg() -> dict:
        custom = get_setting("paths", "ffmpeg", "")
        exe = custom if custom else str(get_ffmpeg_path())
        if not Path(exe).exists():
            return {"status": "Warning", "message": "Executable not found (fallback to yt-dlp internal)."}
        try:
            result = subprocess.run([exe, "-version"], capture_output=True, text=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode == 0:
                version_line = result.stdout.split('\n')[0]
                return {"status": "OK", "message": version_line}
            else:
                return {"status": "Error", "message": "Failed to execute."}
        except Exception as e:
            return {"status": "Error", "message": str(e)}

    @staticmethod
    def check_database() -> dict:
        db_path = get_db_path()
        if not Path(db_path).exists():
            return {"status": "Warning", "message": "Database not found (will be created)."}
        try:
            size_mb = os.path.getsize(db_path) / (1024 * 1024)
            return {"status": "OK", "message": f"Healthy ({size_mb:.2f} MB)"}
        except Exception as e:
            return {"status": "Error", "message": str(e)}

    @staticmethod
    def check_download_folder() -> dict:
        folder = get_setting("general", "download_folder", str(Path.home() / "Downloads" / "Media"))
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
            if os.access(folder, os.W_OK):
                # Check disk space
                total, used, free = shutil.disk_usage(folder)
                free_gb = free / (1024**3)
                return {"status": "OK", "message": f"Writable ({free_gb:.1f} GB free)"}
            else:
                return {"status": "Error", "message": "Folder is not writable."}
        except Exception as e:
            return {"status": "Error", "message": str(e)}

    @staticmethod
    def run_all_diagnostics() -> dict:
        return {
            "yt-dlp": DiagnosticsService.check_ytdlp(),
            "FFmpeg": DiagnosticsService.check_ffmpeg(),
            "Database": DiagnosticsService.check_database(),
            "Output Folder": DiagnosticsService.check_download_folder(),
        }
