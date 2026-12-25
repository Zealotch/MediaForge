import os
import subprocess
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
                               QPushButton, QScrollArea, QComboBox, QLineEdit,
                               QListWidget, QListWidgetItem, QMenu, QTabWidget, QFrame)
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QCursor
from database.repositories import DownloadRepository
from database.models import DownloadRecord
from utils.format_utils import format_size

class LibraryCardWidget(QFrame):
    def __init__(self, record: DownloadRecord, parent=None):
        super().__init__(parent)
        self.record = record
        
        self.setFrameShape(QFrame.StyledPanel)
        self.setStyleSheet("""
            LibraryCardWidget {
                background-color: #2b2b2b;
                border-radius: 8px;
            }
            LibraryCardWidget:hover {
                background-color: #353535;
                border: 1px solid #0078d7;
            }
        """)
        
        self.setFixedSize(200, 240)
        self.setup_ui()
        
    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(5)
        
        # Placeholder for Cover Art / Thumbnail
        self.lbl_thumb = QLabel()
        
        is_audio = self.record.media_type == "Audio"
        if is_audio:
            self.lbl_thumb.setFixedSize(180, 140)
            self.lbl_thumb.setStyleSheet("background-color: #4CAF50; border-radius: 4px; color: white; font-size: 40px; font-weight: bold;")
        else:
            self.lbl_thumb.setFixedSize(180, 101) # 16:9 ratio approximately
            self.lbl_thumb.setStyleSheet("background-color: #F44336; border-radius: 4px; color: white; font-size: 30px; font-weight: bold;")
            
        self.lbl_thumb.setAlignment(Qt.AlignCenter)
        self.lbl_thumb.setText(self.record.title[:1].upper() if self.record.title else "?")
        
        layout.addWidget(self.lbl_thumb, alignment=Qt.AlignHCenter)
        layout.addSpacing(5)
        
        # Title
        lbl_title = QLabel(self.record.title)
        lbl_title.setWordWrap(True)
        lbl_title.setStyleSheet("font-weight: bold; font-size: 13px;")
        # Fix height to exactly 2 lines
        lbl_title.setFixedHeight(34)
        layout.addWidget(lbl_title)
        
        # Subtitle (Artist or Channel)
        subtitle = self.record.artist if is_audio else self.record.channel
        if not subtitle: subtitle = self.record.uploader or "Unknown"
        lbl_subtitle = QLabel(subtitle)
        lbl_subtitle.setStyleSheet("color: #aaaaaa; font-size: 11px;")
        lbl_subtitle.setWordWrap(True)
        lbl_subtitle.setFixedHeight(15)
        layout.addWidget(lbl_subtitle)
        
        # Details (Format • Size)
        fmt = self.record.audio_format if is_audio else "Video"
        size_str = format_size(self.record.file_size) if self.record.file_size else "Unknown"
        lbl_details = QLabel(f"{fmt.upper()} • {size_str}")
        lbl_details.setStyleSheet("color: #888888; font-size: 10px;")
        layout.addWidget(lbl_details)
        
        layout.addStretch()

