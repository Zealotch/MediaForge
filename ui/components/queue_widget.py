from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
                               QPushButton, QScrollArea, QFrame, QProgressBar, QMessageBox, QComboBox)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from core.queue_item import QueueItem
import os
import subprocess

class QueueItemWidget(QWidget):
    retry_requested = Signal(str) # queue_id
    
    def __init__(self, item: QueueItem, parent=None):
        super().__init__(parent)
        self.item = item
        self.setup_ui()
        
    def setup_ui(self):
        from PySide6.QtWidgets import QSizePolicy
        self.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Maximum)
        
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(5, 5, 5, 5)
        
        # Top Row: Title
        self.title_layout = QHBoxLayout()
        self.lbl_title = QLabel()
        self.lbl_title.setWordWrap(True)
        self.lbl_title.setStyleSheet("font-weight: bold;")
        self.title_layout.addWidget(self.lbl_title, stretch=1)
        self.layout.addLayout(self.title_layout)
        
        # Bottom Row: Status, Stats, Progress
        self.status_layout = QHBoxLayout()
        
        self.lbl_status = QLabel()
        self.lbl_status.setFixedWidth(80)
        
        self.lbl_stats = QLabel()
        self.lbl_stats.setStyleSheet("color: gray;")
        
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(10)
        self.progress_bar.setVisible(False)
        
        self.status_layout.addWidget(self.lbl_status)
        self.status_layout.addWidget(self.progress_bar, stretch=1)
        self.status_layout.addWidget(self.lbl_stats)
        self.status_layout.addStretch()
        
        self.layout.addLayout(self.status_layout)
        
        # Action Row (Dynamic based on state)
        self.action_layout = QHBoxLayout()
        self.action_layout.setContentsMargins(0, 0, 0, 0)
        
        # Error Actions
        self.lbl_error = QLabel()
        self.lbl_error.setStyleSheet("color: red; font-size: 11px;")
        self.lbl_error.setWordWrap(True)
        self.btn_view_error = QPushButton("View Error")
        self.btn_retry = QPushButton("Retry")
        self.btn_retry.clicked.connect(lambda: self.retry_requested.emit(self.item.queue_id))
        self.btn_view_error.clicked.connect(self.show_error_dialog)
        
        # Completed Actions
        self.btn_open_file = QPushButton("Open File")
        self.btn_open_file.clicked.connect(self.open_file)
        self.btn_open_folder = QPushButton("Open Folder")
        self.btn_open_folder.clicked.connect(self.open_folder)
        
        self.action_layout.addWidget(self.lbl_error, stretch=1)
        self.action_layout.addWidget(self.btn_view_error)
        self.action_layout.addWidget(self.btn_retry)
        self.action_layout.addStretch()
        self.action_layout.addWidget(self.btn_open_file)
        self.action_layout.addWidget(self.btn_open_folder)
        
        self.action_widget = QWidget()
        self.action_widget.setLayout(self.action_layout)
        self.action_widget.setVisible(False)
        self.layout.addWidget(self.action_widget)
        
        # Add bottom separator
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        self.layout.addWidget(line)
        
        self.update_ui()
        
    def show_error_dialog(self):
        box = QMessageBox(self)
        box.setWindowTitle("Error Details")
        box.setIcon(QMessageBox.Critical)
        box.setText(f"Download Failed: {self.item.title}")
        box.setInformativeText(self.item.error_message)
        box.setDetailedText(self.item.error_detail)
        box.exec()
        
    def open_file(self):
        if self.item.output_path and os.path.exists(self.item.output_path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.item.output_path))
            
    def open_folder(self):
        if self.item.output_path and os.path.exists(self.item.output_path):
            folder = os.path.dirname(self.item.output_path)
            
            # Select file in explorer if on Windows
            if os.name == 'nt':
                subprocess.run(['explorer', '/select,', os.path.normpath(self.item.output_path)])
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def update_ui(self):
        prefix = "○" # Waiting
        self.lbl_status.setStyleSheet("color: gray;")
        
        if self.item.status == "Completed":
            prefix = "✓"
            self.lbl_status.setStyleSheet("color: green; font-weight: bold;")
        elif self.item.status == "Failed":
            prefix = "!"
            self.lbl_status.setStyleSheet("color: red; font-weight: bold;")
        elif self.item.status == "Skipped":
            prefix = "↷"
            self.lbl_status.setStyleSheet("color: orange; font-weight: bold;")
        elif self.item.status in ["Downloading", "Processing", "Retrying"]:
            if self.item.status == "Downloading":
                prefix = "↓"
            elif self.item.status == "Retrying":
                prefix = "⚠"
            else:
                prefix = "⚙"
            self.lbl_status.setStyleSheet("color: #2196F3; font-weight: bold;")
        elif self.item.status == "Cancelled":
            prefix = "×"
            self.lbl_status.setStyleSheet("color: gray; font-weight: bold;")
            
        # Format index + title
        idx_str = f"{self.item.playlist_index:03d}" if self.item.playlist_index > 0 else ""
        prof_str = ""
        if hasattr(self.item, 'profile_name') and self.item.profile_name:
            mode_str = self.item.mode if hasattr(self.item, 'mode') else ""
            fmt_str = self.item.audio_format if mode_str == "Audio" else getattr(self.item, "video_container", "")
            if mode_str and fmt_str:
                prof_str = f"[{self.item.profile_name} | {mode_str} • {fmt_str.upper()}]"
            else:
                prof_str = f"[{self.item.profile_name}]"
        
        self.lbl_title.setText(f"{prefix} {idx_str} {prof_str} {self.item.title}".strip())
        self.lbl_status.setText(self.item.status)
        
        show_progress = self.item.status in ["Downloading", "Processing", "Retrying"]
        self.progress_bar.setVisible(self.item.status in ["Downloading", "Processing"])
        self.lbl_stats.setVisible(show_progress)
        
        if show_progress:
            if self.item.status == "Processing":
                self.progress_bar.setRange(0, 0) # Indeterminate
                self.lbl_stats.setText("Processing...")
            elif self.item.status == "Retrying":
                self.lbl_stats.setText(f"{self.item.error_message} • Waiting for next attempt...")
                self.lbl_stats.setStyleSheet("color: orange;")
            else:
                self.progress_bar.setRange(0, 100)
                self.progress_bar.setValue(int(self.item.progress))
                pct_str = f"{self.item.progress:.1f}%"
                self.lbl_stats.setText(f"{pct_str} • {self.item.speed} • ETA {self.item.eta}")
                self.lbl_stats.setStyleSheet("color: gray;")
                
        # Handle Action Row
        is_failed = self.item.status == "Failed"
        is_completed = self.item.status == "Completed"
        is_cancelled = self.item.status == "Cancelled"
        is_skipped = self.item.status == "Skipped"
        
        has_action = is_failed or is_completed or is_cancelled or is_skipped
        
        self.action_widget.setVisible(has_action)
        self.lbl_error.setVisible(is_failed)
        self.btn_view_error.setVisible(is_failed)
        
        # Retry is available for Failed, Cancelled, and Skipped
        self.btn_retry.setVisible(is_failed or is_cancelled or is_skipped)
        
        if is_failed:
            err_msg = self.item.error_message
            if self.item.attempt_count > 0:
                err_msg = f"{err_msg} (Attempt {self.item.attempt_count})"
            self.lbl_error.setText(err_msg)
            
        self.btn_open_file.setVisible(is_completed)
        self.btn_open_folder.setVisible(is_completed)

