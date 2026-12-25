"""Integration tests for LibraryService and DiagnosticsService."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest

from mediaforge.application import (
    DiagnosticsReport,
    DiagnosticsService,
    LibraryService,
    UpdateCheckResult,
    UpdateResult,
)
from mediaforge.domain.models import DownloadJob, DownloadStatus, FileStatus, JobConfig, MediaType
from mediaforge.infrastructure.engine import BinaryResolver, BinaryUpdater, ThumbnailFetcher
from mediaforge.infrastructure.persistence import DatabaseManager, DownloadRepository
from mediaforge.infrastructure.storage import AppPaths, CacheStore, SettingsStore


@pytest.mark.ui
@pytest.mark.integration
def test_library_service_async_queries_and_missing_file_verification(
    qtbot: Any,
    tmp_path: Path,
) -> None:
    app_dir = tmp_path / "app"
    (app_dir / "data").mkdir(parents=True)
    paths = AppPaths.resolve(app_dir=app_dir, portable_override=True)
    db = DatabaseManager(paths.db_path)
    db.initialize()
    repo = DownloadRepository(db)
    cache = CacheStore(paths)
    fetcher = ThumbnailFetcher(cache)

    existing_file = tmp_path / "present.m4a"
    existing_file.write_bytes(b"audio data")
    missing_file = tmp_path / "gone.m4a"

    j_present = DownloadJob(
        job_id="lib1",
        media_id="m1",
        source_url="https://example.com/1",
        title="Present Song",
        status=DownloadStatus.COMPLETED,
        file_path=str(existing_file),
        file_size=10,
        file_status=FileStatus.UNKNOWN,
        config=JobConfig(media_type=MediaType.AUDIO, audio_format="m4a"),
    )
    j_missing = DownloadJob(
        job_id="lib2",
        media_id="m2",
        source_url="https://example.com/2",
        title="Missing Song",
        status=DownloadStatus.COMPLETED,
        file_path=str(missing_file),
        file_size=10,
        file_status=FileStatus.AVAILABLE,
        config=JobConfig(media_type=MediaType.AUDIO, audio_format="m4a"),
    )
    repo.add_many([j_present, j_missing])

    svc = LibraryService(repo, fetcher)
    try:
        with qtbot.waitSignal(svc.library_loaded, timeout=3000) as blocker:
            svc.query_library_async(query="Song", media_type=MediaType.AUDIO)
        loaded_rows = blocker.args[0]
        assert len(loaded_rows) == 2

        with qtbot.waitSignal(svc.files_verified, timeout=3000) as vblocker:
            svc.verify_files_async(loaded_rows)
        changes = vblocker.args[0]
        assert changes == {"lib1": FileStatus.AVAILABLE, "lib2": FileStatus.MISSING}

        assert repo.get("lib1").file_status == FileStatus.AVAILABLE  # type: ignore[union-attr]
        assert repo.get("lib2").file_status == FileStatus.MISSING  # type: ignore[union-attr]
    finally:
        svc.shutdown()


@pytest.mark.ui
@pytest.mark.integration
def test_diagnostics_service_async_report_backup_and_cache_clear(
    qtbot: Any,
    tmp_path: Path,
) -> None:
    app_dir = tmp_path / "app"
    (app_dir / "data").mkdir(parents=True)
    paths = AppPaths.resolve(app_dir=app_dir, portable_override=True)
    settings = SettingsStore(paths)
    settings.set("paths", "ytdlp", sys.executable)
    settings.set("paths", "ffmpeg", sys.executable)

    db = DatabaseManager(paths.db_path)
    db.initialize()
    cache = CacheStore(paths)
    resolver = BinaryResolver(paths, settings)

    # Seed 1 thumbnail and 1 analysis cache JSON
    thumb = cache.thumbnail_path("t1", ".jpg")
    thumb.write_bytes(b"jpg")
    cache.set_analysis("https://example.com/v1", {"id": "v1"})

    diag = DiagnosticsService(paths, settings, db, resolver, cache)
    try:
        with qtbot.waitSignal(diag.diagnostics_ready, timeout=5000) as blocker:
            diag.run_diagnostics_async(probe_timeout_s=5.0)
        report = blocker.args[0]
        assert isinstance(report, DiagnosticsReport)
        assert report.db_ok is True
        assert report.download_dir_ok is True
        assert report.free_disk_bytes > 0
        assert "yt-dlp" in report.binaries
        assert "ffmpeg" in report.binaries
        assert "ffprobe" in report.binaries
        assert "js_runtime" in report.binaries

        backup_file = tmp_path / "backup" / "app_bak.db"
        with qtbot.waitSignal(diag.backup_finished, timeout=3000) as bblocker:
            diag.backup_database_async(backup_file)
        assert bblocker.args[0] is True
        assert backup_file.is_file()
        conn = sqlite3.connect(str(backup_file))
        assert conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        conn.close()

        with qtbot.waitSignal(diag.cache_cleared, timeout=3000) as cblocker:
            diag.clear_thumbnail_cache_async()
        assert cblocker.args[0] == 1
        assert not thumb.exists()
        assert len(list(paths.cache_dir.glob("*.json"))) == 1
    finally:
        diag.shutdown()


@pytest.mark.ui
@pytest.mark.integration
def test_diagnostics_active_download_guard_and_24h_update_throttle(
    qtbot: Any,
    tmp_path: Path,
) -> None:
    app_dir = tmp_path / "app"
    (app_dir / "data").mkdir(parents=True)
    paths = AppPaths.resolve(app_dir=app_dir, portable_override=True)
    settings = SettingsStore(paths)
    settings.set("paths", "ytdlp", sys.executable)
    db = DatabaseManager(paths.db_path)
    db.initialize()
    cache = CacheStore(paths)
    resolver = BinaryResolver(paths, settings)

    class _StubUpdater(BinaryUpdater):
        def __init__(self) -> None:
            super().__init__()
            self.update_calls = 0

        def check_ytdlp_update(self, current_version: str, **_kwargs: Any) -> UpdateCheckResult:
            return UpdateCheckResult(
                current_version=current_version,
                latest_version="2026.12.12",
                update_available=True,
                asset_url="https://example.invalid/yt-dlp.exe",
                checksums_url="https://example.invalid/SHA2-256SUMS",
                asset_name="yt-dlp.exe",
            )

        def update_ytdlp(self, target_path: Path, **_kwargs: Any) -> UpdateResult:
            self.update_calls += 1
            return UpdateResult(success=True, message="Updated", new_version="2026.12.12")

    stub = _StubUpdater()
    workers_active = [True]
    now = [1_000_000.0]

    diag = DiagnosticsService(
        paths,
        settings,
        db,
        resolver,
        cache,
        active_workers_check=lambda: workers_active[0],
        binary_updater=stub,
        clock=lambda: now[0],
    )
    try:
        # 1) Active-download guard refuses safely without invoking updater
        with qtbot.waitSignal(diag.ytdlp_update_finished, timeout=3000) as blocker:
            diag.update_ytdlp_async()
        assert blocker.args[0] is False
        assert "active" in blocker.args[1].lower()
        assert stub.update_calls == 0

        # 2) Startup update check runs once and then throttles for 24h
        with qtbot.waitSignal(diag.update_check_finished, timeout=3000) as chk:
            assert diag.check_updates_async(only_if_due=True) is True
        assert chk.args[0].update_available is True

        # Within 24h -> skipped
        now[0] += 3600.0
        assert diag.check_updates_async(only_if_due=True) is False

        # After 24h -> due again
        now[0] += 86400.0
        assert diag.is_startup_update_check_due() is True
    finally:
        diag.shutdown()
