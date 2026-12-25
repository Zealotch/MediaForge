"""Headless pytest-qt tests for SettingsView and ProfileEditorDialog."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt

from mediaforge.application import DiagnosticsService, SettingsService, UpdateCheckResult
from mediaforge.domain.models import DownloadProfile, MediaType
from mediaforge.infrastructure.engine import BinaryResolver
from mediaforge.infrastructure.persistence import DatabaseManager
from mediaforge.infrastructure.storage import AppPaths, CacheStore, ProfileStore, SettingsStore
from mediaforge.presentation.theme import ThemeManager
from mediaforge.presentation.views import SettingsView
from mediaforge.presentation.widgets import ProfileEditorDialog


@pytest.mark.ui
@pytest.mark.integration
def test_settings_view_theme_concurrency_diagnostics_and_logs(
    qtbot: Any,
    tmp_path: Path,
) -> None:
    app_dir = tmp_path / "app"
    (app_dir / "data").mkdir(parents=True)
    paths = AppPaths.resolve(app_dir=app_dir, portable_override=True)
    settings_store = SettingsStore(paths)
    settings_store.set("paths", "ytdlp", sys.executable)
    settings_store.set("paths", "ffmpeg", sys.executable)
    profile_store = ProfileStore(paths)
    cache_store = CacheStore(paths)
    settings_svc = SettingsService(paths, settings_store, profile_store, cache_store)

    db = DatabaseManager(paths.db_path)
    db.initialize()
    diag_svc = DiagnosticsService(
        paths,
        settings_store,
        db,
        BinaryResolver(paths, settings_store),
        cache_store,
    )
    tm = ThemeManager("dark")
    view = SettingsView(settings_svc, diag_svc, tm)
    qtbot.addWidget(view)

    try:
        # Instant theme toggle persists cleanly
        light_idx = view.cmb_theme.findData("light")
        view.cmb_theme.setCurrentIndex(light_idx)
        assert tm.theme_name == "light"
        assert settings_svc.get_theme_name() == "light"

        # Save concurrency & auto-resume cleanly (no corrupted text)
        view.spin_concurrency.setValue(3)
        view.chk_auto_resume.setChecked(True)
        view.btn_save_general.click()
        assert settings_svc.get_setting("general", "max_concurrency") == 3
        assert settings_svc.get_setting("general", "auto_resume_on_startup") is True

        # Async diagnostics populates report
        with qtbot.waitSignal(diag_svc.diagnostics_ready, timeout=5000):
            view.run_diagnostics()
        assert "yt-dlp" in view.lbl_diag_output.text()
        assert "sqlite" in view.lbl_diag_output.text()

        # Sub-nav never shows horizontal scrollbar & built-in Delete is disabled
        assert view.nav_list.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        view.list_profiles.setCurrentRow(0)
        assert view.btn_prof_del.isEnabled() is False

        # Up-to-date yt-dlp check demotes/disables Update button
        view._on_update_check_finished(
            UpdateCheckResult(
                current_version="2026.12.12",
                latest_version="2026.12.12",
                update_available=False,
            )
        )
        assert view.btn_update_ytdlp.isEnabled() is False

        # Bounded logs viewer
        (paths.logs_dir / "app.log").write_text(
            "2026-12-25 10:00:00 - mediaforge - INFO - boot ok\n"
            "2026-12-25 10:00:01 - mediaforge - ERROR - test err\n",
            encoding="utf-8",
        )
        view.cmb_log_level.setCurrentText("ERROR")
        assert "test err" in view.txt_logs.toPlainText()
        assert "boot ok" not in view.txt_logs.toPlainText()
    finally:
        diag_svc.shutdown()


@pytest.mark.ui
def test_profile_editor_dialog_builtin_vs_custom_save(qtbot: Any) -> None:
    builtin = DownloadProfile(name="Music M4A", is_builtin=True, media_type=MediaType.AUDIO)
    dlg = ProfileEditorDialog(builtin, existing_names={"Music M4A"})
    qtbot.addWidget(dlg)

    # Built-in Save button must be disabled; Save As Copy creates custom copy
    assert dlg.btn_save.isEnabled() is False
    assert dlg.btn_save_copy.isEnabled() is True

    dlg._save_as_copy()
    assert dlg.result_profile.is_builtin is False
    assert dlg.result_profile.name == "Music M4A (Custom)"
