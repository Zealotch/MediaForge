import os
import subprocess
import shutil
from pathlib import Path

from utils.paths import get_ytdlp_path, get_ffmpeg_path
from utils.config import get_setting

def check_executable(custom_path_key: str, default_path_func, version_arg: str) -> tuple[bool, str, str]:
    """
    Returns (is_available, version_string, executable_path)
    """
    custom_path = get_setting("paths", custom_path_key, "")
    exe_path = Path(custom_path) if custom_path else (default_path_func() if callable(default_path_func) else Path(shutil.which(default_path_func) or ""))
    
    if not exe_path or not exe_path.exists() or not exe_path.is_file():
        return False, "Not Found", str(exe_path)
        
    try:
        result = subprocess.run([str(exe_path), version_arg], capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode == 0:
            # Extract first line for version
            version = result.stdout.strip().split('\n')[0]
            if not version and result.stderr:
                version = result.stderr.strip().split('\n')[0]
            # Clean up long version strings
            if len(version) > 40:
                version = version[:37] + "..."
            return True, version, str(exe_path)
        return False, f"Error Code {result.returncode}", str(exe_path)
    except Exception as e:
        return False, str(e), str(exe_path)

def get_dependency_status() -> dict:
    """Returns a dictionary with the detailed status of all dependencies."""
    yt_ok, yt_ver, yt_path = check_executable("ytdlp", get_ytdlp_path, "--version")
    ff_ok, ff_ver, ff_path = check_executable("ffmpeg", get_ffmpeg_path, "-version")
    
    # Deno check (usually globally installed, so we use shutil.which via passing string "deno" instead of a path func)
    deno_ok, deno_ver, deno_path = check_executable("deno", lambda: Path(shutil.which("deno") or "deno.exe"), "--version")
    
    return {
        "yt-dlp": {"available": yt_ok, "version": yt_ver, "path": yt_path},
        "ffmpeg": {"available": ff_ok, "version": ff_ver, "path": ff_path},
        "deno": {"available": deno_ok, "version": deno_ver, "path": deno_path}
    }