class LibraryWidget(QWidget):
    def __init__(self, repository: DownloadRepository):
        super().__init__()
        self.repository = repository
        self.current_limit = 100
        self.setup_ui()
        
    def setup_ui(self):
        self.layout = QVBoxLayout(self)
        
        # Top Tabs
        self.tabs = QTabWidget()
        self.tabs.addTab(QWidget(), "All")
        self.tabs.addTab(QWidget(), "Music")
        self.tabs.addTab(QWidget(), "Video")
        self.tabs.currentChanged.connect(self.on_tab_changed)
        self.layout.addWidget(self.tabs)
        
        # Toolbar
        toolbar = QHBoxLayout()
        
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Search local library...")
        self.txt_search.textChanged.connect(self.refresh_library)
        
        self.cmb_filter = QComboBox()
        self.cmb_filter.addItems(["All Formats", "M4A", "MP3", "Opus", "MP4", "MKV", "WebM"])
        self.cmb_filter.currentTextChanged.connect(self.refresh_library)
        
        self.cmb_sort = QComboBox()
        self.cmb_sort.addItems(["Recently Added", "Title A-Z", "Title Z-A", "Artist A-Z", "Album A-Z", "Largest", "Smallest"])
        self.cmb_sort.currentTextChanged.connect(self.refresh_library)
        
        btn_refresh = QPushButton("Refresh")
        btn_refresh.clicked.connect(self.refresh_library)
        
        toolbar.addWidget(self.txt_search, stretch=1)
        toolbar.addWidget(self.cmb_filter)
        toolbar.addWidget(self.cmb_sort)
        toolbar.addWidget(btn_refresh)
        self.layout.addLayout(toolbar)
        
        # Grid Area
        self.list_widget = QListWidget()
        self.list_widget.setViewMode(QListWidget.IconMode)
        self.list_widget.setResizeMode(QListWidget.Adjust)
        self.list_widget.setSpacing(10)
        self.list_widget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list_widget.customContextMenuRequested.connect(self.show_context_menu)
        self.list_widget.itemDoubleClicked.connect(self.on_item_double_clicked)
        
        self.layout.addWidget(self.list_widget)
        
        self.lbl_empty = QLabel("No files available.")
        self.lbl_empty.setAlignment(Qt.AlignCenter)
        self.lbl_empty.setStyleSheet("color: gray; font-size: 14px; margin-top: 20px;")
        self.lbl_empty.setVisible(False)
        self.layout.addWidget(self.lbl_empty)
        
        # Load more
        self.btn_load_more = QPushButton("Load More")
        self.btn_load_more.clicked.connect(self.load_more)
        self.btn_load_more.setVisible(False)
        self.layout.addWidget(self.btn_load_more)
        
        self.refresh_library()
        
    def on_tab_changed(self, index):
        self.refresh_library()
        
    def refresh_library(self):
        self.current_limit = 100
        self._load_items()
        
    def load_more(self):
        self.current_limit += 100
        self._load_items()
        
    def _load_items(self):
        self.list_widget.clear()
        
        query = self.txt_search.text().strip()
        sort_by = self.cmb_sort.currentText()
        
        # Fetch raw records
        records = self.repository.search_downloads(
            query=query, 
            filter_status="Completed", 
            sort_by=sort_by,
            limit=self.current_limit * 3
        )
        
        # Get active tab category
        tab_idx = self.tabs.currentIndex()
        media_category = "All"
        if tab_idx == 1: media_category = "Audio"
        elif tab_idx == 2: media_category = "Video"
        
        format_filter = self.cmb_filter.currentText()
        
        displayed_count = 0
        for record in records:
            if displayed_count >= self.current_limit:
                break
                
            # Filter by Category Tab
            if media_category != "All" and record.media_type != media_category:
                continue
                
            # Filter by Format Dropdown
            if format_filter != "All Formats":
                fmt_lower = format_filter.lower()
                if record.media_type == "Audio":
                    if record.audio_format != fmt_lower:
                        continue
                else:
                    if record.file_path and not record.file_path.lower().endswith(fmt_lower):
                        continue
                        
            # Verification: File must exist
            if not record.file_path or not os.path.exists(record.file_path):
                if record.file_status != "Missing":
                    self.repository.update_status(record.id, record.status, file_status="Missing")
                continue
                
            # Add to grid
            item = QListWidgetItem(self.list_widget)
            item.setSizeHint(QSize(200, 240))
            # Store record reference
            item.setData(Qt.UserRole, record)
            
            card = LibraryCardWidget(record)
            self.list_widget.setItemWidget(item, card)
            
            displayed_count += 1
            
        if displayed_count == 0:
            self.list_widget.setVisible(False)
            self.lbl_empty.setVisible(True)
        else:
            self.list_widget.setVisible(True)
            self.lbl_empty.setVisible(False)
            
        self.btn_load_more.setVisible(len(records) > self.current_limit)
        
    def show_context_menu(self, pos):
        item = self.list_widget.itemAt(pos)
        if not item: return
        
        record = item.data(Qt.UserRole)
        if not record: return
        
        menu = QMenu(self)
        
        action_open = menu.addAction("Open File")
        action_folder = menu.addAction("Open Folder")
        action_copy = menu.addAction("Copy Path")
        
        action = menu.exec(self.list_widget.mapToGlobal(pos))
        
        if action == action_open:
            self._open_file(record.file_path)
        elif action == action_folder:
            self._open_folder(record.file_path)
        elif action == action_copy:
            import PySide6.QtGui as QtGui
            QtGui.QGuiApplication.clipboard().setText(record.file_path)
            
    def on_item_double_clicked(self, item):
        record = item.data(Qt.UserRole)
        if record:
            self._open_file(record.file_path)
            
    def _open_file(self, path):
        if not path or not os.path.exists(path): return
        try:
            os.startfile(path)
        except Exception as e:
            print(f"Error opening file: {e}")
            
    def _open_folder(self, path):
        if not path or not os.path.exists(path): return
        folder = os.path.dirname(path)
        try:
            subprocess.Popen(['explorer', folder])
        except Exception as e:
            print(f"Error opening folder: {e}")
