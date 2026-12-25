import sys
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, 
                               QLabel, QLineEdit, QPushButton, QTextEdit,
                               QFileDialog, QTabWidget, QWidget, QFormLayout, QGroupBox, QCheckBox, QComboBox, QMessageBox, QApplication, QListWidget, QSpinBox)
from PySide6.QtCore import Qt
import subprocess
import os
import shutil
from utils.config import load_config, save_config, get_setting, set_setting
from utils.profile_manager import load_profiles, save_profile, delete_profile, reset_builtin_profiles, get_builtin_profiles
from ui.profile_dialog import ProfileDialog
from core.validators import get_dependency_status
from services.diagnostics_service import DiagnosticsService
from utils.logger import get_log_dir, clear_logs as clear_app_logs
from utils.paths import get_base_dir
from database.db import get_db_path

class SettingsWindow(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(650, 500)
        self.setup_ui()
        self.load_current_settings()
        
    def showEvent(self, event):
        super().showEvent(event)
        self.load_logs()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        
        self.tabs = QTabWidget()
        
        # General Tab
        self.tab_general = QWidget()
        form_general = QFormLayout(self.tab_general)
        
        self.txt_download_folder = QLineEdit()
        btn_browse_dl = QPushButton("Browse...")
        btn_browse_dl.clicked.connect(self.browse_download_folder)
        
        dl_layout = QHBoxLayout()
        dl_layout.addWidget(self.txt_download_folder)
        dl_layout.addWidget(btn_browse_dl)
        
        form_general.addRow("Default Download Folder:", dl_layout)
        
        self.combo_queue_mode = QComboBox()
        self.combo_queue_mode.addItem("Fast (Batch)", "fast")
        self.combo_queue_mode.addItem("Safe (Sequential)", "safe")
        form_general.addRow("Queue Mode:", self.combo_queue_mode)
        
        self.tabs.addTab(self.tab_general, "General")
        
        # Storage Tab
        self.tab_storage = QWidget()
        form_storage = QFormLayout(self.tab_storage)
        
        self.combo_storage_mode = QComboBox()
        self.combo_storage_mode.addItems(["Single Folder", "Organize Automatically"])
        form_storage.addRow("Storage Mode:", self.combo_storage_mode)
        
        self.txt_folder_template = QLineEdit()
        self.txt_folder_template.setPlaceholderText("Music/%(artist)s/%(album)s/")
        form_storage.addRow("Folder Template:", self.txt_folder_template)
        
        self.txt_filename_template = QLineEdit()
        self.txt_filename_template.setPlaceholderText("%(playlist_index)s - %(title)s.%(ext)s")
        form_storage.addRow("Filename Template:", self.txt_filename_template)
        
        # Helper label for storage
        lbl_storage_help = QLabel("Templates support variables like %(artist)s, %(album)s, %(title)s, %(ext)s, %(playlist_index)02d.")
        lbl_storage_help.setStyleSheet("color: gray;")
        lbl_storage_help.setWordWrap(True)
        form_storage.addRow(lbl_storage_help)
        
        self.tabs.addTab(self.tab_storage, "Storage")
        
        # Profiles Tab
        self.tab_profiles = QWidget()
        layout_profiles = QVBoxLayout(self.tab_profiles)
        
        self.list_profiles = QListWidget()
        self.list_profiles.currentRowChanged.connect(self.on_profile_selected)
        layout_profiles.addWidget(self.list_profiles)
        
        profile_btn_layout = QHBoxLayout()
        self.btn_new_profile = QPushButton("New")
        self.btn_edit_profile = QPushButton("Edit")
        self.btn_duplicate_profile = QPushButton("Duplicate")
        self.btn_delete_profile = QPushButton("Delete")
        self.btn_reset_profiles = QPushButton("Reset Built-in")
        
        self.btn_new_profile.clicked.connect(self.new_profile)
        self.btn_edit_profile.clicked.connect(self.edit_profile)
        self.btn_duplicate_profile.clicked.connect(self.duplicate_profile)
        self.btn_delete_profile.clicked.connect(self.delete_profile)
        self.btn_reset_profiles.clicked.connect(self.reset_profiles)
        
        profile_btn_layout.addWidget(self.btn_new_profile)
        profile_btn_layout.addWidget(self.btn_edit_profile)
        profile_btn_layout.addWidget(self.btn_duplicate_profile)
        profile_btn_layout.addWidget(self.btn_delete_profile)
        profile_btn_layout.addWidget(self.btn_reset_profiles)
        
        layout_profiles.addLayout(profile_btn_layout)
        self.tabs.addTab(self.tab_profiles, "Profiles")
        
        # Metadata Tab
        self.tab_metadata = QWidget()
        layout_metadata = QVBoxLayout(self.tab_metadata)
        
        self.chk_embed_metadata = QCheckBox("Embed Metadata")
        self.chk_embed_cover = QCheckBox("Embed Cover Art")
        self.chk_use_playlist_album = QCheckBox("Use Playlist Name as Album")
        
        layout_metadata.addWidget(self.chk_embed_metadata)
        layout_metadata.addWidget(self.chk_embed_cover)
        layout_metadata.addWidget(self.chk_use_playlist_album)
        layout_metadata.addStretch()
        
        self.tabs.addTab(self.tab_metadata, "Metadata")
        
        # Dependencies Tab
        self.tab_paths = QWidget()
        paths_layout = QVBoxLayout(self.tab_paths)
        
        form_paths = QFormLayout()
        
        self.txt_ytdlp_path = QLineEdit()
        self.txt_ytdlp_path.setPlaceholderText("Leave empty to use bundled yt-dlp")
        btn_browse_ytdlp = QPushButton("Browse...")
        btn_browse_ytdlp.clicked.connect(lambda: self.browse_exe(self.txt_ytdlp_path))
        ytdlp_layout = QHBoxLayout()
        ytdlp_layout.addWidget(self.txt_ytdlp_path)
        ytdlp_layout.addWidget(btn_browse_ytdlp)
        
        self.txt_ffmpeg_path = QLineEdit()
        self.txt_ffmpeg_path.setPlaceholderText("Leave empty to use bundled ffmpeg")
        btn_browse_ffmpeg = QPushButton("Browse...")
        btn_browse_ffmpeg.clicked.connect(lambda: self.browse_exe(self.txt_ffmpeg_path))
        ffmpeg_layout = QHBoxLayout()
        ffmpeg_layout.addWidget(self.txt_ffmpeg_path)
        ffmpeg_layout.addWidget(btn_browse_ffmpeg)
        
        form_paths.addRow("Custom yt-dlp path:", ytdlp_layout)
        form_paths.addRow("Custom ffmpeg path:", ffmpeg_layout)
        paths_layout.addLayout(form_paths)
        
        # Dependency Status Box
        status_group = QGroupBox("Status")
        status_layout = QVBoxLayout(status_group)
        self.lbl_dep_status = QLabel("Checking...")
        self.lbl_dep_status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        
        btn_refresh = QPushButton("Refresh Status")
        btn_refresh.clicked.connect(self.refresh_dependencies)
        
        status_layout.addWidget(btn_refresh, alignment=Qt.AlignRight)
        status_layout.addWidget(self.lbl_dep_status)
        paths_layout.addWidget(status_group)
        
        paths_layout.addStretch()
        self.tabs.addTab(self.tab_paths, "Dependencies")
        
        # Input & Quick Actions Tab
        self.tab_input = QWidget()
        form_input = QFormLayout(self.tab_input)
        
        self.chk_monitor_clipboard = QCheckBox("Monitor Clipboard for Media URLs")
        self.chk_auto_analyze = QCheckBox("Auto Analyze pasted URL")
        self.chk_enable_drag_drop = QCheckBox("Enable Drag & Drop")
        self.chk_confirm_quick_dl = QCheckBox("Confirmation before Quick Download")
        
        self.combo_default_profile = QComboBox()
        self.combo_default_profile.addItem("Last Used Profile", "")
        
        form_input.addRow("", self.chk_monitor_clipboard)
        form_input.addRow("", self.chk_auto_analyze)
        form_input.addRow("", self.chk_enable_drag_drop)
        form_input.addRow("", self.chk_confirm_quick_dl)
        form_input.addRow("Default Quick Profile:", self.combo_default_profile)
        
        self.tabs.addTab(self.tab_input, "Input & Actions")
        
        # Diagnostics Tab
        self.tab_diag = QWidget()
        layout_diag = QVBoxLayout(self.tab_diag)
        self.btn_run_diag = QPushButton("Test All Diagnostics")
        self.lbl_diag_results = QLabel("Click 'Test All Diagnostics' to check health.")
        self.lbl_diag_results.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_diag_results.setWordWrap(True)
        
        layout_diag.addWidget(self.btn_run_diag)
        layout_diag.addWidget(self.lbl_diag_results)
        
        # Cache & DB Management
        group_maintenance = QGroupBox("Maintenance")
        maint_layout = QVBoxLayout(group_maintenance)
        self.btn_clear_cache = QPushButton("Clear Thumbnail Cache")
        self.btn_backup_db = QPushButton("Backup Database")
        maint_layout.addWidget(self.btn_clear_cache)
        maint_layout.addWidget(self.btn_backup_db)
        layout_diag.addWidget(group_maintenance)
        
        layout_diag.addStretch()
        self.tabs.addTab(self.tab_diag, "Diagnostics")
        
        # Reliability Tab
        self.tab_reliability = QWidget()
        form_rel = QFormLayout(self.tab_reliability)
        
        self.chk_auto_retry = QCheckBox("Enable Automatic Retry")
        self.spin_max_retry = QSpinBox()
        self.spin_max_retry.setRange(0, 10)
        
        self.combo_403 = QComboBox()
        self.combo_403.addItems(["Auto", "None"])
        self.combo_429 = QComboBox()
        self.combo_429.addItems(["Auto", "None"])
        
        self.chk_circuit_breaker = QCheckBox("Enable Circuit Breaker (Anti-Ban Protection)")
        self.spin_cb_threshold = QSpinBox()
        self.spin_cb_threshold.setRange(1, 20)
        self.spin_cb_pause = QSpinBox()
        self.spin_cb_pause.setRange(10, 3600)
        self.spin_cb_pause.setSuffix(" sec")
        
        form_rel.addRow("Automatic Retry:", self.chk_auto_retry)
        form_rel.addRow("Maximum Retries (Transient):", self.spin_max_retry)
        form_rel.addRow("HTTP 403 Backoff Strategy:", self.combo_403)
        form_rel.addRow("HTTP 429 Backoff Strategy:", self.combo_429)
        form_rel.addRow(QLabel(""))
        form_rel.addRow("Circuit Breaker:", self.chk_circuit_breaker)
        form_rel.addRow("Circuit Breaker Threshold:", self.spin_cb_threshold)
        form_rel.addRow("Pause Duration:", self.spin_cb_pause)
        
        self.tabs.addTab(self.tab_reliability, "Reliability")
        
        # Logs Tab
        self.tab_logs = QWidget()
        layout_logs = QVBoxLayout(self.tab_logs)
        self.txt_logs = QTextEdit()
        self.txt_logs.setReadOnly(True)
        
        log_controls = QHBoxLayout()
        self.btn_refresh_logs = QPushButton("Refresh Logs")
        self.btn_clear_logs = QPushButton("Clear Logs")
        self.combo_log_level = QComboBox()
        self.combo_log_level.addItems(["ALL", "INFO", "WARNING", "ERROR"])
        
        log_controls.addWidget(self.combo_log_level)
        log_controls.addWidget(self.btn_refresh_logs)
        log_controls.addWidget(self.btn_clear_logs)
        log_controls.addWidget(self.btn_clear_logs)
        layout_logs.addLayout(log_controls)
        layout_logs.addWidget(self.txt_logs)
        self.tabs.addTab(self.tab_logs, "Logs")
        
        # About Tab
        self.tab_about = QWidget()
        layout_about = QVBoxLayout(self.tab_about)
        
        lbl_app_name = QLabel("<h2>MediaForge</h2>")
        lbl_version = QLabel("Version: 1.0.0")
        
        lbl_engine = QLabel("<b>Engine:</b> yt-dlp<br><b>Media Processing:</b> FFmpeg<br><br>"
                            "MediaForge is distributed under its respective license. "
                            "It uses yt-dlp (Unlicense) and FFmpeg (GPL/LGPL) internally.<br>"
                            "See THIRD_PARTY_LICENSES.txt for full details.")
        lbl_engine.setWordWrap(True)
        
        layout_about.addWidget(lbl_app_name)
        layout_about.addWidget(lbl_version)
        layout_about.addWidget(QLabel("")) # Spacer
        layout_about.addWidget(lbl_engine)
        layout_about.addStretch()
        
        self.tabs.addTab(self.tab_about, "About")
        # Hook up diagnostics/logs signals
        self.btn_run_diag.clicked.connect(self.run_diagnostics)
        self.btn_clear_cache.clicked.connect(self.clear_thumbnail_cache)
        self.btn_backup_db.clicked.connect(self.backup_database)
        self.btn_refresh_logs.clicked.connect(self.load_logs)
        self.btn_clear_logs.clicked.connect(self.clear_logs)
        self.combo_log_level.currentTextChanged.connect(self.load_logs)
        
        layout.addWidget(self.tabs)
        
        # Buttons
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        
        btn_save = QPushButton("Save")
        btn_save.clicked.connect(self.save_and_close)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        
        btn_layout.addWidget(btn_save)
        btn_layout.addWidget(btn_cancel)
        layout.addLayout(btn_layout)

    def browse_download_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Download Folder")
        if folder:
            self.txt_download_folder.setText(folder)

    def browse_exe(self, line_edit):
        file, _ = QFileDialog.getOpenFileName(self, "Select Executable", filter="Executables (*.exe)")
        if file:
            line_edit.setText(file)

    def load_current_settings(self):
        self.txt_download_folder.setText(get_setting("general", "download_folder", ""))
        self.txt_ytdlp_path.setText(get_setting("paths", "ytdlp", ""))
        self.txt_ffmpeg_path.setText(get_setting("paths", "ffmpeg", ""))
        
        queue_mode = get_setting("general", "queue_mode", "fast")
        idx = self.combo_queue_mode.findData(queue_mode)
        if idx >= 0:
            self.combo_queue_mode.setCurrentIndex(idx)
        
        self.chk_embed_metadata.setChecked(get_setting("metadata", "embed_metadata", True))
        self.chk_embed_cover.setChecked(get_setting("metadata", "embed_cover", True))
        self.chk_use_playlist_album.setChecked(get_setting("metadata", "use_playlist_album", True))
    
        self.combo_queue_mode.setCurrentText(get_setting("general", "queue_mode", "fast"))
        
        # Storage
        self.combo_storage_mode.setCurrentText(get_setting("storage", "mode", "Single Folder"))
        self.txt_folder_template.setText(get_setting("storage", "folder_template", "Music/%(artist)s/%(album)s/"))
        self.txt_filename_template.setText(get_setting("storage", "filename_template", "%(playlist_index)s - %(title)s.%(ext)s"))
            
        self.chk_monitor_clipboard.setChecked(get_setting("input", "monitor_clipboard", False))
        self.chk_auto_analyze.setChecked(get_setting("input", "auto_analyze_paste", True))
        self.chk_enable_drag_drop.setChecked(get_setting("input", "enable_drag_drop", True))
        self.chk_confirm_quick_dl.setChecked(get_setting("quick_download", "confirm_quick_download", True))
        
        self.refresh_dependencies()
        self.refresh_profiles_list()
        
        # Reliability
        self.chk_auto_retry.setChecked(get_setting("reliability", "automatic_retry", True))
        self.spin_max_retry.setValue(get_setting("reliability", "max_retries", 3))
        self.combo_403.setCurrentText(get_setting("reliability", "backoff_403", "Auto"))
        self.combo_429.setCurrentText(get_setting("reliability", "backoff_429", "Auto"))
        self.chk_circuit_breaker.setChecked(get_setting("reliability", "circuit_breaker", True))
        self.spin_cb_threshold.setValue(get_setting("reliability", "circuit_breaker_threshold", 5))
        self.spin_cb_pause.setValue(get_setting("reliability", "pause_duration", 60))
        
        # Set default profile combo value
        def_profile = get_setting("quick_download", "default_profile", "")
        idx = self.combo_default_profile.findData(def_profile)
        if idx >= 0:
            self.combo_default_profile.setCurrentIndex(idx)

    def refresh_profiles_list(self):
        self.list_profiles.clear()
        
        # Preserve current selection in combo if possible
        current_def = self.combo_default_profile.currentData()
        self.combo_default_profile.clear()
        self.combo_default_profile.addItem("Last Used Profile", "")
        
        profiles = load_profiles()
        for name in profiles:
            self.list_profiles.addItem(name)
            self.combo_default_profile.addItem(name, name)
            
        # Restore default profile combo selection
        idx = self.combo_default_profile.findData(current_def)
        if idx >= 0:
            self.combo_default_profile.setCurrentIndex(idx)
            
        self.on_profile_selected()
        
    def on_profile_selected(self):
        item = self.list_profiles.currentItem()
        if not item:
            self.btn_edit_profile.setEnabled(False)
            self.btn_duplicate_profile.setEnabled(False)
            self.btn_delete_profile.setEnabled(False)
            return
            
        name = item.text()
        profiles = load_profiles()
        p = profiles.get(name)
        self.btn_edit_profile.setEnabled(True)
        self.btn_duplicate_profile.setEnabled(True)
        self.btn_delete_profile.setEnabled(p and not p.is_builtin)
        
    def new_profile(self):
        dlg = ProfileDialog(parent=self)
        if dlg.exec():
            # Check name conflict
            profiles = load_profiles()
            if dlg.profile.name in profiles:
                QMessageBox.warning(self, "Error", "Profile name already exists!")
                return
            save_profile(dlg.profile)
            self.refresh_profiles_list()
            
    def edit_profile(self):
        item = self.list_profiles.currentItem()
        if not item: return
        name = item.text()
        profiles = load_profiles()
        p = profiles.get(name)
        if not p: return
        
        dlg = ProfileDialog(p, parent=self)
        if dlg.exec():
            # If it was builtin, make a custom copy (handled by is_builtin flag inside, but we need to change name or just set is_builtin=False)
            if p.is_builtin:
                dlg.profile.is_builtin = False
                if dlg.profile.name == name:
                    dlg.profile.name = f"{name} (Custom)"
                    
            save_profile(dlg.profile)
            self.refresh_profiles_list()
            
    def duplicate_profile(self):
        item = self.list_profiles.currentItem()
        if not item: return
        name = item.text()
        profiles = load_profiles()
        p = profiles.get(name)
        if not p: return
        
        import copy
        new_p = copy.deepcopy(p)
        new_p.name = f"{p.name} Copy"
        new_p.is_builtin = False
        
        dlg = ProfileDialog(new_p, parent=self)
        if dlg.exec():
            if dlg.profile.name in profiles:
                QMessageBox.warning(self, "Error", "Profile name already exists!")
                return
            save_profile(dlg.profile)
            self.refresh_profiles_list()
            
    def delete_profile(self):
        item = self.list_profiles.currentItem()
        if not item: return
        name = item.text()
        profiles = load_profiles()
        p = profiles.get(name)
        if not p or p.is_builtin: return
        
        reply = QMessageBox.question(self, "Confirm Delete", f"Delete profile '{name}'?", QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            delete_profile(name)
            self.refresh_profiles_list()
            
    def reset_profiles(self):
        reply = QMessageBox.question(self, "Confirm Reset", "Reset all built-in profiles? Custom profiles will not be deleted.", QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            reset_builtin_profiles()
            self.refresh_profiles_list()
            
    def run_diagnostics(self):
        self.lbl_diag_results.setText("Running diagnostics...")
        QApplication.processEvents()
        
        results = DiagnosticsService.run_all_diagnostics()
        html = "<ul>"
        for key, val in results.items():
            color = "green" if val['status'] == "OK" else "orange" if val['status'] == "Warning" else "red"
            html += f"<li><b>{key}</b>: <span style='color:{color}'>{val['status']}</span> - {val['message']}</li>"
        html += "</ul>"
        self.lbl_diag_results.setText(html)

    def clear_thumbnail_cache(self):
        cache_dir = get_base_dir() / "data" / "cache"
        if cache_dir.exists():
            try:
                shutil.rmtree(cache_dir)
                QMessageBox.information(self, "Success", "Thumbnail cache cleared.")
            except Exception as e:
                QMessageBox.critical(self, "Error", f"Failed to clear cache: {e}")
        else:
            QMessageBox.information(self, "Cache", "Cache is already empty.")

    def backup_database(self):
        db_path = get_db_path()
        if os.path.exists(db_path):
            backup_path, _ = QFileDialog.getSaveFileName(self, "Save Database Backup", "backup.db", "SQLite Database (*.db)")
            if backup_path:
                try:
                    shutil.copy2(db_path, backup_path)
                    QMessageBox.information(self, "Success", f"Database backed up to {backup_path}")
                except Exception as e:
                    QMessageBox.critical(self, "Error", f"Failed to backup database: {e}")

    def load_logs(self):
        log_file = os.path.join(get_log_dir(), "app.log")
        if not os.path.exists(log_file):
            self.txt_logs.setText("No logs found.")
            return
            
        level = self.combo_log_level.currentText()
        try:
            with open(log_file, 'r', encoding='utf-8') as f:
                lines = f.readlines()
                
            filtered = []
            for line in lines:
                if level == "ALL":
                    filtered.append(line)
                elif f" - {level} - " in line:
                    filtered.append(line)
                    
            self.txt_logs.setText("".join(filtered) if filtered else "No matching logs.")
            self.txt_logs.verticalScrollBar().setValue(self.txt_logs.verticalScrollBar().maximum())
        except Exception as e:
            self.txt_logs.setText(f"Failed to load logs: {e}")

    def clear_logs(self):
        reply = QMessageBox.question(self, "Clear Logs", "Are you sure you want to clear all logs?", QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            if clear_app_logs():
                self.txt_logs.clear()
            else:
                QMessageBox.critical(self, "Error", "Failed to clear logs. They might be in use.")

    def refresh_dependencies(self):
        self.lbl_dep_status.setText("Refreshing...")
        # Temporarily save paths so validators use the current input fields
        set_setting("paths", "ytdlp", self.txt_ytdlp_path.text())
        set_setting("paths", "ffmpeg", self.txt_ffmpeg_path.text())
        
        status = get_dependency_status()
        
        lines = []
        for key, data in status.items():
            if data["available"]:
                # Check if it's bundled
                is_bundled = getattr(sys, 'frozen', False) and 'bin' in str(data['path']).lower()
                state = "Detected (Bundled)" if is_bundled else "Detected (System)"
            else:
                state = "Not Detected"
            lines.append(f"<b>{key.upper()}</b>: {state}<br/>Version: {data['version']}<br/>Path: {data['path']}<br/>")
            
        self.lbl_dep_status.setText("<br/>".join(lines))

    def save_and_close(self):
        set_setting("general", "download_folder", self.txt_download_folder.text())
        set_setting("general", "queue_mode", self.combo_queue_mode.currentText())
        set_setting("paths", "ytdlp", self.txt_ytdlp_path.text())
        set_setting("paths", "ffmpeg", self.txt_ffmpeg_path.text())
        
        set_setting("metadata", "embed_metadata", self.chk_embed_metadata.isChecked())
        set_setting("metadata", "embed_cover", self.chk_embed_cover.isChecked())
        set_setting("metadata", "use_playlist_album", self.chk_use_playlist_album.isChecked())

        set_setting("storage", "mode", self.combo_storage_mode.currentText())
        set_setting("storage", "folder_template", self.txt_folder_template.text())
        set_setting("storage", "filename_template", self.txt_filename_template.text())
        
        set_setting("input", "monitor_clipboard", self.chk_monitor_clipboard.isChecked())
        set_setting("input", "auto_analyze_paste", self.chk_auto_analyze.isChecked())
        set_setting("input", "enable_drag_drop", self.chk_enable_drag_drop.isChecked())
        
        set_setting("quick_download", "confirm_quick_download", self.chk_confirm_quick_dl.isChecked())
        set_setting("quick_download", "default_profile", self.combo_default_profile.currentData())
        
        set_setting("reliability", "automatic_retry", self.chk_auto_retry.isChecked())
        set_setting("reliability", "max_retries", self.spin_max_retry.value())
        set_setting("reliability", "backoff_403", self.combo_403.currentText())
        set_setting("reliability", "backoff_429", self.combo_429.currentText())
        set_setting("reliability", "circuit_breaker", self.chk_circuit_breaker.isChecked())
        set_setting("reliability", "circuit_breaker_threshold", self.spin_cb_threshold.value())
        set_setting("reliability", "pause_duration", self.spin_cb_pause.value())
        
        self.accept()
