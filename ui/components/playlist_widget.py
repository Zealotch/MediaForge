from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
                               QPushButton, QScrollArea, QFrame, QCheckBox,
                               QLineEdit, QComboBox, QRadioButton, QButtonGroup)
from PySide6.QtCore import Qt, Signal
from core.media_info import MediaInfo
from ui.format_selector import FormatSelector

class PlaylistItemWidget(QWidget):
    toggled = Signal(int, bool) # index, is_checked
    
    def __init__(self, item, parent=None):
        super().__init__(parent)
        self.item = item
        self.setup_ui()
        
    def setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        
        self.checkbox = QCheckBox()
        # Default selection logic based on precheck_state
        if self.item.status == "Unavailable" or self.item.precheck_state in ["ALREADY_DOWNLOADED", "ALREADY_IN_QUEUE"]:
            self.checkbox.setChecked(False)
            if self.item.status == "Unavailable":
                self.checkbox.setEnabled(False)
            elif self.item.precheck_state in ["ALREADY_DOWNLOADED", "ALREADY_IN_QUEUE"]:
                self.checkbox.setEnabled(False)
        else:
            self.checkbox.setChecked(True) # New, File Missing, Failed, Cancelled are selected by default
            
        self.checkbox.toggled.connect(self._on_toggled)
        
        lbl_index = QLabel(f"{self.item.index:03d}")
        lbl_index.setStyleSheet("color: gray;")
        lbl_index.setFixedWidth(30)
        
        lbl_title = QLabel(self.item.title)
        lbl_title.setWordWrap(True)
        lbl_title.setStyleSheet("font-weight: bold;" if self.item.status != "Unavailable" else "color: gray;")
        
        lbl_duration = QLabel(self.item.formatted_duration)
        lbl_duration.setFixedWidth(50)
        
        lbl_status = QLabel(self.item.status)
        lbl_status.setFixedWidth(80)
        
        lbl_precheck = QLabel("")
        lbl_precheck.setFixedWidth(160)
        
        if self.item.status == "Unavailable":
            lbl_status.setStyleSheet("color: red;")
        else:
            lbl_status.setStyleSheet("color: green;")
            
        if self.item.precheck_state == "ALREADY_DOWNLOADED":
            lbl_precheck.setText("✓ Already downloaded")
            lbl_precheck.setStyleSheet("color: green; font-weight: bold;")
            lbl_title.setStyleSheet("color: gray;")
        elif self.item.precheck_state == "FILE_MISSING":
            lbl_precheck.setText("⚠ File Missing")
            lbl_precheck.setStyleSheet("color: orange; font-weight: bold;")
        elif self.item.precheck_state == "FAILED_PREVIOUSLY":
            lbl_precheck.setText("! Previously Failed")
            lbl_precheck.setStyleSheet("color: red; font-weight: bold;")
        elif self.item.precheck_state == "CANCELLED_PREVIOUSLY":
            lbl_precheck.setText("× Previously Cancelled")
            lbl_precheck.setStyleSheet("color: gray;")
        elif self.item.precheck_state == "SKIPPED":
            lbl_precheck.setText("↷ Skipped")
            lbl_precheck.setStyleSheet("color: orange;")
        elif self.item.precheck_state == "ALREADY_IN_QUEUE":
            lbl_precheck.setText("↓ Already in queue")
            lbl_precheck.setStyleSheet("color: #2196F3; font-weight: bold;")
            lbl_title.setStyleSheet("color: gray;")
        elif self.item.precheck_state == "NEW":
            lbl_precheck.setText("Ready")
            
        layout.addWidget(self.checkbox)
        layout.addWidget(lbl_index)
        layout.addWidget(lbl_title, stretch=1)
        layout.addWidget(lbl_duration)
        layout.addWidget(lbl_status)
        layout.addWidget(lbl_precheck)
        
    def _on_toggled(self, checked):
        self.toggled.emit(self.item.index, checked)
        
    def set_checked(self, checked):
        if self.checkbox.isEnabled():
            self.checkbox.setChecked(checked)
            
    def is_visible_by_filter(self, search_text, filter_mode):
        # 1. Search text
        if search_text:
            if search_text.lower() not in self.item.title.lower():
                # Also check uploader or id if needed, but title is primary
                if search_text.lower() not in self.item.uploader.lower():
                    return False
        
        # 2. Filter mode
        if filter_mode == "Available":
            if self.item.status == "Unavailable": return False
        elif filter_mode == "Unavailable":
            if self.item.status != "Unavailable": return False
        elif filter_mode == "Selected":
            if not self.checkbox.isChecked(): return False
        elif filter_mode == "Unselected":
            if self.checkbox.isChecked(): return False
        elif filter_mode == "New":
            if self.item.precheck_state != "NEW": return False
        elif filter_mode == "Already Downloaded":
            if self.item.precheck_state != "ALREADY_DOWNLOADED": return False
        elif filter_mode == "File Missing":
            if self.item.precheck_state != "FILE_MISSING": return False
        elif filter_mode == "Previously Failed":
            if self.item.precheck_state != "FAILED_PREVIOUSLY": return False
        elif filter_mode == "Cancelled":
            if self.item.precheck_state != "CANCELLED_PREVIOUSLY": return False
        elif filter_mode == "Already in Queue":
            if self.item.precheck_state != "ALREADY_IN_QUEUE": return False
        elif filter_mode == "Skipped":
            if self.item.precheck_state != "SKIPPED": return False
            
        return True

