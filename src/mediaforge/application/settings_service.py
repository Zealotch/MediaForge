"""Application-layer facade over settings, profiles, URL history, UI state, and log tail."""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from PySide6.QtCore import QObject, Signal

from mediaforge.domain.models.profile import DownloadProfile
from mediaforge.infrastructure.logging.logger import clear_log_file
from mediaforge.infrastructure.platform.platform_ops import PlatformOps
from mediaforge.infrastructure.storage.app_paths import AppPaths
from mediaforge.infrastructure.storage.atomic_io import atomic_write_json
from mediaforge.infrastructure.storage.cache_store import CacheStore
from mediaforge.infrastructure.storage.profile_store import ProfileStore
from mediaforge.infrastructure.storage.settings_store import SettingsStore

logger = logging.getLogger("mediaforge.application.settings_service")


class SettingsService(QObject):
    """Single application facade shielding Presentation from infrastructure storage."""

    settings_changed = Signal(str)  # category
    theme_changed = Signal(str)  # "dark" | "light"
    profiles_changed = Signal()
    url_history_changed = Signal()

    def __init__(
        self,
        paths: AppPaths,
        settings_store: SettingsStore,
        profile_store: ProfileStore,
        cache_store: CacheStore,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._paths = paths
        self._settings = settings_store
        self._profiles = profile_store
        self._cache = cache_store

    # --- Settings ---

    def get_setting(self, category: str, key: str, default: Any = None) -> Any:
        return self._settings.get(category, key, default)

    def set_setting(self, category: str, key: str, value: Any) -> None:
        self.update_settings(category, {key: value})

    def update_settings(self, category: str, values: dict[str, Any]) -> None:
        if not values:
            return
        prev_theme = self._settings.get("interface", "theme", "dark")
        self._settings.update_category(category, values)
        self.settings_changed.emit(category)

        if category == "interface" and "theme" in values:
            new_theme = str(self._settings.get("interface", "theme", "dark"))
            if new_theme != prev_theme:
                self.theme_changed.emit(new_theme)

    def get_default_download_dir(self) -> str:
        configured = str(self._settings.get("general", "download_folder", "") or "").strip()
        return configured or str(self._paths.default_downloads_dir)

    def get_theme_name(self) -> str:
        raw = str(self._settings.get("interface", "theme", "dark")).strip().lower()
        return "light" if raw == "light" else "dark"

    @staticmethod
    def apply_native_window_theme(hwnd: int, is_dark: bool) -> None:
        """Delegate native OS titlebar dark/light theming cleanly through PlatformOps."""
        PlatformOps.apply_window_theme(hwnd, is_dark)

    # --- UI State (replaces legacy QSettings Windows Registry sprawl) ---

    def load_ui_state(self) -> dict[str, Any]:
        path = self._paths.ui_state_path
        if not path.is_file():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except (OSError, json.JSONDecodeError) as exc:
            logger.debug("Could not load UI state from %s: %s", path, exc)
            return {}

    def save_ui_state(self, state: dict[str, Any]) -> None:
        try:
            atomic_write_json(self._paths.ui_state_path, state)
        except OSError as exc:
            logger.warning("Could not save UI state: %s", exc)

    # --- Profiles ---

    def list_profiles(self) -> list[DownloadProfile]:
        return self._profiles.list_profiles()

    def get_profile(self, name: str) -> DownloadProfile | None:
        return self._profiles.get(name)

    def save_profile(self, profile: DownloadProfile) -> None:
        self._profiles.save(profile)
        self.profiles_changed.emit()

    def delete_profile(self, name: str) -> bool:
        deleted = self._profiles.delete(name)
        if deleted:
            self.profiles_changed.emit()
        return deleted

    def reset_profiles(self) -> None:
        self._profiles.reset_builtins()
        self.profiles_changed.emit()

    # --- URL History ---

    def get_url_history(self) -> list[str]:
        return self._cache.get_url_history()

    def add_url_history(self, url: str) -> list[str]:
        updated = self._cache.add_url_history(url)
        self.url_history_changed.emit()
        return updated

    # --- Bounded Log Tail ---

    def read_recent_logs(
        self,
        *,
        max_lines: int = 500,
        level: str = "ALL",
        max_bytes: int = 256 * 1024,
    ) -> list[str]:
        """Read only the tail of `app.log` (capped at `max_bytes`) safely."""
        log_file = self._paths.logs_dir / "app.log"
        if not log_file.is_file():
            return []
        try:
            size = log_file.stat().st_size
            read_size = min(size, max(4096, max_bytes))
            with log_file.open("rb") as fh:
                if size > read_size:
                    fh.seek(size - read_size, os.SEEK_SET)
                raw = fh.read(read_size)
            text = raw.decode("utf-8", errors="replace")
            lines = text.splitlines()
            if size > read_size and len(lines) > 1:
                lines = lines[1:]  # Drop potentially truncated first line
        except OSError as exc:
            logger.warning("Failed to read log tail: %s", exc)
            return []

        norm_level = level.strip().upper()
        if norm_level and norm_level != "ALL":
            marker = f" - {norm_level} - "
            lines = [ln for ln in lines if marker in ln]

        return lines[-max(1, max_lines) :]

    def clear_logs(self) -> bool:
        return clear_log_file(self._paths.logs_dir)
