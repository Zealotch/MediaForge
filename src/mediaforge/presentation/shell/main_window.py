"""Main application shell hosting SidebarNav, all 5 feature views, ToastManager, and shortcuts."""

from __future__ import annotations

import base64
import logging

from PySide6.QtCore import QByteArray, QEvent, Qt, QTimer
from PySide6.QtGui import (
    QCloseEvent,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
    QKeySequence,
    QShortcut,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mediaforge.application.analyzer_service import AnalyzerService
from mediaforge.application.diagnostics_service import (
    DiagnosticsReport,
    DiagnosticsService,
    UpdateCheckResult,
)
from mediaforge.application.library_service import LibraryService
from mediaforge.application.queue_engine import QueueEngine
from mediaforge.application.settings_service import SettingsService
from mediaforge.domain.naming import is_valid_http_url
from mediaforge.presentation.shell.sidebar import SidebarNav
from mediaforge.presentation.shell.tray_icon import MediaForgeTrayIcon
from mediaforge.presentation.theme.icons import render_svg_icon
from mediaforge.presentation.theme.theme_manager import ThemeManager
from mediaforge.presentation.theme.tokens import ThemeTokens
from mediaforge.presentation.views.download_view import DownloadView
from mediaforge.presentation.views.history_view import HistoryView
from mediaforge.presentation.views.library_view import LibraryView
from mediaforge.presentation.views.queue_view import QueueView
from mediaforge.presentation.views.settings_view import SettingsView
from mediaforge.presentation.widgets.common import ClipboardBanner
from mediaforge.presentation.widgets.toast import ToastManager

logger = logging.getLogger("mediaforge.presentation.shell.main_window")


class MainWindow(QMainWindow):
    """MediaForge v2 top-level window with sidebar navigation and clean shutdown."""

    def __init__(
        self,
        *,
        queue_engine: QueueEngine,
        analyzer_service: AnalyzerService,
        library_service: LibraryService,
        diagnostics_service: DiagnosticsService,
        settings_service: SettingsService,
        theme_manager: ThemeManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._queue = queue_engine
        self._analyzer = analyzer_service
        self._library = library_service
        self._diagnostics = diagnostics_service
        self._settings = settings_service
        self._theme = theme_manager
        self._last_clipboard_url = ""
        self._last_auto_pasted_url = ""
        self._startup_diag_checked = False
        self._startup_update_notified = False
        self._shutting_down = False
        self._force_quit = False

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(300)
        self._refresh_timer.timeout.connect(self._refresh_active_collection_view)

        self.setWindowTitle("MediaForge")
        self.setMinimumSize(940, 640)
        self.setAcceptDrops(True)

        self._build_ui()
        self._wire_signals()
        self._setup_shortcuts()
        self._restore_ui_state()
        self._update_queue_badge()

    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        central.setProperty("surface", "canvas")
        self.setCentralWidget(central)

        shell_layout = QHBoxLayout(central)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)

        self.sidebar = SidebarNav(self._theme, central)
        shell_layout.addWidget(self.sidebar)

        right_container = QWidget(central)
        right_container.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        right_container.setProperty("surface", "canvas")
        right_layout = QVBoxLayout(right_container)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        # Top Banners Host (Clipboard + Startup Queue Recovery)
        banner_wrap = QWidget(right_container)
        banner_wrap.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        banner_wrap.setProperty("surface", "canvas")
        banner_layout = QVBoxLayout(banner_wrap)
        banner_layout.setContentsMargins(24, 10, 24, 0)
        banner_layout.setSpacing(8)

        self.clipboard_banner = ClipboardBanner(self._theme, banner_wrap)
        banner_layout.addWidget(self.clipboard_banner)

        self.recovery_banner = QFrame(banner_wrap)
        self.recovery_banner.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.recovery_banner.setProperty("surface", "banner")
        rec_lay = QHBoxLayout(self.recovery_banner)
        rec_lay.setContentsMargins(12, 8, 10, 8)
        rec_lay.setSpacing(8)
        self.lbl_recovery = QLabel("", self.recovery_banner)
        btn_rec_open = QPushButton("Open Queue", self.recovery_banner)
        btn_rec_open.setProperty("variant", "secondary")
        btn_rec_open.clicked.connect(self._open_recovered_queue)
        btn_rec_resume = QPushButton("Resume All", self.recovery_banner)
        btn_rec_resume.setProperty("variant", "primary")
        btn_rec_resume.clicked.connect(self._resume_recovered_queue)
        self._btn_rec_close = QToolButton(self.recovery_banner)
        self._btn_rec_close.setProperty("variant", "ghost")
        self._btn_rec_close.setProperty("icon_only", True)
        self._btn_rec_close.setFixedSize(26, 26)
        self._btn_rec_close.setIcon(
            render_svg_icon("close", color=self._theme.tokens.text_secondary, size=14)
        )
        self._btn_rec_close.clicked.connect(self.recovery_banner.hide)
        rec_lay.addWidget(self.lbl_recovery, stretch=1)
        rec_lay.addWidget(btn_rec_open)
        rec_lay.addWidget(btn_rec_resume)
        rec_lay.addWidget(self._btn_rec_close)
        self.recovery_banner.hide()
        banner_layout.addWidget(self.recovery_banner)

        right_layout.addWidget(banner_wrap)

        # Stacked Feature Views (all 5 real views)
        self.pages = QStackedWidget(right_container)
        self.pages.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.pages.setProperty("surface", "canvas")
        right_layout.addWidget(self.pages, stretch=1)

        self.download_view = DownloadView(
            analyzer_service=self._analyzer,
            queue_engine=self._queue,
            library_service=self._library,
            settings_service=self._settings,
            theme_manager=self._theme,
            parent=self.pages,
        )
        self.queue_view = QueueView(
            queue_engine=self._queue,
            library_service=self._library,
            theme_manager=self._theme,
            parent=self.pages,
        )
        self.library_view = LibraryView(
            library_service=self._library,
            queue_engine=self._queue,
            theme_manager=self._theme,
            parent=self.pages,
        )
        self.history_view = HistoryView(
            library_service=self._library,
            queue_engine=self._queue,
            theme_manager=self._theme,
            parent=self.pages,
        )
        self.settings_view = SettingsView(
            settings_service=self._settings,
            diagnostics_service=self._diagnostics,
            theme_manager=self._theme,
            parent=self.pages,
        )

        self.pages.addWidget(self.download_view)  # 0
        self.pages.addWidget(self.queue_view)  # 1
        self.pages.addWidget(self.library_view)  # 2
        self.pages.addWidget(self.history_view)  # 3
        self.pages.addWidget(self.settings_view)  # 4

        shell_layout.addWidget(right_container, stretch=1)
        self.toast_manager = ToastManager(self, self._theme)
        self.tray_icon = MediaForgeTrayIcon(self)

    def _wire_signals(self) -> None:
        self.sidebar.page_selected.connect(self.navigate_to)
        self.clipboard_banner.analyze_requested.connect(self._on_clipboard_analyze)

        for view in (
            self.download_view,
            self.queue_view,
            self.library_view,
            self.history_view,
            self.settings_view,
        ):
            view.toast_requested.connect(
                lambda msg, lvl: self.toast_manager.show_toast(msg, level=lvl)
            )

        self.download_view.navigate_to_queue.connect(lambda: self.navigate_to(1))
        self.library_view.navigate_to_queue.connect(lambda: self.navigate_to(1))
        self.history_view.navigate_to_queue.connect(lambda: self.navigate_to(1))
        self.library_view.navigate_to_download.connect(lambda: self.navigate_to(0))
        self.history_view.navigate_to_download.connect(lambda: self.navigate_to(0))
        self.download_view.customize_profile_requested.connect(
            self.settings_view.open_profile_editor
        )
        self._theme.theme_applied.connect(self._on_theme_applied)

        self._queue.queue_changed.connect(self._update_queue_badge)
        self._queue.job_updated.connect(lambda _jid: self._update_queue_badge())
        self._queue.job_finished.connect(self._on_job_finished)
        self._queue.circuit_breaker_changed.connect(self._on_circuit_breaker_changed)
        self._diagnostics.diagnostics_ready.connect(self._on_startup_diagnostics_ready)
        self._diagnostics.update_check_finished.connect(self._on_startup_update_check_finished)

        self.tray_icon.open_requested.connect(self.bring_to_front)
        self.tray_icon.pause_all_requested.connect(self._queue.pause_all)
        self.tray_icon.resume_all_requested.connect(self._queue.resume_all)
        self.tray_icon.quit_requested.connect(self.quit_application)

        cb = QApplication.clipboard()
        if cb is not None:
            cb.dataChanged.connect(self._on_clipboard_changed)

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+L"), self).activated.connect(self._focus_download_url)
        QShortcut(QKeySequence("Ctrl+Return"), self).activated.connect(
            self.download_view.trigger_analyze
        )
        QShortcut(QKeySequence("Ctrl+Enter"), self).activated.connect(
            self.download_view.trigger_analyze
        )
        for idx in range(5):
            QShortcut(QKeySequence(f"Ctrl+{idx + 1}"), self).activated.connect(
                lambda i=idx: self.navigate_to(i)
            )

    def navigate_to(self, index: int) -> None:
        if 0 <= index < self.pages.count():
            self.pages.setCurrentIndex(index)
            self.sidebar.set_active_index(index, emit=False)
            if index == 2:
                self.library_view.refresh()
            elif index == 3:
                self.history_view.refresh()
            elif index == 4:
                self.settings_view.load_from_settings()

    def notify_restored_queue(self, count: int) -> None:
        """Inform user of restored unfinished jobs without saturating bandwidth unexpectedly."""
        self._update_queue_badge()
        if count <= 0:
            return
        if bool(self._settings.get_setting("general", "auto_resume_on_startup", False)):
            self._queue.start()
            self.toast_manager.show_toast(
                f"Auto-resumed {count} unfinished download(s).",
                level="info",
            )
        else:
            self.lbl_recovery.setText(
                f"Restored {count} unfinished download(s) from your previous session."
            )
            self.recovery_banner.show()

    def schedule_startup_diagnostics(self) -> None:
        """Trigger non-blocking dependency probe and 24h-throttled yt-dlp update check."""
        QTimer.singleShot(150, self._diagnostics.run_diagnostics_async)
        QTimer.singleShot(
            1200,
            lambda: self._diagnostics.check_updates_async(only_if_due=True),
        )

    def _on_startup_update_check_finished(self, result_obj: object) -> None:
        if self._startup_update_notified or not isinstance(result_obj, UpdateCheckResult):
            return
        self._startup_update_notified = True
        if result_obj.update_available and not result_obj.error:
            cur = result_obj.current_version or "installed"
            self.toast_manager.show_toast(
                f"yt-dlp update available ({cur} → {result_obj.latest_version}). "
                "Update in Settings → Diagnostics.",
                level="info",
                duration_ms=5500,
            )

    def _on_startup_diagnostics_ready(self, report_obj: object) -> None:
        if self._startup_diag_checked or not isinstance(report_obj, DiagnosticsReport):
            return
        self._startup_diag_checked = True
        missing = [k for k, b in report_obj.binaries.items() if b.required and not b.available]
        if missing:
            self.toast_manager.show_toast(
                f"Missing required dependencies: {', '.join(missing)}. "
                "Check Settings → Diagnostics.",
                level="warning",
                duration_ms=6000,
            )

    def _open_recovered_queue(self) -> None:
        self.recovery_banner.hide()
        self.navigate_to(1)

    def _resume_recovered_queue(self) -> None:
        self.recovery_banner.hide()
        self._queue.resume_all()
        self.navigate_to(1)

    def _focus_download_url(self) -> None:
        self.navigate_to(0)
        self.download_view.focus_url_input()

    def _on_theme_applied(self, tokens: ThemeTokens) -> None:
        self._btn_rec_close.setIcon(render_svg_icon("close", color=tokens.text_secondary, size=14))
        self._apply_native_titlebar(tokens)

    def _apply_native_titlebar(self, tokens: ThemeTokens) -> None:
        try:
            hwnd = int(self.winId())
        except Exception:
            return
        if hwnd:
            self._settings.apply_native_window_theme(hwnd, is_dark=(tokens.name == "dark"))

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self._apply_native_titlebar(self._theme.tokens)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if (
            event.type() == QEvent.Type.ActivationChange
            and self.isActiveWindow()
            and not self._shutting_down
        ):
            self._try_auto_paste_clipboard()

    def _try_auto_paste_clipboard(self) -> None:
        """Smart auto-paste valid media URL from clipboard on window focus."""
        if not bool(self._settings.get_setting("general", "auto_paste_clipboard", True)):
            return
        cb = QApplication.clipboard()
        if cb is None:
            return
        raw = cb.text()
        if not raw or "\n" in raw.strip():
            return
        text = raw.strip()
        if not is_valid_http_url(text) or text == self._last_auto_pasted_url:
            return
        if self.download_view.apply_auto_pasted_url(text):
            self._last_auto_pasted_url = text

    def _update_queue_badge(self) -> None:
        active_count = sum(1 for j in self._queue.jobs if j.status.is_active)
        has_paused = any(j.status.value == "Paused" for j in self._queue.jobs)
        self.sidebar.set_queue_badge(active_count)
        self.tray_icon.update_queue_state(active_count, has_paused=has_paused)

    def bring_to_front(self, url: str = "") -> None:
        """Restore window to foreground and optionally analyze `url`."""
        self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        clean = url.strip()
        if clean.startswith(("http://", "https://")):
            self.navigate_to(0)
            self.download_view.load_url(clean, auto_analyze=True)

    def _on_job_finished(self, _job_id: str, title: str, success: bool) -> None:
        if success:
            self.toast_manager.show_toast(f"Completed: {title}", level="success")
        else:
            self.toast_manager.show_toast(f"Failed: {title}", level="error", duration_ms=4500)
        # Debounced lazy refresh ONLY if Library or History is currently visible
        if self.pages.currentIndex() in (2, 3):
            self._refresh_timer.start()

    def _refresh_active_collection_view(self) -> None:
        idx = self.pages.currentIndex()
        if idx == 2:
            self.library_view.refresh()
        elif idx == 3:
            self.history_view.refresh()

    def _on_circuit_breaker_changed(self, is_paused: bool, remaining: float) -> None:
        if is_paused:
            self.toast_manager.show_toast(
                f"Temporary access restriction — queue paused for {int(remaining)}s.",
                level="warning",
                duration_ms=5000,
            )

    # --- Clipboard & Drag-and-Drop ---

    def _on_clipboard_changed(self) -> None:
        if not bool(self._settings.get_setting("input", "monitor_clipboard", False)):
            return
        cb = QApplication.clipboard()
        if cb is None:
            return
        text = cb.text().strip()
        if not text.startswith(("http://", "https://")) or text == self._last_clipboard_url:
            return
        self._last_clipboard_url = text
        self.clipboard_banner.show_url(text)

    def _on_clipboard_analyze(self, url: str) -> None:
        self.navigate_to(0)
        self.download_view.load_url(url, auto_analyze=True)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if not bool(self._settings.get_setting("input", "enable_drag_drop", True)):
            return
        mime = event.mimeData()
        if mime is not None and (mime.hasUrls() or mime.hasText()):
            self.download_view.drop_zone.set_drag_active(True)
            event.acceptProposedAction()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:  # noqa: N802
        self.download_view.drop_zone.set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        self.download_view.drop_zone.set_drag_active(False)
        if not bool(self._settings.get_setting("input", "enable_drag_drop", True)):
            return
        mime = event.mimeData()
        if mime is None:
            return
        urls: list[str] = []
        if mime.hasUrls():
            urls = [u.toString() for u in mime.urls()]
        elif mime.hasText():
            urls = [ln.strip() for ln in mime.text().splitlines() if ln.strip()]

        valid = [u for u in urls if u.startswith(("http://", "https://"))]
        if not valid:
            self.toast_manager.show_toast(
                "Dropped item is not a valid HTTP/HTTPS URL.",
                level="warning",
            )
            return

        self.navigate_to(0)
        if len(valid) > 1:
            self.download_view.open_batch_urls_dialog("\n".join(valid))
            return
        auto = bool(self._settings.get_setting("input", "auto_analyze_paste", True))
        self.download_view.load_url(valid[0], auto_analyze=auto)

    # --- Multi-Monitor Safe State Persistence & Clean Shutdown ---

    def _restore_ui_state(self) -> None:
        state = self._settings.load_ui_state()
        restored = False
        geom_b64 = state.get("window_geometry_b64")
        if isinstance(geom_b64, str) and geom_b64:
            try:
                raw = base64.b64decode(geom_b64.encode("ascii"))
                restored = self.restoreGeometry(QByteArray(raw))
            except Exception as exc:
                logger.debug("Ignoring invalid saved geometry: %s", exc)

        if not restored or not self._is_visible_on_any_screen():
            self.resize(1160, 760)
            self._center_on_primary_screen()

        if bool(state.get("sidebar_collapsed", False)):
            self.sidebar.set_collapsed(True)

    def _is_visible_on_any_screen(self) -> bool:
        screens = QApplication.screens()
        if not screens:
            return True
        rect = self.frameGeometry()
        return any(screen.availableGeometry().intersects(rect) for screen in screens)

    def _center_on_primary_screen(self) -> None:
        primary = QApplication.primaryScreen()
        if primary is None:
            return
        avail = primary.availableGeometry()
        x = avail.left() + max(0, (avail.width() - self.width()) // 2)
        y = avail.top() + max(0, (avail.height() - self.height()) // 2)
        self.move(x, y)

    def _save_ui_state(self) -> None:
        geom_bytes = bytes(self.saveGeometry().data())
        payload = self._settings.load_ui_state()
        payload["window_geometry_b64"] = base64.b64encode(geom_bytes).decode("ascii")
        payload["sidebar_collapsed"] = self.sidebar.is_collapsed
        self._settings.save_ui_state(payload)

    def quit_application(self) -> None:
        """Force full application exit, bypassing minimize-to-tray."""
        self._force_quit = True
        self.shutdown_services()
        QApplication.quit()

    def shutdown_services(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        self._refresh_timer.stop()
        self._save_ui_state()
        self.tray_icon.hide()
        self._analyzer.shutdown(timeout_ms=2000)
        self._library.shutdown(timeout_ms=2000)
        self._diagnostics.shutdown(timeout_ms=2000)
        self._queue.shutdown(timeout_ms=5000)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if (
            not self._force_quit
            and bool(self._settings.get_setting("general", "minimize_to_tray", False))
            and self.tray_icon.is_available
        ):
            event.ignore()
            self.hide()
            self.tray_icon.notify_background_once()
            return
        self.shutdown_services()
        event.accept()
