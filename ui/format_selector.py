from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, 
                               QRadioButton, QComboBox, QLabel, QButtonGroup, QCheckBox, QLineEdit, QPushButton, QFileDialog)
from PySide6.QtCore import Qt
from core.media_info import MediaInfo, FormatInfo
from utils.profile_manager import load_profiles, get_profile

class FormatSelector(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.media_info = None
        self.video_formats = []
        self.audio_formats = []
        self.is_updating_ui = False
        self.setup_ui()
        self.refresh_profiles()
        
        # Apply default profile if set
        from utils.config import get_setting
        def_prof = get_setting("quick_download", "default_profile", "")
        if def_prof:
            idx = self.combo_profile.findText(def_prof)
            if idx >= 0:
                self.combo_profile.setCurrentIndex(idx)

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        
        # Profile Section
        prof_layout = QHBoxLayout()
        lbl_prof = QLabel("Profile:")
        lbl_prof.setFixedWidth(60)
        self.combo_profile = QComboBox()
        self.combo_profile.currentTextChanged.connect(self._on_profile_selected)
        
        self.btn_customize = QPushButton("Customize")
        self.btn_customize.clicked.connect(self._open_profile_editor)
        
        prof_layout.addWidget(lbl_prof)
        prof_layout.addWidget(self.combo_profile, stretch=1)
        prof_layout.addWidget(self.btn_customize)
        
        # Mode Selection
        mode_layout = QHBoxLayout()
        mode_label = QLabel("Mode:")
        mode_label.setFixedWidth(60)
        
        self.btn_group = QButtonGroup(self)
        self.rb_video = QRadioButton("Video")
        self.rb_audio = QRadioButton("Audio")
        self.rb_video.setChecked(True)
        
        self.btn_group.addButton(self.rb_video)
        self.btn_group.addButton(self.rb_audio)
        
        mode_layout.addWidget(mode_label)
        mode_layout.addWidget(self.rb_video)
        mode_layout.addWidget(self.rb_audio)
        mode_layout.addStretch()
        
        # Format Dropdown
        format_layout = QHBoxLayout()
        format_label = QLabel("Format:")
        format_label.setFixedWidth(60)
        self.combo_format = QComboBox()
        self.combo_format.setMinimumWidth(350)
        self.combo_format.currentIndexChanged.connect(self._on_manual_edit)
        
        format_layout.addWidget(format_label)
        format_layout.addWidget(self.combo_format)
        format_layout.addStretch()
        
        # Options Row
        switches_layout = QHBoxLayout()
        self.chk_metadata = QCheckBox("Metadata")
        self.chk_cover = QCheckBox("Cover Art")
        self.chk_playlist = QCheckBox("Playlist as Album")
        
        self.chk_metadata.toggled.connect(self._on_manual_edit)
        self.chk_cover.toggled.connect(self._on_manual_edit)
        self.chk_playlist.toggled.connect(self._on_manual_edit)
        
        switches_layout.addWidget(self.chk_metadata)
        switches_layout.addWidget(self.chk_cover)
        switches_layout.addWidget(self.chk_playlist)
        switches_layout.addStretch()
        
        # Output Row
        out_layout = QHBoxLayout()
        lbl_out = QLabel("Output:")
        lbl_out.setFixedWidth(60)
        self.txt_output = QLineEdit()
        self.txt_output.setPlaceholderText("Default Download Folder")
        self.txt_output.textChanged.connect(self._on_manual_edit)
        btn_out = QPushButton("...")
        btn_out.clicked.connect(self._browse_output)
        
        out_layout.addWidget(lbl_out)
        out_layout.addWidget(self.txt_output)
        out_layout.addWidget(btn_out)
        
        # Preview Row
        preview_layout = QHBoxLayout()
        lbl_preview_cap = QLabel("Path Preview:")
        lbl_preview_cap.setFixedWidth(80)
        self.lbl_preview = QLabel("Waiting for media...")
        self.lbl_preview.setStyleSheet("color: gray; font-style: italic;")
        self.lbl_preview.setWordWrap(True)
        preview_layout.addWidget(lbl_preview_cap, alignment=Qt.AlignTop)
        preview_layout.addWidget(self.lbl_preview, stretch=1)
        
        layout.addLayout(prof_layout)
        layout.addLayout(mode_layout)
        layout.addLayout(format_layout)
        layout.addLayout(switches_layout)
        layout.addLayout(out_layout)
        layout.addLayout(preview_layout)
        
        # Connect signals
        self.rb_video.toggled.connect(self._on_manual_edit)
        self.rb_video.toggled.connect(self.on_mode_changed)

    def _format_size(self, size_bytes):
        if not size_bytes: return "Size unknown"
        mb = size_bytes / 1024 / 1024
        return f"~{mb:.1f} MB"

    def _format_bitrate(self, bitrate):
        if not bitrate: return "Unknown kbps"
        return f"{int(bitrate)} kbps"

    def refresh_profiles(self):
        self.is_updating_ui = True
        curr = self.combo_profile.currentText()
        self.combo_profile.clear()
        for p in load_profiles():
            self.combo_profile.addItem(p)
        self.combo_profile.addItem("Custom")
        
        idx = self.combo_profile.findText(curr)
        if idx >= 0:
            self.combo_profile.setCurrentIndex(idx)
        else:
            self.combo_profile.setCurrentText("Custom")
        self.is_updating_ui = False
        
    def _open_profile_editor(self):
        from ui.profile_dialog import ProfileDialog
        pname = self.combo_profile.currentText()
        if pname == "Custom":
            dlg = ProfileDialog(None, self.window())
        else:
            from utils.profile_manager import get_profile
            p = get_profile(pname)
            dlg = ProfileDialog(p, self.window())
            
        if dlg.exec() == QDialog.Accepted:
            from utils.profile_manager import save_profile
            save_profile(dlg.profile)
            self.refresh_profiles()
            self.combo_profile.setCurrentText(dlg.profile.name)
        
    def _browse_output(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Output Folder")
        if folder:
            self.txt_output.setText(folder)
            
    def _on_manual_edit(self, *args):
        if self.is_updating_ui: return
        self.is_updating_ui = True
        curr = self.combo_profile.currentText()
        if curr != "Custom":
            self.combo_profile.setCurrentText("Custom")
        self.is_updating_ui = False
        self.update_preview()
        
    def _on_profile_selected(self, name):
        if self.is_updating_ui: return
        self.update_preview()
        if name == "Custom": return
        
        p = get_profile(name)
        if p:
            self.is_updating_ui = True
            
            if p.mode == "Audio":
                self.rb_audio.setChecked(True)
            else:
                self.rb_video.setChecked(True)
                
            self.on_mode_changed(self.rb_video.isChecked())
            
            # Try to select the format in the dropdown
            fmt_str = p.audio_format if p.mode == "Audio" else p.video_quality
            for i in range(self.combo_format.count()):
                text = self.combo_format.itemText(i).lower()
                if fmt_str.lower() in text or (fmt_str == "best" and "best" in text):
                    self.combo_format.setCurrentIndex(i)
                    break
                    
            self.chk_metadata.setChecked(p.metadata_enabled)
            self.chk_cover.setChecked(p.cover_enabled)
            self.chk_playlist.setChecked(p.use_playlist_as_album)
            self.txt_output.setText(p.output_dir)
            
            self.is_updating_ui = False

    def on_mode_changed(self, checked):
        if self.is_updating_ui:
            # We still need to populate format dropdown even if updating UI (because profile switch changes mode)
            pass
            
        self.combo_format.clear()
        
        if self.rb_video.isChecked():
            if self.video_formats:
                best = self.video_formats[0]
                best_str = f"Best Video: {best.resolution} • {best.ext.upper()} • {best.vcodec.split('.')[0]} • {self._format_size(best.filesize_approx)}"
                self.combo_format.addItem(best_str, userData={"format_id": best.format_id, "audio_format": ""})
                
                for f in self.video_formats:
                    fps_str = f"{f.fps}fps" if f.fps else ""
                    codec_short = f.vcodec.split(".")[0] if f.vcodec and f.vcodec != "none" else "Unknown"
                    text = f"{f.resolution} {fps_str} • {f.ext.upper()} • {codec_short} • {self._format_size(f.filesize_approx)}"
                    self.combo_format.addItem(text, userData={"format_id": f.format_id, "audio_format": ""})
            else:
                self.combo_format.addItem("Best Video + Audio", {"format_id": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best", "audio_format": ""})
                self.combo_format.addItem("Best Available", {"format_id": "bestvideo+bestaudio/best", "audio_format": ""})
                self.combo_format.addItem("1080p", {"format_id": "bestvideo[height<=1080]+bestaudio/best", "audio_format": ""})
                self.combo_format.addItem("720p", {"format_id": "bestvideo[height<=720]+bestaudio/best", "audio_format": ""})
                self.combo_format.addItem("480p", {"format_id": "bestvideo[height<=480]+bestaudio/best", "audio_format": ""})
        else:
            # Generic explicitly chosen audio options
            self.combo_format.addItem("M4A / AAC", {"format_id": "bestaudio[ext=m4a]/bestaudio", "audio_format": "m4a"})
            self.combo_format.addItem("Opus", {"format_id": "bestaudio", "audio_format": "opus"})
            self.combo_format.addItem("MP3", {"format_id": "bestaudio", "audio_format": "mp3"})
            
            # Additional native streams for power users
            for f in self.audio_formats:
                codec_short = f.acodec.split(".")[0] if f.acodec and f.acodec != "none" else "Unknown"
                text = f"[Native Stream] {f.ext.upper()} • {codec_short} • {self._format_bitrate(f.bitrate)} • {self._format_size(f.filesize_approx)}"
                self.combo_format.addItem(text, userData={"format_id": f.format_id, "audio_format": ""})

    def set_media_info(self, info: MediaInfo):
        self.media_info = info
        self.video_formats = []
        self.audio_formats = []
        
        if not info.is_playlist and info.formats:
            for f in info.formats:
                # We show 'video' (muxed) and 'video_only' as video options
                if f.type in ["video", "video_only"]:
                    self.video_formats.append(f)
                elif f.type == "audio_only":
                    self.audio_formats.append(f)
                    
            # Sort video by resolution height, then fps, then codec preference, then bitrate
            def vid_sort_key(f):
                try:
                    res_h = int(f.resolution.split("x")[1]) if "x" in f.resolution else 0
                except:
                    res_h = 0
                codec_score = 2 if "avc" in f.vcodec or "h264" in f.vcodec else 1
                return (res_h, f.fps or 0, codec_score, f.bitrate or 0)
                
            self.video_formats.sort(key=vid_sort_key, reverse=True)
            
            # Sort audio by codec preference (m4a > opus > others), then bitrate
            def aud_sort_key(f):
                codec_score = 3 if "mp4a" in f.acodec or f.ext == "m4a" else (2 if "opus" in f.acodec else 1)
                return (codec_score, f.bitrate or 0)
                
            self.audio_formats.sort(key=aud_sort_key, reverse=True)
            
        self.on_mode_changed(self.rb_video.isChecked())
        self.update_preview()
        
    def get_current_configuration(self) -> dict:
        data = self.combo_format.currentData()
        if not data:
            data = {"format_id": "", "audio_format": ""}
            
        mode = "Audio" if self.rb_audio.isChecked() else "Video"
            
        from utils.profile_manager import get_profile
        pname = self.combo_profile.currentText()
        p = get_profile(pname)
        
        return {
            "profile_name": pname,
            "mode": mode,
            "format_id": data.get("format_id", ""),
            "audio_format": data.get("audio_format", ""),
            "metadata_enabled": self.chk_metadata.isChecked(),
            "cover_enabled": self.chk_cover.isChecked(),
            "use_playlist_as_album": self.chk_playlist.isChecked(),
            "output_dir": self.txt_output.text().strip(),
            "storage_mode": getattr(self, "_temp_storage_mode", "Single Folder"),
            "root_folder": getattr(self, "_temp_root_folder", ""),
            "folder_template": getattr(self, "_temp_folder_template", ""),
            "filename_template": getattr(self, "_temp_filename_template", ""),
            "audio_quality": p.audio_quality if p else "Best Available",
            "audio_bitrate": p.audio_bitrate if p else "320",
            "audio_normalization": p.audio_normalization if p else False,
            "audio_channels": p.audio_channels if p else "Original",
            "video_container": p.video_container if p else "mp4",
            "video_codec": p.video_codec if p else "Auto",
            "audio_codec": p.audio_codec if p else "Auto",
            "fps": p.fps if p else "Source",
            "prefer_remux": p.prefer_remux if p else True,
            "save_thumbnail_separately": p.save_thumbnail_separately if p else False,
            "ytdlp_advanced": p.ytdlp_advanced if p else {},
            "ffmpeg_advanced": p.ffmpeg_advanced if p else {}
        }

    def update_preview(self):
        if not self.media_info:
            return
            
        from utils.config import get_setting
        from utils.profile_manager import get_profile
        from utils.path_resolver import resolve_output_path
        
        pname = self.combo_profile.currentText()
        p = get_profile(pname)
        
        if p and pname != "Custom":
            storage_mode = p.storage_mode
            root_folder = p.root_folder
            folder_template = p.folder_template
            filename_template = p.filename_template
        else:
            storage_mode = get_setting("storage", "mode", "Single Folder")
            root_folder = self.txt_output.text().strip() or get_setting("general", "download_folder", "")
            folder_template = get_setting("storage", "folder_template", "")
            filename_template = get_setting("storage", "filename_template", "")
            
        self._temp_storage_mode = storage_mode
        self._temp_root_folder = root_folder
        self._temp_folder_template = folder_template
        self._temp_filename_template = filename_template
            
        # Get extension
        data = self.combo_format.currentData()
        ext = "ext"
        if data:
            if "audio_format" in data and data["audio_format"]:
                ext = data["audio_format"]
            elif "format_id" in data:
                f_id = data["format_id"]
                if "mp4" in f_id: ext = "mp4"
                elif "m4a" in f_id: ext = "m4a"
                else: ext = "mkv" # Generic fallback for preview
                
        if storage_mode == "Single Folder":
            folder_template = ""
            
        preview_path = resolve_output_path(root_folder, folder_template, filename_template, self.media_info, ext)
        self.lbl_preview.setText(preview_path)