class QueueWidget(QWidget):
    retry_requested = Signal(str)
    retry_failed_requested = Signal()
    
    def __init__(self, queue_manager, parent=None):
        super().__init__(parent)
        self.queue_manager = queue_manager
        self.item_widgets = {}
        self.current_filter = "All"
        self.setup_ui()
        
        # Connect signals
        self.queue_manager.queue_updated.connect(self.refresh_queue)
        self.queue_manager.item_updated.connect(self.update_item)
        
    def setup_ui(self):
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        
        # Filter Area
        filter_layout = QHBoxLayout()
        filter_layout.addWidget(QLabel("Filter:"))
        self.cmb_filter = QComboBox()
        self.cmb_filter.addItems(["All", "Waiting", "Downloading", "Processing", "Completed", "Failed", "Skipped", "Cancelled"])
        self.cmb_filter.currentTextChanged.connect(self.apply_filter)
        filter_layout.addWidget(self.cmb_filter)
        filter_layout.addStretch()
        self.layout.addLayout(filter_layout)
        
        # Empty State
        self.lbl_empty = QLabel("Queue is empty.\nAdd media or playlist items to the queue from the Download page.")
        self.lbl_empty.setAlignment(Qt.AlignCenter)
        self.lbl_empty.setStyleSheet("color: gray; font-size: 14px;")
        
        # List Area
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_widget = QWidget()
        self.list_layout = QVBoxLayout(self.scroll_widget)
        self.list_layout.setAlignment(Qt.AlignTop)
        
        self.scroll_area.setWidget(self.scroll_widget)
        
        self.layout.addWidget(self.scroll_area)
        
        self.list_layout.addWidget(self.lbl_empty)
        self.lbl_empty.setVisible(True)
        
        # Summary Area
        summary_frame = QFrame()
        summary_frame.setFrameShape(QFrame.StyledPanel)
        summary_layout = QVBoxLayout(summary_frame)
        
        self.lbl_main_progress = QLabel("Progress: 0 / 0")
        self.lbl_main_progress.setStyleSheet("font-size: 14px; font-weight: bold;")
        
        self.lbl_circuit_breaker = QLabel()
        self.lbl_circuit_breaker.setStyleSheet("color: white; background-color: #ff9800; padding: 5px; font-weight: bold; border-radius: 3px;")
        self.lbl_circuit_breaker.setVisible(False)
        self.lbl_circuit_breaker.setWordWrap(True)
        
        self.global_progress = QProgressBar()
        self.global_progress.setRange(0, 100)
        
        self.lbl_detailed_stats = QLabel("Completed: 0   Failed: 0   Skipped: 0   Waiting: 0")
        self.lbl_detailed_stats.setStyleSheet("color: gray;")
        
        summary_layout.addWidget(self.lbl_circuit_breaker)
        summary_layout.addWidget(self.lbl_main_progress)
        summary_layout.addWidget(self.global_progress)
        summary_layout.addWidget(self.lbl_detailed_stats)
        
        self.layout.addWidget(summary_frame)

    def apply_filter(self, text):
        self.current_filter = text
        for item in self.queue_manager.queue:
            if item.queue_id in self.item_widgets:
                w = self.item_widgets[item.queue_id]
                if self.current_filter == "All" or item.status == self.current_filter:
                    w.setVisible(True)
                else:
                    w.setVisible(False)

    def refresh_queue(self):
        # Full refresh
        for i in reversed(range(self.list_layout.count())): 
            widget = self.list_layout.itemAt(i).widget()
            if widget and widget != self.lbl_empty:
                widget.setParent(None)
                widget.deleteLater()
        self.item_widgets.clear()
        
        for item in self.queue_manager.queue:
            w = QueueItemWidget(item)
            w.retry_requested.connect(self.retry_requested.emit)
            self.list_layout.addWidget(w)
            self.item_widgets[item.queue_id] = w
            
        self.lbl_empty.setVisible(len(self.queue_manager.queue) == 0)
        self.apply_filter(self.current_filter)
        self.update_summary()
        
    def update_item(self, queue_id: str):
        if queue_id == "CIRCUIT_BREAKER_TRIPPED":
            self.lbl_circuit_breaker.setVisible(True)
            self.lbl_circuit_breaker.setText(f"⚠ Temporary access restriction detected. Queue paused for {self.queue_manager.circuit_breaker.get_remaining_pause()} seconds...")
            return
            
        if queue_id in self.item_widgets:
            w = self.item_widgets[queue_id]
            w.update_ui()
            item = w.item
            if self.current_filter != "All" and item.status != self.current_filter:
                w.setVisible(False)
            elif self.current_filter == "All" or item.status == self.current_filter:
                w.setVisible(True)
                
        self.update_summary()
        
    def update_summary(self):
        # Hide circuit breaker warning if no longer paused
        if hasattr(self.queue_manager, 'circuit_breaker') and not self.queue_manager.circuit_breaker.is_paused():
            self.lbl_circuit_breaker.setVisible(False)
            
        q = self.queue_manager.queue
        total = len(q)
        completed = sum(1 for i in q if i.status == "Completed")
        failed = sum(1 for i in q if i.status == "Failed")
        skipped = sum(1 for i in q if i.status == "Skipped")
        cancelled = sum(1 for i in q if i.status == "Cancelled")
        waiting = sum(1 for i in q if i.status == "Waiting")
        retrying = sum(1 for i in q if i.status == "Retrying")
        
        self.lbl_main_progress.setText(f"Progress: {completed} / {total}")
        
        self.lbl_detailed_stats.setText(
            f"Completed: {completed}   Failed: {failed}   Retrying: {retrying}   Skipped: {skipped}   Cancelled: {cancelled}   Waiting: {waiting}"
        )
        
        if total > 0:
            self.global_progress.setValue(int((completed / total) * 100))
        else:
            self.global_progress.setValue(0)
