"""Virtualized History view with debounced search, pagination, and async file verification."""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from mediaforge.application.library_service import LibraryService
from mediaforge.application.queue_engine import QueueEngine
from mediaforge.domain.models import DownloadJob, DownloadStatus
from mediaforge.presentation.delegates.history_delegate import HistoryItemDelegate
from mediaforge.presentation.models.history_model import HistoryListModel, HistoryRoles
from mediaforge.presentation.theme.icons import render_svg_icon
from mediaforge.presentation.theme.theme_manager import ThemeManager
from mediaforge.presentation.theme.tokens import ThemeTokens
from mediaforge.presentation.widgets.common import EmptyStateWidget
from mediaforge.presentation.widgets.error_dialog import ErrorDetailDialog

_PAGE_SIZE = 50


class HistoryView(QWidget):
    """Searchable, paginated download history executing all DB/disk I/O asynchronously."""

    toast_requested = Signal(str, str)
    navigate_to_queue = Signal()
    navigate_to_download = Signal()

    def __init__(
        self,
        library_service: LibraryService,
        queue_engine: QueueEngine,
        theme_manager: ThemeManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._library = library_service
        self._queue = queue_engine
        self._theme = theme_manager

        self._offset = 0
        self._loading_more = False
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("surface", "canvas")

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(250)
        self._search_timer.timeout.connect(self.refresh)

        self._build_ui()
        self._wire_signals()
        self._apply_theme(self._theme.tokens)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        head = QHBoxLayout()
        lbl = QLabel("History", self)
        lbl.setProperty("role", "title")
        head.addWidget(lbl)
        head.addStretch()

        self.btn_verify = QPushButton("Verify Files", self)
        self.btn_verify.setProperty("variant", "secondary")
        self.btn_verify.clicked.connect(self._verify_files)

        self.btn_clear = QPushButton("Clear History", self)
        self.btn_clear.setProperty("variant", "subtle_danger")
        self.btn_clear.clicked.connect(self._clear_all)

        head.addWidget(self.btn_verify)
        head.addWidget(self.btn_clear)
        root.addLayout(head)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.txt_search = QLineEdit(self)
        self.txt_search.setPlaceholderText("Search history by title, artist, playlist, URL...")
        self.txt_search.setClearButtonEnabled(True)
        self.txt_search.textChanged.connect(lambda _t: self._search_timer.start())

        self.cmb_status = QComboBox(self)
        self.cmb_status.addItems(["All", "Completed", "Failed", "Cancelled", "Skipped"])
        self.cmb_status.currentTextChanged.connect(lambda _s: self.refresh())

        bar.addWidget(self.txt_search, stretch=1)
        bar.addWidget(self.cmb_status)
        root.addLayout(bar)

        self.stack = QStackedWidget(self)
        self.empty_state = EmptyStateWidget(
            self._theme,
            icon_name="history",
            title="No Download History",
            subtitle="Completed, failed, skipped, and cancelled downloads will be logged here.",
            cta_label="Go to Download",
            cta_variant="secondary",
            parent=self,
        )
        self.empty_state.cta_clicked.connect(self.navigate_to_download.emit)
        self.stack.addWidget(self.empty_state)

        list_wrap = QWidget(self)
        l_layout = QVBoxLayout(list_wrap)
        l_layout.setContentsMargins(0, 0, 0, 0)
        l_layout.setSpacing(8)

        self.model = HistoryListModel(self)
        self.delegate = HistoryItemDelegate(self._theme.tokens, self)

        self.list_view = QListView(list_wrap)
        self.list_view.setModel(self.model)
        self.list_view.setItemDelegate(self.delegate)
        self.list_view.setUniformItemSizes(True)
        self.list_view.setMouseTracking(True)
        self.list_view.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.list_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_view.customContextMenuRequested.connect(self._show_context_menu)
        l_layout.addWidget(self.list_view, stretch=1)

        self.btn_load_more = QPushButton("Load More", list_wrap)
        self.btn_load_more.setProperty("variant", "secondary")
        self.btn_load_more.clicked.connect(self.load_more)
        self.btn_load_more.hide()
        l_layout.addWidget(self.btn_load_more, alignment=Qt.AlignmentFlag.AlignCenter)

        self.stack.addWidget(list_wrap)
        root.addWidget(self.stack, stretch=1)

    def _wire_signals(self) -> None:
        self._library.history_loaded.connect(self._on_history_loaded)
        self._library.files_verified.connect(self._on_files_verified)
        self.delegate.action_triggered.connect(self._handle_action)
        self._theme.theme_applied.connect(self._apply_theme)

    def _apply_theme(self, tokens: ThemeTokens) -> None:
        self.btn_verify.setIcon(render_svg_icon("check", color=tokens.text_primary, size=14))
        self.btn_clear.setIcon(render_svg_icon("trash", color=tokens.text_secondary, size=14))
        self.delegate.set_tokens(tokens)
        self.list_view.viewport().update()

    def _selected_status(self) -> DownloadStatus | None:
        raw = self.cmb_status.currentText()
        if raw == "All":
            return None
        return DownloadStatus.from_raw(raw)

    def refresh(self) -> None:
        self._offset = 0
        self._loading_more = False
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("surface", "canvas")
        self._library.query_history_async(
            query=self.txt_search.text().strip(),
            status=self._selected_status(),
            limit=_PAGE_SIZE,
            offset=0,
        )

    def load_more(self) -> None:
        self._offset += _PAGE_SIZE
        self._loading_more = True
        self._library.query_history_async(
            query=self.txt_search.text().strip(),
            status=self._selected_status(),
            limit=_PAGE_SIZE,
            offset=self._offset,
        )

    def _on_history_loaded(self, rows: object) -> None:
        jobs: list[DownloadJob] = rows if isinstance(rows, list) else []
        self.model.set_jobs(jobs, append=self._loading_more)
        self._loading_more = False

        has_any = self.model.rowCount() > 0
        self.stack.setCurrentIndex(1 if has_any else 0)
        self.btn_load_more.setVisible(len(jobs) >= _PAGE_SIZE)

    def _verify_files(self) -> None:
        self._library.verify_files_async(self.model.jobs())

    def _on_files_verified(self, changes: object) -> None:
        if isinstance(changes, dict):
            self.model.apply_file_status_changes(changes)

    def _handle_action(self, job_id: str, action: str) -> None:
        job = next((j for j in self.model.jobs() if j.job_id == job_id), None)
        if job is None:
            return
        if action == "open":
            if not self._library.open_file(job.file_path):
                self.toast_requested.emit("File not found on disk.", "warning")
        elif action == "reveal":
            if not self._library.reveal_in_folder(job.file_path):
                self.toast_requested.emit("File not found on disk.", "warning")
        elif action == "retry":
            if self._queue.retry_job(job_id):
                self.toast_requested.emit(f"Queued retry: {job.title}", "info")
                self.navigate_to_queue.emit()
        elif action == "error":
            dlg = ErrorDetailDialog(job, self)
            dlg.copied.connect(lambda msg: self.toast_requested.emit(msg, "info"))
            dlg.exec()
        elif action == "remove":
            self._library.delete_history_item(job_id)
            self.refresh()

    def _show_context_menu(self, pos: QPoint) -> None:
        idx: QModelIndex = self.list_view.indexAt(pos)
        if not idx.isValid():
            return
        job = idx.data(int(HistoryRoles.JOB))
        if not isinstance(job, DownloadJob):
            return

        menu = QMenu(self)
        labels = {
            "open": "Open File",
            "reveal": "Reveal in Folder",
            "retry": "Retry Download",
            "error": "View Error Details",
            "remove": "Remove Record",
        }
        for action in HistoryItemDelegate.actions_for_job(job):
            act = menu.addAction(labels[action])
            act.triggered.connect(lambda _c=False, a=action: self._handle_action(job.job_id, a))
        menu.exec(self.list_view.viewport().mapToGlobal(pos))

    def _clear_all(self) -> None:
        reply = QMessageBox.question(
            self,
            "Clear History",
            "Remove all finished history records? Active queue items and files on disk are kept.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            removed = self._library.clear_history()
            self.refresh()
            self.toast_requested.emit(f"Cleared {removed} history record(s).", "info")
