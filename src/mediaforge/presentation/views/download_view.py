"""Download & virtualized Playlist workspace view."""

from __future__ import annotations

import os

from PySide6.QtCore import QEvent, QObject, QStringListModel, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QCompleter,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mediaforge.application.analyzer_service import AnalyzerService
from mediaforge.application.job_factory import FormatSelection, JobFactory
from mediaforge.application.library_service import LibraryService
from mediaforge.application.queue_engine import QueueEngine
from mediaforge.application.settings_service import SettingsService
from mediaforge.domain.models import MediaInfo, PrecheckResult, PrecheckState
from mediaforge.domain.naming import parse_batch_urls
from mediaforge.presentation.delegates.playlist_delegate import PlaylistItemDelegate
from mediaforge.presentation.models.playlist_model import (
    PlaylistFilterProxyModel,
    PlaylistListModel,
)
from mediaforge.presentation.theme.icons import render_svg_icon
from mediaforge.presentation.theme.theme_manager import ThemeManager
from mediaforge.presentation.theme.tokens import ThemeTokens
from mediaforge.presentation.widgets.batch_urls_dialog import BatchUrlsDialog
from mediaforge.presentation.widgets.common import DropZoneEmptyCard, StatusPill, repolish
from mediaforge.presentation.widgets.format_panel import FormatPanel