class PlaylistWidget(QWidget):
    selection_changed = Signal(int) # count
    
    def __init__(self, duplicate_service=None, queue_manager=None, parent=None):
        super().__init__(parent)
        self.item_widgets = []
        self.duplicate_service = duplicate_service
        self.queue_manager = queue_manager
        self.setup_ui()
        
    def setup_ui(self):
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        
        # Header
        self.lbl_title = QLabel("Playlist: -")
        self.lbl_title.setStyleSheet("font-size: 16px; font-weight: bold;")
        self.lbl_stats = QLabel("0 items • 0 available • 0 unavailable")
        self.lbl_stats.setStyleSheet("color: gray;")
        
        self.layout.addWidget(self.lbl_title)
        self.layout.addWidget(self.lbl_stats)
        
        # Controls
        controls_layout = QHBoxLayout()
        btn_select_all = QPushButton("Select All")
        btn_select_all.clicked.connect(self.select_all)
        
        btn_deselect_all = QPushButton("Deselect All")
        btn_deselect_all.clicked.connect(self.deselect_all)
        
        btn_select_available = QPushButton("Select Available")
        btn_select_available.clicked.connect(self.select_available)
        
        self.lbl_showing = QLabel("Showing: 0")
        self.lbl_selection = QLabel("Selected: 0")
        
        controls_layout.addWidget(btn_select_all)
        controls_layout.addWidget(btn_deselect_all)
        controls_layout.addWidget(btn_select_available)
        controls_layout.addStretch()
        controls_layout.addWidget(self.lbl_showing)
        controls_layout.addSpacing(10)
        controls_layout.addWidget(self.lbl_selection)
        
        self.layout.addLayout(controls_layout)
        
        # Search and Filter
        filter_layout = QHBoxLayout()
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Search playlist by title...")
        self.txt_search.textChanged.connect(self.apply_filters)
        
        self.cmb_filter = QComboBox()
        self.cmb_filter.addItems([
            "All", "Available", "Unavailable", "Selected", "Unselected", 
            "New", "Already Downloaded", "File Missing", "Previously Failed", 
            "Cancelled", "Already in Queue", "Skipped"
        ])
        self.cmb_filter.currentTextChanged.connect(self.apply_filters)
        
        filter_layout.addWidget(self.txt_search, stretch=1)
        filter_layout.addWidget(QLabel("Filter:"))
        filter_layout.addWidget(self.cmb_filter)
        
        self.layout.addLayout(filter_layout)
        
        # List Area
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_widget = QWidget()
        self.list_layout = QVBoxLayout(self.scroll_widget)
        self.list_layout.setAlignment(Qt.AlignTop)
        
        self.scroll_area.setWidget(self.scroll_widget)
        self.layout.addWidget(self.scroll_area)
        
        # Download Options (Generic)
        opts_frame = QFrame()
        opts_frame = QFrame()
        opts_frame.setFrameShape(QFrame.StyledPanel)
        opts_layout = QVBoxLayout(opts_frame)
        
        lbl_opts = QLabel("Playlist Download Options")
        lbl_opts.setStyleSheet("font-weight: bold;")
        opts_layout.addWidget(lbl_opts)
        
        self.format_selector = FormatSelector()
        opts_layout.addWidget(self.format_selector)
        
        self.layout.addWidget(opts_frame)
        
    def load_playlist(self, media_info: MediaInfo):
        self.media_info = media_info
        
        # Clear existing
        for w in self.item_widgets:
            self.list_layout.removeWidget(w)
            w.deleteLater()
        self.item_widgets.clear()
        
        counts = {
            "NEW": 0, "ALREADY_DOWNLOADED": 0, "FILE_MISSING": 0,
            "FAILED_PREVIOUSLY": 0, "CANCELLED_PREVIOUSLY": 0,
            "SKIPPED": 0, "ALREADY_IN_QUEUE": 0
        }
        
        # Precheck bulk
        if self.duplicate_service and self.queue_manager:
            active_ids = set([q.media_id for q in self.queue_manager.queue if q.status in ["Waiting", "Downloading", "Processing"]])
            results = self.duplicate_service.bulk_precheck(media_info.playlist_items, active_ids)
            for item in media_info.playlist_items:
                if item.id in results:
                    item.precheck_state = results[item.id].state.value
                    item.precheck_message = results[item.id].message
                    counts[item.precheck_state] += 1
            
        if not media_info.playlist_info:
            return
            
        pl = media_info.playlist_info
        self.lbl_title.setText(f"Playlist: {pl.title}")
        
        stats = []
        stats.append(f"{pl.total_items} total")
        if counts["NEW"]: stats.append(f"{counts['NEW']} new")
        if counts["ALREADY_DOWNLOADED"]: stats.append(f"{counts['ALREADY_DOWNLOADED']} downloaded")
        if counts["FILE_MISSING"]: stats.append(f"{counts['FILE_MISSING']} missing")
        if counts["FAILED_PREVIOUSLY"]: stats.append(f"{counts['FAILED_PREVIOUSLY']} failed")
        if counts["ALREADY_IN_QUEUE"]: stats.append(f"{counts['ALREADY_IN_QUEUE']} in queue")
        
        self.lbl_stats.setText(" • ".join(stats))
        
        # Reset filters
        self.txt_search.blockSignals(True)
        self.cmb_filter.blockSignals(True)
        self.txt_search.clear()
        self.cmb_filter.setCurrentIndex(0)
        self.txt_search.blockSignals(False)
        self.cmb_filter.blockSignals(False)
        
        # Load items
        for item in media_info.playlist_items:
            w = PlaylistItemWidget(item)
            w.toggled.connect(self.update_selection_count)
            self.list_layout.addWidget(w)
            self.item_widgets.append(w)
            
        self.apply_filters()
        self.update_selection_count()
        
    def apply_filters(self):
        search_text = self.txt_search.text().strip()
        filter_mode = self.cmb_filter.currentText()
        
        visible_count = 0
        for w in self.item_widgets:
            is_visible = w.is_visible_by_filter(search_text, filter_mode)
            w.setVisible(is_visible)
            if is_visible:
                visible_count += 1
                
        total = len(self.item_widgets)
        self.lbl_showing.setText(f"Showing: {visible_count} / {total}")
        if visible_count == 0:
            if not getattr(self, "lbl_no_results", None):
                self.lbl_no_results = QLabel("No matching items.")
                self.lbl_no_results.setAlignment(Qt.AlignCenter)
                self.lbl_no_results.setStyleSheet("color: gray;")
                self.list_layout.addWidget(self.lbl_no_results)
            self.lbl_no_results.setVisible(True)
        else:
            if getattr(self, "lbl_no_results", None):
                self.lbl_no_results.setVisible(False)
        
    def select_all(self):
        # Select all available items, regardless of search filter
        for w in self.item_widgets:
            if w.checkbox.isEnabled():
                w.set_checked(True)
                
    def deselect_all(self):
        for w in self.item_widgets:
            w.set_checked(False)
            
    def select_available(self):
        for w in self.item_widgets:
            if w.item.status == "Available" and w.checkbox.isEnabled():
                w.set_checked(True)
                
    def update_selection_count(self, index=None, checked=None):
        count = sum(1 for w in self.item_widgets if w.checkbox.isChecked())
        total = len(self.item_widgets) # denominator as TOTAL according to user
        self.lbl_selection.setText(f"Selected: {count} / {total}")
        self.selection_changed.emit(count)
        # Re-apply filters if filtering by Selected/Unselected and a checkbox changed
        if self.cmb_filter.currentText() in ["Selected", "Unselected"] and index is not None:
            self.apply_filters()
        
    def get_selected_items(self):
        selected = []
        for w in self.item_widgets:
            if w.checkbox.isChecked():
                selected.append(w.item)
        return selected

    def get_download_options(self):
        return self.format_selector.get_current_configuration()
