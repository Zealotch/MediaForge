"""Headless pytest-qt tests for Queue model, delegate, ErrorDetailDialog, and QueueView."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QPointF, QRect, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QStyleOptionViewItem

from mediaforge.application import DuplicateService, LibraryService, QueueEngine
from mediaforge.domain.models import (
    DownloadJob,
    DownloadProgress,
    DownloadStatus,
    ErrorCategory,
    JobConfig,
)
from mediaforge.infrastructure.engine import (
    BinaryResolver,
    DownloadWorker,
    ThumbnailFetcher,
    WorkerOutcome,
)
from mediaforge.infrastructure.persistence import DatabaseManager, DownloadRepository
from mediaforge.infrastructure.storage import AppPaths, CacheStore, SettingsStore
from mediaforge.presentation.delegates import QueueItemDelegate
from mediaforge.presentation.theme import DARK_TOKENS, ThemeManager
from mediaforge.presentation.views import QueueView
from mediaforge.presentation.widgets import ErrorDetailDialog


class _IdleWorker(DownloadWorker):
    def execute(self, job: Any, binaries: Any, **kwargs: Any) -> WorkerOutcome:
        return WorkerOutcome(status=DownloadStatus.PAUSED)


def _setup_queue_view(tmp_path: Path) -> tuple[QueueView, QueueEngine, LibraryService]:
    app_dir = tmp_path / "app"
    (app_dir / "data").mkdir(parents=True)
    paths = AppPaths.resolve(app_dir=app_dir, portable_override=True)
    settings = SettingsStore(paths)
    settings.set("paths", "ytdlp", sys.executable)
    db = DatabaseManager(paths.db_path)
    db.initialize()
    repo = DownloadRepository(db)
    engine = QueueEngine(
        repo,
        settings,
        BinaryResolver(paths, settings),
        DuplicateService(repo),
        worker_factory=_IdleWorker,
    )
    lib = LibraryService(repo, ThumbnailFetcher(CacheStore(paths)))
    view = QueueView(engine, lib, ThemeManager("dark"))
    return view, engine, lib


@pytest.mark.ui
@pytest.mark.integration
def test_queue_model_single_row_progress_and_delegate_hit_testing(
    qtbot: Any,
    tmp_path: Path,
) -> None:
    view, engine, lib = _setup_queue_view(tmp_path)
    qtbot.addWidget(view)
    try:
        engine.enqueue_jobs(
            [
                DownloadJob(job_id="q1", media_id="m1", source_url="https://ex/1", title="One"),
                DownloadJob(job_id="q2", media_id="m2", source_url="https://ex/2", title="Two"),
            ]
        )
        assert view.model.rowCount() == 2
        assert view.stack.currentIndex() == 1
        assert view.global_progress.isTextVisible() is False

        # Progress ticks MUST emit targeted single-row dataChanged — NEVER modelReset!
        reset_count = 0
        changed_rows: list[int] = []

        def _on_reset() -> None:
            nonlocal reset_count
            reset_count += 1

        view.model.modelReset.connect(_on_reset)
        view.model.dataChanged.connect(lambda tl, _br, _roles: changed_rows.append(tl.row()))

        engine.job_progress_updated.emit("q1", DownloadProgress(percent=42.5, speed_bps=1200.0))
        assert reset_count == 0
        assert changed_rows == [0]

        # Retry countdown updates single row cleanly
        engine.retry_scheduled.emit("q2", 1, 3, 12.0)
        assert reset_count == 0
        assert changed_rows[-1] == 1

        # Deterministic delegate hit-testing on action_rects
        job1 = engine.get_job("q1")
        assert job1 is not None
        option = QStyleOptionViewItem()
        option.rect = QRect(0, 0, 640, 92)
        rects = QueueItemDelegate.action_rects(option, job1)
        assert QueueItemDelegate.actions_for_job(job1) == ["start", "pause", "remove"]
        assert set(rects.keys()) == {"start", "pause", "remove"}
        assert rects["start"].left() < rects["pause"].left() < rects["remove"].left()
        assert "cancel" not in rects

        # Active & Paused jobs expose distinct non-redundant actions
        dl_job = DownloadJob(
            job_id="d1",
            media_id="md1",
            source_url="https://ex/d1",
            title="Running",
            status=DownloadStatus.DOWNLOADING,
        )
        paused_job = DownloadJob(
            job_id="p1",
            media_id="mp1",
            source_url="https://ex/p1",
            title="Paused",
            status=DownloadStatus.PAUSED,
        )
        retrying_job = DownloadJob(
            job_id="rt1",
            media_id="mrt1",
            source_url="https://ex/rt1",
            title="Retrying Track",
            status=DownloadStatus.RETRYING,
            error_message="HTTP 403 Forbidden",
        )
        assert QueueItemDelegate.actions_for_job(dl_job) == ["pause", "cancel"]
        assert QueueItemDelegate.actions_for_job(paused_job) == ["resume", "cancel"]
        assert QueueItemDelegate.actions_for_job(retrying_job) == [
            "error",
            "pause",
            "cancel",
            "remove",
        ]
        assert QueueItemDelegate._stats_text(retrying_job, (2, 3, 12.0)) == (
            "Retrying in 12s · HTTP 403 Forbidden"
        )

        clicked_actions: list[tuple[str, str]] = []
        delegate = QueueItemDelegate(DARK_TOKENS)
        delegate.action_triggered.connect(lambda jid, act: clicked_actions.append((jid, act)))

        start_center = rects["start"].center()
        ev_start = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(start_center),
            QPointF(start_center),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        idx = view.model.index(0, 0)
        assert delegate.editorEvent(ev_start, view.model, option, idx) is True

        pause_center = rects["pause"].center()
        ev = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(pause_center),
            QPointF(pause_center),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        assert delegate.editorEvent(ev, view.model, option, idx) is True
        assert clicked_actions == [("q1", "start"), ("q1", "pause")]

        # Circuit breaker banner visibility & reset
        engine.circuit_breaker_changed.emit(True, 45.0)
        assert not view.circuit_banner.isHidden()
        assert "45s" in view.lbl_circuit.text()
        engine.circuit_breaker_changed.emit(False, 0.0)
        assert view.circuit_banner.isHidden()
    finally:
        lib.shutdown()
        engine.shutdown()


@pytest.mark.ui
def test_error_detail_dialog_displays_and_copies_log(qtbot: Any) -> None:
    failed_job = DownloadJob(
        job_id="err1",
        media_id="me1",
        source_url="https://ex/err",
        title="Broken Track",
        config=JobConfig(),
        status=DownloadStatus.FAILED,
        error_category=ErrorCategory.TRANSIENT,
        error_message="HTTP 403 Forbidden",
        error_detail="ERROR: HTTP Error 403: Forbidden",
        attempt_count=3,
        total_attempts=5,
    )
    dlg = ErrorDetailDialog(failed_job)
    qtbot.addWidget(dlg)

    copied_msgs: list[str] = []
    dlg.copied.connect(copied_msgs.append)
    assert "HTTP Error 403" in dlg.txt_log.toPlainText()
    dlg.btn_copy.click()
    assert len(copied_msgs) == 1
