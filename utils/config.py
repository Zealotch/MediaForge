import json
import os
from pathlib import Path
from typing import Any, Dict

from utils.paths import get_config_path, get_downloads_dir

_config_cache: Dict[str, Any] = {}
_config_loaded = False

DEFAULT_CONFIG = {
    "general": {
        "download_folder": "", # Resolved dynamically in load_config
        "temp_folder": "",
        "default_mode": "video",
        "default_format": "best",
        "default_quality": "1080p",
        "max_retries": 3,
        "existing_file_behavior": "Skip", # Skip, Overwrite, Rename
        "prepend_playlist_index": True,
        "embed_metadata": False,
        "embed_thumbnail": False
    },
    "storage": {
        "mode": "Single Folder",
        "folder_template": "Music/%(artist)s/%(album)s/",
        "filename_template": "%(playlist_index)s - %(title)s.%(ext)s"
    },
    "input": {
        "auto_analyze_paste": True,
        "monitor_clipboard": False,
        "enable_drag_drop": True
    },
    "quick_download": {
        "confirm_quick_download": True,
        "default_profile": "",
        "last_used_profile": ""
    },
    "paths": {
        "ytdlp": "",
        "ffmpeg": ""
    },
    "interface": {
        "theme": "dark"
    }
}

def load_config() -> Dict[str, Any]:
    global _config_cache, _config_loaded
    if _config_loaded:
        return _config_cache

    config_path = get_config_path()
    if not config_path.exists():
        _config_cache = DEFAULT_CONFIG.copy()
        _config_cache["general"]["download_folder"] = str(get_downloads_dir())
        save_config()
        _config_loaded = True
        return _config_cache

    try:
        with open(config_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            _config_cache = {**DEFAULT_CONFIG, **data}
    except Exception:
        _config_cache = DEFAULT_CONFIG.copy()

    if not _config_cache.get("general", {}).get("download_folder"):
        if "general" not in _config_cache:
            _config_cache["general"] = {}
        _config_cache["general"]["download_folder"] = str(get_downloads_dir())

    _config_loaded = True
    return _config_cache

def save_config():
    global _config_cache
    config_path = get_config_path()
    try:
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(_config_cache, f, indent=4)
    except Exception as e:
        print(f"Failed to save config: {e}")

def get_setting(category: str, key: str, default: Any = None) -> Any:
    config = load_config()
    return config.get(category, {}).get(key, default)

def set_setting(category: str, key: str, value: Any):
    global _config_cache
    config = load_config()
    if category not in config:
        config[category] = {}
    config[category][key] = value
    _config_cache = config
    save_config()
