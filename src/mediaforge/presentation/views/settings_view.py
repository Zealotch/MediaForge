"""Full-page Settings view with sub-nav, live theme, profiles, diagnostics, and logs."""

from __future__ import annotations

import copy
import os
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from mediaforge import __version__
from mediaforge.application.bridge_service import BridgeService
from mediaforge.application.diagnostics_service import (
    DiagnosticsReport,
    DiagnosticsService,
    UpdateCheckResult,
)
from mediaforge.application.settings_service import SettingsService
from mediaforge.domain.models import StorageMode
from mediaforge.domain.naming import TemplateEngine
from mediaforge.presentation.theme.theme_manager import ThemeManager
from mediaforge.presentation.widgets.common import StatusPill, repolish
from mediaforge.presentation.widgets.profile_editor_dialog import ProfileEditorDialog

_SECTIONS = (
    "General",
    "Storage & Naming",
    "Profiles",
    "Reliability",
    "Browser Companion",
    "Dependencies & Diagnostics",
    "Logs",
    "About",
)


class SettingsView(QWidget):
    """Modern full-page settings workspace replacing v1's cramped 10-tab modal."""

    toast_requested = Signal(str, str)

    def __init__(
        self,
        settings_service: SettingsService,
        diagnostics_service: DiagnosticsService,
        theme_manager: ThemeManager,
        bridge_service: BridgeService | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings_service
        self._diagnostics = diagnostics_service
        self._theme = theme_manager
        self._bridge = bridge_service
        self._loading = False
        self._latest_update_check: UpdateCheckResult | None = None

        self._build_ui()
        self._wire_signals()
        self.load_from_settings()

    def _build_ui(self) -> None:
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("surface", "canvas")

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        lbl_title = QLabel("Settings", self)
        lbl_title.setProperty("role", "title")
        root.addWidget(lbl_title)

        body = QHBoxLayout()
        body.setSpacing(16)

        # Left sub-nav
        self.nav_list = QListWidget(self)
        self.nav_list.setProperty("role", "settings_nav")
        self.nav_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav_list.setFixedWidth(220)
        self.nav_list.addItems(list(_SECTIONS))
        self.nav_list.setCurrentRow(0)
        body.addWidget(self.nav_list)

        # Right content stack
        self.stack = QStackedWidget(self)
        self.stack.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.stack.setProperty("surface", "canvas")
        self.stack.addWidget(self._wrap_scroll(self._build_general_page()))
        self.stack.addWidget(self._wrap_scroll(self._build_storage_page()))
        self.stack.addWidget(self._wrap_scroll(self._build_profiles_page()))
        self.stack.addWidget(self._wrap_scroll(self._build_reliability_page()))
        self.stack.addWidget(self._wrap_scroll(self._build_bridge_page()))
        self.stack.addWidget(self._wrap_scroll(self._build_diagnostics_page()))
        self.stack.addWidget(self._build_logs_page())
        self.stack.addWidget(self._wrap_scroll(self._build_about_page()))
        body.addWidget(self.stack, stretch=1)

        root.addLayout(body, stretch=1)

    @staticmethod
    def _wrap_scroll(widget: QWidget) -> QScrollArea:
        widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        widget.setProperty("surface", "canvas")
        area = QScrollArea()
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        area.setProperty("surface", "canvas")
        area.setWidgetResizable(True)
        area.setWidget(widget)
        return area

    @staticmethod
    def _right_aligned_footer(btn: QPushButton) -> QHBoxLayout:
        btn.setMinimumWidth(150)
        btn.setFixedHeight(36)
        row = QHBoxLayout()
        row.setContentsMargins(0, 6, 0, 0)
        row.addStretch()
        row.addWidget(btn)
        return row

    def _make_card(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame(self)
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        card.setProperty("surface", "card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)
        lbl = QLabel(title, card)
        lbl.setProperty("role", "section")
        lay.addWidget(lbl)
        return card, lay

    # --- Page 1: General ---
    def _build_general_page(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(14)

        card, c_lay = self._make_card("General Preferences")
        form = QFormLayout()
        form.setSpacing(10)

        self.cmb_theme = QComboBox(card)
        self.cmb_theme.addItem("Dark", "dark")
        self.cmb_theme.addItem("Light", "light")
        self.cmb_theme.currentIndexChanged.connect(self._on_theme_changed)
        form.addRow("Appearance:", self.cmb_theme)

        self.spin_concurrency = QSpinBox(card)
        self.spin_concurrency.setRange(1, 4)
        form.addRow("Max Concurrent Downloads:", self.spin_concurrency)

        self.cmb_quick_profile = QComboBox(card)
        form.addRow("Default Quick Profile:", self.cmb_quick_profile)

        dl_row = QHBoxLayout()
        self.txt_dl_folder = QLineEdit(card)
        btn_browse_dl = QPushButton("Browse...", card)
        btn_browse_dl.clicked.connect(self._browse_download_folder)
        dl_row.addWidget(self.txt_dl_folder, stretch=1)
        dl_row.addWidget(btn_browse_dl)
        form.addRow("Default Download Folder:", dl_row)

        self.chk_clipboard = QCheckBox("Detect supported media URLs in clipboard", card)
        self.chk_auto_paste = QCheckBox("Auto-analyze when clicking Paste or dropping links", card)
        self.chk_auto_resume = QCheckBox("Auto-resume unfinished queue items on startup", card)
        self.chk_check_updates = QCheckBox(
            "Check for yt-dlp updates automatically on startup (once every 24h)", card
        )
        form.addRow("", self.chk_clipboard)
        form.addRow("", self.chk_auto_paste)
        form.addRow("", self.chk_auto_resume)
        form.addRow("", self.chk_check_updates)

        c_lay.addLayout(form)
        self.btn_save_general = QPushButton("Save General Settings", card)
        self.btn_save_general.setProperty("variant", "primary")
        self.btn_save_general.clicked.connect(self._save_general)
        c_lay.addLayout(self._right_aligned_footer(self.btn_save_general))
        lay.addWidget(card)
        lay.addStretch()
        return page

    # --- Page 2: Storage & Naming ---
    def _build_storage_page(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(14)

        card, c_lay = self._make_card("Storage & Naming Templates")
        form = QFormLayout()
        form.setSpacing(10)

        self.cmb_storage_mode = QComboBox(card)
        self.cmb_storage_mode.addItems(
            [StorageMode.SINGLE_FOLDER.value, StorageMode.ORGANIZE_AUTO.value]
        )
        self.cmb_storage_mode.currentTextChanged.connect(self._update_storage_preview)
        form.addRow("Default Storage Mode:", self.cmb_storage_mode)

        self.txt_folder_tmpl = QLineEdit(card)
        self.txt_folder_tmpl.textChanged.connect(self._update_storage_preview)
        form.addRow("Folder Template:", self.txt_folder_tmpl)

        self.txt_filename_tmpl = QLineEdit(card)
        self.txt_filename_tmpl.textChanged.connect(self._update_storage_preview)
        form.addRow("Filename Template:", self.txt_filename_tmpl)

        self.chk_pl_album = QCheckBox("Use playlist name as Album tag by default", card)
        form.addRow("", self.chk_pl_album)

        self.lbl_storage_preview = QLabel("", card)
        self.lbl_storage_preview.setProperty("role", "mono")
        self.lbl_storage_preview.setWordWrap(True)
        form.addRow("Preview:", self.lbl_storage_preview)

        c_lay.addLayout(form)
        self.btn_save_storage = QPushButton("Save Storage Settings", card)
        self.btn_save_storage.setProperty("variant", "primary")
        self.btn_save_storage.clicked.connect(self._save_storage)
        c_lay.addLayout(self._right_aligned_footer(self.btn_save_storage))
        lay.addWidget(card)
        lay.addStretch()
        return page

    # --- Page 3: Profiles ---
    def _build_profiles_page(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(14)

        card, c_lay = self._make_card("Download Profiles")
        self.list_profiles = QListWidget(card)
        self.list_profiles.setMinimumHeight(200)
        self.list_profiles.currentRowChanged.connect(self._on_profile_row_changed)
        c_lay.addWidget(self.list_profiles)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_prof_new = QPushButton("New", card)
        self.btn_prof_new.setProperty("variant", "primary")
        self.btn_prof_edit = QPushButton("Edit", card)
        self.btn_prof_dup = QPushButton("Duplicate", card)
        self.btn_prof_del = QPushButton("Delete", card)
        self.btn_prof_del.setProperty("variant", "danger")
        self.btn_prof_reset = QPushButton("Reset Defaults", card)
        self.btn_prof_reset.setProperty("variant", "ghost")

        self.btn_prof_new.clicked.connect(self._new_profile)
        self.btn_prof_edit.clicked.connect(self._edit_profile)
        self.btn_prof_dup.clicked.connect(self._duplicate_profile)
        self.btn_prof_del.clicked.connect(self._delete_profile)
        self.btn_prof_reset.clicked.connect(self._reset_profiles)

        for b in (
            self.btn_prof_new,
            self.btn_prof_edit,
            self.btn_prof_dup,
            self.btn_prof_del,
            self.btn_prof_reset,
        ):
            btn_row.addWidget(b)
        btn_row.addStretch()
        c_lay.addLayout(btn_row)
        lay.addWidget(card)
        lay.addStretch()
        return page

    # --- Page 4: Reliability ---
    def _build_reliability_page(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(14)

        card, c_lay = self._make_card("Reliability, Retries & Circuit Breaker")
        form = QFormLayout()
        form.setSpacing(10)

        self.chk_auto_retry = QCheckBox("Enable Automatic Retries for Transient Errors", card)
        self.spin_max_retries = QSpinBox(card)
        self.spin_max_retries.setRange(0, 10)

        self.cmb_403 = QComboBox(card)
        self.cmb_403.addItems(["Auto", "None"])
        self.cmb_429 = QComboBox(card)
        self.cmb_429.addItems(["Auto", "None"])

        self.chk_cb = QCheckBox("Enable Circuit Breaker (anti-rate-limit pause)", card)
        self.spin_cb_threshold = QSpinBox(card)
        self.spin_cb_threshold.setRange(1, 20)
        self.spin_cb_pause = QSpinBox(card)
        self.spin_cb_pause.setRange(10, 3600)
        self.spin_cb_pause.setSuffix(" s")

        form.addRow("", self.chk_auto_retry)
        form.addRow("Max Retries:", self.spin_max_retries)
        form.addRow("HTTP 403 Backoff:", self.cmb_403)
        form.addRow("HTTP 429 Backoff:", self.cmb_429)
        form.addRow("", self.chk_cb)
        form.addRow("Circuit Breaker Threshold:", self.spin_cb_threshold)
        form.addRow("Pause Duration:", self.spin_cb_pause)

        c_lay.addLayout(form)
        self.btn_save_reliability = QPushButton("Save Reliability Settings", card)
        self.btn_save_reliability.setProperty("variant", "primary")
        self.btn_save_reliability.clicked.connect(self._save_reliability)
        c_lay.addLayout(self._right_aligned_footer(self.btn_save_reliability))
        lay.addWidget(card)
        lay.addStretch()
        return page

    # --- Page 5: Dependencies & Diagnostics ---
    def _build_diagnostics_page(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(14)

        paths_card, p_lay = self._make_card("External Binary Overrides")
        form = QFormLayout()
        form.setSpacing(10)

        yt_row = QHBoxLayout()
        self.txt_ytdlp = QLineEdit(paths_card)
        self.txt_ytdlp.setPlaceholderText("Auto-detect bundled bin/yt-dlp or PATH")
        btn_yt = QPushButton("Browse...", paths_card)
        btn_yt.clicked.connect(lambda: self._browse_exe(self.txt_ytdlp))
        yt_row.addWidget(self.txt_ytdlp, stretch=1)
        yt_row.addWidget(btn_yt)
        form.addRow("yt-dlp Path:", yt_row)

        ff_row = QHBoxLayout()
        self.txt_ffmpeg = QLineEdit(paths_card)
        self.txt_ffmpeg.setPlaceholderText("Auto-detect bundled bin/ffmpeg or PATH")
        btn_ff = QPushButton("Browse...", paths_card)
        btn_ff.clicked.connect(lambda: self._browse_exe(self.txt_ffmpeg))
        ff_row.addWidget(self.txt_ffmpeg, stretch=1)
        ff_row.addWidget(btn_ff)
        form.addRow("FFmpeg Path:", ff_row)

        p_lay.addLayout(form)
        self.btn_save_paths = QPushButton("Save Paths", paths_card)
        self.btn_save_paths.setProperty("variant", "primary")
        self.btn_save_paths.clicked.connect(self._save_paths)
        p_lay.addLayout(self._right_aligned_footer(self.btn_save_paths))
        lay.addWidget(paths_card)

        diag_card, d_lay = self._make_card("Health Diagnostics & Updates")

        # yt-dlp Update Row
        upd_row = QHBoxLayout()
        upd_row.setSpacing(10)
        lbl_upd = QLabel("yt-dlp Engine:", diag_card)
        lbl_upd.setProperty("role", "subtitle")
        self.pill_ytdlp_update = StatusPill("Not checked", variant="neutral", parent=diag_card)
        self.btn_check_updates = QPushButton("Check for Updates", diag_card)
        self.btn_check_updates.setProperty("variant", "secondary")
        self.btn_check_updates.clicked.connect(self.check_ytdlp_updates)

        self.btn_update_ytdlp = QPushButton("Update yt-dlp", diag_card)
        self.btn_update_ytdlp.setProperty("variant", "primary")
        self.btn_update_ytdlp.clicked.connect(self.update_ytdlp)

        upd_row.addWidget(lbl_upd)
        upd_row.addWidget(self.pill_ytdlp_update)
        upd_row.addStretch()
        upd_row.addWidget(self.btn_check_updates)
        upd_row.addWidget(self.btn_update_ytdlp)
        d_lay.addLayout(upd_row)

        self.progress_ytdlp_update = QProgressBar(diag_card)
        self.progress_ytdlp_update.setRange(0, 100)
        self.progress_ytdlp_update.setValue(0)
        self.progress_ytdlp_update.setTextVisible(False)
        self.progress_ytdlp_update.hide()
        d_lay.addWidget(self.progress_ytdlp_update)

        self.lbl_update_status = QLabel("", diag_card)
        self.lbl_update_status.setProperty("role", "subtitle")
        self.lbl_update_status.setWordWrap(True)
        self.lbl_update_status.hide()
        d_lay.addWidget(self.lbl_update_status)

        btn_row = QHBoxLayout()
        self.btn_run_diag = QPushButton("Run Diagnostics", diag_card)
        self.btn_run_diag.setProperty("variant", "secondary")
        self.btn_run_diag.clicked.connect(self.run_diagnostics)

        self.btn_backup_db = QPushButton("Backup Database...", diag_card)
        self.btn_backup_db.setProperty("variant", "secondary")
        self.btn_backup_db.clicked.connect(self._backup_database)

        self.btn_clear_cache = QPushButton("Clear Thumbnail Cache", diag_card)
        self.btn_clear_cache.setProperty("variant", "subtle_danger")
        self.btn_clear_cache.clicked.connect(self._diagnostics.clear_thumbnail_cache_async)

        btn_row.addWidget(self.btn_run_diag)
        btn_row.addWidget(self.btn_backup_db)
        btn_row.addWidget(self.btn_clear_cache)
        btn_row.addStretch()
        d_lay.addLayout(btn_row)

        self.lbl_diag_output = QLabel(
            "Click 'Run Diagnostics' to inspect binaries, SQLite, and disk.", diag_card
        )
        self.lbl_diag_output.setWordWrap(True)
        self.lbl_diag_output.setProperty("role", "mono")
        d_lay.addWidget(self.lbl_diag_output)
        lay.addWidget(diag_card)
        lay.addStretch()
        return page

    # --- Page 6: Logs ---
    def _build_logs_page(self) -> QWidget:
        page = QWidget(self)
        page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        page.setProperty("surface", "canvas")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        controls = QHBoxLayout()
        self.cmb_log_level = QComboBox(page)
        self.cmb_log_level.addItems(["ALL", "INFO", "WARNING", "ERROR"])
        self.cmb_log_level.currentTextChanged.connect(lambda _lvl: self.refresh_logs())

        self.btn_log_refresh = QPushButton("Refresh", page)
        self.btn_log_refresh.clicked.connect(self.refresh_logs)

        self.btn_log_copy = QPushButton("Copy", page)
        self.btn_log_copy.clicked.connect(self._copy_logs)

        self.btn_log_clear = QPushButton("Clear Logs", page)
        self.btn_log_clear.setProperty("variant", "danger")
        self.btn_log_clear.clicked.connect(self._clear_logs)

        controls.addWidget(self.cmb_log_level)
        controls.addWidget(self.btn_log_refresh)
        controls.addWidget(self.btn_log_copy)
        controls.addStretch()
        controls.addWidget(self.btn_log_clear)
        lay.addLayout(controls)

        self.txt_logs = QPlainTextEdit(page)
        self.txt_logs.setReadOnly(True)
        lay.addWidget(self.txt_logs, stretch=1)
        return page

    # --- Page 5: Browser Companion ---
    def _build_bridge_page(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(14)

        card, c_lay = self._make_card("Browser Companion & System Tray")

        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        status_lbl = QLabel("Bridge Status:", card)
        status_lbl.setProperty("role", "subtitle")
        self.pill_bridge_status = StatusPill("Stopped", variant="muted", parent=card)
        status_row.addWidget(status_lbl)
        status_row.addWidget(self.pill_bridge_status)
        status_row.addStretch()
        c_lay.addLayout(status_row)

        form = QFormLayout()
        form.setSpacing(10)

        self.chk_bridge_enabled = QCheckBox(
            "Enable Local Browser Bridge (127.0.0.1 loopback only)", card
        )
        self.chk_bridge_enabled.toggled.connect(self._on_bridge_enabled_toggled)
        form.addRow("", self.chk_bridge_enabled)

        self.chk_minimize_to_tray = QCheckBox(
            "Minimize to System Tray when closing the window", card
        )
        form.addRow("", self.chk_minimize_to_tray)

        self.spin_bridge_port = QSpinBox(card)
        self.spin_bridge_port.setRange(1024, 65535)
        self.spin_bridge_port.setValue(47821)
        form.addRow("Bridge Port:", self.spin_bridge_port)

        token_row = QHBoxLayout()
        token_row.setSpacing(6)
        self.txt_bridge_token = QLineEdit(card)
        self.txt_bridge_token.setReadOnly(True)
        self.txt_bridge_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.btn_toggle_token = QPushButton("Show", card)
        self.btn_toggle_token.setProperty("variant", "secondary")
        self.btn_toggle_token.setCheckable(True)
        self.btn_toggle_token.toggled.connect(self._on_toggle_token_visibility)
        self.btn_copy_token = QPushButton("Copy Token", card)
        self.btn_copy_token.setProperty("variant", "secondary")
        self.btn_copy_token.clicked.connect(self._copy_bridge_token)
        self.btn_regen_token = QPushButton("Regenerate", card)
        self.btn_regen_token.setProperty("variant", "subtle_danger")
        self.btn_regen_token.clicked.connect(self._regenerate_bridge_token)
        token_row.addWidget(self.txt_bridge_token, stretch=1)
        token_row.addWidget(self.btn_toggle_token)
        token_row.addWidget(self.btn_copy_token)
        token_row.addWidget(self.btn_regen_token)
        form.addRow("API Token:", token_row)

        c_lay.addLayout(form)

        note = QLabel(
            "Authenticate the MediaForge browser extension with this token. "
            "Only loopback requests with a valid extension origin and token are accepted.",
            card,
        )
        note.setWordWrap(True)
        note.setProperty("role", "muted")
        c_lay.addWidget(note)

        self.btn_save_bridge = QPushButton("Save Companion Settings", card)
        self.btn_save_bridge.setProperty("variant", "primary")
        self.btn_save_bridge.clicked.connect(self._save_bridge)
        c_lay.addLayout(self._right_aligned_footer(self.btn_save_bridge))

        lay.addWidget(card)
        lay.addStretch()
        return page

    # --- Page 7: About ---
    def _build_about_page(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 8, 0)

        card, c_lay = self._make_card(f"MediaForge v{__version__}")
        lbl = QLabel(
            "Modern open-source desktop media downloader and local library manager.\n\n"
            "License: MIT License\n"
            "Privacy: Strictly cookie-free — never accesses browser cookies or profiles.\n\n"
            "Powered by:\n"
            "• PySide6 (Qt for Python, LGPLv3)\n"
            "• yt-dlp (Unlicense)\n"
            "• FFmpeg (GPL / LGPL)\n"
            "• Pillow & platformdirs",
            card,
        )
        lbl.setWordWrap(True)
        lbl.setProperty("role", "subtitle")
        c_lay.addWidget(lbl)
        lay.addWidget(card)
        lay.addStretch()
        return page

    # --- Wiring & Actions ---

    def _wire_signals(self) -> None:
        self.nav_list.currentRowChanged.connect(self._on_section_changed)
        self._settings.profiles_changed.connect(self.refresh_profiles)
        self._diagnostics.diagnostics_ready.connect(self._on_diagnostics_ready)
        self._diagnostics.update_check_finished.connect(self._on_update_check_finished)
        self._diagnostics.ytdlp_update_progress.connect(self._on_ytdlp_update_progress)
        self._diagnostics.ytdlp_update_finished.connect(self._on_ytdlp_update_finished)
        self._diagnostics.backup_finished.connect(
            lambda ok, msg: self.toast_requested.emit(msg, "success" if ok else "error")
        )
        self._diagnostics.cache_cleared.connect(
            lambda n: self.toast_requested.emit(f"Cleared {n} cached thumbnail(s).", "info")
        )
        if self._bridge is not None:
            self._bridge.status_changed.connect(self._on_bridge_status_changed)

    def _on_section_changed(self, row: int) -> None:
        if 0 <= row < self.stack.count():
            self.stack.setCurrentIndex(row)
            if row == 6:
                self.refresh_logs()

    def load_from_settings(self) -> None:
        self._loading = True
        theme = self._settings.get_theme_name()
        idx = self.cmb_theme.findData(theme)
        if idx >= 0:
            self.cmb_theme.setCurrentIndex(idx)

        self.spin_concurrency.setValue(
            int(self._settings.get_setting("general", "max_concurrency", 2))
        )
        dl_dir = self._settings.get_default_download_dir()
        self.txt_dl_folder.setText(os.path.normpath(dl_dir) if dl_dir else "")
        self.chk_clipboard.setChecked(
            bool(self._settings.get_setting("input", "monitor_clipboard", False))
        )
        self.chk_auto_paste.setChecked(
            bool(self._settings.get_setting("input", "auto_analyze_paste", True))
        )
        self.chk_auto_resume.setChecked(
            bool(self._settings.get_setting("general", "auto_resume_on_startup", False))
        )
        self.chk_check_updates.setChecked(
            bool(self._settings.get_setting("general", "check_ytdlp_updates_on_startup", True))
        )

        self.cmb_storage_mode.setCurrentText(
            str(self._settings.get_setting("storage", "mode", StorageMode.SINGLE_FOLDER.value))
        )
        self.txt_folder_tmpl.setText(
            str(self._settings.get_setting("storage", "folder_template", ""))
        )
        self.txt_filename_tmpl.setText(
            str(self._settings.get_setting("storage", "filename_template", ""))
        )
        self.chk_pl_album.setChecked(
            bool(self._settings.get_setting("metadata", "use_playlist_album", True))
        )

        self.chk_auto_retry.setChecked(
            bool(self._settings.get_setting("reliability", "automatic_retry", True))
        )
        self.spin_max_retries.setValue(
            int(self._settings.get_setting("reliability", "max_retries", 3))
        )
        self.cmb_403.setCurrentText(
            str(self._settings.get_setting("reliability", "backoff_403", "Auto"))
        )
        self.cmb_429.setCurrentText(
            str(self._settings.get_setting("reliability", "backoff_429", "Auto"))
        )
        self.chk_cb.setChecked(
            bool(self._settings.get_setting("reliability", "circuit_breaker", True))
        )
        self.spin_cb_threshold.setValue(
            int(self._settings.get_setting("reliability", "circuit_breaker_threshold", 5))
        )
        self.spin_cb_pause.setValue(
            int(self._settings.get_setting("reliability", "pause_duration", 60))
        )

        self.txt_ytdlp.setText(str(self._settings.get_setting("paths", "ytdlp", "") or ""))
        self.txt_ffmpeg.setText(str(self._settings.get_setting("paths", "ffmpeg", "") or ""))

        self.chk_bridge_enabled.setChecked(
            bool(self._settings.get_setting("bridge", "enabled", False))
        )
        self.chk_minimize_to_tray.setChecked(
            bool(self._settings.get_setting("general", "minimize_to_tray", False))
        )
        self.spin_bridge_port.setValue(
            int(self._settings.get_setting("bridge", "port", 47821))
        )
        self.txt_bridge_token.setText(
            str(self._settings.get_setting("bridge", "token", "") or "")
        )
        if self._bridge is not None:
            self._on_bridge_status_changed(self._bridge.is_running, self._bridge.port)

        self.refresh_profiles()
        self._update_storage_preview()
        self._loading = False

    def _on_bridge_enabled_toggled(self, checked: bool) -> None:
        if not self._loading and checked and not self.chk_minimize_to_tray.isChecked():
            self.chk_minimize_to_tray.setChecked(True)

    def _on_bridge_status_changed(self, running: bool, port: int) -> None:
        if running:
            self.pill_bridge_status.set_status(f"Running on 127.0.0.1:{port}", variant="success")
        else:
            self.pill_bridge_status.set_status("Stopped", variant="muted")

    def _on_toggle_token_visibility(self, visible: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        self.txt_bridge_token.setEchoMode(mode)
        self.btn_toggle_token.setText("Hide" if visible else "Show")

    def _copy_bridge_token(self) -> None:
        token = self.txt_bridge_token.text().strip()
        if not token:
            self.toast_requested.emit("Enable the bridge first to generate a token.", "warning")
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(token)
        self.toast_requested.emit("API token copied to clipboard.", "info")

    def _regenerate_bridge_token(self) -> None:
        if self._bridge is None:
            return
        token = self._bridge.regenerate_token()
        self.txt_bridge_token.setText(token)
        self.toast_requested.emit("Generated a new API token.", "info")

    def _save_bridge(self) -> None:
        self._settings.set_setting(
            "general", "minimize_to_tray", self.chk_minimize_to_tray.isChecked()
        )
        enabled = self.chk_bridge_enabled.isChecked()
        port = self.spin_bridge_port.value()
        if self._bridge is None:
            self._settings.update_settings("bridge", {"enabled": enabled, "port": port})
            self.toast_requested.emit("Companion settings saved.", "success")
            return
        ok, message = self._bridge.apply_settings(enabled, port)
        self.txt_bridge_token.setText(self._bridge.get_token())
        self.toast_requested.emit(message, "success" if ok else "warning")

    def _on_theme_changed(self, _idx: int) -> None:
        if self._loading:
            return
        theme_val = str(self.cmb_theme.currentData() or "dark")
        self._theme.apply(theme_val)
        self._settings.set_setting("interface", "theme", theme_val)

    def _browse_download_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, "Select Download Folder", self.txt_dl_folder.text()
        )
        if chosen:
            self.txt_dl_folder.setText(os.path.normpath(chosen))

    def _browse_exe(self, target: QLineEdit) -> None:
        chosen, _ = QFileDialog.getOpenFileName(self, "Select Executable")
        if chosen:
            target.setText(chosen)

    def _save_general(self) -> None:
        self._settings.update_settings(
            "general",
            {
                "max_concurrency": self.spin_concurrency.value(),
                "download_folder": self.txt_dl_folder.text().strip(),
                "auto_resume_on_startup": self.chk_auto_resume.isChecked(),
                "check_ytdlp_updates_on_startup": self.chk_check_updates.isChecked(),
            },
        )
        self._settings.update_settings(
            "input",
            {
                "monitor_clipboard": self.chk_clipboard.isChecked(),
                "auto_analyze_paste": self.chk_auto_paste.isChecked(),
            },
        )
        self._settings.set_setting(
            "quick_download",
            "default_profile",
            self.cmb_quick_profile.currentText(),
        )
        self.toast_requested.emit("General settings saved.", "success")

    def _save_storage(self) -> None:
        self._settings.update_settings(
            "storage",
            {
                "mode": self.cmb_storage_mode.currentText(),
                "folder_template": self.txt_folder_tmpl.text().strip(),
                "filename_template": self.txt_filename_tmpl.text().strip(),
            },
        )
        self._settings.set_setting("metadata", "use_playlist_album", self.chk_pl_album.isChecked())
        self.toast_requested.emit("Storage settings saved.", "success")

    def _save_reliability(self) -> None:
        self._settings.update_settings(
            "reliability",
            {
                "automatic_retry": self.chk_auto_retry.isChecked(),
                "max_retries": self.spin_max_retries.value(),
                "backoff_403": self.cmb_403.currentText(),
                "backoff_429": self.cmb_429.currentText(),
                "circuit_breaker": self.chk_cb.isChecked(),
                "circuit_breaker_threshold": self.spin_cb_threshold.value(),
                "pause_duration": self.spin_cb_pause.value(),
            },
        )
        self.toast_requested.emit("Reliability settings saved.", "success")

    def _save_paths(self) -> None:
        self._settings.update_settings(
            "paths",
            {
                "ytdlp": self.txt_ytdlp.text().strip(),
                "ffmpeg": self.txt_ffmpeg.text().strip(),
            },
        )
        self.toast_requested.emit("Binary paths saved.", "success")

    def _update_storage_preview(self) -> None:
        preview = TemplateEngine.resolve_preview_path(
            root_folder=self.txt_dl_folder.text().strip()
            or self._settings.get_default_download_dir(),
            storage_mode=StorageMode.from_raw(self.cmb_storage_mode.currentText()),
            folder_template=self.txt_folder_tmpl.text().strip(),
            filename_template=self.txt_filename_tmpl.text().strip(),
            context={
                "artist": "Ado",
                "album": "Kyougen",
                "title": "Gira Gira",
                "playlist_index": 1,
                "ext": "m4a",
            },
            ext="m4a",
        )
        self.lbl_storage_preview.setText(preview)

    # --- Profiles Management ---

    def refresh_profiles(self) -> None:
        profiles = self._settings.list_profiles()
        self.list_profiles.clear()
        self.cmb_quick_profile.clear()
        for prof in profiles:
            suffix = " (Built-in)" if prof.is_builtin else ""
            self.list_profiles.addItem(f"{prof.name}{suffix}")
            self.cmb_quick_profile.addItem(prof.name)

        default_prof = str(
            self._settings.get_setting("quick_download", "default_profile", "Music M4A")
        )
        idx = self.cmb_quick_profile.findText(default_prof)
        if idx >= 0:
            self.cmb_quick_profile.setCurrentIndex(idx)
        self._on_profile_row_changed(self.list_profiles.currentRow())

    def _selected_profile_name(self) -> str:
        item = self.list_profiles.currentItem()
        if item is None:
            return ""
        return item.text().removesuffix(" (Built-in)")

    def _on_profile_row_changed(self, _row: int) -> None:
        name = self._selected_profile_name()
        prof = self._settings.get_profile(name) if name else None
        has_sel = prof is not None
        self.btn_prof_edit.setEnabled(has_sel)
        self.btn_prof_dup.setEnabled(has_sel)
        self.btn_prof_del.setEnabled(has_sel and not prof.is_builtin)  # type: ignore[union-attr]

    def open_profile_editor(self, profile_name: str = "") -> None:
        existing_names = {p.name for p in self._settings.list_profiles()}
        prof = (
            self._settings.get_profile(profile_name)
            if profile_name and profile_name != "Custom"
            else None
        )
        dlg = ProfileEditorDialog(prof, existing_names=existing_names, parent=self)
        if dlg.exec():
            self._settings.save_profile(dlg.result_profile)
            self.toast_requested.emit(f"Saved profile '{dlg.result_profile.name}'.", "success")

    def _new_profile(self) -> None:
        self.open_profile_editor("")

    def _edit_profile(self) -> None:
        name = self._selected_profile_name()
        if name:
            self.open_profile_editor(name)

    def _duplicate_profile(self) -> None:
        name = self._selected_profile_name()
        prof = self._settings.get_profile(name) if name else None
        if prof is None:
            return
        cloned = copy.deepcopy(prof)
        cloned.name = f"{prof.name} Copy"
        cloned.is_builtin = False
        existing_names = {p.name for p in self._settings.list_profiles()}
        dlg = ProfileEditorDialog(cloned, existing_names=existing_names, parent=self)
        if dlg.exec():
            self._settings.save_profile(dlg.result_profile)
            self.toast_requested.emit(f"Created profile '{dlg.result_profile.name}'.", "success")

    def _delete_profile(self) -> None:
        name = self._selected_profile_name()
        if not name:
            return
        if self._settings.delete_profile(name):
            self.toast_requested.emit(f"Deleted profile '{name}'.", "info")

    def _reset_profiles(self) -> None:
        reply = QMessageBox.question(
            self,
            "Reset Built-in Profiles",
            "Restore all built-in profiles to defaults? Custom profiles are preserved.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._settings.reset_profiles()
            self.toast_requested.emit("Built-in profiles reset.", "info")

    # --- Diagnostics, Updates & Logs ---

    def check_ytdlp_updates(self) -> None:
        self.btn_check_updates.setEnabled(False)
        self.btn_update_ytdlp.setEnabled(False)
        self.pill_ytdlp_update.set_status("Checking...", variant="info")
        self.lbl_update_status.setText("Checking GitHub Releases for latest yt-dlp...")
        self.lbl_update_status.show()
        self._diagnostics.check_updates_async(only_if_due=False)

    def update_ytdlp(self) -> None:
        self.btn_check_updates.setEnabled(False)
        self.btn_update_ytdlp.setEnabled(False)
        self.progress_ytdlp_update.setValue(0)
        self.progress_ytdlp_update.show()
        self.pill_ytdlp_update.set_status("Updating...", variant="info")
        self.lbl_update_status.setText("Downloading and verifying SHA256 for yt-dlp...")
        self.lbl_update_status.show()
        self._diagnostics.update_ytdlp_async(check_result=self._latest_update_check)

    def _on_update_check_finished(self, result_obj: object) -> None:
        self.btn_check_updates.setEnabled(True)
        if not isinstance(result_obj, UpdateCheckResult):
            self.btn_update_ytdlp.setEnabled(True)
            return
        self._latest_update_check = result_obj
        if result_obj.error:
            self.btn_update_ytdlp.setEnabled(True)
            self.btn_update_ytdlp.setProperty("variant", "secondary")
            repolish(self.btn_update_ytdlp)
            self.pill_ytdlp_update.set_status("Check failed", variant="warning")
            self.lbl_update_status.setText(result_obj.error)
            self.lbl_update_status.show()
            return

        if result_obj.update_available:
            self.btn_update_ytdlp.setEnabled(True)
            self.btn_update_ytdlp.setProperty("variant", "primary")
            repolish(self.btn_update_ytdlp)
            self.pill_ytdlp_update.set_status(
                f"Update available: {result_obj.latest_version}",
                variant="warning",
            )
            cur = result_obj.current_version or "not installed"
            self.lbl_update_status.setText(
                f"Installed: {cur}  •  Latest: {result_obj.latest_version}"
            )
        else:
            self.btn_update_ytdlp.setEnabled(False)
            self.btn_update_ytdlp.setProperty("variant", "secondary")
            repolish(self.btn_update_ytdlp)
            self.pill_ytdlp_update.set_status(
                f"Up to date ({result_obj.latest_version or result_obj.current_version})",
                variant="success",
            )
            self.lbl_update_status.setText(
                f"yt-dlp is on the latest release ({result_obj.latest_version})."
            )
        self.lbl_update_status.show()

    def _on_ytdlp_update_progress(self, percent: int) -> None:
        self.progress_ytdlp_update.setValue(max(0, min(100, percent)))
        self.progress_ytdlp_update.show()
        self.lbl_update_status.setText(f"Downloading yt-dlp... {percent}%")
        self.lbl_update_status.show()

    def _on_ytdlp_update_finished(self, success: bool, message: str, new_version: str) -> None:
        self.btn_check_updates.setEnabled(True)
        self.progress_ytdlp_update.hide()
        self.lbl_update_status.setText(message)
        self.lbl_update_status.show()
        if success:
            self._latest_update_check = None
            self.btn_update_ytdlp.setEnabled(False)
            self.btn_update_ytdlp.setProperty("variant", "secondary")
            repolish(self.btn_update_ytdlp)
            ver_label = f" ({new_version})" if new_version else ""
            self.pill_ytdlp_update.set_status(f"Up to date{ver_label}", variant="success")
            self.toast_requested.emit(message, "success")
            self.run_diagnostics()
        else:
            self.btn_update_ytdlp.setEnabled(True)
            self.pill_ytdlp_update.set_status("Update blocked", variant="warning")
            self.toast_requested.emit(message, "warning")

    def run_diagnostics(self) -> None:
        self.lbl_diag_output.setText("Running async health checks...")
        self.btn_run_diag.setEnabled(False)
        self._diagnostics.run_diagnostics_async()

    def _on_diagnostics_ready(self, report_obj: object) -> None:
        self.btn_run_diag.setEnabled(True)
        if not isinstance(report_obj, DiagnosticsReport):
            return
        lines: list[str] = []
        for key, status in report_obj.binaries.items():
            tag = (
                "OK"
                if status.available
                else ("MISSING (REQUIRED)" if status.required else "Optional (Not Found)")
            )
            loc = f" [{status.source}]" if status.available else ""
            lines.append(f"{key:12s}: {tag}{loc} — {status.version}")
        db_mb = report_obj.db_size_bytes / (1024 * 1024)
        db_tag = "OK" if report_obj.db_ok else "ERROR"
        dl_tag = "OK" if report_obj.download_dir_ok else "ERROR"
        lines.append(f"{'sqlite':12s}: {db_tag} — {report_obj.db_message} ({db_mb:.2f} MiB)")
        lines.append(f"{'storage':12s}: {dl_tag} — {report_obj.download_dir_message}")
        ff_status = report_obj.binaries.get("ffmpeg")
        if ff_status is not None and not ff_status.available:
            lines.append("Tip: Install FFmpeg via scripts/fetch_binaries.ps1 or gyan.dev builds.")
        js_status = report_obj.binaries.get("js_runtime")
        if js_status is not None and not js_status.available:
            lines.append(
                "Tip: Install Deno (deno.land) or Node.js for YouTube JS challenge support."
            )
        self.lbl_diag_output.setText("\n".join(lines))

    def _backup_database(self) -> None:
        dest, _ = QFileDialog.getSaveFileName(
            self,
            "Backup MediaForge Database",
            "mediaforge-backup.db",
            "SQLite Database (*.db)",
        )
        if dest:
            self._diagnostics.backup_database_async(Path(dest))

    def refresh_logs(self) -> None:
        level = self.cmb_log_level.currentText()
        lines = self._settings.read_recent_logs(max_lines=500, level=level)
        self.txt_logs.setPlainText("\n".join(lines) if lines else "No log entries found.")
        bar = self.txt_logs.verticalScrollBar()
        if bar is not None:
            bar.setValue(bar.maximum())

    def _copy_logs(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self.txt_logs.toPlainText())
        self.toast_requested.emit("Recent logs copied to clipboard.", "info")

    def _clear_logs(self) -> None:
        if self._settings.clear_logs():
            self.txt_logs.clear()
            self.toast_requested.emit("Log file cleared.", "info")
        else:
            self.toast_requested.emit("Could not clear log file.", "warning")
