import os
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
                               QPushButton, QScrollArea, QFrame, QComboBox, 
                               QLineEdit, QMessageBox, QFileDialog)
from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
import subprocess
from database.repositories import DownloadRepository
from database.models import DownloadRecord
from utils.format_utils import format_size
from datetime import datetime

class HistoryItemWidget(QFrame):
    def __init__(self, record: DownloadRecord, repository: DownloadRepository, parent=None):
        super().__init__(parent)
        self.record = record
        self.repository = repository
        self.parent_widget = parent
        
        self.setFrameShape(QFrame.StyledPanel)
        self.setStyleSheet("HistoryItemWidget { background-color: #252525; border-radius: 5px; margin-bottom: 5px; }")
        self.setup_ui()
        
    def setup_ui(self):
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(10, 10, 10, 10)
        
        # Determine status icon and color
        status_text = self.record.status
        color = "gray"
        icon = "○"
        
        if self.record.status == "Completed":
            if self.record.file_status == "Available":
                color = "green"
                icon = "✓"
                status_text = "Completed"
            else:
                color = "orange"
                icon = "⚠"
                status_text = "Completed\n⚠ File Missing"
        elif self.record.status == "Failed":
            color = "red"
            icon = "!"
        elif self.record.status == "Cancelled":
            color = "gray"
            icon = "×"
        elif self.record.status == "Skipped":
            color = "orange"
            icon = "↷"
        elif self.record.status in ["Downloading", "Processing"]:
            color = "#2196F3"
            icon = "↓"
            
        # Top Row
        top_layout = QHBoxLayout()
        self.lbl_title = QLabel(f"{icon} {self.record.title}")
        self.lbl_title.setStyleSheet(f"font-weight: bold; color: {color};")
        
        # Try to parse date
        date_str = self.record.created_at
        try:
            dt = datetime.fromisoformat(self.record.created_at)
            date_str = dt.strftime("%d %b %Y %H:%M")
        except:
            pass
            
        self.lbl_date = QLabel(date_str)
        self.lbl_date.setStyleSheet("color: gray; font-size: 11px;")
        
        top_layout.addWidget(self.lbl_title, stretch=1)
        top_layout.addWidget(self.lbl_date)
        self.layout.addLayout(top_layout)
        
        # Info Row
        info_layout = QHBoxLayout()
        subtitle = self.record.uploader or self.record.artist or self.record.channel or "Unknown Artist"
        if self.record.playlist_title:
            subtitle += f" • {self.record.playlist_title}"
            
        self.lbl_subtitle = QLabel(subtitle)
        self.lbl_subtitle.setStyleSheet("color: #AAAAAA;")
        
        size_str = format_size(self.record.file_size) if self.record.file_size else "Size unknown"
        if self.record.status == "Waiting" or not self.record.file_size:
            size_str = "Size unknown"
            
        fmt_str = self.record.audio_format.upper() if self.record.media_type == "Audio" else self.record.format_id
        
        # Don't show status text inline if it's already multi-line for Missing
        inline_status = self.record.status if self.record.status != "Completed" else "Completed"
        
        self.lbl_meta = QLabel(f"{self.record.media_type} • {fmt_str} • {size_str} • {inline_status}")
        self.lbl_meta.setStyleSheet("color: gray;")
        
        info_layout.addWidget(self.lbl_subtitle, stretch=1)
        info_layout.addWidget(self.lbl_meta)
        self.layout.addLayout(info_layout)
        
        # If File Missing, add a specific warning label below info
        if self.record.status == "Completed" and self.record.file_status == "Missing":
            lbl_missing = QLabel("⚠ File Missing")
            lbl_missing.setStyleSheet("color: orange; font-weight: bold; font-size: 11px;")
            self.layout.addWidget(lbl_missing)
        
        # Action Row
        self.action_layout = QHBoxLayout()
        self.action_layout.addStretch()
        
        if self.record.status == "Completed":
            if self.record.file_status == "Available":
                btn_open = QPushButton("Open File")
                btn_open.clicked.connect(self.open_file)
                btn_folder = QPushButton("Open Folder")
                btn_folder.clicked.connect(self.open_folder)
                self.action_layout.addWidget(btn_open)
                self.action_layout.addWidget(btn_folder)
            else:
                btn_locate = QPushButton("Locate File")
                btn_locate.clicked.connect(self.locate_file)
                btn_redownload = QPushButton("Redownload")
                btn_redownload.clicked.connect(self.retry_download)
                self.action_layout.addWidget(btn_locate)
                self.action_layout.addWidget(btn_redownload)
            
        elif self.record.status in ["Failed", "Cancelled", "Skipped", "Waiting", "Downloading", "Processing"]:
            btn_retry = QPushButton("Retry")
            if self.record.status in ["Waiting", "Downloading", "Processing"]:
                btn_retry.setText("Resume")
            btn_retry.clicked.connect(self.retry_download)
            self.action_layout.addWidget(btn_retry)
            
        if self.record.source_url:
            btn_url = QPushButton("Open Link")
            btn_url.clicked.connect(self.open_url)
            self.action_layout.addWidget(btn_url)
            
        btn_remove = QPushButton("Remove History")
        btn_remove.setStyleSheet("color: #ff5555;")
        btn_remove.clicked.connect(self.remove_history)
        self.action_layout.addWidget(btn_remove)
        
        self.layout.addLayout(self.action_layout)
        
    def open_url(self):
        if self.record.source_url:
            QDesktopServices.openUrl(QUrl(self.record.source_url))
            
    def open_file(self):
        if self.record.file_path and os.path.exists(self.record.file_path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.record.file_path))
            
    def open_folder(self):
        if self.record.file_path and os.path.exists(self.record.file_path):
            folder = os.path.dirname(self.record.file_path)
            if os.name == 'nt':
                subprocess.run(['explorer', '/select,', os.path.normpath(self.record.file_path)])
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
                
    def locate_file(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "Locate Missing File", "", "All Files (*.*)")
        if file_path and os.path.exists(file_path):
            self.repository.update_status(self.record.id, "Completed", file_status="Available", file_path=file_path, file_size=os.path.getsize(file_path))
            if hasattr(self.parent_widget, 'refresh_history'):
                from PySide6.QtCore import QTimer
                QTimer.singleShot(0, self.parent_widget.refresh_history)
                
    def retry_download(self):
        # We need to communicate with QueueManager. This is better handled via a signal.
        if hasattr(self.parent_widget, 'retry_requested'):
            self.parent_widget.retry_requested.emit(self.record.id)
            
    def remove_history(self):
        reply = QMessageBox.question(self, "Confirm Remove", "Remove this item from history? The downloaded file will NOT be deleted.",
                                     QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply == QMessageBox.Yes:
            self.repository.delete_history(self.record.id)
            if hasattr(self.parent_widget, 'refresh_history'):
                from PySide6.QtCore import QTimer
                QTimer.singleShot(0, self.parent_widget.refresh_history)

from PySide6.QtCore import Signal
class HistoryWidget(QWidget):
    retry_requested = Signal(str) # queue_id
    
    def __init__(self, repository: DownloadRepository):
        super().__init__()
        self.repository = repository
        self.current_limit = 100
        self.setup_ui()
        
    def setup_ui(self):
        self.layout = QVBoxLayout(self)
        
        # Toolbar
        toolbar = QHBoxLayout()
        
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Search history...")
        self.txt_search.textChanged.connect(self.refresh_history)
        
        self.cmb_filter = QComboBox()
        self.cmb_filter.addItems(["All", "Completed", "Failed", "Skipped", "Cancelled"])
        self.cmb_filter.currentTextChanged.connect(self.refresh_history)
        
        btn_refresh = QPushButton("Refresh")
        btn_refresh.clicked.connect(self.refresh_history)
        
        btn_remove_all = QPushButton("Remove All")
        btn_remove_all.clicked.connect(self.remove_all_history)
        btn_remove_all.setStyleSheet("color: #F44336;")
        
        toolbar.addWidget(self.txt_search, stretch=1)
        toolbar.addWidget(self.cmb_filter)
        toolbar.addWidget(btn_refresh)
        toolbar.addWidget(btn_remove_all)
        self.layout.addLayout(toolbar)
        
        # List Area
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_widget = QWidget()
        self.list_layout = QVBoxLayout(self.scroll_widget)
        self.list_layout.setAlignment(Qt.AlignTop)
        self.scroll_area.setWidget(self.scroll_widget)
        
        self.layout.addWidget(self.scroll_area)
        
        self.lbl_empty = QLabel("No download history yet.")
        self.lbl_empty.setAlignment(Qt.AlignCenter)
        self.lbl_empty.setStyleSheet("color: gray; font-size: 14px; margin-top: 20px;")
        self.lbl_empty.setVisible(False)
        self.list_layout.addWidget(self.lbl_empty)
        
        # Load more
        self.btn_load_more = QPushButton("Load More")
        self.btn_load_more.clicked.connect(self.load_more)
        self.btn_load_more.setVisible(False)
        self.layout.addWidget(self.btn_load_more)
        
        self.refresh_history()
        
    def refresh_history(self):
        self.current_limit = 100
        self._load_items()
        
    def load_more(self):
        self.current_limit += 100
        self._load_items()
        
    def _load_items(self):
        # Clear existing
        for i in reversed(range(self.list_layout.count())): 
            widget = self.list_layout.itemAt(i).widget()
            if isinstance(widget, HistoryItemWidget):
                widget.setParent(None)
                widget.deleteLater()
                
        query = self.txt_search.text().strip()
        status = self.cmb_filter.currentText()
        
        # Exclude active states from History
        exclude = ["Waiting", "Downloading", "Processing"]
        
        records = self.repository.search_downloads(query=query, filter_status=status, exclude_statuses=exclude, limit=self.current_limit)
        
        # Validate file existence lazily
        for record in records:
            if record.status == "Completed":
                exists = bool(record.file_path and os.path.exists(record.file_path))
                expected = "Available" if exists else "Missing"
                if record.file_status != expected:
                    record.file_status = expected
                    self.repository.update_status(record.id, record.status, file_status=expected)
        
        if not records:
            self.lbl_empty.setVisible(True)
        else:
            self.lbl_empty.setVisible(False)
            
        for record in records:
            w = HistoryItemWidget(record, self.repository, self)
            self.list_layout.addWidget(w)
            
        if len(records) >= self.current_limit:
            self.btn_load_more.setVisible(True)
        else:
            self.btn_load_more.setVisible(False)
            
    def remove_all_history(self):
        reply = QMessageBox.question(self, "Confirm Remove All", "Are you sure you want to remove ALL history records? (Active queue items and downloaded files will not be affected)",
                                     QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply == QMessageBox.Yes:
            self.repository.clear_history()
            self.refresh_history()
