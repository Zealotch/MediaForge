"""Bootstrap test assembling the complete MediaForge v2 composition root in isolation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from mediaforge.app import build_application_context
from mediaforge.domain.models import DownloadJob, DownloadStatus, JobConfig
from mediaforge.infrastructure.persistence import DatabaseManager, DownloadRepository
from mediaforge.infrastructure.storage import AppPaths


@pytest.mark.ui
@pytest.mark.integration
def test_build_application_context_isolated_startup_recovery_and_shutdown(
    qtbot: Any,
    tmp_path: Path,
) -> None:
    app_dir = tmp_path / "isolated_app"
    (app_dir / "data").mkdir(parents=True)
    paths = AppPaths.resolve(app_dir=app_dir, portable_override=True)

    # Pre-seed an interrupted job in isolated DB (never touches real data/app.db!)
    seed_db = DatabaseManager(paths.db_path)
    assert seed_db.initialize() == 4
    seed_repo = DownloadRepository(seed_db)
    seed_repo.add(
        DownloadJob(
            job_id="interrupted-1",
            media_id="mid_1",
            source_url="https://www.youtube.com/watch?v=mid_1",
            title="Interrupted Track",
            status=DownloadStatus.DOWNLOADING,
            config=JobConfig(),
        )
    )

    ctx = build_application_context(paths=paths, enable_console_log=False)
    qtbot.addWidget(ctx.window)
    try:
        # PySide6 6.11+ requires weakref support on ApplicationContext for bound-method signals
        from PySide6.QtWidgets import QApplication

        qapp = QApplication.instance()
        assert qapp is not None
        qapp.aboutToQuit.connect(ctx.shutdown)
        qapp.aboutToQuit.disconnect(ctx.shutdown)

        # All 5 real views mounted
        assert ctx.window.pages.count() == 5

        # Startup recovery restores interrupted job without auto-starting (default False)
        restored = ctx.restore_on_startup()
        assert restored == 1
        assert ctx.queue_engine.is_running is False
        assert not ctx.window.recovery_banner.isHidden()

        job = ctx.queue_engine.get_job("interrupted-1")
        assert job is not None
        assert job.status == DownloadStatus.QUEUED
    finally:
        ctx.shutdown()
