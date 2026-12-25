from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, 
                               QLabel, QLineEdit, QPushButton, QFileDialog, 
                               QFormLayout, QComboBox, QCheckBox, QMessageBox, QTabWidget, QWidget)
from PySide6.QtCore import Qt
from core.profile import DownloadProfile

class ProfileDialog(QDialog):
    def __init__(self, profile: DownloadProfile = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit Profile" if profile else "New Profile")
        self.resize(500, 450)
        
        self.original_profile = profile
        self.profile = profile or DownloadProfile(
            name="New Profile",
            is_builtin=False,
            mode="Audio",
            audio_format="m4a",
            video_quality="1080p",
            metadata_enabled=True,
            cover_enabled=True,
            use_playlist_as_album=True,
            output_dir=""
        )
        
        self.setup_ui()
        self.load_data()
        
    def setup_ui(self):
        layout = QVBoxLayout(self)
        
        # Tabs
        self.tabs = QTabWidget()
        
        # --- GENERAL TAB ---
        self.tab_general = QWidget()
        form_gen = QFormLayout(self.tab_general)
        
        self.txt_name = QLineEdit()
        form_gen.addRow("Profile Name:", self.txt_name)
        
        self.combo_mode = QComboBox()
        self.combo_mode.addItems(["Audio", "Video"])
        self.combo_mode.currentTextChanged.connect(self.on_mode_changed)
        form_gen.addRow("Mode:", self.combo_mode)
        
        self.combo_format = QComboBox()
        form_gen.addRow("Format/Quality:", self.combo_format)
        
        self.txt_output = QLineEdit()
        self.txt_output.setPlaceholderText("Leave empty for default (Root Folder)")
        btn_browse = QPushButton("...")
        btn_browse.clicked.connect(self.browse)
        hl = QHBoxLayout()
        hl.addWidget(self.txt_output)
        hl.addWidget(btn_browse)
        form_gen.addRow("Root Output Folder:", hl)
        
        self.combo_storage_mode = QComboBox()
        self.combo_storage_mode.addItems(["Single Folder", "Organize Automatically"])
        form_gen.addRow("Storage Mode:", self.combo_storage_mode)
        
        self.txt_folder_template = QLineEdit()
        self.txt_folder_template.setPlaceholderText("e.g. Music/%(artist)s/%(album)s/")
        form_gen.addRow("Folder Template:", self.txt_folder_template)
        
        self.txt_filename_template = QLineEdit()
        self.txt_filename_template.setPlaceholderText("e.g. %(playlist_index)s - %(title)s.%(ext)s")
        form_gen.addRow("Filename Template:", self.txt_filename_template)
        
        # --- AUDIO TAB ---
        self.tab_audio = QWidget()
        form_aud = QFormLayout(self.tab_audio)
        self.cmb_audio_quality = QComboBox()
        self.cmb_audio_quality.addItems(["Best Available", "High", "Medium", "Custom"])
        form_aud.addRow("Audio Quality:", self.cmb_audio_quality)
        
        self.cmb_audio_bitrate = QComboBox()
        self.cmb_audio_bitrate.addItems(["320", "256", "192", "128", "Custom"])
        form_aud.addRow("Audio Bitrate (kbps):", self.cmb_audio_bitrate)
        
        self.cmb_audio_channels = QComboBox()
        self.cmb_audio_channels.addItems(["Original", "Stereo", "Mono"])
        form_aud.addRow("Audio Channels:", self.cmb_audio_channels)
        
        self.chk_normalization = QCheckBox("Enable Audio Normalization (Warning: additional processing)")
        form_aud.addRow("", self.chk_normalization)
        
        # --- VIDEO TAB ---
        self.tab_video = QWidget()
        form_vid = QFormLayout(self.tab_video)
        
        self.cmb_video_container = QComboBox()
        self.cmb_video_container.addItems(["mp4", "mkv", "webm"])
        form_vid.addRow("Container:", self.cmb_video_container)
        
        self.cmb_video_codec = QComboBox()
        self.cmb_video_codec.addItems(["Auto", "H.264", "H.265/HEVC", "VP9", "AV1"])
        form_vid.addRow("Video Codec Pref:", self.cmb_video_codec)
        
        self.cmb_audio_codec = QComboBox()
        self.cmb_audio_codec.addItems(["Auto", "AAC", "Opus"])
        form_vid.addRow("Audio Codec Pref:", self.cmb_audio_codec)
        
        self.cmb_fps = QComboBox()
        self.cmb_fps.addItems(["Source", "30", "60"])
        form_vid.addRow("FPS:", self.cmb_fps)
        
        self.chk_prefer_remux = QCheckBox("Prefer Remux (Avoid Re-encoding if possible)")
        self.chk_prefer_remux.setChecked(True)
        form_vid.addRow("", self.chk_prefer_remux)
        
        # --- METADATA TAB ---
        self.tab_meta = QWidget()
        form_meta = QFormLayout(self.tab_meta)
        
        self.chk_metadata = QCheckBox("Embed Metadata")
        form_meta.addRow("", self.chk_metadata)
        
        self.chk_cover = QCheckBox("Embed Cover Art")
        form_meta.addRow("", self.chk_cover)
        
        self.chk_playlist = QCheckBox("Use Playlist Name as Album")
        form_meta.addRow("", self.chk_playlist)
        
        self.chk_save_thumbnail = QCheckBox("Save Thumbnail Separately")
        form_meta.addRow("", self.chk_save_thumbnail)
        
        # --- ADVANCED TAB ---
        self.tab_adv = QWidget()
        form_adv = QFormLayout(self.tab_adv)
        lbl_adv_warn = QLabel("Advanced options. Leave as default if unsure.")
        lbl_adv_warn.setStyleSheet("color: orange;")
        form_adv.addRow(lbl_adv_warn)
        
        self.txt_retry = QLineEdit("3")
        form_adv.addRow("Retry Count:", self.txt_retry)
        self.txt_concurrent = QLineEdit("1")
        form_adv.addRow("Concurrent Fragments:", self.txt_concurrent)
        
        self.tabs.addTab(self.tab_general, "General")
        self.tabs.addTab(self.tab_audio, "Audio")
        self.tabs.addTab(self.tab_video, "Video")
        self.tabs.addTab(self.tab_meta, "Metadata")
        self.tabs.addTab(self.tab_adv, "Advanced")
        
        layout.addWidget(self.tabs)
        
        # Buttons
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        
        self.btn_save_as = QPushButton("Save As Copy")
        self.btn_save_as.clicked.connect(self.save_as)
        btn_layout.addWidget(self.btn_save_as)
        
        self.btn_save = QPushButton("Save")
        self.btn_save.clicked.connect(self.save)
        if self.profile.is_builtin:
            self.btn_save.setEnabled(False) # Builtin profiles must use Save As
            
        btn_layout.addWidget(self.btn_save)
        
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(btn_cancel)
        
        layout.addLayout(btn_layout)
        
    def on_mode_changed(self, mode):
        self.combo_format.clear()
        if mode == "Audio":
            self.combo_format.addItems(["m4a", "mp3", "opus", "best"])
            self.chk_cover.setEnabled(True)
            self.chk_playlist.setEnabled(True)
            self.tabs.setTabVisible(1, True)
            self.tabs.setTabVisible(2, False)
        else:
            self.combo_format.addItems(["best", "1080p", "720p", "480p"])
            self.chk_cover.setEnabled(False)
            self.chk_playlist.setEnabled(False)
            self.tabs.setTabVisible(1, False)
            self.tabs.setTabVisible(2, True)
            
    def load_data(self):
        p = self.profile
        self.txt_name.setText(p.name)
        self.combo_mode.setCurrentText(p.mode)
        self.on_mode_changed(p.mode)
        if p.mode == "Audio":
            self.combo_format.setCurrentText(p.audio_format)
        else:
            self.combo_format.setCurrentText(p.video_quality)
            
        self.txt_output.setText(p.root_folder or p.output_dir)
        self.combo_storage_mode.setCurrentText(p.storage_mode)
        self.txt_folder_template.setText(p.folder_template)
        self.txt_filename_template.setText(p.filename_template)
        
        self.cmb_audio_quality.setCurrentText(p.audio_quality)
        self.cmb_audio_bitrate.setCurrentText(p.audio_bitrate)
        self.cmb_audio_channels.setCurrentText(p.audio_channels)
        self.chk_normalization.setChecked(p.audio_normalization)
        
        self.cmb_video_container.setCurrentText(p.video_container)
        self.cmb_video_codec.setCurrentText(p.video_codec)
        self.cmb_audio_codec.setCurrentText(p.audio_codec)
        self.cmb_fps.setCurrentText(p.fps)
        self.chk_prefer_remux.setChecked(p.prefer_remux)
        
        self.chk_metadata.setChecked(p.metadata_enabled)
        self.chk_cover.setChecked(p.cover_enabled)
        self.chk_playlist.setChecked(p.use_playlist_as_album)
        self.chk_save_thumbnail.setChecked(p.save_thumbnail_separately)
        
        retry = p.ytdlp_advanced.get("retry_count", "3")
        self.txt_retry.setText(str(retry))
        conc = p.ytdlp_advanced.get("concurrent_fragments", "1")
        self.txt_concurrent.setText(str(conc))

    def browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Output Folder")
        if folder:
            self.txt_output.setText(folder)
            
    def validate(self):
        name = self.txt_name.text().strip()
        if not name:
            QMessageBox.warning(self, "Error", "Profile name cannot be empty.")
            return False
            
        if self.combo_mode.currentText() == "Video" and not self.chk_prefer_remux.isChecked():
            res = QMessageBox.question(self, "Re-encode Warning", 
                "Disabling 'Prefer Remux' will force a re-encode. This may reduce quality and significantly increase processing time. Continue?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if res != QMessageBox.Yes:
                return False
                
        return True
            
    def save_data_to_profile(self, p):
        p.name = self.txt_name.text().strip()
        p.mode = self.combo_mode.currentText()
        if p.mode == "Audio":
            p.audio_format = self.combo_format.currentText()
        else:
            p.video_quality = self.combo_format.currentText()
            
        p.output_dir = self.txt_output.text().strip()
        p.root_folder = self.txt_output.text().strip()
        p.storage_mode = self.combo_storage_mode.currentText()
        p.folder_template = self.txt_folder_template.text().strip()
        p.filename_template = self.txt_filename_template.text().strip()
        
        p.audio_quality = self.cmb_audio_quality.currentText()
        p.audio_bitrate = self.cmb_audio_bitrate.currentText()
        p.audio_channels = self.cmb_audio_channels.currentText()
        p.audio_normalization = self.chk_normalization.isChecked()
        
        p.video_container = self.cmb_video_container.currentText()
        p.video_codec = self.cmb_video_codec.currentText()
        p.audio_codec = self.cmb_audio_codec.currentText()
        p.fps = self.cmb_fps.currentText()
        p.prefer_remux = self.chk_prefer_remux.isChecked()
        
        p.metadata_enabled = self.chk_metadata.isChecked()
        p.cover_enabled = self.chk_cover.isChecked()
        p.use_playlist_as_album = self.chk_playlist.isChecked()
        p.save_thumbnail_separately = self.chk_save_thumbnail.isChecked()
        
        p.ytdlp_advanced["retry_count"] = self.txt_retry.text().strip() or "3"
        p.ytdlp_advanced["concurrent_fragments"] = self.txt_concurrent.text().strip() or "1"
        
    def save(self):
        if not self.validate(): return
        self.save_data_to_profile(self.profile)
        self.accept()
        
    def save_as(self):
        if not self.validate(): return
        
        import copy
        new_profile = copy.deepcopy(self.profile)
        new_profile.is_builtin = False
        if new_profile.name == (self.original_profile.name if self.original_profile else ""):
            new_profile.name = new_profile.name + " (Copy)"
            self.txt_name.setText(new_profile.name)
            
        self.save_data_to_profile(new_profile)
        self.profile = new_profile
        self.accept()
