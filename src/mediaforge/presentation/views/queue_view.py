"""Virtualized Queue view with global controls, filters, context menu, and circuit banner."""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, QPoint, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListView,
    QMenu,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from mediaforge.application.library_service import LibraryService
from mediaforge.application.queue_engine import QueueEngine
from mediaforge.domain.models import DownloadJob, DownloadStatus
from mediaforge.presentation.delegates.queue_delegate import QueueItemDelegate
from mediaforge.presentation.models.queue_model import (
    QueueFilterProxyModel,
    QueueListModel,
    QueueRoles,
)
from mediaforge.presentation.theme.icons import render_svg_icon
from mediaforge.presentation.theme.theme_manager import ThemeManager
from mediaforge.presentation.theme.tokens import ThemeTokens
from mediaforge.presentation.widgets.common import EmptyStateWidget
from mediaforge.presentation.widgets.error_dialog import ErrorDetailDialog

_FILTER_PILLS = ("All", "Active", "Queued", "Paused", "Completed", "Failed")


class QueueView(QWidget):
    """Queue workspace with virtualized list, inline actions, and circuit breaker banner."""

    toast_requested = Signal(str, str)  # (message, level)

    def __init__(
        self,
        queue_engine: QueueEngine,
        library_service: LibraryService,
        theme_manager: ThemeManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._engine = queue_engine
        self._library = library_service
        self._theme = theme_manager
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("surface", "canvas")

        self._build_ui()
        self._wire_signals()
        self._setup_shortcuts()
        self._apply_theme(self._theme.tokens)
        self._update_summary()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # --- Top Summary & Controls Card ---
        summary_card = QFrame(self)
        summary_card.setProperty("surface", "card")
        s_layout = QVBoxLayout(summary_card)
        s_layout.setContentsMargins(16, 14, 16, 14)
        s_layout.setSpacing(10)

        top_row = QHBoxLayout()
        top_row.setSpacing(10)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        lbl_title = QLabel("Download Queue", summary_card)
        lbl_title.setProperty("role", "title")
        self.lbl_counts = QLabel("0 active  •  0 queued  •  0 completed  •  0 failed", summary_card)
        self.lbl_counts.setProperty("role", "subtitle")
        title_col.addWidget(lbl_title)
        title_col.addWidget(self.lbl_counts)

        self.btn_start_all = QPushButton("Start / Resume All", summary_card)
        self.btn_start_all.setProperty("variant", "primary")
        self.btn_start_all.clicked.connect(self._engine.resume_all)

        self.btn_pause_all = QPushButton("Pause All", summary_card)
        self.btn_pause_all.setProperty("variant", "secondary")
        self.btn_pause_all.clicked.connect(self._engine.pause_all)

        self.btn_retry_failed = QPushButton("Retry Failed", summary_card)
        self.btn_retry_failed.setProperty("variant", "secondary")
        self.btn_retry_failed.clicked.connect(self._on_retry_failed)

        self.btn_clear_done = QPushButton("Clear Completed", summary_card)
        self.btn_clear_done.setProperty("variant", "subtle_danger")
        self.btn_clear_done.clicked.connect(self._on_clear_completed)

        top_row.addLayout(title_col, stretch=1)
        top_row.addWidget(self.btn_start_all)
        top_row.addWidget(self.btn_pause_all)
        top_row.addWidget(self.btn_retry_failed)
        top_row.addWidget(self.btn_clear_done)
        s_layout.addLayout(top_row)

        prog_row = QHBoxLayout()
        prog_row.setSpacing(10)
        self.global_progress = QProgressBar(summary_card)
        self.global_progress.setRange(0, 100)
        self.global_progress.setValue(0)
        self.global_progress.setTextVisible(False)
        self.lbl_overall_pct = QLabel("0%", summary_card)
        self.lbl_overall_pct.setProperty("role", "mono")
        prog_row.addWidget(self.global_progress, stretch=1)
        prog_row.addWidget(self.lbl_overall_pct)
        s_layout.addLayout(prog_row)
        root.addWidget(summary_card)

        # --- Circuit Breaker Banner (hidden unless tripped) ---
        self.circuit_banner = QFrame(self)
        self.circuit_banner.setProperty("surface", "banner")
        cb_layout = QHBoxLayout(self.circuit_banner)
        cb_layout.setContentsMargins(14, 10, 14, 10)
        cb_layout.setSpacing(10)
        self.lbl_circuit = QLabel("Temporary access restriction detected.", self.circuit_banner)
        self.btn_circuit_reset = QPushButton("Reset / Resume", self.circuit_banner)
        self.btn_circuit_reset.setProperty("variant", "primary")
        self.btn_circuit_reset.clicked.connect(self._engine.reset_circuit_breaker)
        cb_layout.addWidget(self.lbl_circuit, stretch=1)
        cb_layout.addWidget(self.btn_circuit_reset)
        self.circuit_banner.hide()
        root.addWidget(self.circuit_banner)

        # --- Segmented Filter Pill Container ---
        self.model = QueueListModel(self._engine, self)
        self.proxy = QueueFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)

        filter_outer = QHBoxLayout()
        seg_bar = QFrame(self)
        seg_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        seg_bar.setProperty("surface", "segmented_bar")
        filter_row = QHBoxLayout(seg_bar)
        filter_row.setContentsMargins(4, 4, 4, 4)
        filter_row.setSpacing(4)
        self._filter_group = QButtonGroup(self)
        self._filter_group.setExclusive(True)
        self._filter_buttons: dict[str, QPushButton] = {}
        for idx, name in enumerate(_FILTER_PILLS):
            btn = QPushButton(name, seg_bar)
            btn.setCheckable(True)
            btn.setProperty("segmented", True)
            btn.setChecked(idx == 0)
            btn.clicked.connect(lambda _c=False, n=name: self.proxy.set_status_filter(n))
            self._filter_group.addButton(btn)
            self._filter_buttons[name] = btn
            filter_row.addWidget(btn)
        filter_outer.addWidget(seg_bar)
        filter_outer.addStretch()
        root.addLayout(filter_outer)

        # --- Queue List / Empty Stack ---
        self.stack = QStackedWidget(self)
        root.addWidget(self.stack, stretch=1)

        self.empty_state = EmptyStateWidget(
            self._theme,
            icon_name="queue",
            title="Queue is Empty",
            subtitle=(
                "Add a single track or playlist from the Download workspace to start downloading."
            ),
            parent=self,
        )
        self.stack.addWidget(self.empty_state)

        self.delegate = QueueItemDelegate(self._theme.tokens, self)

        self.list_view = QListView(self)
        self.list_view.setModel(self.proxy)
        self.list_view.setItemDelegate(self.delegate)
        self.list_view.setUniformItemSizes(True)
        self.list_view.setMouseTracking(True)
        self.list_view.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.list_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_view.customContextMenuRequested.connect(self._show_context_menu)
        self.stack.addWidget(self.list_view)

    def _wire_signals(self) -> None:
        self.delegate.action_triggered.connect(self._handle_action)
        self._engine.queue_changed.connect(self._update_summary)
        self._engine.job_updated.connect(lambda _jid: self._update_summary())
        self._engine.circuit_breaker_changed.connect(self._on_circuit_breaker_changed)
        self._theme.theme_applied.connect(self._apply_theme)

    def _setup_shortcuts(self) -> None:
        sc_space = QShortcut(QKeySequence(Qt.Key.Key_Space), self.list_view)
        sc_space.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc_space.activated.connect(self._toggle_selected_pause)

        sc_del = QShortcut(QKeySequence(Qt.Key.Key_Delete), self.list_view)
        sc_del.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc_del.activated.connect(self._remove_selected)

    def _apply_theme(self, tokens: ThemeTokens) -> None:
        self.btn_start_all.setIcon(render_svg_icon("play", color=tokens.text_on_accent, size=14))
        self.btn_pause_all.setIcon(render_svg_icon("pause", color=tokens.text_primary, size=14))
        self.btn_retry_failed.setIcon(render_svg_icon("retry", color=tokens.text_primary, size=14))
        self.delegate.set_tokens(tokens)
        self.list_view.viewport().update()

    def _update_summary(self) -> None:
        jobs = self._engine.jobs
        total = len(jobs)
        active = sum(
            1
            for j in jobs
            if j.status
            in (DownloadStatus.DOWNLOADING, DownloadStatus.POST_PROCESSING, DownloadStatus.RETRYING)
        )
        queued = sum(1 for j in jobs if j.status == DownloadStatus.QUEUED)
        completed = sum(
            1 for j in jobs if j.status in (DownloadStatus.COMPLETED, DownloadStatus.SKIPPED)
        )
        failed = sum(1 for j in jobs if j.status == DownloadStatus.FAILED)

        self.lbl_counts.setText(
            f"{active} active  •  {queued} queued  •  {completed} completed  •  {failed} failed"
        )
        pct = int((completed / total) * 100) if total > 0 else 0
        self.global_progress.setValue(pct)
        self.lbl_overall_pct.setText(f"{pct}%")
        self.stack.setCurrentIndex(1 if total > 0 else 0)

    def _on_circuit_breaker_changed(self, is_paused: bool, remaining: float) -> None:
        if is_paused:
            self.lbl_circuit.setText(
                f"Temporary access restriction — queue paused for {max(1, int(remaining))}s."
            )
            self.circuit_banner.show()
        else:
            self.circuit_banner.hide()

    def _on_retry_failed(self) -> None:
        count = self._engine.retry_failed()
        if count > 0:
            self.toast_requested.emit(f"Retrying {count} failed item(s).", "info")
        else:
            self.toast_requested.emit("No retry-eligible failed items found.", "info")

    def _on_clear_completed(self) -> None:
        removed = self._engine.clear_completed()
        if removed > 0:
            self.toast_requested.emit(f"Cleared {removed} finished item(s).", "info")

    def _selected_job(self) -> DownloadJob | None:
        idx = self.list_view.currentIndex()
        if not idx.isValid():
            return None
        job = idx.data(int(QueueRoles.JOB))
        return job if isinstance(job, DownloadJob) else None

    def _toggle_selected_pause(self) -> None:
        job = self._selected_job()
        if job is None:
            return
        if job.status == DownloadStatus.PAUSED:
            self._engine.resume_job(job.job_id)
        elif job.status.is_active:
            self._engine.pause_job(job.job_id)

    def _remove_selected(self) -> None:
        job = self._selected_job()
        if job is not None:
            self._engine.remove_job(job.job_id)

    def _handle_action(self, job_id: str, action: str) -> None:
        job = self._engine.get_job(job_id)
        if job is None:
            return
        if action == "start":
            self._engine.start_job(job_id)
        elif action == "pause":
            self._engine.pause_job(job_id)
        elif action == "resume":
            self._engine.resume_job(job_id)
        elif action == "cancel":
            self._engine.cancel_job(job_id)
        elif action == "retry":
            self._engine.retry_job(job_id)
        elif action == "open":
            if not self._library.open_file(job.file_path):
                self.toast_requested.emit("File not found on disk.", "warning")
        elif action == "reveal":
            if not self._library.reveal_in_folder(job.file_path):
                self.toast_requested.emit("File not found on disk.", "warning")
        elif action == "error":
            self._open_error_dialog(job)
        elif action == "remove":
            self._engine.remove_job(job_id)

    def _open_error_dialog(self, job: DownloadJob) -> None:
        dlg = ErrorDetailDialog(job, self)
        dlg.copied.connect(lambda msg: self.toast_requested.emit(msg, "info"))
        dlg.exec()

    def _show_context_menu(self, pos: QPoint) -> None:
        idx: QModelIndex = self.list_view.indexAt(pos)
        if not idx.isValid():
            return
        job = idx.data(int(QueueRoles.JOB))
        if not isinstance(job, DownloadJob):
            return

        menu = QMenu(self)
        for action_name in QueueItemDelegate.actions_for_job(job):
            label = {
                "start": "Start Now",
                "pause": "Pause",
                "resume": "Resume",
                "cancel": "Cancel",
                "retry": "Retry",
                "open": "Open File",
                "reveal": "Reveal in Folder",
                "error": "View Error Details",
                "remove": "Remove from Queue",
            }[action_name]
            act = menu.addAction(label)
            act.triggered.connect(
                lambda _c=False, a=action_name: self._handle_action(job.job_id, a)
            )

        if job.status == DownloadStatus.QUEUED:
            menu.addSeparator()
            act_top = menu.addAction("Move to Top")
            act_top.triggered.connect(lambda: self._engine.reorder_job(job.job_id, 0))

        menu.exec(self.list_view.viewport().mapToGlobal(pos))
