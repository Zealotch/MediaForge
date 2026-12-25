"""Main application shell hosting SidebarNav, stacked pages, ToastManager, and shortcuts."""

from __future__ import annotations

import base64
import logging

from PySide6.QtCore import QByteArray
from PySide6.QtGui import QCloseEvent, QDragEnterEvent, QDropEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from mediaforge.application.analyzer_service import AnalyzerService
from mediaforge.application.diagnostics_service import DiagnosticsService
from mediaforge.application.library_service import LibraryService
from mediaforge.application.queue_engine import QueueEngine
from mediaforge.application.settings_service import SettingsService
from mediaforge.presentation.shell.sidebar import SidebarNav
from mediaforge.presentation.theme.theme_manager import ThemeManager
from mediaforge.presentation.views.download_view import DownloadView
from mediaforge.presentation.widgets.common import ClipboardBanner, EmptyStateWidget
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

        self.setWindowTitle("MediaForge")
        self.setMinimumSize(900, 620)
        self.setAcceptDrops(True)

        self._build_ui()
        self._wire_signals()
        self._setup_shortcuts()
        self._restore_ui_state()
        self._update_queue_badge()

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)

        shell_layout = QHBoxLayout(central)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)

        self.sidebar = SidebarNav(self._theme, central)
        shell_layout.addWidget(self.sidebar)

        right_container = QWidget(central)
        right_layout = QVBoxLayout(right_container)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        # Non-intrusive clipboard banner
        banner_wrap = QWidget(right_container)
        banner_layout = QVBoxLayout(banner_wrap)
        banner_layout.setContentsMargins(24, 12, 24, 0)
        banner_layout.setSpacing(0)
        self.clipboard_banner = ClipboardBanner(self._theme, banner_wrap)
        banner_layout.addWidget(self.clipboard_banner)
        right_layout.addWidget(banner_wrap)

        # Stacked Feature Views (5 pages)
        self.pages = QStackedWidget(right_container)
        right_layout.addWidget(self.pages, stretch=1)

        self.download_view = DownloadView(
            analyzer_service=self._analyzer,
            queue_engine=self._queue,
            library_service=self._library,
            settings_service=self._settings,
            theme_manager=self._theme,
            parent=self.pages,
        )
        self.pages.addWidget(self.download_view)

        # Phase 3B placeholders (replaced cleanly via set_page_widget)
        placeholders = [
            ("queue", "Queue", "Active downloads and retry management land in Phase 3B."),
            ("library", "Library", "Local media grid with thumbnails lands in Phase 3B."),
            ("history", "History", "Searchable download history lands in Phase 3B."),
            (
                "settings",
                "Settings",
                "Preferences, profiles, diagnostics, and logs land in Phase 3B.",
            ),
        ]
        for icon_name, title, subtitle in placeholders:
            self.pages.addWidget(
                EmptyStateWidget(
                    self._theme,
                    icon_name=icon_name,
                    title=title,
                    subtitle=subtitle,
                    parent=self.pages,
                )
            )

        shell_layout.addWidget(right_container, stretch=1)
        self.toast_manager = ToastManager(self, self._theme)

    def _wire_signals(self) -> None:
        self.sidebar.page_selected.connect(self.navigate_to)
        self.sidebar.theme_toggle_requested.connect(self._toggle_theme)

        self.clipboard_banner.analyze_requested.connect(self._on_clipboard_analyze)

        self.download_view.toast_requested.connect(
            lambda msg, lvl: self.toast_manager.show_toast(msg, level=lvl)
        )
        self.download_view.navigate_to_queue.connect(lambda: self.navigate_to(1))

        self._queue.queue_changed.connect(self._update_queue_badge)
        self._queue.job_updated.connect(lambda _jid: self._update_queue_badge())
        self._queue.job_finished.connect(self._on_job_finished)
        self._queue.circuit_breaker_changed.connect(self._on_circuit_breaker_changed)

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

    def _focus_download_url(self) -> None:
        self.navigate_to(0)
        self.download_view.focus_url_input()

    def _toggle_theme(self) -> None:
        tokens = self._theme.toggle()
        self._settings.set_setting("interface", "theme", tokens.name)

    def _update_queue_badge(self) -> None:
        active_count = sum(1 for j in self._queue.jobs if j.status.is_active)
        self.sidebar.set_queue_count(active_count)

    def _on_job_finished(self, _job_id: str, title: str, success: bool) -> None:
        if success:
            self.toast_manager.show_toast(f"Completed: {title}", level="success")
        else:
            self.toast_manager.show_toast(f"Failed: {title}", level="error", duration_ms=4500)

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
        if not text.startswith(("http://", "https://")):
            return
        if text == self._last_clipboard_url:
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
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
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
                "Dropped item is not a valid HTTP/HTTPS URL.", level="warning"
            )
            return

        self.navigate_to(0)
        auto = bool(self._settings.get_setting("input", "auto_analyze_paste", True))
        self.download_view.load_url(valid[0], auto_analyze=auto)
        if len(valid) > 1:
            self.toast_manager.show_toast(
                f"Detected {len(valid)} URLs — loaded the first link.",
                level="info",
            )

    # --- State Persistence & Clean Shutdown ---

    def _restore_ui_state(self) -> None:
        state = self._settings.load_ui_state()
        geom_b64 = state.get("window_geometry_b64")
        if isinstance(geom_b64, str) and geom_b64:
            try:
                raw = base64.b64decode(geom_b64.encode("ascii"))
                self.restoreGeometry(QByteArray(raw))
            except Exception as exc:
                logger.debug("Ignoring invalid saved geometry: %s", exc)
        else:
            self.resize(1120, 740)

        collapsed = bool(state.get("sidebar_collapsed", False))
        if collapsed:
            self.sidebar.set_collapsed(True)

    def _save_ui_state(self) -> None:
        geom_bytes = bytes(self.saveGeometry().data())
        payload = {
            "window_geometry_b64": base64.b64encode(geom_bytes).decode("ascii"),
            "sidebar_collapsed": self.sidebar.is_collapsed,
        }
        self._settings.save_ui_state(payload)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self._save_ui_state()
        self._analyzer.shutdown(timeout_ms=2000)
        self._library.shutdown(timeout_ms=2000)
        self._diagnostics.shutdown(timeout_ms=2000)
        self._queue.shutdown(timeout_ms=5000)
        event.accept()
