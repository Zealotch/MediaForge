"""Headless pytest-qt tests for LibraryView (async cover art + drawer) and HistoryView."""

from __future__ import annotations

import io
import sys
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from mediaforge.application import DuplicateService, LibraryService, QueueEngine
from mediaforge.domain.models import DownloadJob, DownloadStatus, FileStatus, JobConfig, MediaType
from mediaforge.infrastructure.engine import (
    BinaryResolver,
    DownloadWorker,
    ThumbnailFetcher,
    WorkerOutcome,
)
from mediaforge.infrastructure.persistence import DatabaseManager, DownloadRepository
from mediaforge.infrastructure.storage import AppPaths, CacheStore, SettingsStore
from mediaforge.presentation.models import LibraryRoles
from mediaforge.presentation.theme import ThemeManager
from mediaforge.presentation.views import HistoryView, LibraryView


class _IdleWorker(DownloadWorker):
    def execute(self, job: Any, binaries: Any, **kwargs: Any) -> WorkerOutcome:
        return WorkerOutcome(status=DownloadStatus.PAUSED)


def _png_bytes() -> bytes:
    img = Image.new("RGB", (64, 36), color=(64, 128, 240))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.ui
@pytest.mark.integration
def test_library_view_async_cover_art_search_and_detail_drawer(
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
    repo = DownloadRepository(db)
    cache = CacheStore(paths)

    # Seed cached PNG thumbnail on disk for m1
    cache.thumbnail_path("m1", ".png").write_bytes(_png_bytes())

    present = tmp_path / "song1.m4a"
    present.write_bytes(b"audio")
    repo.add_many(
        [
            DownloadJob(
                job_id="l1",
                media_id="m1",
                source_url="https://ex/1",
                title="Ado Live",
                artist="Ado",
                album="Kyougen",
                status=DownloadStatus.COMPLETED,
                file_path=str(present),
                file_size=5000,
                file_status=FileStatus.UNKNOWN,
                config=JobConfig(media_type=MediaType.AUDIO, audio_format="m4a"),
            ),
            DownloadJob(
                job_id="l2",
                media_id="m2",
                source_url="https://ex/2",
                title="Missing Clip",
                status=DownloadStatus.COMPLETED,
                file_path=str(tmp_path / "missing.mp4"),
                file_size=9000,
                file_status=FileStatus.AVAILABLE,
                config=JobConfig(media_type=MediaType.VIDEO, video_container="mp4"),
            ),
        ]
    )

    lib_svc = LibraryService(repo, ThumbnailFetcher(cache))
    engine = QueueEngine(
        repo,
        settings,
        BinaryResolver(paths, settings),
        DuplicateService(repo),
        worker_factory=_IdleWorker,
    )
    view = LibraryView(lib_svc, engine, ThemeManager("dark"))
    qtbot.addWidget(view)

    try:
        with qtbot.waitSignal(lib_svc.library_loaded, timeout=3000):
            view.refresh()
        assert view.model.rowCount() == 2

        # Request thumbnail -> single-row dataChanged populates LRU QPixmap cache
        changed_rows: list[int] = []
        view.model.dataChanged.connect(lambda tl, _br, _r: changed_rows.append(tl.row()))
        with qtbot.waitSignal(lib_svc.thumbnail_ready, timeout=3000):
            _ = view.model.data(view.model.index(0, 0), int(LibraryRoles.THUMBNAIL))
        assert view.model.get_or_request_thumbnail("m1") is not None
        assert len(changed_rows) >= 1

        # Clicking card opens Detail Drawer with metadata
        view._on_card_clicked(view.model.index(0, 0))
        assert not view.drawer.isHidden()
        assert view.lbl_drawer_title.text() == "Ado Live"

        # Async file verification updates missing status
        with qtbot.waitSignal(lib_svc.files_verified, timeout=3000):
            view._verify_files()
        assert repo.get("l2").file_status == FileStatus.MISSING  # type: ignore[union-attr]
    finally:
        lib_svc.shutdown()
        engine.shutdown()


@pytest.mark.ui
@pytest.mark.integration
def test_history_view_filter_and_pagination(qtbot: Any, tmp_path: Path) -> None:
    app_dir = tmp_path / "app"
    (app_dir / "data").mkdir(parents=True)
    paths = AppPaths.resolve(app_dir=app_dir, portable_override=True)
    settings = SettingsStore(paths)
    settings.set("paths", "ytdlp", sys.executable)
    db = DatabaseManager(paths.db_path)
    db.initialize()
    repo = DownloadRepository(db)

    repo.add_many(
        [
            DownloadJob(
                job_id=f"h{i}",
                media_id=f"mh{i}",
                source_url=f"https://ex/{i}",
                title=f"Hist Item {i}",
                status=DownloadStatus.FAILED if i == 1 else DownloadStatus.COMPLETED,
                config=JobConfig(),
            )
            for i in range(1, 56)
        ]
    )

    lib_svc = LibraryService(repo, ThumbnailFetcher(CacheStore(paths)))
    engine = QueueEngine(
        repo,
        settings,
        BinaryResolver(paths, settings),
        DuplicateService(repo),
        worker_factory=_IdleWorker,
    )
    view = HistoryView(lib_svc, engine, ThemeManager("dark"))
    qtbot.addWidget(view)

    try:
        with qtbot.waitSignal(lib_svc.history_loaded, timeout=3000):
            view.refresh()
        assert view.model.rowCount() == 50
        assert not view.btn_load_more.isHidden()

        # Load next page (remaining 5 items)
        with qtbot.waitSignal(lib_svc.history_loaded, timeout=3000):
            view.load_more()
        assert view.model.rowCount() == 55
        assert view.btn_load_more.isHidden()

        # Filter Failed
        with qtbot.waitSignal(lib_svc.history_loaded, timeout=3000):
            view.cmb_status.setCurrentText("Failed")
        assert view.model.rowCount() == 1
    finally:
        lib_svc.shutdown()
        engine.shutdown()
