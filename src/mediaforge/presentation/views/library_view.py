"""Visual Local Library view with debounced search, async cover art, and Detail Drawer."""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mediaforge.application.library_service import LibraryService
from mediaforge.application.queue_engine import QueueEngine
from mediaforge.domain.models import DownloadJob, FileStatus, MediaType
from mediaforge.presentation.delegates.library_delegate import LibraryCardDelegate
from mediaforge.presentation.models.library_model import LibraryListModel, LibraryRoles
from mediaforge.presentation.theme.icons import render_svg_icon
from mediaforge.presentation.theme.theme_manager import ThemeManager
from mediaforge.presentation.theme.tokens import ThemeTokens
from mediaforge.presentation.widgets.common import EmptyStateWidget, StatusPill


def _fmt_size(num: int) -> str:
    if num <= 0:
        return "Unknown"
    val = float(num)
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024.0:
            return f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{val:.1f} TB"


def _fmt_dur(seconds: int) -> str:
    if seconds <= 0:
        return "Unknown"
    hrs, rem = divmod(seconds, 3600)
    mins, secs = divmod(rem, 60)
    return f"{hrs}:{mins:02d}:{secs:02d}" if hrs > 0 else f"{mins:02d}:{secs:02d}"


class LibraryView(QWidget):
    """Responsive grid library paired with a collapsible metadata Detail Drawer."""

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
        self._category: MediaType | None = None
        self._selected_job: DownloadJob | None = None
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

        # Toolbar
        top = QHBoxLayout()
        top.setSpacing(10)
        lbl = QLabel("Library", self)
        lbl.setProperty("role", "title")
        top.addWidget(lbl)
        top.addStretch()

        self.btn_verify = QPushButton("Verify Files", self)
        self.btn_verify.setProperty("variant", "secondary")
        self.btn_verify.clicked.connect(self._verify_files)
        top.addWidget(self.btn_verify)
        root.addLayout(top)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.txt_search = QLineEdit(self)
        self.txt_search.setPlaceholderText("Search library by title, artist, album...")
        self.txt_search.setClearButtonEnabled(True)
        self.txt_search.textChanged.connect(lambda _t: self._search_timer.start())

        seg_bar = QFrame(self)
        seg_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        seg_bar.setProperty("surface", "segmented_bar")
        seg_lay = QHBoxLayout(seg_bar)
        seg_lay.setContentsMargins(4, 4, 4, 4)
        seg_lay.setSpacing(4)

        self._cat_group = QButtonGroup(self)
        self._cat_group.setExclusive(True)
        for idx, (label, cat) in enumerate(
            [("All", None), ("Audio", MediaType.AUDIO), ("Video", MediaType.VIDEO)]
        ):
            btn = QPushButton(label, seg_bar)
            btn.setCheckable(True)
            btn.setProperty("segmented", True)
            btn.setChecked(idx == 0)
            btn.clicked.connect(lambda _c=False, c=cat: self._set_category(c))
            self._cat_group.addButton(btn)
            seg_lay.addWidget(btn)

        self.cmb_sort = QComboBox(self)
        self.cmb_sort.addItems(["Newest", "Oldest", "Title", "Size"])
        self.cmb_sort.currentTextChanged.connect(lambda _s: self.refresh())

        bar.addWidget(self.txt_search, stretch=1)
        bar.addWidget(seg_bar)
        bar.addWidget(self.cmb_sort)
        root.addLayout(bar)

        # Content Row: Grid + Collapsible Detail Drawer
        body = QHBoxLayout()
        body.setSpacing(14)

        self.stack = QStackedWidget(self)
        self.empty_state = EmptyStateWidget(
            self._theme,
            icon_name="library",
            title="Your Local Library is Empty",
            subtitle="Completed downloads appear here with cover art and quick local playback.",
            cta_label="Go to Download",
            cta_variant="secondary",
            parent=self,
        )
        self.empty_state.cta_clicked.connect(self.navigate_to_download.emit)
        self.stack.addWidget(self.empty_state)

        self.model = LibraryListModel(self._library, parent=self)
        self.delegate = LibraryCardDelegate(self._theme.tokens, self)

        self.grid_view = QListView(self)
        self.grid_view.setModel(self.model)
        self.grid_view.setItemDelegate(self.delegate)
        self.grid_view.setViewMode(QListView.ViewMode.IconMode)
        self.grid_view.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid_view.setMovement(QListView.Movement.Static)
        self.grid_view.setUniformItemSizes(True)
        self.grid_view.setSpacing(4)
        self.grid_view.setMouseTracking(True)
        self.grid_view.clicked.connect(self._on_card_clicked)
        self.grid_view.doubleClicked.connect(self._on_card_double_clicked)
        self.stack.addWidget(self.grid_view)

        body.addWidget(self.stack, stretch=1)
        body.addWidget(self._build_detail_drawer())
        root.addLayout(body, stretch=1)

    def _build_detail_drawer(self) -> QFrame:
        self.drawer = QFrame(self)
        self.drawer.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.drawer.setProperty("surface", "card")
        self.drawer.setFixedWidth(304)
        d_layout = QVBoxLayout(self.drawer)
        d_layout.setContentsMargins(16, 14, 16, 16)
        d_layout.setSpacing(12)

        head = QHBoxLayout()
        lbl_d = QLabel("Media Details", self.drawer)
        lbl_d.setProperty("role", "section")
        self.btn_close_drawer = QToolButton(self.drawer)
        self.btn_close_drawer.setProperty("variant", "ghost")
        self.btn_close_drawer.setProperty("icon_only", True)
        self.btn_close_drawer.setFixedSize(26, 26)
        self.btn_close_drawer.clicked.connect(self.drawer.hide)
        head.addWidget(lbl_d)
        head.addStretch()
        head.addWidget(self.btn_close_drawer)
        d_layout.addLayout(head)

        self.lbl_drawer_thumb = QLabel("No Cover", self.drawer)
        self.lbl_drawer_thumb.setFixedSize(272, 153)
        self.lbl_drawer_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_drawer_thumb.setProperty("surface", "elevated")
        d_layout.addWidget(self.lbl_drawer_thumb)

        self.lbl_drawer_title = QLabel("-", self.drawer)
        self.lbl_drawer_title.setProperty("role", "section")
        self.lbl_drawer_title.setWordWrap(True)
        self.lbl_drawer_title.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum
        )
        d_layout.addWidget(self.lbl_drawer_title)

        self.pill_drawer_status = StatusPill("Available", variant="success", parent=self.drawer)
        d_layout.addWidget(self.pill_drawer_status)

        self.lbl_drawer_meta = QLabel("-", self.drawer)
        self.lbl_drawer_meta.setProperty("role", "subtitle")
        self.lbl_drawer_meta.setWordWrap(True)
        d_layout.addWidget(self.lbl_drawer_meta)

        self.lbl_drawer_path = QLabel("-", self.drawer)
        self.lbl_drawer_path.setProperty("role", "mono")
        self.lbl_drawer_path.setWordWrap(True)
        d_layout.addWidget(self.lbl_drawer_path)

        d_layout.addStretch()

        self.btn_open = QPushButton("Open File", self.drawer)
        self.btn_open.setProperty("variant", "primary")
        self.btn_open.clicked.connect(self._open_selected)

        self.btn_reveal = QPushButton("Reveal in Folder", self.drawer)
        self.btn_reveal.setProperty("variant", "secondary")
        self.btn_reveal.clicked.connect(self._reveal_selected)

        self.btn_redownload = QPushButton("Re-download / Retry", self.drawer)
        self.btn_redownload.setProperty("variant", "secondary")
        self.btn_redownload.clicked.connect(self._redownload_selected)

        self.btn_remove = QPushButton("Remove from Library", self.drawer)
        self.btn_remove.setProperty("variant", "subtle_danger")
        self.btn_remove.clicked.connect(self._remove_selected)

        d_layout.addWidget(self.btn_open)
        d_layout.addWidget(self.btn_reveal)
        d_layout.addWidget(self.btn_redownload)
        d_layout.addWidget(self.btn_remove)

        self.drawer.hide()
        return self.drawer

    def _wire_signals(self) -> None:
        self._library.library_loaded.connect(self._on_library_loaded)
        self._library.files_verified.connect(self._on_files_verified)
        self._library.thumbnail_ready.connect(self._on_drawer_thumbnail)
        self._theme.theme_applied.connect(self._apply_theme)

    def _apply_theme(self, tokens: ThemeTokens) -> None:
        self.btn_close_drawer.setIcon(
            render_svg_icon("close", color=tokens.text_secondary, size=14)
        )
        self.btn_verify.setIcon(render_svg_icon("check", color=tokens.text_primary, size=14))
        self.delegate.set_tokens(tokens)
        self.grid_view.viewport().update()

    def _set_category(self, category: MediaType | None) -> None:
        self._category = category
        self.refresh()

    def refresh(self) -> None:
        self._library.query_library_async(
            query=self.txt_search.text().strip(),
            media_type=self._category,
            sort_by=self.cmb_sort.currentText(),
            limit=200,
        )

    def _on_library_loaded(self, rows: object) -> None:
        jobs: list[DownloadJob] = rows if isinstance(rows, list) else []
        self.model.set_jobs(jobs)
        self.stack.setCurrentIndex(1 if jobs else 0)
        if self._selected_job is not None:
            match = next((j for j in jobs if j.job_id == self._selected_job.job_id), None)
            if match is None:
                self._selected_job = None
                self.drawer.hide()
            else:
                self._show_drawer(match)

    def _verify_files(self) -> None:
        self._library.verify_files_async(self.model.jobs())

    def _on_files_verified(self, changes: object) -> None:
        if not isinstance(changes, dict):
            return
        self.model.apply_file_status_changes(changes)
        if self._selected_job is not None and self._selected_job.job_id in changes:
            self._selected_job.file_status = changes[self._selected_job.job_id]
            self._show_drawer(self._selected_job)
        if changes:
            self.toast_requested.emit(f"Updated file status for {len(changes)} item(s).", "info")

    def _on_card_clicked(self, index: QModelIndex) -> None:
        job = index.data(int(LibraryRoles.JOB))
        if isinstance(job, DownloadJob):
            self._show_drawer(job)

    def _on_card_double_clicked(self, index: QModelIndex) -> None:
        job = index.data(int(LibraryRoles.JOB))
        if isinstance(job, DownloadJob) and not self._library.open_file(job.file_path):
            self.toast_requested.emit("File not found on disk.", "warning")

    def _show_drawer(self, job: DownloadJob) -> None:
        self._selected_job = job
        self.lbl_drawer_title.setText(job.title)

        if job.file_status == FileStatus.MISSING:
            self.pill_drawer_status.set_status("File Missing", variant="danger")
        elif job.file_status == FileStatus.AVAILABLE:
            self.pill_drawer_status.set_status("Available", variant="success")
        else:
            self.pill_drawer_status.set_status("Unverified", variant="neutral")

        fmt = (
            job.config.audio_format.upper()
            if job.config.media_type == MediaType.AUDIO
            else job.config.video_container.upper()
        )
        lines = [
            f"Artist: {job.artist or job.uploader or 'Unknown'}",
            f"Album: {job.album or job.playlist_title or '-'}",
            f"Format: {job.config.media_type.value} • {fmt}",
            f"Size: {_fmt_size(job.file_size)}  •  Duration: {_fmt_dur(job.duration)}",
        ]
        self.lbl_drawer_meta.setText("\n".join(lines))
        self.lbl_drawer_path.setText(job.file_path or "No path recorded")

        pm = self.model.get_or_request_thumbnail(job.media_id)
        self._set_drawer_pixmap(pm)
        self.drawer.show()

    def _on_drawer_thumbnail(self, media_id: str, data: bytes) -> None:
        if self._selected_job is None or self._selected_job.media_id != media_id:
            return
        pm = QPixmap()
        if pm.loadFromData(data):
            self._set_drawer_pixmap(pm)

    def _set_drawer_pixmap(self, pm: QPixmap | None) -> None:
        if pm is not None and not pm.isNull():
            target = self.lbl_drawer_thumb.size()
            scaled = pm.scaled(
                target,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = max(0, (scaled.width() - target.width()) // 2)
            y = max(0, (scaled.height() - target.height()) // 2)
            cropped = scaled.copy(x, y, target.width(), target.height())
            self.lbl_drawer_thumb.setPixmap(cropped)
            self.lbl_drawer_thumb.setText("")
        else:
            self.lbl_drawer_thumb.setPixmap(QPixmap())
            self.lbl_drawer_thumb.setText("No Cover Art")

    def _open_selected(self) -> None:
        if self._selected_job and not self._library.open_file(self._selected_job.file_path):
            self.toast_requested.emit("File not found on disk.", "warning")

    def _reveal_selected(self) -> None:
        if self._selected_job and not self._library.reveal_in_folder(self._selected_job.file_path):
            self.toast_requested.emit("File not found on disk.", "warning")

    def _redownload_selected(self) -> None:
        if self._selected_job is None:
            return
        # Reset status and enqueue fresh copy
        new_job = DownloadJob(
            job_id=f"redl-{self._selected_job.job_id[:8]}-{len(self._queue.jobs)}",
            media_id=self._selected_job.media_id,
            source_url=self._selected_job.source_url,
            title=self._selected_job.title,
            config=self._selected_job.config,
            uploader=self._selected_job.uploader,
            channel=self._selected_job.channel,
            artist=self._selected_job.artist,
            album=self._selected_job.album,
            playlist_id=self._selected_job.playlist_id,
            playlist_title=self._selected_job.playlist_title,
            playlist_index=self._selected_job.playlist_index,
            duration=self._selected_job.duration,
        )
        report = self._queue.enqueue_jobs([new_job])
        if report.added_ids:
            self._queue.start()
            self.toast_requested.emit(f"Queued re-download: {new_job.title}", "success")
            self.navigate_to_queue.emit()
        else:
            self.toast_requested.emit("File already exists or is already in queue.", "info")

    def _remove_selected(self) -> None:
        if self._selected_job is None:
            return
        self._library.delete_history_item(self._selected_job.job_id)
        self._selected_job = None
        self.drawer.hide()
        self.refresh()
        self.toast_requested.emit("Removed record from library (file on disk kept).", "info")
