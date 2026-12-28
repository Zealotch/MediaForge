"""Thread-safe application settings store with deep-merge, sanitization, and atomic writes."""

from __future__ import annotations

import copy
import json
import logging
import threading
from pathlib import Path
from typing import Any

from mediaforge.infrastructure.storage.app_paths import AppPaths
from mediaforge.infrastructure.storage.atomic_io import atomic_write_json

logger = logging.getLogger("mediaforge.infrastructure.storage.settings_store")

DEFAULT_SETTINGS: dict[str, dict[str, Any]] = {
    "general": {
        "download_folder": "",
        "temp_folder": "",
        "default_mode": "Audio",
        "default_format": "best",
        "default_quality": "1080p",
        "queue_mode": "fast",
        "max_concurrency": 2,
        "auto_resume_on_startup": False,
        "check_ytdlp_updates_on_startup": True,
        "existing_file_behavior": "Skip",
        "prepend_playlist_index": True,
        "minimize_to_tray": False,
    },
    "storage": {
        "mode": "Single Folder",
        "folder_template": "Music/%(artist)s/%(album)s/",
        "filename_template": "%(playlist_index)s - %(title)s.%(ext)s",
    },
    "metadata": {
        "embed_metadata": True,
        "embed_cover": True,
        "use_playlist_album": True,
    },
    "input": {
        "auto_analyze_paste": True,
        "monitor_clipboard": False,
        "enable_drag_drop": True,
    },
    "quick_download": {
        "confirm_quick_download": True,
        "default_profile": "Music M4A",
        "last_used_profile": "",
    },
    "paths": {
        "ytdlp": "",
        "ffmpeg": "",
        "ffprobe": "",
        "js_runtime": "",
    },
    "reliability": {
        "automatic_retry": True,
        "max_retries": 3,
        "backoff_403": "Auto",
        "backoff_429": "Auto",
        "circuit_breaker": True,
        "circuit_breaker_threshold": 5,
        "pause_duration": 60,
    },
    "interface": {
        "theme": "dark",
    },
    "bridge": {
        "enabled": False,
        "port": 47821,
        "token": "",
    },
}


def deep_merge(defaults: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge `override` onto a deep copy of `defaults`."""
    merged = copy.deepcopy(defaults)
    for key, value in override.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(value, dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


class SettingsStore:
    """Thread-safe configuration repository backed by `<data_dir>/config.json`."""

    def __init__(self, paths: AppPaths) -> None:
        self._paths = paths
        self._lock = threading.RLock()
        self._data: dict[str, dict[str, Any]] = {}
        self.load()

    def load(self) -> dict[str, dict[str, Any]]:
        """Load, deep-merge, and sanitize settings from disk."""
        with self._lock:
            config_path = self._paths.config_path
            raw: dict[str, Any] = {}
            needs_save = False

            if config_path.exists():
                try:
                    loaded = json.loads(config_path.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        raw = loaded
                    else:
                        logger.warning("config.json root is not an object; resetting defaults")
                        needs_save = True
                except (OSError, json.JSONDecodeError) as exc:
                    logger.warning("Failed to parse %s (%s); using defaults", config_path, exc)
                    needs_save = True
            else:
                needs_save = True

            merged = deep_merge(DEFAULT_SETTINGS, raw)
            sanitized_changed = self._sanitize(merged)
            self._data = merged

            if needs_save or sanitized_changed:
                self._persist_unlocked()

            return copy.deepcopy(self._data)

    def _sanitize(self, data: dict[str, Any]) -> bool:
        """Repair legacy v1 corrupted settings and strip removed keys."""
        changed = False

        # Cookie-free invariant: strip legacy auth section if present
        if "auth" in data:
            del data["auth"]
            changed = True

        general = data.setdefault("general", {})

        # Fix v1 SettingsWindow bug where display text was saved instead of mode key
        raw_mode = str(general.get("queue_mode", "fast")).strip().lower()
        if raw_mode in ("fast", "fast (batch)", "batch"):
            norm_mode = "fast"
        elif raw_mode in ("safe", "safe (sequential)", "sequential"):
            norm_mode = "safe"
        else:
            norm_mode = "fast"
        if general.get("queue_mode") != norm_mode:
            general["queue_mode"] = norm_mode
            changed = True

        # Clamp concurrency cleanly to [1, 4]
        try:
            conc = int(general.get("max_concurrency", 2))
        except (TypeError, ValueError):
            conc = 2
        conc = max(1, min(4, conc))
        if general.get("max_concurrency") != conc:
            general["max_concurrency"] = conc
            changed = True

        # Repair empty or stale uncreatable download_folder (e.g. old PersonalMediaDownloader path)
        dl_folder = str(general.get("download_folder", "")).strip()
        if not dl_folder or self._is_stale_legacy_path(dl_folder):
            general["download_folder"] = str(self._paths.default_downloads_dir)
            changed = True

        # Normalize theme
        interface = data.setdefault("interface", {})
        theme = str(interface.get("theme", "dark")).strip().lower()
        if theme not in ("dark", "light", "system"):
            interface["theme"] = "dark"
            changed = True

        # Clamp bridge port to valid unprivileged range [1024, 65535]
        bridge = data.setdefault("bridge", {})
        try:
            port = int(bridge.get("port", 47821))
        except (TypeError, ValueError):
            port = 47821
        port = max(1024, min(65535, port))
        if bridge.get("port") != port:
            bridge["port"] = port
            changed = True

        return changed

    @staticmethod
    def _is_stale_legacy_path(raw_path: str) -> bool:
        lower = raw_path.lower()
        path = Path(raw_path)
        if "personalmediadownloader" in lower and not path.exists():
            return True
        # Check if drive/root doesn't exist (e.g., disconnected drive or wrong OS path)
        return bool(path.anchor and not Path(path.anchor).exists())

    def get(self, category: str, key: str, default: Any = None) -> Any:
        with self._lock:
            cat = self._data.get(category)
            if isinstance(cat, dict) and key in cat:
                return copy.deepcopy(cat[key])
            return default

    def set(self, category: str, key: str, value: Any) -> None:
        with self._lock:
            if category not in self._data or not isinstance(self._data[category], dict):
                self._data[category] = {}
            self._data[category][key] = copy.deepcopy(value)
            self._sanitize(self._data)
            self._persist_unlocked()

    def update_category(self, category: str, values: dict[str, Any]) -> None:
        """Update multiple keys in one atomic write."""
        with self._lock:
            if category not in self._data or not isinstance(self._data[category], dict):
                self._data[category] = {}
            for key, value in values.items():
                self._data[category][key] = copy.deepcopy(value)
            self._sanitize(self._data)
            self._persist_unlocked()

    def snapshot(self) -> dict[str, dict[str, Any]]:
        """Return a thread-safe deep copy of all settings."""
        with self._lock:
            return copy.deepcopy(self._data)

    def _persist_unlocked(self) -> None:
        try:
            atomic_write_json(self._paths.config_path, self._data)
        except OSError as exc:
            logger.error("Failed to save settings to %s: %s", self._paths.config_path, exc)