def _format_duration(seconds: int) -> str:
    if seconds <= 0:
        return "Live / Unknown"
    hrs, rem = divmod(seconds, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


class DownloadView(QWidget):
    """Primary workspace for URL analysis, single-media download, and virtualized playlists."""

    toast_requested = Signal(str, str)  # (message, level)
    navigate_to_queue = Signal()
    customize_profile_requested = Signal(str)  # profile_name

    def __init__(
        self,
        analyzer_service: AnalyzerService,
        queue_engine: QueueEngine,
        library_service: LibraryService,
        settings_service: SettingsService,
        theme_manager: ThemeManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._analyzer = analyzer_service
        self._queue = queue_engine
        self._library = library_service
        self._settings = settings_service
        self._theme = theme_manager

        self._current_media: MediaInfo | None = None
        self._current_prechecks: dict[str, PrecheckResult] = {}
        self._is_analyzing = False
        self._quick_download_pending = False
        self._last_auto_pasted_url = ""

        self._url_hint_timer = QTimer(self)
        self._url_hint_timer.setSingleShot(True)
        self._url_hint_timer.setInterval(4000)

        self._build_ui()
        self._wire_signals()
        self._refresh_url_completer()
        self._apply_theme(self._theme.tokens)

    def _build_ui(self) -> None:
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("surface", "canvas")

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(16)

        # --- Hero URL Command Bar ---
        hero = QFrame(self)
        hero.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        hero.setProperty("surface", "card")
        hero_layout = QVBoxLayout(hero)
        hero_layout.setContentsMargins(16, 14, 16, 14)
        hero_layout.setSpacing(10)

        bar_row = QHBoxLayout()
        bar_row.setSpacing(8)

        self.txt_url = QLineEdit(hero)
        self.txt_url.setPlaceholderText("Paste a YouTube or media URL to analyze (Ctrl+L)...")
        self.txt_url.setClearButtonEnabled(True)
        self.txt_url.returnPressed.connect(self.trigger_analyze)
        self.txt_url.installEventFilter(self)

        self._completer_model = QStringListModel(self)
        self._completer = QCompleter(self._completer_model, self)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.txt_url.setCompleter(self._completer)

        self.btn_paste = QToolButton(hero)
        self.btn_paste.setProperty("variant", "secondary")
        self.btn_paste.setProperty("icon_only", True)
        self.btn_paste.setFixedSize(34, 34)
        self.btn_paste.setToolTip("Paste from Clipboard")
        self.btn_paste.clicked.connect(self._paste_from_clipboard)

        self.btn_analyze = QPushButton("Analyze", hero)
        self.btn_analyze.setProperty("variant", "primary")
        self.btn_analyze.setMinimumWidth(104)
        self.btn_analyze.clicked.connect(self._on_analyze_button_clicked)

        self.btn_quick_dl = QPushButton("Quick Download", hero)
        self.btn_quick_dl.setProperty("variant", "secondary")
        self.btn_quick_dl.clicked.connect(self.trigger_quick_download)

        self.btn_batch_urls = QPushButton("Batch URLs", hero)
        self.btn_batch_urls.setProperty("variant", "secondary")
        self.btn_batch_urls.setToolTip(
            "Paste multiple newline-separated URLs to queue in one click"
        )
        self.btn_batch_urls.clicked.connect(lambda: self.open_batch_urls_dialog())

        bar_row.addWidget(self.txt_url, stretch=1)
        bar_row.addWidget(self.btn_paste)
        bar_row.addWidget(self.btn_analyze)
        bar_row.addWidget(self.btn_quick_dl)
        bar_row.addWidget(self.btn_batch_urls)
        hero_layout.addLayout(bar_row)

        self.lbl_url_hint = QLabel("", hero)
        self.lbl_url_hint.setProperty("role", "subtitle")
        self.lbl_url_hint.hide()
        self.txt_url.textEdited.connect(lambda _t: self.lbl_url_hint.hide())
        self._url_hint_timer.timeout.connect(self.lbl_url_hint.hide)
        hero_layout.addWidget(self.lbl_url_hint)

        self.progress_analyze = QProgressBar(hero)
        self.progress_analyze.setRange(0, 0)
        self.progress_analyze.setVisible(False)
        hero_layout.addWidget(self.progress_analyze)

        root.addWidget(hero)

        # --- Content Body Stack ---
        self.stack = QStackedWidget(self)
        self.stack.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.stack.setProperty("surface", "canvas")
        root.addWidget(self.stack, stretch=1)

        # Page 0: Anchored Drop-Zone Empty State
        self.drop_zone = DropZoneEmptyCard(self._theme, parent=self)
        self.empty_state = self.drop_zone
        self.stack.addWidget(self.drop_zone)

        # Page 1: Single Media View
        self._build_single_page()

        # Page 2: Virtualized Playlist View
        self._build_playlist_page()

        self.stack.setCurrentIndex(0)

    def _build_single_page(self) -> None:
        scroll = QScrollArea(self)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        container = QWidget(scroll)
        container.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        container.setProperty("surface", "canvas")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        # Media Preview Card
        card = QFrame(container)
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        card.setProperty("surface", "card")
        card_layout = QHBoxLayout(card)
        card_layout.setContentsMargins(16, 16, 16, 16)
        card_layout.setSpacing(18)

        self.lbl_thumb = QLabel("No Preview", card)
        self.lbl_thumb.setFixedSize(240, 135)
        self.lbl_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_thumb.setProperty("surface", "elevated")

        meta_col = QVBoxLayout()
        meta_col.setSpacing(6)

        self.lbl_single_title = QLabel("-", card)
        self.lbl_single_title.setProperty("role", "section")
        self.lbl_single_title.setWordWrap(True)

        self.lbl_single_channel = QLabel("-", card)
        self.lbl_single_channel.setProperty("role", "subtitle")

        pills_row = QHBoxLayout()
        pills_row.setSpacing(8)
        self.pill_duration = StatusPill("00:00", variant="neutral", parent=card)
        self.pill_single_precheck = StatusPill("Ready", variant="accent", parent=card)
        pills_row.addWidget(self.pill_duration)
        pills_row.addWidget(self.pill_single_precheck)
        pills_row.addStretch()

        meta_col.addWidget(self.lbl_single_title)
        meta_col.addWidget(self.lbl_single_channel)
        meta_col.addLayout(pills_row)
        meta_col.addStretch()

        card_layout.addWidget(self.lbl_thumb, alignment=Qt.AlignmentFlag.AlignTop)
        card_layout.addLayout(meta_col, stretch=1)
        layout.addWidget(card)

        # Single Media Format Panel
        self.single_format_panel = FormatPanel(
            self._settings,
            self._theme,
            is_playlist_mode=False,
            parent=container,
        )
        self.single_format_panel.customize_profile_requested.connect(
            self.customize_profile_requested.emit
        )
        layout.addWidget(self.single_format_panel)

        # Action Row (centered)
        actions = QHBoxLayout()
        actions.setSpacing(12)
        actions.addStretch()
        self.btn_single_add_queue = QPushButton("Add to Queue", container)
        self.btn_single_add_queue.setProperty("variant", "secondary")
        self.btn_single_add_queue.clicked.connect(lambda: self._enqueue_single(start_now=False))

        self.btn_single_download = QPushButton("Download Now", container)
        self.btn_single_download.setProperty("variant", "primary")
        self.btn_single_download.clicked.connect(lambda: self._enqueue_single(start_now=True))

        actions.addWidget(self.btn_single_add_queue)
        actions.addWidget(self.btn_single_download)
        actions.addStretch()
        layout.addLayout(actions)
        layout.addStretch()

        scroll.setWidget(container)
        self.stack.addWidget(scroll)

    def _build_playlist_page(self) -> None:
        page = QWidget(self)
        page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        page.setProperty("surface", "canvas")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        # Playlist Header
        header_card = QFrame(page)
        header_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        header_card.setProperty("surface", "card")
        h_layout = QHBoxLayout(header_card)
        h_layout.setContentsMargins(16, 12, 16, 12)
        h_layout.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.lbl_pl_title = QLabel("Playlist", header_card)
        self.lbl_pl_title.setProperty("role", "section")
        self.lbl_pl_stats = QLabel("0 items", header_card)
        self.lbl_pl_stats.setProperty("role", "subtitle")
        title_col.addWidget(self.lbl_pl_title)
        title_col.addWidget(self.lbl_pl_stats)

        self.pill_pl_selected = StatusPill("Selected: 0 / 0", variant="accent", parent=header_card)
        self.btn_toggle_pl_opts = QPushButton("Download Options", header_card)
        self.btn_toggle_pl_opts.setProperty("variant", "secondary")
        self.btn_toggle_pl_opts.setCheckable(True)
        self.btn_toggle_pl_opts.setChecked(False)
        self.btn_toggle_pl_opts.toggled.connect(self._toggle_playlist_options)

        h_layout.addLayout(title_col, stretch=1)
        h_layout.addWidget(self.pill_pl_selected)
        h_layout.addWidget(self.btn_toggle_pl_opts)
        layout.addWidget(header_card)

        # Search & Filter Toolbar
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.txt_pl_search = QLineEdit(page)
        self.txt_pl_search.setPlaceholderText("Filter playlist by title or artist...")
        self.txt_pl_search.setClearButtonEnabled(True)

        self.cmb_pl_filter = QComboBox(page)
        self.cmb_pl_filter.addItems(["All", "New Only", "Downloaded", "In Queue"])

        self.btn_pl_select_new = QPushButton("Select New", page)
        self.btn_pl_select_new.setProperty("variant", "secondary")
        self.btn_pl_select_all = QPushButton("Select All", page)
        self.btn_pl_select_all.setProperty("variant", "secondary")
        self.btn_pl_clear = QPushButton("Clear", page)
        self.btn_pl_clear.setProperty("variant", "subtle_danger")

        toolbar.addWidget(self.txt_pl_search, stretch=1)
        toolbar.addWidget(self.cmb_pl_filter)
        toolbar.addWidget(self.btn_pl_select_new)
        toolbar.addWidget(self.btn_pl_select_all)
        toolbar.addWidget(self.btn_pl_clear)
        layout.addLayout(toolbar)

        # Virtualized QListView
        self.playlist_model = PlaylistListModel(self)
        self.playlist_proxy = PlaylistFilterProxyModel(self)
        self.playlist_proxy.setSourceModel(self.playlist_model)
        self.playlist_delegate = PlaylistItemDelegate(self._theme.tokens, self)

        self.playlist_list = QListView(page)
        self.playlist_list.setProperty("surface", "card")
        self.playlist_list.setModel(self.playlist_proxy)
        self.playlist_list.setItemDelegate(self.playlist_delegate)
        self.playlist_list.setUniformItemSizes(True)
        self.playlist_list.setMouseTracking(True)
        self.playlist_list.setSelectionMode(QListView.SelectionMode.SingleSelection)
        self.playlist_list.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        layout.addWidget(self.playlist_list, stretch=1)

        # Docked/Collapsible Playlist FormatPanel (collapsed by default to maximize list space)
        self.playlist_format_panel = FormatPanel(
            self._settings,
            self._theme,
            is_playlist_mode=True,
            parent=page,
        )
        self.playlist_format_panel.customize_profile_requested.connect(
            self.customize_profile_requested.emit
        )
        self.playlist_format_panel.configuration_changed.connect(
            self._update_playlist_options_summary
        )
        self.playlist_format_panel.hide()
        layout.addWidget(self.playlist_format_panel)

        # Compact 1-line summary bar shown above bottom action bar
        self.pl_options_bar = QFrame(page)
        self.pl_options_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.pl_options_bar.setProperty("surface", "card")
        sum_lay = QHBoxLayout(self.pl_options_bar)
        sum_lay.setContentsMargins(14, 8, 12, 8)
        sum_lay.setSpacing(10)

        self.lbl_pl_options_summary = QLabel("", self.pl_options_bar)
        self.lbl_pl_options_summary.setProperty("role", "subtitle")
        self.btn_pl_change_opts = QPushButton("Change Options", self.pl_options_bar)
        self.btn_pl_change_opts.setProperty("variant", "secondary")
        self.btn_pl_change_opts.clicked.connect(self.btn_toggle_pl_opts.toggle)

        sum_lay.addWidget(self.lbl_pl_options_summary, stretch=1)
        sum_lay.addWidget(self.btn_pl_change_opts)
        layout.addWidget(self.pl_options_bar)
        self._update_playlist_options_summary()

        # Sticky Bottom Action Bar (centered)
        bottom = QHBoxLayout()
        bottom.setSpacing(12)
        bottom.addStretch()

        self.btn_pl_add_queue = QPushButton("Add 0 Selected to Queue", page)
        self.btn_pl_add_queue.setProperty("variant", "secondary")
        self.btn_pl_add_queue.setEnabled(False)
        self.btn_pl_add_queue.clicked.connect(lambda: self._enqueue_playlist(start_now=False))

        self.btn_pl_download_now = QPushButton("Download 0 Selected Now", page)
        self.btn_pl_download_now.setProperty("variant", "primary")
        self.btn_pl_download_now.setEnabled(False)
        self.btn_pl_download_now.clicked.connect(lambda: self._enqueue_playlist(start_now=True))

        bottom.addWidget(self.btn_pl_add_queue)
        bottom.addWidget(self.btn_pl_download_now)
        bottom.addStretch()
        layout.addLayout(bottom)

        # Wire playlist controls
        self.txt_pl_search.textChanged.connect(self.playlist_proxy.set_search_text)
        self.cmb_pl_filter.currentTextChanged.connect(self.playlist_proxy.set_status_filter)
        self.btn_pl_select_new.clicked.connect(
            lambda: self.playlist_model.select_new_only(self.playlist_proxy.visible_source_rows())
        )
        self.btn_pl_select_all.clicked.connect(
            lambda: self.playlist_model.select_all(self.playlist_proxy.visible_source_rows())
        )
        self.btn_pl_clear.clicked.connect(self.playlist_model.deselect_all)
        self.playlist_model.selection_count_changed.connect(self._on_playlist_selection_changed)

        self.stack.addWidget(page)

    def _wire_signals(self) -> None:
        self._analyzer.analysis_started.connect(self._on_analysis_started)
        self._analyzer.analysis_finished.connect(self._on_analysis_finished)
        self._analyzer.analysis_failed.connect(self._on_analysis_failed)
        self._library.thumbnail_ready.connect(self._on_thumbnail_ready)
        self._settings.url_history_changed.connect(self._refresh_url_completer)
        self._theme.theme_applied.connect(self._apply_theme)

    def _apply_theme(self, tokens: ThemeTokens) -> None:
        self.btn_paste.setIcon(render_svg_icon("paste", color=tokens.text_primary, size=15))
        self.btn_quick_dl.setIcon(render_svg_icon("sparkles", color=tokens.accent, size=15))
        self.btn_toggle_pl_opts.setIcon(
            render_svg_icon("sliders", color=tokens.text_secondary, size=14)
        )
        self.playlist_delegate.set_tokens(tokens)
        self.playlist_list.viewport().update()

    def _refresh_url_completer(self) -> None:
        self._completer_model.setStringList(self._settings.get_url_history())

    # --- Public Helpers ---

    def focus_url_input(self) -> None:
        self.txt_url.setFocus()
        self.txt_url.selectAll()

    def load_url(self, url: str, *, auto_analyze: bool = True) -> None:
        self.lbl_url_hint.hide()
        self.txt_url.setText(url.strip())
        self.txt_url.setCursorPosition(0)
        if auto_analyze:
            self.trigger_analyze()

    def apply_auto_pasted_url(self, url: str) -> bool:
        """Populate URL bar on window focus if empty or unchanged since last auto-paste."""
        clean = url.strip()
        if not clean or clean == self._last_auto_pasted_url:
            return False
        current = self.txt_url.text().strip()
        if current and current != self._last_auto_pasted_url:
            return False
        self._last_auto_pasted_url = clean
        self.txt_url.setText(clean)
        self.txt_url.setCursorPosition(0)
        self.lbl_url_hint.setText("Pasted URL from clipboard")
        self.lbl_url_hint.show()
        self._url_hint_timer.start()
        return True

    def open_batch_urls_dialog(self, initial_text: str = "") -> None:
        """Open multi-URL paste dialog and enqueue all valid URLs with the chosen profile."""
        profiles = self._settings.list_profiles()
        profile_names = [p.name for p in profiles]
        if not profile_names:
            self.toast_requested.emit("No download profiles configured.", "error")
            return
        active_prof = self.single_format_panel.active_profile()
        default_prof = (
            active_prof.name
            if active_prof is not None
            else str(
                self._settings.get_setting("quick_download", "default_profile", profile_names[0])
                or profile_names[0]
            )
        )
        dlg = BatchUrlsDialog(
            profile_names,
            default_profile=default_prof,
            initial_text=initial_text,
            parent=self,
        )
        if not dlg.exec() or not dlg.urls:
            return

        prof = self._settings.get_profile(dlg.selected_profile_name) or profiles[0]
        base_sel = self.single_format_panel.current_selection()
        selection = FormatSelection(
            profile_name=prof.name,
            media_type=prof.media_type,
            format_selector=JobFactory.default_selector_for_profile(prof),
            audio_format=prof.audio_format,
            video_quality=prof.video_quality,
            metadata_enabled=prof.metadata_enabled,
            cover_enabled=prof.cover_enabled,
            use_playlist_as_album=prof.use_playlist_as_album,
            output_dir=prof.output_dir or base_sel.output_dir,
            sponsorblock_remove=base_sel.sponsorblock_remove or prof.sponsorblock_remove,
            embed_chapters=base_sel.embed_chapters or prof.embed_chapters,
            download_subtitles=base_sel.download_subtitles or prof.download_subtitles,
        )
        jobs = JobFactory.from_batch_urls(
            dlg.urls,
            selection,
            profile=prof,
            settings=self._settings,
        )
        report = self._queue.enqueue_jobs(jobs)
        added = len(report.added_ids)
        skipped = len(report.skipped_duplicate_ids)
        if added > 0:
            if dlg.start_immediately:
                self._queue.start()
            msg = f"Queued {added} URL(s) ({prof.name})" + (
                f" · {skipped} duplicate skipped" if skipped else ""
            )
            self.toast_requested.emit(msg, "success")
            self.navigate_to_queue.emit()
        else:
            self.toast_requested.emit("All pasted URLs are already downloaded or queued.", "info")

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is self.txt_url and event.type() == QEvent.Type.KeyPress:
            key_event = event
            if isinstance(key_event, QKeyEvent) and key_event.matches(
                QKeySequence.StandardKey.Paste
            ):
                cb = QApplication.clipboard()
                if cb is not None:
                    raw = cb.text()
                    if "\n" in raw and len(parse_batch_urls(raw)) > 1:
                        self.open_batch_urls_dialog(raw)
                        return True
        return super().eventFilter(watched, event)

    def trigger_analyze(self) -> None:
        url = self.txt_url.text().strip()
        if not url:
            self.toast_requested.emit("Please enter a media or playlist URL first.", "warning")
            return
        self._quick_download_pending = False
        self._analyzer.analyze(url)

    def trigger_quick_download(self) -> None:
        url = self.txt_url.text().strip()
        if not url:
            self.toast_requested.emit("Please enter a URL for Quick Download.", "warning")
            return
        self._quick_download_pending = True
        self._analyzer.analyze(url)

    # --- Internal Slots ---

    def _paste_from_clipboard(self) -> None:
        cb = QApplication.clipboard()
        if cb is None:
            return
        raw = cb.text()
        text = raw.strip()
        if not text:
            return
        batch = parse_batch_urls(raw)
        if len(batch) > 1:
            self.open_batch_urls_dialog(raw)
            return
        self.lbl_url_hint.hide()
        self.txt_url.setText(batch[0] if batch else text)
        self.txt_url.setCursorPosition(0)
        if bool(self._settings.get_setting("input", "auto_analyze_paste", True)):
            self.trigger_analyze()

    def _on_analyze_button_clicked(self) -> None:
        if self._is_analyzing:
            self._quick_download_pending = False
            self._analyzer.cancel()
            self._set_analyzing(False)
            self.toast_requested.emit("Analysis cancelled.", "info")
        else:
            self.trigger_analyze()

    def _set_analyzing(self, active: bool) -> None:
        self._is_analyzing = active
        self.progress_analyze.setVisible(active)
        self.btn_quick_dl.setEnabled(not active)
        if active:
            self.btn_analyze.setText("Cancel")
            self.btn_analyze.setProperty("variant", "danger")
        else:
            self.btn_analyze.setText("Analyze")
            self.btn_analyze.setProperty("variant", "primary")
        repolish(self.btn_analyze)

    def _on_analysis_started(self, _url: str) -> None:
        self._set_analyzing(True)

    def _on_analysis_failed(self, short_msg: str, _detail: str) -> None:
        self._quick_download_pending = False
        self._set_analyzing(False)
        self.toast_requested.emit(short_msg, "error")

    def _on_analysis_finished(self, info_obj: object, prechecks_obj: object) -> None:
        self._set_analyzing(False)
        if not isinstance(info_obj, MediaInfo):
            return

        prechecks: dict[str, PrecheckResult] = (
            prechecks_obj if isinstance(prechecks_obj, dict) else {}
        )
        self._current_media = info_obj
        self._current_prechecks = prechecks
        self._refresh_url_completer()
        self.txt_url.setCursorPosition(0)

        if info_obj.is_playlist:
            self._populate_playlist_view(info_obj, prechecks)
            if self._quick_download_pending:
                self._quick_download_pending = False
                self.toast_requested.emit(
                    "Playlist detected — review selected tracks and click Download.",
                    "info",
                )
        else:
            self._populate_single_view(info_obj, prechecks)
            if self._quick_download_pending:
                self._quick_download_pending = False
                self._execute_quick_download(info_obj, prechecks)

    def _populate_single_view(
        self,
        info: MediaInfo,
        prechecks: dict[str, PrecheckResult],
    ) -> None:
        self.lbl_single_title.setText(info.title)
        self.lbl_single_channel.setText(info.channel or info.uploader or "Unknown Channel")
        self.pill_duration.set_status(_format_duration(info.duration), variant="neutral")

        pre = prechecks.get(info.media_id)
        if pre is not None:
            variant_map = {
                PrecheckState.NEW: ("Ready", "accent"),
                PrecheckState.ALREADY_DOWNLOADED: ("Already Downloaded", "success"),
                PrecheckState.ALREADY_IN_QUEUE: ("Already in Queue", "info"),
                PrecheckState.FILE_MISSING: ("File Missing", "warning"),
            }
            label, var = variant_map.get(pre.state, ("Ready", "accent"))
            self.pill_single_precheck.set_status(label, variant=var)
        else:
            self.pill_single_precheck.set_status("Ready", variant="accent")

        self.single_format_panel.clear_clip_inputs()
        self.single_format_panel.set_media_info(info)
        self.lbl_thumb.setPixmap(QPixmap())
        self.lbl_thumb.setText("Loading preview..." if info.thumbnail else "No Preview")
        if info.thumbnail:
            self._library.fetch_thumbnail_async(info.media_id, info.thumbnail)

        self.stack.setCurrentIndex(1)

    def _populate_playlist_view(
        self,
        info: MediaInfo,
        prechecks: dict[str, PrecheckResult],
    ) -> None:
        pl = info.playlist_info
        title = pl.title if pl else info.title
        uploader = pl.uploader if pl else info.uploader
        total = pl.total_items if pl else len(info.playlist_items)

        self.lbl_pl_title.setText(title)
        downloaded = sum(
            1 for p in prechecks.values() if p.state == PrecheckState.ALREADY_DOWNLOADED
        )
        stats_parts = [f"{total} items"]
        if uploader:
            stats_parts.append(uploader)
        if downloaded:
            stats_parts.append(f"{downloaded} already downloaded")
        self.lbl_pl_stats.setText("  •  ".join(stats_parts))

        self.txt_pl_search.clear()
        self.cmb_pl_filter.setCurrentIndex(0)
        self.playlist_model.load_items(info.playlist_items, prechecks)
        self.playlist_format_panel.set_media_info(info)
        self.btn_toggle_pl_opts.setChecked(False)
        self._update_playlist_options_summary()
        self.stack.setCurrentIndex(2)

    def _on_thumbnail_ready(self, media_id: str, data: bytes) -> None:
        if self._current_media is None or self._current_media.media_id != media_id:
            return
        pixmap = QPixmap()
        if pixmap.loadFromData(data):
            scaled = pixmap.scaled(
                self.lbl_thumb.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.lbl_thumb.setPixmap(scaled)
            self.lbl_thumb.setText("")

    def _toggle_playlist_options(self, visible: bool) -> None:
        self.playlist_format_panel.setVisible(visible)
        self.pl_options_bar.setVisible(not visible)
        self.btn_pl_change_opts.setText("Hide Options" if visible else "Change Options")

    def _update_playlist_options_summary(self) -> None:
        sel = self.playlist_format_panel.current_selection()
        prof = self.playlist_format_panel.active_profile()
        out_dir = (
            sel.output_dir
            or (prof.output_dir if prof else "")
            or self._settings.get_default_download_dir()
        )
        out_display = os.path.normpath(out_dir) if out_dir else "Default folder"
        fmt_tag = (
            sel.audio_format.upper()
            if sel.audio_format
            else (prof.video_container.upper() if prof else sel.video_quality)
        )
        self.lbl_pl_options_summary.setText(
            f"Profile: {sel.profile_name}  ·  {sel.media_type.value} {fmt_tag}"
            f"  ·  Save to: {out_display}"
        )

    def _on_playlist_selection_changed(self, selected: int, total: int) -> None:
        self.pill_pl_selected.set_status(f"Selected: {selected} / {total}", variant="accent")
        self.btn_pl_add_queue.setText(f"Add {selected} Selected to Queue")
        self.btn_pl_download_now.setText(f"Download {selected} Selected Now")
        self.btn_pl_add_queue.setEnabled(selected > 0)
        self.btn_pl_download_now.setEnabled(selected > 0)

    def _enqueue_single(self, *, start_now: bool) -> None:
        if self._current_media is None:
            return
        clip_ok, clip_err = self.single_format_panel.validate_clip_inputs()
        if not clip_ok:
            self.toast_requested.emit(clip_err, "warning")
            return
        selection = self.single_format_panel.current_selection()
        profile = self.single_format_panel.active_profile()
        job = JobFactory.from_media_info(
            self._current_media,
            selection,
            profile=profile,
            settings=self._settings,
        )
        report = self._queue.enqueue_jobs([job])
        if report.added_ids:
            if start_now:
                self._queue.start()
            self.toast_requested.emit(f"Queued: {self._current_media.title}", "success")
            self.navigate_to_queue.emit()
        else:
            self.toast_requested.emit("Already downloaded or in queue.", "warning")

    def _enqueue_playlist(self, *, start_now: bool) -> None:
        if self._current_media is None:
            return
        selected = self.playlist_model.selected_items()
        if not selected:
            return
        selection = self.playlist_format_panel.current_selection()
        profile = self.playlist_format_panel.active_profile()
        jobs = JobFactory.from_playlist_items(
            self._current_media,
            selected,
            selection,
            profile=profile,
            settings=self._settings,
        )
        report = self._queue.enqueue_jobs(jobs)
        added = len(report.added_ids)
        skipped = len(report.skipped_duplicate_ids)
        if added > 0:
            if start_now:
                self._queue.start()
            msg = f"Queued {added} item(s)" + (f" ({skipped} duplicate skipped)" if skipped else "")
            self.toast_requested.emit(msg, "success")
            self.navigate_to_queue.emit()
        else:
            self.toast_requested.emit(
                "All selected items are already downloaded or queued.", "info"
            )

    def _execute_quick_download(
        self,
        info: MediaInfo,
        prechecks: dict[str, PrecheckResult],
    ) -> None:
        pre = prechecks.get(info.media_id)
        if pre is not None and pre.state in (
            PrecheckState.ALREADY_DOWNLOADED,
            PrecheckState.ALREADY_IN_QUEUE,
        ):
            self.toast_requested.emit(f"Skipped: {pre.message}", "info")
            return

        default_name = str(
            self._settings.get_setting("quick_download", "default_profile", "Music M4A") or ""
        )
        profile = (
            self._settings.get_profile(default_name) or self.single_format_panel.active_profile()
        )
        if profile is None:
            profiles = self._settings.list_profiles()
            if not profiles:
                self.toast_requested.emit("No download profiles configured.", "error")
                return
            profile = profiles[0]

        job = JobFactory.from_profile_for_media(info, profile, settings=self._settings)
        report = self._queue.enqueue_jobs([job])
        if report.added_ids:
            self._queue.start()
            self.toast_requested.emit(
                f"Quick Download started ({profile.name}): {info.title}", "success"
            )
            self.navigate_to_queue.emit()
        else:
            self.toast_requested.emit("Already downloaded or in queue.", "info")
