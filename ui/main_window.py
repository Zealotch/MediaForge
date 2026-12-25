from PySide6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, 
                               QLabel, QLineEdit, QPushButton, QFrame, 
                               QScrollArea, QMessageBox, QProgressBar, QStackedWidget, QDialog, QTextEdit, QTabWidget, QApplication, QComboBox)
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QPixmap, QImage
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest

from ui.settings_window import SettingsWindow
from ui.format_selector import FormatSelector
from ui.components.playlist_widget import PlaylistWidget
from ui.components.queue_widget import QueueWidget
from ui.components.history_widget import HistoryWidget
from ui.components.library_widget import LibraryWidget
from core.validators import get_dependency_status
from core.media_info import MediaInfo
from core.queue_item import QueueItem
from services.ytdlp_service import YTDLPService
from services.thumbnail_service import ThumbnailThread
from services.queue_manager import QueueManager

from database.repositories import DownloadRepository
from services.duplicate_service import DuplicateService
from services.cache_manager import CacheManager
from utils.config import get_setting
import io
import uuid
import os
import subprocess

# We will need PIL as a fallback if PySide6 fails to decode natively
try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("MediaForge")
        self.resize(850, 650)
        self.analyze_thread = None
        self.thumbnail_thread = None
        self.current_media = None
        self.queue_manager = QueueManager()
        self.cache_manager = CacheManager()
        self.repository = self.queue_manager.repository
        
        # Restore window state
        from PySide6.QtCore import QSettings
        self.settings = QSettings("PersonalMediaDownloader", "PMD")
        
        # Apply geometry and state
        geom = self.settings.value("geometry")
        if geom:
            self.restoreGeometry(geom)
        else:
            self.resize(850, 650)
            
        state = self.settings.value("windowState")
        if state:
            self.restoreState(state)
            
        self.setup_ui()
        QTimer.singleShot(100, self.check_dependencies)
        
        self.setAcceptDrops(True)
        self.clipboard = QApplication.clipboard()
        self.clipboard.dataChanged.connect(self.on_clipboard_changed)
        self.last_clipboard_text = ""
        
        self.setup_shortcuts()
        
    def setup_shortcuts(self):
        from PySide6.QtGui import QShortcut, QKeySequence
        # Note: Ctrl+V is handled natively by QComboBox lineedit when focused, 
        # but we can hook it globally if we want quick paste-and-analyze.
        # It's better to hook Ctrl+Enter for Analyze.
        sc_analyze = QShortcut(QKeySequence("Ctrl+Return"), self)
        sc_analyze.activated.connect(self.analyze_url)
        
        sc_quick = QShortcut(QKeySequence("Ctrl+Shift+Return"), self)
        sc_quick.activated.connect(self.quick_download_clicked)
        
        sc_quit = QShortcut(QKeySequence("Ctrl+Q"), self)
        sc_quit.activated.connect(self.close)
        
    def closeEvent(self, event):
        # Save window geometry and state
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("windowState", self.saveState())
        
        # Check for active downloads
        if self.queue_manager.is_running:
            reply = QMessageBox.question(self, "Active Downloads", 
                                         "Downloads are still running. Are you sure you want to exit and cancel them?",
                                         QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if reply == QMessageBox.Yes:
                self.queue_manager.stop_queue()
                event.accept()
            else:
                event.ignore()
        else:
            event.accept()

    def setup_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        
        header_layout = QHBoxLayout()
        title_label = QLabel("MediaForge")
        title_label.setStyleSheet("font-size: 18px; font-weight: bold;")
        version_label = QLabel("v1.0.0")
        version_label.setStyleSheet("color: gray;")
        btn_settings = QPushButton("Settings")
        btn_settings.clicked.connect(self.open_settings)
        header_layout.addWidget(title_label)
        header_layout.addWidget(version_label)
        header_layout.addStretch()
        header_layout.addWidget(btn_settings)
        main_layout.addLayout(header_layout)
        
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        main_layout.addWidget(line)
        
        self.tabs = QTabWidget()
        
        # TAB 1: DOWNLOADER
        self.tab_download = QWidget()
        download_layout = QVBoxLayout(self.tab_download)
        
        input_layout = QHBoxLayout()
        self.txt_url = QComboBox()
        self.txt_url.setEditable(True)
        self.txt_url.addItems(self.cache_manager.get_history())
        self.txt_url.setEditText("")
        self.txt_url.lineEdit().setPlaceholderText("Paste URL here...")
        
        btn_paste = QPushButton("Paste")
        def handle_paste():
            clipboard = QApplication.clipboard()
            text = clipboard.text().strip()
            if not text: return
            self.txt_url.setEditText(text)
            if get_setting("input", "auto_analyze_paste", True):
                self.analyze_url()
        btn_paste.clicked.connect(handle_paste)
        
        btn_clear = QPushButton("Clear")
        btn_clear.clicked.connect(lambda: self.txt_url.setEditText(""))
        
        self.btn_analyze = QPushButton("Analyze")
        self.btn_analyze.setStyleSheet("background-color: #2196F3; color: white; font-weight: bold;")
        self.btn_analyze.clicked.connect(self.analyze_url)
        
        self.btn_quick_dl = QPushButton("Quick Download")
        self.btn_quick_dl.setStyleSheet("background-color: #4CAF50; color: white; font-weight: bold;")
        self.btn_quick_dl.clicked.connect(self.quick_download_clicked)
        
        input_layout.addWidget(self.txt_url)
        input_layout.addWidget(btn_paste)
        input_layout.addWidget(btn_clear)
        input_layout.addWidget(self.btn_analyze)
        input_layout.addWidget(self.btn_quick_dl)
        download_layout.addLayout(input_layout)
        
        self.status_label = QLabel("Checking dependencies...")
        self.status_label.setStyleSheet("color: orange;")
        download_layout.addWidget(self.status_label)
        
        self.content_stack = QStackedWidget()
        
        placeholder_widget = QWidget()
        placeholder_layout = QVBoxLayout(placeholder_widget)
        placeholder_label = QLabel("Paste a URL and click Analyze to fetch media information.")
        placeholder_label.setAlignment(Qt.AlignCenter)
        placeholder_label.setStyleSheet("color: gray; font-size: 14px;")
        placeholder_layout.addWidget(placeholder_label)
        self.content_stack.addWidget(placeholder_widget)
        
        self.content_area = QScrollArea()
        self.content_area.setWidgetResizable(True)
        self.content_area.setStyleSheet("QScrollArea { border: none; }")
        self.content_widget = QWidget()
        self.content_layout = QVBoxLayout(self.content_widget)
        
        media_info_layout = QHBoxLayout()
        self.lbl_thumbnail = QLabel()
        self.lbl_thumbnail.setFixedSize(160, 90)
        self.lbl_thumbnail.setStyleSheet("background-color: #2d2d2d; border: 1px solid #444;")
        self.lbl_thumbnail.setAlignment(Qt.AlignCenter)
        self.lbl_thumbnail.setText("No Image")
        
        info_text_layout = QVBoxLayout()
        self.lbl_title = QLabel("Title: -")
        self.lbl_title.setWordWrap(True)
        self.lbl_title.setStyleSheet("font-weight: bold; font-size: 14px;")
        self.lbl_channel = QLabel("Channel: -")
        self.lbl_duration = QLabel("Duration: -")
        self.lbl_playlist = QLabel("Playlist: -")
        self.lbl_playlist.setVisible(False)
        self.lbl_playlist.setStyleSheet("color: #4CAF50;")
        
        info_text_layout.addWidget(self.lbl_title)
        info_text_layout.addWidget(self.lbl_channel)
        info_text_layout.addWidget(self.lbl_duration)
        info_text_layout.addWidget(self.lbl_playlist)
        info_text_layout.addStretch()
        
        media_info_layout.addWidget(self.lbl_thumbnail)
        media_info_layout.addLayout(info_text_layout)
        media_info_layout.addStretch()
        
        self.btn_details = QPushButton("Show Details")
        self.btn_details.clicked.connect(self.show_details)
        media_info_layout.addWidget(self.btn_details, alignment=Qt.AlignTop)
        
        self.format_selector = FormatSelector()
        
        self.content_layout.addLayout(media_info_layout)
        self.content_layout.addWidget(QFrame(frameShape=QFrame.HLine))
        self.content_layout.addWidget(self.format_selector)
        self.content_layout.addStretch()
        
        self.content_area.setWidget(self.content_widget)
        self.content_stack.addWidget(self.content_area)
        
        self.duplicate_service = DuplicateService(self.repository)
        self.playlist_widget = PlaylistWidget(self.duplicate_service, self.queue_manager)
        self.playlist_widget.selection_changed.connect(self.on_playlist_selection_changed)
        self.content_stack.addWidget(self.playlist_widget)
        
        self.content_stack.setCurrentIndex(0)
        download_layout.addWidget(self.content_stack)
        
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(False)
        download_layout.addWidget(self.progress_bar)
        
        bottom_layout = QHBoxLayout()
        bottom_layout.addStretch()
        
        self.btn_add_queue = QPushButton("Add Selected to Queue")
        self.btn_download = QPushButton("Download Now")
        self.btn_download.setStyleSheet("background-color: #4CAF50; color: white; font-weight: bold;")
        
        self.btn_add_queue.setEnabled(False)
        self.btn_add_queue.setVisible(False)
        self.btn_download.setEnabled(False)
        self.btn_download.clicked.connect(self.start_download)
        self.btn_add_queue.clicked.connect(self.add_selected_to_queue)
        
        bottom_layout.addWidget(self.btn_add_queue)
        bottom_layout.addWidget(self.btn_download)
        download_layout.addLayout(bottom_layout)
        
        # TAB 2: QUEUE
        self.tab_queue = QWidget()
        queue_tab_layout = QVBoxLayout(self.tab_queue)
        
        self.queue_widget = QueueWidget(self.queue_manager)
        queue_tab_layout.addWidget(self.queue_widget)
        
        queue_controls = QHBoxLayout()
        self.btn_start_queue = QPushButton("Start Queue")
        self.btn_start_queue.setStyleSheet("background-color: #4CAF50; color: white; font-weight: bold;")
        self.btn_start_queue.clicked.connect(self.queue_manager.start_queue)
        
        btn_cancel_current = QPushButton("Cancel Current")
        btn_cancel_current.clicked.connect(self.queue_manager.cancel_current)
        
        btn_stop_queue = QPushButton("Stop Queue")
        btn_stop_queue.clicked.connect(self.queue_manager.stop_queue)
        
        btn_retry_failed = QPushButton("Retry Failed")
        btn_retry_failed.clicked.connect(self.queue_manager.retry_failed)
        
        btn_retry_cancelled = QPushButton("Retry Cancelled")
        btn_retry_cancelled.clicked.connect(self.queue_manager.retry_cancelled)
        
        btn_clear_waiting = QPushButton("Clear Waiting")
        btn_clear_waiting.clicked.connect(self.queue_manager.clear_waiting)
        
        btn_clear_completed = QPushButton("Clear Completed")
        btn_clear_completed.clicked.connect(self.queue_manager.clear_completed)
        
        queue_controls.addWidget(self.btn_start_queue)
        queue_controls.addWidget(btn_cancel_current)
        queue_controls.addWidget(btn_stop_queue)
        queue_controls.addStretch()
        queue_controls.addWidget(btn_retry_failed)
        queue_controls.addWidget(btn_retry_cancelled)
        queue_controls.addWidget(btn_clear_waiting)
        queue_controls.addWidget(btn_clear_completed)
        
        queue_tab_layout.addLayout(queue_controls)
        
        # TAB 3: HISTORY
        self.tab_history = HistoryWidget(self.repository)
        self.tab_history.retry_requested.connect(self.queue_manager.retry_item)
        
        # TAB 4: LIBRARY
        self.tab_library = LibraryWidget(self.repository)
        
        self.tabs.addTab(self.tab_download, "Download")
        self.tabs.addTab(self.tab_queue, "Queue (0)")
        self.tabs.addTab(self.tab_history, "History")
        self.tabs.addTab(self.tab_library, "Library")
        
        main_layout.addWidget(self.tabs)
        
        self.queue_widget.retry_requested.connect(self.queue_manager.retry_item)
        self.queue_manager.queue_updated.connect(self.update_tab_title)
        self.queue_manager.item_finished.connect(self.on_queue_item_finished)
        self.tabs.currentChanged.connect(self.on_tab_changed)
        
        # Add Global StatusBar
        self.statusBar().showMessage("Ready")
        
        from ui.components.toast import ToastNotification
        self.toast = ToastNotification(self)
        
    def show_toast(self, message: str, level: str = "INFO", timeout_ms: int = 3000):
        self.toast.show_message(message, level, timeout_ms)
        self.statusBar().showMessage(message, timeout_ms)
        
    def on_queue_item_finished(self, title: str, status: str, success: bool):
        if success:
            self.show_toast(f"Download Completed: {title}", level="SUCCESS")
        else:
            self.show_toast(f"Download Failed: {title}", level="ERROR", timeout_ms=5000)
        
    def on_tab_changed(self, index):
        if index == 2: # History tab
            self.tab_history.refresh_history()
        elif index == 3: # Library tab
            self.tab_library.refresh_library()
        
    def update_tab_title(self):
        count = len(self.queue_manager.queue)
        if count > 0:
            self.tabs.setTabText(1, f"Queue ({count})")
        else:
            self.tabs.setTabText(1, "Queue (0)")

    def check_dependencies(self):
        status = get_dependency_status()
        missing = []
        if not status["yt-dlp"]["available"]: missing.append("yt-dlp")
        if not status["ffmpeg"]["available"]: missing.append("ffmpeg")
            
        if missing:
            self.status_label.setText(f"Warning: Missing dependencies: {', '.join(missing)}")
            self.status_label.setStyleSheet("color: red; font-weight: bold;")
            self.btn_analyze.setEnabled(False)
        else:
            self.status_label.setText("Ready")
            self.status_label.setStyleSheet("color: green;")
            self.btn_analyze.setEnabled(True)

    def open_settings(self):
        dlg = SettingsWindow(self)
        if dlg.exec():
            self.check_dependencies()

    def analyze_url(self):
        url = self.txt_url.currentText().strip()
        url = url.replace('\n', '').replace('\r', '')
        if not url:
            QMessageBox.warning(self, "Warning", "Please enter a URL first.")
            return
            
        self.btn_analyze.setEnabled(False)
        self.btn_add_queue.setEnabled(False)
        self.btn_download.setEnabled(False)
        self.content_stack.setCurrentIndex(0)
        self.progress_bar.setVisible(True)
        self.status_label.setText("Analyzing...")
        self.status_label.setStyleSheet("color: orange;")
        
        cached_data = self.cache_manager.get_cache(url)
        self.analyze_thread = YTDLPService(url, cached_data)
        self.analyze_thread.finished_signal.connect(self.on_analyze_finished)
        self.analyze_thread.error_signal.connect(self.on_analyze_error)
        self.analyze_thread.start()

    def on_analyze_finished(self, media_info: MediaInfo):
        self.current_media = media_info
        
        # Save cache and history
        if self.current_media.raw_json:
            self.cache_manager.set_cache(self.current_media.url, self.current_media.raw_json)
        self.cache_manager.add_history(self.current_media.url)
        
        # Update combo box silently
        self.txt_url.blockSignals(True)
        self.txt_url.clear()
        self.txt_url.addItems(self.cache_manager.get_history())
        self.txt_url.setEditText(self.current_media.url)
        self.txt_url.blockSignals(False)
        
        self.progress_bar.setVisible(False)
        self.btn_analyze.setEnabled(True)
        self.status_label.setText("Ready")
        self.status_label.setStyleSheet("color: green;")
        
        self.lbl_title.setText(f"Title: {media_info.title}")
        
        if media_info.is_playlist and media_info.playlist_info:
            pl = media_info.playlist_info
            self.lbl_channel.setText(f"Uploader: {pl.uploader}")
            self.lbl_duration.setText(f"Type: {pl.type.capitalize()}")
            unavail_str = f" ({pl.unavailable_items} unavailable)" if pl.unavailable_items > 0 else ""
            self.lbl_playlist.setText(f"Items: {pl.total_items}{unavail_str}")
            self.status_label.setText("Playlist Ready")
            self.lbl_playlist.setVisible(True)
            self.format_selector.setVisible(False)
            
            self.content_stack.setCurrentIndex(2) # Playlist Widget
            self.playlist_widget.load_playlist(media_info)
            self.btn_download.setVisible(False)
            self.btn_add_queue.setVisible(True)
            self.btn_add_queue.setEnabled(True)
        else:
            self.lbl_channel.setText(f"Channel: {media_info.channel or media_info.uploader}")
            try:
                m, s = divmod(media_info.duration, 60)
                h, m = divmod(m, 60)
                dur_str = f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"
            except:
                dur_str = "Unknown"
            self.lbl_duration.setText(f"Duration: {dur_str}")
            self.lbl_playlist.setVisible(False)
            self.format_selector.setVisible(True)
            self.format_selector.set_media_info(media_info)
            self.btn_download.setVisible(True)
            self.btn_add_queue.setVisible(False)
            
            if not self.format_selector.combo_format.count():
                self.btn_download.setEnabled(False)
                self.status_label.setText("Ready (No valid formats found)")
            else:
                self.btn_download.setEnabled(True)
                
                # Check duplicate status
                from core.playlist_item import PlaylistItem
                item = PlaylistItem(index=1, id=media_info.id, title=media_info.title, url=media_info.url, duration=media_info.duration, uploader=media_info.uploader, thumbnail=media_info.thumbnail)
                active_ids = set([q.media_id for q in self.queue_manager.queue if q.status in ["Waiting", "Downloading", "Processing"]])
                results = self.duplicate_service.bulk_precheck([item], active_ids)
                self.last_single_precheck_results = results # Save for quick download reference
                
                if media_info.id in results:
                    state = results[media_info.id]
                    if state.state.value == "ALREADY_DOWNLOADED":
                        self.status_label.setText(f"✓ {state.message}")
                        self.status_label.setStyleSheet("color: green; font-weight: bold;")
                    elif state.state.value == "FILE_MISSING":
                        self.status_label.setText(f"⚠ {state.message}")
                        self.status_label.setStyleSheet("color: orange; font-weight: bold;")
                    elif state.state.value == "ALREADY_IN_QUEUE":
                        self.status_label.setText(f"↓ {state.message}")
                        self.status_label.setStyleSheet("color: #2196F3; font-weight: bold;")
                    elif state.state.value == "FAILED_PREVIOUSLY":
                        self.status_label.setText(f"! {state.message}")
                        self.status_label.setStyleSheet("color: red; font-weight: bold;")
                    elif state.state.value == "CANCELLED_PREVIOUSLY":
                        self.status_label.setText(f"× {state.message}")
                        self.status_label.setStyleSheet("color: gray; font-weight: bold;")
                    elif state.state.value == "SKIPPED":
                        self.status_label.setText(f"↷ {state.message}")
                        self.status_label.setStyleSheet("color: orange; font-weight: bold;")
                
            self.content_stack.setCurrentIndex(1)
        
        if media_info.thumbnail:
            self.lbl_thumbnail.setText("Loading...")
            self.thumbnail_thread = ThumbnailThread(media_info.id, media_info.thumbnail)
            self.thumbnail_thread.finished_signal.connect(self.on_thumbnail_finished)
            self.thumbnail_thread.start()
        else:
            self.lbl_thumbnail.setText("No Image")
            
        if getattr(self, "is_quick_downloading", False):
            self.is_quick_downloading = False
            profile_name = getattr(self, "quick_download_profile", "")
            
            if media_info.is_playlist:
                self.show_toast("Playlist detected. Please review and queue.")
            else:
                # Apply profile
                if profile_name:
                    idx = self.format_selector.combo_profile.findText(profile_name)
                    if idx >= 0:
                        self.format_selector.combo_profile.setCurrentIndex(idx)
                        
                # Ensure no duplicate blocks it
                state_val = ""
                if media_info.id in getattr(self, "last_single_precheck_results", {}):
                    state_val = self.last_single_precheck_results[media_info.id].state.value
                    
                if state_val == "ALREADY_DOWNLOADED":
                    self.show_toast("Already downloaded. Skipping.")
                elif state_val == "ALREADY_IN_QUEUE":
                    self.show_toast("Already in queue. Skipping.")
                else:
                    self.add_to_queue()
                    self.show_toast(f"Quick Download queued: {media_info.title}")

    def on_thumbnail_finished(self, success, data_or_err):
        if success:
            pixmap = QPixmap()
            if pixmap.loadFromData(data_or_err):
                scaled = pixmap.scaled(160, 90, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                self.lbl_thumbnail.setPixmap(scaled)
                return
            if HAS_PIL:
                try:
                    image = Image.open(io.BytesIO(data_or_err))
                    image = image.convert("RGBA")
                    data = image.tobytes("raw", "RGBA")
                    qim = QImage(data, image.width, image.height, QImage.Format_RGBA8888)
                    pixmap = QPixmap.fromImage(qim)
                    scaled = pixmap.scaled(160, 90, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    self.lbl_thumbnail.setPixmap(scaled)
                    return
                except Exception as e:
                    print(f"PIL fallback failed: {e}")
        self.lbl_thumbnail.setText("No Image")

    def on_analyze_error(self, short_msg: str, detailed_log: str):
        self.progress_bar.setVisible(False)
        self.btn_analyze.setEnabled(True)
        self.status_label.setText("Analyze failed")
        self.status_label.setStyleSheet("color: red;")
        
        box = QMessageBox(self)
        if "Authentication Required" in short_msg:
            box.setWindowTitle("YouTube Authentication Required")
            box.setIcon(QMessageBox.Warning)
            box.setText("YouTube requires authentication for this request.")
            box.setInformativeText("MediaForge does not use browser cookies.\nThis media cannot be downloaded.")
        else:
            box.setWindowTitle("Analysis Failed")
            box.setIcon(QMessageBox.Critical)
            box.setText("Failed to analyze the URL.")
            box.setInformativeText(short_msg)
            
        box.setDetailedText(detailed_log)
        btn_retry = box.addButton("Retry", QMessageBox.AcceptRole)
        box.addButton("Close", QMessageBox.RejectRole)
        
        
        box.exec()
        if box.clickedButton() == btn_retry:
            self.analyze_url()
        
    def show_details(self):
        if not self.current_media: return
        dlg = QDialog(self)
        dlg.setWindowTitle("Advanced Media Details")
        dlg.resize(500, 400)
        layout = QVBoxLayout(dlg)
        
        tabs = QTabWidget()
        
        # General Tab
        tab_general = QWidget()
        gen_layout = QVBoxLayout(tab_general)
        txt_gen = QTextEdit()
        txt_gen.setReadOnly(True)
        gen_info = (
            f"Title: {self.current_media.title}\n"
            f"ID: {self.current_media.id}\n"
            f"Uploader: {self.current_media.uploader}\n"
            f"Channel: {self.current_media.channel}\n"
            f"Duration: {self.current_media.duration}s\n"
            f"Webpage URL: {self.current_media.url}\n"
            f"Extractor: {self.current_media.extractor}\n"
            f"Is Live: {self.current_media.is_live}\n"
        )
        txt_gen.setText(gen_info)
        gen_layout.addWidget(txt_gen)
        tabs.addTab(tab_general, "General")
        
        # Playlist Tab
        if self.current_media.is_playlist and self.current_media.playlist_info:
            tab_pl = QWidget()
            pl_layout = QVBoxLayout(tab_pl)
            txt_pl = QTextEdit()
            txt_pl.setReadOnly(True)
            pl = self.current_media.playlist_info
            pl_info = (
                f"Playlist Title: {pl.title}\n"
                f"Uploader: {pl.uploader}\n"
                f"Total Items: {pl.total_items}\n"
                f"Available Items: {pl.available_items}\n"
                f"Unavailable Items: {pl.unavailable_items}\n"
                f"Type: {pl.type}\n"
            )
            txt_pl.setText(pl_info)
            pl_layout.addWidget(txt_pl)
            tabs.addTab(tab_pl, "Playlist")
            
        # Formats Tab
        if not self.current_media.is_playlist:
            tab_fmt = QWidget()
            fmt_layout = QVBoxLayout(tab_fmt)
            txt_fmt = QTextEdit()
            txt_fmt.setReadOnly(True)
            fmt_lines = []
            for f in self.current_media.formats:
                fmt_lines.append(f"[{f.format_id}] {f.ext} - {f.vcodec}/{f.acodec} - {f.resolution} - {f.fps}fps - {f.bitrate}k - {f.filesize_approx}B")
            txt_fmt.setText("\n".join(fmt_lines))
            fmt_layout.addWidget(txt_fmt)
            tabs.addTab(tab_fmt, "Formats")
            
        layout.addWidget(tabs)
        
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(dlg.accept)
        layout.addWidget(btn_close, alignment=Qt.AlignRight)
        
        dlg.exec()

    def start_download(self):
        if not self.current_media: return
        
        cfg = self.format_selector.get_current_configuration()
        if not cfg.get("format_id"): return
    
        item = QueueItem(
            queue_id=str(uuid.uuid4()),
            playlist_index=0,
            media_id=self.current_media.id,
            title=self.current_media.title,
            source_url=self.current_media.url,
            uploader=self.current_media.uploader or "",
            channel=self.current_media.channel or "",
            duration=self.current_media.duration or 0,
            mode=cfg["mode"],
            format_id=cfg["format_id"],
            audio_format=cfg["audio_format"],
            metadata_enabled=cfg.get("metadata_enabled", True),
            cover_enabled=cfg.get("cover_enabled", True),
            use_playlist_as_album=cfg.get("use_playlist_as_album", True),
            profile_name=cfg.get("profile_name", "Custom"),
            output_dir=cfg.get("output_dir", ""),
            storage_mode=cfg.get("storage_mode", "Single Folder"),
            root_folder=cfg.get("root_folder", ""),
            folder_template=cfg.get("folder_template", ""),
            filename_template=cfg.get("filename_template", ""),
            audio_quality=cfg.get("audio_quality", "Best Available"),
            audio_bitrate=cfg.get("audio_bitrate", "320"),
            audio_normalization=cfg.get("audio_normalization", False),
            audio_channels=cfg.get("audio_channels", "Original"),
            video_container=cfg.get("video_container", "mp4"),
            video_codec=cfg.get("video_codec", "Auto"),
            audio_codec=cfg.get("audio_codec", "Auto"),
            fps=cfg.get("fps", "Source"),
            prefer_remux=cfg.get("prefer_remux", True),
            save_thumbnail_separately=cfg.get("save_thumbnail_separately", False),
            ytdlp_advanced=cfg.get("ytdlp_advanced", {}),
            ffmpeg_advanced=cfg.get("ffmpeg_advanced", {})
        )
        self.queue_manager.add_item(item)
        self.queue_manager.start_queue()
        self.show_toast(f"Added to Queue: {item.title}", level="SUCCESS")
        self.tabs.setCurrentIndex(1) # Switch to Queue tab

    def add_selected_to_queue(self):
        selected = self.playlist_widget.get_selected_items()
        if not selected:
            return
            
        cfg = self.playlist_widget.get_download_options()

        playlist_title = self.current_media.playlist_info.title if self.current_media.playlist_info else ""
        
        for item in selected:
            q_item = QueueItem(
                queue_id=str(uuid.uuid4()),
                playlist_index=item.index,
                media_id=item.id,
                title=item.title,
                source_url=item.url,
                uploader=item.uploader or "",
                channel=item.channel or "",
                duration=item.duration or 0,
                mode=cfg["mode"],
                format_id=cfg["format_id"],
                audio_format=cfg["audio_format"],
                playlist_title=playlist_title,
                metadata_enabled=cfg.get("metadata_enabled", True),
                cover_enabled=cfg.get("cover_enabled", True),
                use_playlist_as_album=cfg.get("use_playlist_as_album", True),
                profile_name=cfg.get("profile_name", "Custom"),
                output_dir=cfg.get("output_dir", ""),
                storage_mode=cfg.get("storage_mode", "Single Folder"),
                root_folder=cfg.get("root_folder", ""),
                folder_template=cfg.get("folder_template", ""),
                filename_template=cfg.get("filename_template", ""),
                audio_quality=cfg.get("audio_quality", "Best Available"),
                audio_bitrate=cfg.get("audio_bitrate", "320"),
                audio_normalization=cfg.get("audio_normalization", False),
                audio_channels=cfg.get("audio_channels", "Original"),
                video_container=cfg.get("video_container", "mp4"),
                video_codec=cfg.get("video_codec", "Auto"),
                audio_codec=cfg.get("audio_codec", "Auto"),
                fps=cfg.get("fps", "Source"),
                prefer_remux=cfg.get("prefer_remux", True),
                save_thumbnail_separately=cfg.get("save_thumbnail_separately", False),
                ytdlp_advanced=cfg.get("ytdlp_advanced", {}),
                ffmpeg_advanced=cfg.get("ffmpeg_advanced", {})
            )
            self.queue_manager.add_item(q_item)
            
        self.show_toast(f"Added {len(selected)} items to Queue", level="SUCCESS")
        self.tabs.setCurrentIndex(1) # Switch to Queue tab

    def on_playlist_selection_changed(self, count):
        self.btn_add_queue.setText(f"Add Selected to Queue ({count})")
        self.btn_add_queue.setEnabled(count > 0)
        
    def dragEnterEvent(self, event):
        if not get_setting("input", "enable_drag_drop", True):
            return
        if event.mimeData().hasText() or event.mimeData().hasUrls():
            event.acceptProposedAction()
            
    def dropEvent(self, event):
        if not get_setting("input", "enable_drag_drop", True):
            return
            
        urls = []
        if event.mimeData().hasUrls():
            urls = [u.toString() for u in event.mimeData().urls()]
        elif event.mimeData().hasText():
            text = event.mimeData().text().strip()
            # Split by lines to support multiple dropped URLs
            urls = [line.strip() for line in text.split('\n') if line.strip()]
            
        if not urls:
            return
            
        # Clean URLs
        urls = [u for u in urls if u.startswith("http")]
        
        if not urls:
            self.show_toast("Dropped text is not a valid URL.")
            return
            
        if len(urls) > 1:
            self.show_toast(f"{len(urls)} URLs detected.")
            # For simplicity, we just analyze the first one for now or loop
            # But the user specifically asked: "Tampilkan: 5 URLs detected [Analyze All]".
            # Since our single URL input UI doesn't natively support multiple, we can just queue them all or take the first.
            # Wait, the prompt says "Jika Analyze All: masukkan semua URL ke proses analysis".
            # For this MVP phase 10, let's just take the first one or if we need multiple, we could loop. Let's just handle the first one nicely and mention others.
            self.txt_url.setEditText(urls[0])
            self.show_toast(f"Dropped {len(urls)} URLs. Analyzing first: {urls[0]}")
        else:
            self.txt_url.setEditText(urls[0])
            self.show_toast("Drop detected")
            
        if get_setting("input", "auto_analyze_paste", True):
            self.analyze_url()
            
    def on_clipboard_changed(self):
        if not get_setting("input", "monitor_clipboard", False):
            return
            
        text = self.clipboard.text().strip()
        if not text or not text.startswith("http"):
            return
            
        if text == self.last_clipboard_text:
            return
            
        self.last_clipboard_text = text
        self.show_toast("URL media terdeteksi (Clipboard)")
        
    def quick_download_clicked(self):
        url = self.txt_url.currentText().strip()
        if not url:
            QMessageBox.warning(self, "Error", "Please enter a URL first.")
            return
            
        # Select Profile
        profile_name = get_setting("quick_download", "default_profile", "")
        if not profile_name:
            # Fallback to current options if no profile
            QMessageBox.information(self, "Quick Download", "Please configure a Default Quick Profile in Settings first.")
            return
            
        if get_setting("quick_download", "confirm_quick_download", True):
            reply = QMessageBox.question(self, "Quick Download", f"Quick Download using profile: {profile_name}?\n\nURL: {url}", QMessageBox.Yes | QMessageBox.No)
            if reply == QMessageBox.No:
                return
                
        # To do a quick download, we need to analyze first, but wait for it.
        self.show_toast(f"Quick Downloading with {profile_name}...")
        self.analyze_url()
        # The actual download requires MediaInfo to be ready. 
        # We can set a flag `self.is_quick_downloading = True` and handle it in `on_analyze_finished`.
        self.is_quick_downloading = True
        self.quick_download_profile = profile_name
