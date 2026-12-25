import os
import sys
from pathlib import Path

def is_frozen() -> bool:
    """Returns True if the application is running as a PyInstaller bundle."""
    return getattr(sys, 'frozen', False)

def get_app_dir() -> Path:
    """Returns the directory containing the executable if frozen, or the project root if running from source."""
    if is_frozen():
        return Path(sys.executable).parent
    else:
        return Path(__file__).resolve().parent.parent

def get_base_dir() -> Path:
    """Legacy wrapper for get_app_dir()."""
    return get_app_dir()

def get_data_dir() -> Path:
    """
    Returns the writable data directory. 
    Prefers 'data' next to the executable for portability.
    If not writable, falls back to %APPDATA%/MediaForge/data.
    """
    app_data = get_app_dir() / "data"
    
    # Check if app directory is writable by trying to create data folder or checking if it exists
    try:
        app_data.mkdir(parents=True, exist_ok=True)
        # Verify writability by creating a temporary file
        test_file = app_data / ".write_test"
        test_file.touch()
        test_file.unlink()
        return app_data
    except (OSError, PermissionError):
        # Fallback to APPDATA
        fallback = Path(os.getenv('APPDATA', Path.home())) / "MediaForge" / "data"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback

def get_bin_dir() -> Path:
    """Returns the bin directory where executables are stored."""
    return get_app_dir() / "bin"

def get_downloads_dir() -> Path:
    """Returns the default downloads directory (inside data folder)."""
    dl_dir = get_data_dir() / "downloads"
    dl_dir.mkdir(parents=True, exist_ok=True)
    return dl_dir

def get_ytdlp_path() -> Path:
    """Returns the path to the bundled yt-dlp executable."""
    return get_bin_dir() / "yt-dlp.exe"

def get_ffmpeg_path() -> Path:
    """Returns the path to the bundled ffmpeg executable."""
    return get_bin_dir() / "ffmpeg.exe"

def get_config_path() -> Path:
    """Returns the path to the config.json file."""
    return get_data_dir() / "config.json"
