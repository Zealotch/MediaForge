"""Headless pytest-qt integration tests for MainWindow shell, DownloadView, and SettingsService."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from PySide6.QtCore import QSize

from mediaforge.application import (
    AnalyzerService,
    DiagnosticsService,
    DuplicateService,
    LibraryService,
    QueueEngine,
    SettingsService,
)
from mediaforge.domain.models import (
    DownloadJob,
    DownloadStatus,
    FormatSpec,
    MediaInfo,
    PlaylistItem,
    PlaylistMetadata,
    PrecheckResult,
    PrecheckState,
)
from mediaforge.infrastructure.engine import (
    BinaryResolver,
    DownloadWorker,
    ThumbnailFetcher,
    WorkerOutcome,
    YtDlpAnalyzer,
)
from mediaforge.infrastructure.persistence import DatabaseManager, DownloadRepository
from mediaforge.infrastructure.storage import AppPaths, CacheStore, ProfileStore, SettingsStore
from mediaforge.presentation.shell import MainWindow
from mediaforge.presentation.theme import ThemeManager


class _NoOpWorker(DownloadWorker):
    def execute(self, job: Any, binaries: Any, **kwargs: Any) -> WorkerOutcome:
        return WorkerOutcome(status=DownloadStatus.PAUSED)


def _build_window(tmp_path: Path) -> tuple[MainWindow, SettingsService, QueueEngine]:
    app_dir = tmp_path / "app"
    (app_dir / "data").mkdir(parents=True)
    paths = AppPaths.resolve(app_dir=app_dir, portable_override=True)

    settings_store = SettingsStore(paths)
    settings_store.set("paths", "ytdlp", sys.executable)
    profile_store = ProfileStore(paths)
    cache_store = CacheStore(paths)
    settings_service = SettingsService(paths, settings_store, profile_store, cache_store)

    db = DatabaseManager(paths.db_path)
    db.initialize()
    repo = DownloadRepository(db)
    dup = DuplicateService(repo)
    resolver = BinaryResolver(paths, settings_store)

    queue_engine = QueueEngine(
        repo,
        settings_store,
        resolver,
        dup,
        worker_factory=_NoOpWorker,
    )
    analyzer = AnalyzerService(
        YtDlpAnalyzer(cache_store),
        resolver,
        dup,
        active_queue_ids_provider=lambda: {j.media_id for j in queue_engine.jobs},
    )
    library = LibraryService(repo, ThumbnailFetcher(cache_store))
    diagnostics = DiagnosticsService(paths, settings_store, db, resolver, cache_store)
    theme_manager = ThemeManager(settings_service.get_theme_name())

    window = MainWindow(
        queue_engine=queue_engine,
        analyzer_service=analyzer,
        library_service=library,
        diagnostics_service=diagnostics,
        settings_service=settings_service,
        theme_manager=theme_manager,
    )
    return window, settings_service, queue_engine


@pytest.mark.ui
@pytest.mark.integration
def test_shell_navigation_theme_clipboard_and_log_tail(qtbot: Any, tmp_path: Path) -> None:
    window, settings_service, queue_engine = _build_window(tmp_path)
    qtbot.addWidget(window)
    try:
        # Navigation & sidebar collapse
        window.navigate_to(2)
        assert window.pages.currentIndex() == 2
        assert window.sidebar.active_index == 2

        window.sidebar.toggle_collapsed()
        assert window.sidebar.is_collapsed is True
        assert window.sidebar.width() == window.sidebar.COLLAPSED_WIDTH

        # Theme switching belongs in Settings (not Sidebar)
        assert not hasattr(window.sidebar, "_btn_theme")
        light_idx = window.settings_view.cmb_theme.findData("light")
        window.settings_view.cmb_theme.setCurrentIndex(light_idx)
        assert settings_service.get_theme_name() == "light"

        # Clipboard banner triggers analyze without crashing
        captured_urls: list[str] = []
        window.clipboard_banner.analyze_requested.connect(captured_urls.append)
        window.clipboard_banner.show_url("https://www.youtube.com/watch?v=abc123")
        assert (
            window.clipboard_banner.isVisible() is False
            or window.clipboard_banner.detected_url != ""
        )
        window.clipboard_banner._on_analyze()
        assert captured_urls == ["https://www.youtube.com/watch?v=abc123"]

        # Bounded log tail reader
        log_file = settings_service._paths.logs_dir / "app.log"
        log_file.write_text(
            "\n".join(
                f"2026-12-25 10:00:00 - mediaforge - {'ERROR' if i % 2 else 'INFO'} - msg {i}"
                for i in range(100)
            ),
            encoding="utf-8",
        )
        recent_errors = settings_service.read_recent_logs(max_lines=10, level="ERROR")
        assert len(recent_errors) == 10
        assert all(" - ERROR - " in line for line in recent_errors)
    finally:
        window.close()
        queue_engine.shutdown()


@pytest.mark.ui
@pytest.mark.integration
def test_download_view_single_playlist_and_quick_download_flows(
    qtbot: Any,
    tmp_path: Path,
) -> None:
    window, _settings_service, queue_engine = _build_window(tmp_path)
    qtbot.addWidget(window)
    dv = window.download_view

    try:
        # 1) Single Media enqueue flow (with Unicode title & playlist_index strip check)
        single_info = MediaInfo(
            media_id="single_1",
            title="塵世を見守りて",
            url="https://www.youtube.com/watch?v=single_1",
            uploader="ArtistA",
            channel="ArtistA",
            duration=210,
            formats=[
                FormatSpec(
                    format_id="140",
                    ext="m4a",
                    acodec="mp4a.40.2",
                    bitrate=128.0,
                    stream_type="audio_only",
                )
            ],
        )
        single_pre = {"single_1": PrecheckResult(PrecheckState.NEW, "single_1", "Ready")}
        dv.single_format_panel.txt_output.setText(os.path.normpath("D:/DOWNLOAD"))
        dv._on_analysis_finished(single_info, single_pre)
        assert dv.stack.currentIndex() == 1
        assert dv.single_format_panel.chk_playlist_album.isHidden() is True
        assert dv.playlist_format_panel.chk_playlist_album.isHidden() is False
        preview_full = dv.single_format_panel.lbl_preview.toolTip()
        assert "1 - " not in preview_full
        assert preview_full.endswith(os.path.join("DOWNLOAD", "塵世を見守りて.m4a"))

        dv.btn_single_add_queue.click()
        assert len(queue_engine.jobs) == 1
        assert queue_engine.jobs[0].media_id == "single_1"
        assert window.pages.currentIndex() == 1  # navigated to Queue

        # 2) Playlist single-batch enqueue flow
        pl_items = [
            PlaylistItem(
                index=i, media_id=f"pl_{i}", title=f"Song {i}", url=f"https://example.com/{i}"
            )
            for i in range(1, 4)
        ]
        pl_info = MediaInfo(
            media_id="PL_1",
            title="Test Album",
            url="https://www.youtube.com/playlist?list=PL_1",
            is_playlist=True,
            playlist_info=PlaylistMetadata(
                playlist_id="PL_1",
                title="Test Album",
                uploader="Curator",
                total_items=3,
                available_items=3,
                unavailable_items=0,
                extractor_type="youtube:tab",
            ),
            playlist_items=pl_items,
        )
        pl_pre = {
            p.media_id: PrecheckResult(PrecheckState.NEW, p.media_id, "Ready") for p in pl_items
        }
        dv.txt_url.setText("https://www.youtube.com/playlist?list=PL_1&very_long_param=1234567890")
        dv._on_analysis_finished(pl_info, pl_pre)
        assert dv.stack.currentIndex() == 2
        assert dv.txt_url.cursorPosition() == 0
        assert dv.playlist_format_panel.isHidden() is True
        assert not dv.pl_options_bar.isHidden()
        assert "001 - Song 1.m4a" in dv.playlist_format_panel.lbl_preview.toolTip()
        assert dv.playlist_model.selected_count() == 3

        with patch.object(queue_engine, "enqueue_jobs", wraps=queue_engine.enqueue_jobs) as spy_enq:
            dv.btn_pl_add_queue.click()
            # Must be ONE single batch enqueue call!
            assert spy_enq.call_count == 1

        assert len(queue_engine.jobs) == 4  # 1 single + 3 playlist

        # 3) Quick Download flow (verifies v1 AttributeError crash is eliminated!)
        quick_info = MediaInfo(
            media_id="quick_1",
            title="Quick Track",
            url="https://www.youtube.com/watch?v=quick_1",
            uploader="QuickArtist",
            duration=150,
        )
        quick_pre = {"quick_1": PrecheckResult(PrecheckState.NEW, "quick_1", "Ready")}
        dv.txt_url.setText(quick_info.url)
        with patch.object(window._analyzer, "analyze") as spy_analyze:
            dv.trigger_quick_download()
            assert spy_analyze.call_count == 1
        assert dv._quick_download_pending is True

        dv._on_analysis_finished(quick_info, quick_pre)
        assert dv._quick_download_pending is False
        assert any(j.media_id == "quick_1" for j in queue_engine.jobs)
    finally:
        window.close()
        queue_engine.shutdown()


@pytest.mark.ui
@pytest.mark.integration
def test_startup_queue_badge_and_sidebar_collapse_button(qtbot: Any, tmp_path: Path) -> None:
    window, _settings_service, queue_engine = _build_window(tmp_path)
    qtbot.addWidget(window)
    try:
        # Collapse button geometry & crisp icon check
        btn = window.sidebar.collapse_button
        assert btn.size() == QSize(28, 28)
        assert btn.iconSize() == QSize(16, 16)
        assert not btn.icon().isNull()

        # Persist 2 queued items and simulate startup restore
        queue_engine._repository.add_many(
            [
                DownloadJob(
                    job_id="boot_1",
                    media_id="bm1",
                    source_url="https://example.com/1",
                    title="Boot 1",
                    status=DownloadStatus.QUEUED,
                ),
                DownloadJob(
                    job_id="boot_2",
                    media_id="bm2",
                    source_url="https://example.com/2",
                    title="Boot 2",
                    status=DownloadStatus.QUEUED,
                ),
            ]
        )
        restored = queue_engine.restore_persisted_queue()
        window.notify_restored_queue(restored)

        assert restored == 2
        assert window.sidebar.queue_badge.text() == "2"
        assert not window.sidebar.queue_badge.isHidden()

        # Badge stays visible in collapsed mode too
        window.sidebar.set_collapsed(True)
        assert window.sidebar.queue_badge.text() == "2"
        assert not window.sidebar.queue_badge.isHidden()
    finally:
        window.close()
        queue_engine.shutdown()
