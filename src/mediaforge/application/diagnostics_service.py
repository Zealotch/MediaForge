"""Async system diagnostics, safe DB backup, cache maintenance, and yt-dlp updater service."""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from mediaforge.infrastructure.engine.binary_resolver import BinaryResolver, BinaryStatus
from mediaforge.infrastructure.engine.binary_updater import (
    BinaryUpdater,
    UpdateCheckResult,
    UpdateResult,
)
from mediaforge.infrastructure.persistence.database import DatabaseManager
from mediaforge.infrastructure.platform.platform_ops import PlatformOps
from mediaforge.infrastructure.storage.app_paths import AppPaths
from mediaforge.infrastructure.storage.atomic_io import atomic_write_json
from mediaforge.infrastructure.storage.cache_store import CacheStore
from mediaforge.infrastructure.storage.settings_store import SettingsStore

logger = logging.getLogger("mediaforge.application.diagnostics_service")

UPDATE_CHECK_INTERVAL_SECONDS = 24 * 60 * 60  # 24 hours
_UI_STATE_CHECK_TS_KEY = "last_ytdlp_update_check_ts"

__all__ = [
    "DiagnosticsReport",
    "DiagnosticsService",
    "UpdateCheckResult",
    "UpdateResult",
]


@dataclass(frozen=True, slots=True)
class DiagnosticsReport:
    """Comprehensive system health snapshot."""

    binaries: dict[str, BinaryStatus]
    db_ok: bool
    db_message: str
    db_size_bytes: int
    download_dir_ok: bool
    download_dir_message: str
    free_disk_bytes: int

    @property
    def required_binaries_ok(self) -> bool:
        return all(b.available for b in self.binaries.values() if b.required)


class _DiagTask(QRunnable):
    def __init__(self, fn: Callable[[], None]) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._fn = fn

    def run(self) -> None:
        try:
            self._fn()
        except Exception:
            logger.exception("Unhandled error in DiagnosticsService worker task")


