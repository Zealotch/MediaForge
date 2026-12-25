"""Modal editor dialog for creating, editing, and duplicating DownloadProfiles."""

from __future__ import annotations

import copy

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mediaforge.domain.models import DownloadProfile, MediaType, StorageMode
from mediaforge.domain.naming import TemplateEngine


class ProfileEditorDialog(QDialog):
    """Profile editor exposing strictly the options honored by YtDlpCommandBuilder."""

    def __init__(
        self,
        profile: DownloadProfile | None = None,
        *,
        existing_names: set[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._original = copy.deepcopy(profile) if profile is not None else None
        self._existing_names = existing_names or set()
        self._result_profile = (
            copy.deepcopy(profile)
            if profile is not None
            else DownloadProfile(
                name="New Profile",
                is_builtin=False,
                media_type=MediaType.AUDIO,
            )
        )

        self.setWindowTitle(
            f"Edit Profile — {self._result_profile.name}" if profile else "New Profile"
        )
        self.resize(540, 470)
        self._build_ui()
        self._load_into_widgets(self._result_profile)

    @property
    def result_profile(self) -> DownloadProfile:
        return self._result_profile

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        self.tabs = QTabWidget(self)
        root.addWidget(self.tabs, stretch=1)

        # Tab 1: General & Media
        tab_gen = QWidget(self)
        fg = QFormLayout(tab_gen)
        fg.setSpacing(10)

        self.txt_name = QLineEdit(tab_gen)
        fg.addRow("Profile Name:", self.txt_name)

        self.cmb_mode = QComboBox(tab_gen)
        self.cmb_mode.addItems([MediaType.AUDIO.value, MediaType.VIDEO.value])
        self.cmb_mode.currentTextChanged.connect(self._on_mode_changed)
        fg.addRow("Mode:", self.cmb_mode)

        # Audio-specific fields
        self.cmb_audio_fmt = QComboBox(tab_gen)
        self.cmb_audio_fmt.addItems(["m4a", "opus", "mp3", "best"])
        self.cmb_audio_fmt.currentTextChanged.connect(self._update_preview)
        fg.addRow("Audio Format:", self.cmb_audio_fmt)

        self.cmb_audio_bitrate = QComboBox(tab_gen)
        self.cmb_audio_bitrate.addItems(["source", "320", "256", "192", "128"])
        fg.addRow("Audio Bitrate (kbps):", self.cmb_audio_bitrate)

        self.cmb_audio_channels = QComboBox(tab_gen)
        self.cmb_audio_channels.addItems(["Original", "Stereo", "Mono"])
        fg.addRow("Audio Channels:", self.cmb_audio_channels)

        self.chk_norm = QCheckBox("Enable EBU R128 Audio Normalization (loudnorm)", tab_gen)
        fg.addRow("", self.chk_norm)

        # Video-specific fields
        self.cmb_video_quality = QComboBox(tab_gen)
        self.cmb_video_quality.addItems(["best", "2160p", "1440p", "1080p", "720p", "480p"])
        fg.addRow("Video Quality:", self.cmb_video_quality)

        self.cmb_video_container = QComboBox(tab_gen)
        self.cmb_video_container.addItems(["mp4", "mkv", "webm"])
        self.cmb_video_container.currentTextChanged.connect(self._update_preview)
        fg.addRow("Container:", self.cmb_video_container)

        self.cmb_fps = QComboBox(tab_gen)
        self.cmb_fps.addItems(["Source", "60", "30"])
        fg.addRow("Target FPS:", self.cmb_fps)

        self.chk_remux = QCheckBox("Prefer Remux (avoid re-encoding when possible)", tab_gen)
        fg.addRow("", self.chk_remux)

        self.tabs.addTab(tab_gen, "Format")

        # Tab 2: Storage & Naming
        tab_store = QWidget(self)
        fs = QFormLayout(tab_store)
        fs.setSpacing(10)

        out_row = QHBoxLayout()
        self.txt_output = QLineEdit(tab_store)
        self.txt_output.setPlaceholderText("Leave empty to use global default download folder")
        self.txt_output.textChanged.connect(self._update_preview)
        btn_browse = QPushButton("Browse...", tab_store)
        btn_browse.clicked.connect(self._browse_dir)
        out_row.addWidget(self.txt_output, stretch=1)
        out_row.addWidget(btn_browse)
        fs.addRow("Output Folder:", out_row)

        self.cmb_storage_mode = QComboBox(tab_store)
        self.cmb_storage_mode.addItems(
            [StorageMode.SINGLE_FOLDER.value, StorageMode.ORGANIZE_AUTO.value]
        )
        self.cmb_storage_mode.currentTextChanged.connect(self._update_preview)
        fs.addRow("Storage Mode:", self.cmb_storage_mode)

        self.txt_folder_tmpl = QLineEdit(tab_store)
        self.txt_folder_tmpl.setPlaceholderText("Music/%(artist)s/%(album)s/")
        self.txt_folder_tmpl.textChanged.connect(self._update_preview)
        fs.addRow("Folder Template:", self.txt_folder_tmpl)

        self.txt_filename_tmpl = QLineEdit(tab_store)
        self.txt_filename_tmpl.setPlaceholderText("%(playlist_index)s - %(title)s.%(ext)s")
        self.txt_filename_tmpl.textChanged.connect(self._update_preview)
        fs.addRow("Filename Template:", self.txt_filename_tmpl)

        self.lbl_preview = QLabel("", tab_store)
        self.lbl_preview.setProperty("role", "mono")
        self.lbl_preview.setWordWrap(True)
        fs.addRow("Preview:", self.lbl_preview)

        self.tabs.addTab(tab_store, "Storage & Naming")

        # Tab 3: Metadata & Engine Tuning
        tab_meta = QWidget(self)
        fm = QFormLayout(tab_meta)
        fm.setSpacing(10)

        self.chk_meta = QCheckBox("Embed Metadata Tags", tab_meta)
        self.chk_cover = QCheckBox("Embed Cover Art", tab_meta)
        self.chk_pl_album = QCheckBox("Use Playlist Name as Album", tab_meta)
        self.chk_sidecar_thumb = QCheckBox(
            "Save Separate Thumbnail File (OFF recommended)", tab_meta
        )
        self.chk_sidecar_json = QCheckBox("Write .info.json Sidecar (OFF recommended)", tab_meta)

        self.spin_retries = QSpinBox(tab_meta)
        self.spin_retries.setRange(0, 20)

        self.spin_frags = QSpinBox(tab_meta)
        self.spin_frags.setRange(1, 16)

        fm.addRow("", self.chk_meta)
        fm.addRow("", self.chk_cover)
        fm.addRow("", self.chk_pl_album)
        fm.addRow("", self.chk_sidecar_thumb)
        fm.addRow("", self.chk_sidecar_json)
        fm.addRow("yt-dlp Retries:", self.spin_retries)
        fm.addRow("Concurrent Fragments:", self.spin_frags)

        self.tabs.addTab(tab_meta, "Metadata & Advanced")

        # Buttons
        btns = QHBoxLayout()
        btns.addStretch()

        self.btn_save_copy = QPushButton("Save As Copy", self)
        self.btn_save_copy.setProperty("variant", "secondary")
        self.btn_save_copy.clicked.connect(self._save_as_copy)

        self.btn_save = QPushButton("Save", self)
        self.btn_save.setProperty("variant", "primary")
        self.btn_save.clicked.connect(self._save)
        if self._result_profile.is_builtin:
            self.btn_save.setEnabled(False)

        btn_cancel = QPushButton("Cancel", self)
        btn_cancel.setProperty("variant", "ghost")
        btn_cancel.clicked.connect(self.reject)

        btns.addWidget(self.btn_save_copy)
        btns.addWidget(self.btn_save)
        btns.addWidget(btn_cancel)
        root.addLayout(btns)

    def _load_into_widgets(self, p: DownloadProfile) -> None:
        self.txt_name.setText(p.name)
        self.cmb_mode.setCurrentText(p.media_type.value)
        self.cmb_audio_fmt.setCurrentText(p.audio_format)
        self.cmb_audio_bitrate.setCurrentText(p.audio_bitrate)
        self.cmb_audio_channels.setCurrentText(p.audio_channels)
        self.chk_norm.setChecked(p.audio_normalization)

        self.cmb_video_quality.setCurrentText(p.video_quality)
        self.cmb_video_container.setCurrentText(p.video_container)
        self.cmb_fps.setCurrentText(p.fps)
        self.chk_remux.setChecked(p.prefer_remux)

        self.txt_output.setText(p.output_dir)
        self.cmb_storage_mode.setCurrentText(p.storage_mode.value)
        self.txt_folder_tmpl.setText(p.folder_template)
        self.txt_filename_tmpl.setText(p.filename_template)

        self.chk_meta.setChecked(p.metadata_enabled)
        self.chk_cover.setChecked(p.cover_enabled)
        self.chk_pl_album.setChecked(p.use_playlist_as_album)
        self.chk_sidecar_thumb.setChecked(p.save_thumbnail_separately)
        self.chk_sidecar_json.setChecked(p.write_info_json)
        self.spin_retries.setValue(p.retry_count)
        self.spin_frags.setValue(p.concurrent_fragments)

        self._on_mode_changed(p.media_type.value)
        self._update_preview()

    def _on_mode_changed(self, mode_text: str) -> None:
        is_audio = mode_text == MediaType.AUDIO.value
        for w in (
            self.cmb_audio_fmt,
            self.cmb_audio_bitrate,
            self.cmb_audio_channels,
            self.chk_norm,
        ):
            w.setEnabled(is_audio)
        for w in (self.cmb_video_quality, self.cmb_video_container, self.cmb_fps, self.chk_remux):
            w.setEnabled(not is_audio)
        self._update_preview()

    def _browse_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Select Output Folder", self.txt_output.text()
        )
        if folder:
            self.txt_output.setText(folder)

    def _update_preview(self) -> None:
        is_audio = self.cmb_mode.currentText() == MediaType.AUDIO.value
        ext = (
            self.cmb_audio_fmt.currentText() if is_audio else self.cmb_video_container.currentText()
        )
        if ext == "best":
            ext = "m4a"
        preview = TemplateEngine.resolve_preview_path(
            root_folder=self.txt_output.text().strip() or "Downloads",
            storage_mode=StorageMode.from_raw(self.cmb_storage_mode.currentText()),
            folder_template=self.txt_folder_tmpl.text().strip(),
            filename_template=self.txt_filename_tmpl.text().strip(),
            context={
                "artist": "Ado",
                "album": "Kyougen",
                "title": "Gira Gira",
                "playlist_index": 3,
                "ext": ext,
            },
            fallback_title="Gira Gira",
            ext=ext,
        )
        self.lbl_preview.setText(preview)

    def _build_profile_from_form(self, *, force_custom: bool) -> DownloadProfile | None:
        name = self.txt_name.text().strip()
        if not name:
            QMessageBox.warning(self, "Invalid Profile", "Profile name cannot be empty.")
            return None

        if force_custom and self._original is not None and name == self._original.name:
            name = f"{name} (Custom)"
            self.txt_name.setText(name)

        original_name = self._original.name if self._original else ""
        if name in self._existing_names and (force_custom or name != original_name):
            QMessageBox.warning(
                self,
                "Duplicate Name",
                f"A profile named '{name}' already exists. Choose a unique name.",
            )
            return None

        return DownloadProfile(
            name=name,
            is_builtin=False if force_custom else self._result_profile.is_builtin,
            media_type=MediaType.from_raw(self.cmb_mode.currentText()),
            audio_format=self.cmb_audio_fmt.currentText(),
            audio_bitrate=self.cmb_audio_bitrate.currentText(),
            audio_channels=self.cmb_audio_channels.currentText(),
            audio_normalization=self.chk_norm.isChecked(),
            video_quality=self.cmb_video_quality.currentText(),
            video_container=self.cmb_video_container.currentText(),
            fps=self.cmb_fps.currentText(),
            prefer_remux=self.chk_remux.isChecked(),
            metadata_enabled=self.chk_meta.isChecked(),
            cover_enabled=self.chk_cover.isChecked(),
            use_playlist_as_album=self.chk_pl_album.isChecked(),
            save_thumbnail_separately=self.chk_sidecar_thumb.isChecked(),
            write_info_json=self.chk_sidecar_json.isChecked(),
            storage_mode=StorageMode.from_raw(self.cmb_storage_mode.currentText()),
            output_dir=self.txt_output.text().strip(),
            folder_template=self.txt_folder_tmpl.text().strip(),
            filename_template=self.txt_filename_tmpl.text().strip(),
            retry_count=self.spin_retries.value(),
            concurrent_fragments=self.spin_frags.value(),
        )

    def _save(self) -> None:
        prof = self._build_profile_from_form(force_custom=False)
        if prof is not None:
            self._result_profile = prof
            self.accept()

    def _save_as_copy(self) -> None:
        prof = self._build_profile_from_form(force_custom=True)
        if prof is not None:
            self._result_profile = prof
            self.accept()
