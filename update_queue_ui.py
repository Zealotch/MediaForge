import sys

with open('ui/components/queue_widget.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

new_lines = []
skip = False
for i, line in enumerate(lines):
    if line.strip() == 'def update_ui(self):':
        skip = True
        
        # INSERT update_ui
        new_ui = '''    def update_ui(self):
        prefix = "  "
        if self.item.status == "Completed":
            prefix = "✓ "
            self.lbl_status.setStyleSheet("color: green; font-weight: bold;")
        elif self.item.status == "Failed":
            prefix = "! "
            self.lbl_status.setStyleSheet("color: red; font-weight: bold;")
        elif self.item.status == "Skipped":
            prefix = "  "
            self.lbl_status.setStyleSheet("color: orange; font-weight: bold;")
        elif self.item.status in ["Downloading", "Processing"]:
            prefix = "↓ "
            self.lbl_status.setStyleSheet("color: #2196F3; font-weight: bold;")
        else:
            self.lbl_status.setStyleSheet("color: gray;")
            
        # Format index + title
        idx_str = f"{self.item.playlist_index + 1:03d}" if self.item.playlist_index >= 0 else ""
        self.lbl_title.setText(f"{prefix}{idx_str} {self.item.title}".strip())
        self.lbl_status.setText(self.item.status)
        
        show_progress = self.item.status in ["Downloading", "Processing"]
        self.progress_bar.setVisible(show_progress)
        self.lbl_stats.setVisible(show_progress)
        
        if show_progress:
            self.progress_bar.setValue(int(self.item.progress))
            self.lbl_stats.setText(f"{self.item.size} | {self.item.speed} | {self.item.eta}")
            if self.item.status == "Processing":
                self.progress_bar.setRange(0, 0) # Indeterminate
            else:
                self.progress_bar.setRange(0, 100)
                
        show_error = self.item.status == "Failed"
        self.lbl_error.setVisible(show_error)
        self.btn_retry.setVisible(show_error)
        if show_error:
            self.lbl_error.setText(self.item.error_message)
'''
        new_lines.append(new_ui + '\n')
        continue

    if skip and line.strip() == 'class QueueWidget(QWidget):':
        skip = False
        
    if not skip:
        if line.strip() == 'def setup_ui(self):':
            skip = True
            new_setup = '''    def setup_ui(self):
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        
        # List Area
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_widget = QWidget()
        self.list_layout = QVBoxLayout(self.scroll_widget)
        self.list_layout.setAlignment(Qt.AlignTop)
        
        self.scroll_area.setWidget(self.scroll_widget)
        self.layout.addWidget(self.scroll_area)
        
        # Global Progress Header
        self.global_progress_layout = QHBoxLayout()
        self.lbl_summary = QLabel("Progress: 0 / 0")
        self.lbl_summary.setStyleSheet("font-size: 14px; font-weight: bold;")
        self.global_progress = QProgressBar()
        self.global_progress.setRange(0, 100)
        
        self.global_progress_layout.addWidget(self.lbl_summary)
        self.global_progress_layout.addWidget(self.global_progress)
        self.layout.addLayout(self.global_progress_layout)
'''
            new_lines.append(new_setup + '\n')
            continue
            
    if skip and line.strip() == 'def refresh_queue(self):':
        skip = False
        
    if not skip:
        if line.strip() == 'def update_summary(self):':
            skip = True
            new_summary = '''    def update_summary(self):
        q = self.queue_manager.queue
        total = len(q)
        completed = sum(1 for i in q if i.status == "Completed")
        failed = sum(1 for i in q if i.status == "Failed")
        skipped = sum(1 for i in q if i.status == "Skipped")
        
        processed = completed + failed + skipped
        self.lbl_summary.setText(f"Progress: {processed} / {total}")
        
        if total > 0:
            self.global_progress.setValue(int((processed / total) * 100))
        else:
            self.global_progress.setValue(0)
'''
            new_lines.append(new_summary + '\n')
            break
            
    if not skip:
        new_lines.append(line)

with open('ui/components/queue_widget.py', 'w', encoding='utf-8') as f:
    f.writelines(new_lines)