class DiagnosticsService(QObject):
    """Runs dependency probes, SQLite checks, backups, cache cleanup, and yt-dlp updates."""

    diagnostics_ready = Signal(object)  # DiagnosticsReport
    backup_finished = Signal(bool, str)  # (success, message)
    cache_cleared = Signal(int)  # removed_files_count
    update_check_finished = Signal(object)  # UpdateCheckResult
    ytdlp_update_progress = Signal(int)  # 0..100
    ytdlp_update_finished = Signal(bool, str, str)  # (success, message, new_version)

    def __init__(
        self,
        paths: AppPaths,
        settings: SettingsStore,
        db: DatabaseManager,
        binary_resolver: BinaryResolver,
        cache_store: CacheStore,
        *,
        active_workers_check: Callable[[], bool] | None = None,
        binary_updater: BinaryUpdater | None = None,
        thread_pool: QThreadPool | None = None,
        clock: Callable[[], float] = time.time,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._paths = paths
        self._settings = settings
        self._db = db
        self._binary_resolver = binary_resolver
        self._cache_store = cache_store
        self._active_workers_check = active_workers_check or (lambda: False)
        self._updater = binary_updater or BinaryUpdater()
        self._clock = clock
        self._update_lock = threading.Lock()
        self._updating = False
        self._pool = thread_pool or QThreadPool(self)
        self._pool.setMaxThreadCount(2)

    def run_diagnostics_sync(self, *, probe_timeout_s: float = 5.0) -> DiagnosticsReport:
        """Execute full diagnostics synchronously (called from worker thread or tests)."""
        binaries = self._binary_resolver.probe_all(timeout_s=probe_timeout_s)

        # Database health
        db_size = self._db.db_path.stat().st_size if self._db.db_path.exists() else 0
        try:
            db_ok, db_msg = self._db.integrity_check()
        except Exception as exc:
            db_ok, db_msg = False, str(exc)

        # Download directory writability & free space
        dl_raw = str(self._settings.get("general", "download_folder", "") or "").strip()
        dl_dir = Path(dl_raw) if dl_raw else self._paths.default_downloads_dir
        dl_ok = False
        free_bytes = 0
        try:
            dl_dir.mkdir(parents=True, exist_ok=True)
            writable = os.access(dl_dir, os.W_OK)
            usage = shutil.disk_usage(dl_dir)
            free_bytes = usage.free
            if writable:
                dl_ok = True
                dl_msg = f"Writable ({free_bytes / (1024**3):.1f} GiB free)"
            else:
                dl_msg = f"Directory is not writable: {dl_dir}"
        except OSError as exc:
            dl_msg = f"Directory error: {exc}"

        return DiagnosticsReport(
            binaries=binaries,
            db_ok=db_ok,
            db_message=db_msg,
            db_size_bytes=db_size,
            download_dir_ok=dl_ok,
            download_dir_message=dl_msg,
            free_disk_bytes=free_bytes,
        )

    def run_diagnostics_async(self, *, probe_timeout_s: float = 5.0) -> None:
        def _work() -> None:
            report = self.run_diagnostics_sync(probe_timeout_s=probe_timeout_s)
            self.diagnostics_ready.emit(report)

        self._pool.start(_DiagTask(_work))

    def is_startup_update_check_due(self) -> bool:
        """Return True if startup yt-dlp update checking is enabled and >= 24h elapsed."""
        if not bool(self._settings.get("general", "check_ytdlp_updates_on_startup", True)):
            return False
        state = self._read_ui_state()
        last_ts = state.get(_UI_STATE_CHECK_TS_KEY)
        return not (
            isinstance(last_ts, (int, float))
            and (self._clock() - float(last_ts)) < UPDATE_CHECK_INTERVAL_SECONDS
        )

    def check_updates_async(self, *, only_if_due: bool = False) -> bool:
        """Query GitHub Releases for latest yt-dlp off the UI thread.

        Returns False without scheduling work when `only_if_due=True` and check is throttled.
        """
        if only_if_due and not self.is_startup_update_check_due():
            return False

        def _work() -> None:
            status = self._binary_resolver.probe_binary(
                "yt-dlp",
                "--version",
                required=True,
                setting_key="ytdlp",
                timeout_s=5.0,
            )
            current = status.version if status.available else ""
            result = self._updater.check_ytdlp_update(current)
            if not result.error:
                self._record_update_check_timestamp()
            self.update_check_finished.emit(result)

        self._pool.start(_DiagTask(_work))
        return True

    def update_ytdlp_async(self, *, check_result: UpdateCheckResult | None = None) -> None:
        """Safely download, SHA256-verify, and replace yt-dlp unless downloads are active."""
        if self._active_workers_check():
            self.ytdlp_update_finished.emit(
                False,
                "Cannot update yt-dlp while downloads are active. "
                "Pause or stop active downloads first.",
                "",
            )
            return

        with self._update_lock:
            if self._updating:
                self.ytdlp_update_finished.emit(
                    False, "A yt-dlp update is already in progress.", ""
                )
                return
            self._updating = True

        def _work() -> None:
            try:
                if self._active_workers_check():
                    self.ytdlp_update_finished.emit(
                        False,
                        "Cannot update yt-dlp while downloads are active. "
                        "Pause or stop active downloads first.",
                        "",
                    )
                    return

                target_path = self._resolve_ytdlp_update_target()
                result = self._updater.update_ytdlp(
                    target_path,
                    check_result=check_result,
                    progress_callback=self.ytdlp_update_progress.emit,
                )
                if not result.success:
                    self.ytdlp_update_finished.emit(False, result.message, "")
                    return

                probed = self._binary_resolver.probe_binary(
                    "yt-dlp",
                    "--version",
                    required=True,
                    setting_key="ytdlp",
                    timeout_s=5.0,
                )
                final_ver = probed.version if probed.available else result.new_version
                self._record_update_check_timestamp()
                self.ytdlp_update_finished.emit(True, result.message, final_ver)
            finally:
                with self._update_lock:
                    self._updating = False

        self._pool.start(_DiagTask(_work))

    def _resolve_ytdlp_update_target(self) -> Path:
        resolved, source = self._binary_resolver.resolve("yt-dlp", setting_key="ytdlp")
        if resolved is not None and source in ("custom", "bundled"):
            return resolved
        return self._paths.bin_dir / PlatformOps.executable_name("yt-dlp")

    def _read_ui_state(self) -> dict[str, object]:
        path = self._paths.ui_state_path
        if not path.is_file():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _record_update_check_timestamp(self) -> None:
        state = self._read_ui_state()
        state[_UI_STATE_CHECK_TS_KEY] = self._clock()
        try:
            atomic_write_json(self._paths.ui_state_path, state)
        except OSError as exc:
            logger.debug("Could not persist update check timestamp: %s", exc)

    def backup_database_async(self, dest_path: Path) -> None:
        def _work() -> None:
            try:
                self._db.backup_to(dest_path)
                self.backup_finished.emit(True, f"Database backed up to {dest_path}")
            except Exception as exc:
                logger.error("Database backup failed: %s", exc)
                self.backup_finished.emit(False, f"Backup failed: {exc}")

        self._pool.start(_DiagTask(_work))

    def clear_thumbnail_cache_async(self) -> None:
        def _work() -> None:
            removed = self._cache_store.clear_thumbnails()
            self.cache_cleared.emit(removed)

        self._pool.start(_DiagTask(_work))

    def shutdown(self, timeout_ms: int = 3000) -> bool:
        return self._pool.waitForDone(timeout_ms)
