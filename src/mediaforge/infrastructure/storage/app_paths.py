"""Cached portable vs. standard OS path resolution for MediaForge."""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_cache_dir, user_data_dir, user_log_dir

logger = logging.getLogger("mediaforge.infrastructure.storage.app_paths")


def _is_writable_dir(directory: Path) -> bool:
    """Perform a single writability probe for `directory`."""
    probe = directory / ".mf_write_probe"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def _default_app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    # src/mediaforge/infrastructure/storage/app_paths.py -> repo root (5 levels up)
    return Path(__file__).resolve().parents[4]


@dataclass(frozen=True, slots=True)
class AppPaths:
    """Immutable, pre-resolved application directory layout.

    Resolved ONCE at startup — reading any path attribute never touches disk.
    """

    app_dir: Path
    bin_dir: Path
    data_dir: Path
    logs_dir: Path
    cache_dir: Path
    thumbnails_dir: Path
    default_downloads_dir: Path
    is_portable: bool

    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def config_path(self) -> Path:
        return self.data_dir / "config.json"

    @property
    def profiles_path(self) -> Path:
        return self.data_dir / "profiles.json"

    @property
    def history_path(self) -> Path:
        return self.data_dir / "history.json"

    @property
    def ui_state_path(self) -> Path:
        return self.data_dir / "ui_state.json"

    @property
    def legacy_profiles_path(self) -> Path:
        return self.app_dir / "profiles.json"

    def ensure_directories(self) -> None:
        """Create required runtime directories once."""
        for directory in (
            self.data_dir,
            self.logs_dir,
            self.cache_dir,
            self.thumbnails_dir,
            self.default_downloads_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    @classmethod
    def resolve(
        cls,
        *,
        app_dir: Path | None = None,
        portable_override: bool | None = None,
        ensure_dirs: bool = True,
    ) -> AppPaths:
        """Resolve and cache all paths once according to portable vs. OS standard rules."""
        resolved_app_dir = (app_dir or _default_app_dir()).resolve()
        bin_dir = resolved_app_dir / "bin"
        local_data = resolved_app_dir / "data"

        wants_portable = (
            portable_override
            if portable_override is not None
            else (
                (resolved_app_dir / ".portable").exists()
                or (resolved_app_dir / "portable.flag").exists()
                or local_data.exists()
            )
        )

        is_portable = False
        if wants_portable and _is_writable_dir(local_data):
            is_portable = True
            data_dir = local_data
            logs_dir = data_dir / "logs"
            cache_dir = data_dir / "cache"
            default_downloads_dir = data_dir / "downloads"
        else:
            data_dir = Path(user_data_dir("MediaForge", appauthor=False))
            logs_dir = Path(user_log_dir("MediaForge", appauthor=False))
            cache_dir = Path(user_cache_dir("MediaForge", appauthor=False))
            default_downloads_dir = Path.home() / "Downloads" / "MediaForge"

        paths = cls(
            app_dir=resolved_app_dir,
            bin_dir=bin_dir,
            data_dir=data_dir,
            logs_dir=logs_dir,
            cache_dir=cache_dir,
            thumbnails_dir=cache_dir / "thumbnails",
            default_downloads_dir=default_downloads_dir,
            is_portable=is_portable,
        )
        if ensure_dirs:
            paths.ensure_directories()
        logger.debug("Resolved AppPaths (portable=%s, data_dir=%s)", is_portable, data_dir)
        return paths
