"""Tests for v2.2 power features: SQLite pragmas, Smart Auto-Paste, clip validation, batch URLs."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from mediaforge.app import build_application_context
from mediaforge.application.job_factory import FormatSelection, JobFactory
from mediaforge.domain.models import MediaType
from mediaforge.infrastructure.persistence import DatabaseManager
from mediaforge.infrastructure.storage import AppPaths
from mediaforge.presentation.widgets.batch_urls_dialog import BatchUrlsDialog


def test_sqlite_wal_pragmas_and_optimize(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "app.db")
    db.initialize()
    with db.read_connection() as conn:
        sync_val = int(conn.execute("PRAGMA synchronous;").fetchone()[0])
        temp_store = int(conn.execute("PRAGMA temp_store;").fetchone()[0])
        cache_size = int(conn.execute("PRAGMA cache_size;").fetchone()[0])
    assert sync_val == 1  # NORMAL
    assert temp_store == 2  # MEMORY
    assert cache_size == -16000
    db.optimize()


@pytest.mark.ui
def test_smart_auto_paste_and_clip_options_ui(
    qtbot: object,
    tmp_path: Path,
) -> None:
    del qtbot
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    paths = AppPaths(
        app_dir=tmp_path,
        data_dir=tmp_path / "data",
        bin_dir=tmp_path / "bin",
        logs_dir=tmp_path / "data" / "logs",
        cache_dir=tmp_path / "data" / "cache",
        thumbnails_dir=tmp_path / "data" / "cache" / "thumbnails",
        default_downloads_dir=tmp_path / "downloads",
        is_portable=True,
    )
    ctx = build_application_context(paths=paths, app=app, enable_console_log=False)
    try:
        dv = ctx.window.download_view
        assert dv.apply_auto_pasted_url("https://www.youtube.com/watch?v=abc12345") is True
        assert dv.txt_url.text() == "https://www.youtube.com/watch?v=abc12345"
        # Same URL does not re-trigger
        assert dv.apply_auto_pasted_url("https://www.youtube.com/watch?v=abc12345") is False
        # New URL replaces unchanged auto-pasted URL
        assert dv.apply_auto_pasted_url("https://music.youtube.com/watch?v=xyz98765") is True
        assert dv.txt_url.text() == "https://music.youtube.com/watch?v=xyz98765"
        # User-edited URL is NOT overwritten
        dv.txt_url.setText("https://custom.example.com/my-link")
        assert dv.apply_auto_pasted_url("https://www.youtube.com/watch?v=new11111") is False
        assert dv.txt_url.text() == "https://custom.example.com/my-link"

        # FormatPanel clip validation & options propagation
        fp = dv.single_format_panel
        fp.txt_clip_start.setText("01:30")
        fp.txt_clip_end.setText("00:45")
        ok, err = fp.validate_clip_inputs()
        assert not ok
        assert "End time" in err

        fp.txt_clip_start.setText("00:10")
        fp.txt_clip_end.setText("00:45")
        fp.chk_sponsorblock.setChecked(True)
        fp.chk_chapters.setChecked(True)
        fp.chk_subtitles.setChecked(True)
        ok2, err2 = fp.validate_clip_inputs()
        assert ok2
        assert err2 == ""
        sel = fp.current_selection()
        assert sel.clip_start == "00:10"
        assert sel.clip_end == "00:45"
        assert sel.sponsorblock_remove is True
        assert sel.embed_chapters is True
        assert sel.download_subtitles is True

        # BatchUrlsDialog + JobFactory.from_batch_urls
        dlg = BatchUrlsDialog(
            ["Music M4A", "Video 1080p"],
            default_profile="Music M4A",
            initial_text=(
                "https://www.youtube.com/watch?v=vid111\n"
                "not-a-url\n"
                "https://youtu.be/vid222\n"
                "https://www.youtube.com/watch?v=vid111\n"
            ),
        )
        assert dlg.btn_add_queue.isEnabled()
        dlg._accept_with(start_now=True)
        assert dlg.urls == [
            "https://www.youtube.com/watch?v=vid111",
            "https://youtu.be/vid222",
        ]
        jobs = JobFactory.from_batch_urls(
            dlg.urls,
            FormatSelection(media_type=MediaType.AUDIO, audio_format="m4a"),
            profile=ctx.settings_service.get_profile("Music M4A"),
            settings=ctx.settings_service,
        )
        assert [j.media_id for j in jobs] == ["vid111", "vid222"]
    finally:
        ctx.shutdown()
