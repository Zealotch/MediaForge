"""Shared download configuration panel with profile sync, mode toggle, and live path preview."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mediaforge.application.job_factory import FormatSelection
from mediaforge.application.settings_service import SettingsService
from mediaforge.domain.models import (
    DownloadProfile,
    FormatSpec,
    MediaInfo,
    MediaType,
    StorageMode,
)
from mediaforge.domain.naming import TemplateEngine, validate_clip_range
from mediaforge.presentation.theme.icons import render_svg_icon
from mediaforge.presentation.theme.theme_manager import ThemeManager
from mediaforge.presentation.theme.tokens import ThemeTokens


def _format_size(num_bytes: int) -> str:
    if num_bytes <= 0:
        return "Size unknown"
    mb = num_bytes / (1024 * 1024)
    if mb >= 1024:
        return f"~{mb / 1024:.2f} GB"
    return f"~{mb:.1f} MB"


class FormatPanel(QFrame):
    """Reusable download format & profile panel for Single Media and Playlist views."""

    configuration_changed = Signal()
    customize_profile_requested = Signal(str)  # profile_name

    def __init__(
        self,
        settings_service: SettingsService,
        theme_manager: ThemeManager,
        *,
        is_playlist_mode: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings_service
        self._theme = theme_manager
        self._is_playlist_mode = is_playlist_mode

        self._media_info: MediaInfo | None = None
        self._video_formats: list[FormatSpec] = []
        self._audio_formats: list[FormatSpec] = []
        self._updating_ui = False

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("surface", "card")
        self._build_ui()

        self._settings.profiles_changed.connect(self.refresh_profiles)
        self._theme.theme_applied.connect(self._apply_icons)

        self.refresh_profiles()
        self._apply_default_profile()
        self._apply_icons(self._theme.tokens)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # Row 1: Profile + Mode Segmented Toggle
        row1 = QHBoxLayout()
        row1.setSpacing(10)

        lbl_prof = QLabel("Profile", self)
        lbl_prof.setProperty("role", "subtitle")
        self.combo_profile = QComboBox(self)
        self.combo_profile.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.combo_profile.currentTextChanged.connect(self._on_profile_selected)

        self.btn_customize = QToolButton(self)
        self.btn_customize.setProperty("variant", "secondary")
        self.btn_customize.setProperty("icon_only", True)
        self.btn_customize.setFixedSize(32, 32)
        self.btn_customize.setToolTip("Customize Profile")
        self.btn_customize.clicked.connect(
            lambda: self.customize_profile_requested.emit(self.combo_profile.currentText())
        )

        # Segmented Mode Toggle
        seg_wrap = QFrame(self)
        seg_wrap.setProperty("surface", "elevated")
        seg_layout = QHBoxLayout(seg_wrap)
        seg_layout.setContentsMargins(3, 3, 3, 3)
        seg_layout.setSpacing(2)

        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)

        self.btn_mode_audio = QPushButton("Audio", seg_wrap)
        self.btn_mode_audio.setCheckable(True)
        self.btn_mode_audio.setProperty("segmented", True)

        self.btn_mode_video = QPushButton("Video", seg_wrap)
        self.btn_mode_video.setCheckable(True)
        self.btn_mode_video.setProperty("segmented", True)

        self._mode_group.addButton(self.btn_mode_audio)
        self._mode_group.addButton(self.btn_mode_video)
        self.btn_mode_audio.setChecked(True)
        self.btn_mode_audio.toggled.connect(self._on_mode_toggled)

        seg_layout.addWidget(self.btn_mode_audio)
        seg_layout.addWidget(self.btn_mode_video)

        row1.addWidget(lbl_prof)
        row1.addWidget(self.combo_profile, stretch=1)
        row1.addWidget(self.btn_customize)
        row1.addSpacing(8)
        row1.addWidget(seg_wrap)
        root.addLayout(row1)

        # Row 2: Format / Quality selector
        row2 = QHBoxLayout()
        row2.setSpacing(10)
        lbl_fmt = QLabel("Format", self)
        lbl_fmt.setProperty("role", "subtitle")
        self.combo_format = QComboBox(self)
        self.combo_format.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.combo_format.currentIndexChanged.connect(self._on_manual_change)
        row2.addWidget(lbl_fmt)
        row2.addWidget(self.combo_format, stretch=1)
        root.addLayout(row2)

        # Row 3: Metadata / Cover / Album switches
        row3 = QHBoxLayout()
        row3.setSpacing(16)
        self.chk_metadata = QCheckBox("Embed Metadata", self)
        self.chk_cover = QCheckBox("Embed Cover Art", self)
        self.chk_playlist_album = QCheckBox("Playlist as Album", self)
        self.chk_metadata.setChecked(True)
        self.chk_cover.setChecked(True)
        self.chk_playlist_album.setChecked(self._is_playlist_mode)
        self.chk_playlist_album.setVisible(self._is_playlist_mode)

        self.chk_metadata.toggled.connect(self._on_manual_change)
        self.chk_cover.toggled.connect(self._on_manual_change)
        self.chk_playlist_album.toggled.connect(self._on_manual_change)

        row3.addWidget(self.chk_metadata)
        row3.addWidget(self.chk_cover)
        row3.addWidget(self.chk_playlist_album)
        row3.addStretch()
        root.addLayout(row3)

        # Row 3b: SponsorBlock / Chapters / Subtitles switches
        row3b = QHBoxLayout()
        row3b.setSpacing(16)
        self.chk_sponsorblock = QCheckBox("Remove Sponsor Segments", self)
        self.chk_chapters = QCheckBox("Embed Chapters", self)
        self.chk_subtitles = QCheckBox("Download Subtitles", self)

        self.chk_sponsorblock.setChecked(
            bool(self._settings.get_setting("metadata", "sponsorblock_remove", False))
        )
        self.chk_chapters.setChecked(
            bool(self._settings.get_setting("metadata", "embed_chapters", False))
        )
        self.chk_subtitles.setChecked(
            bool(self._settings.get_setting("metadata", "download_subtitles", False))
        )

        self.chk_sponsorblock.toggled.connect(self._on_manual_change)
        self.chk_chapters.toggled.connect(self._on_manual_change)
        self.chk_subtitles.toggled.connect(self._on_manual_change)

        row3b.addWidget(self.chk_sponsorblock)
        row3b.addWidget(self.chk_chapters)
        row3b.addWidget(self.chk_subtitles)
        row3b.addStretch()
        root.addLayout(row3b)

        # Row 3c: Optional Timestamp Clipping (Single Media)
        self.clip_row_widget = QWidget(self)
        clip_row = QHBoxLayout(self.clip_row_widget)
        clip_row.setContentsMargins(0, 0, 0, 0)
        clip_row.setSpacing(8)

        lbl_clip = QLabel("Clip Range", self.clip_row_widget)
        lbl_clip.setProperty("role", "subtitle")

        self.txt_clip_start = QLineEdit(self.clip_row_widget)
        self.txt_clip_start.setPlaceholderText("00:00")
        self.txt_clip_start.setFixedWidth(96)
        self.txt_clip_start.setToolTip("Optional start timestamp (HH:MM:SS or MM:SS)")
        self.txt_clip_start.textChanged.connect(self._on_clip_changed)

        lbl_clip_sep = QLabel("to", self.clip_row_widget)
        lbl_clip_sep.setProperty("role", "subtitle")

        self.txt_clip_end = QLineEdit(self.clip_row_widget)
        self.txt_clip_end.setPlaceholderText("00:00")
        self.txt_clip_end.setFixedWidth(96)
        self.txt_clip_end.setToolTip("Optional end timestamp (HH:MM:SS or MM:SS)")
        self.txt_clip_end.textChanged.connect(self._on_clip_changed)

        self.lbl_clip_hint = QLabel("Optional (HH:MM:SS or MM:SS)", self.clip_row_widget)
        self.lbl_clip_hint.setProperty("role", "subtitle")

        clip_row.addWidget(lbl_clip)
        clip_row.addWidget(self.txt_clip_start)
        clip_row.addWidget(lbl_clip_sep)
        clip_row.addWidget(self.txt_clip_end)
        clip_row.addWidget(self.lbl_clip_hint)
        clip_row.addStretch()
        self.clip_row_widget.setVisible(not self._is_playlist_mode)
        root.addWidget(self.clip_row_widget)

        # Row 4: Output Folder picker
        row4 = QHBoxLayout()
        row4.setSpacing(8)
        lbl_out = QLabel("Save to", self)
        lbl_out.setProperty("role", "subtitle")
        self.txt_output = QLineEdit(self)
        default_dl_dir = self._settings.get_default_download_dir()
        self.txt_output.setPlaceholderText(
            os.path.normpath(default_dl_dir) if default_dl_dir else ""
        )
        self.txt_output.textChanged.connect(self._on_manual_change)

        self.btn_browse = QToolButton(self)
        self.btn_browse.setProperty("variant", "secondary")
        self.btn_browse.setProperty("icon_only", True)
        self.btn_browse.setFixedSize(32, 32)
        self.btn_browse.setToolTip("Choose Output Folder")
        self.btn_browse.clicked.connect(self._browse_output)

        row4.addWidget(lbl_out)
        row4.addWidget(self.txt_output, stretch=1)
        row4.addWidget(self.btn_browse)
        root.addLayout(row4)

        # Row 5: Live Path Preview (elided, full path in tooltip)
        self.lbl_preview = QLabel("Path preview will appear once media is analyzed.", self)
        self.lbl_preview.setProperty("role", "mono")
        self.lbl_preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        root.addWidget(self.lbl_preview)

    def _apply_icons(self, tokens: ThemeTokens) -> None:
        self.btn_customize.setIcon(render_svg_icon("sliders", color=tokens.text_primary, size=15))
        self.btn_browse.setIcon(render_svg_icon("folder", color=tokens.text_primary, size=15))
        self.btn_mode_audio.setIcon(render_svg_icon("music", color=tokens.text_secondary, size=14))
        self.btn_mode_video.setIcon(render_svg_icon("video", color=tokens.text_secondary, size=14))

    def _apply_default_profile(self) -> None:
        default_name = str(
            self._settings.get_setting("quick_download", "default_profile", "Music M4A") or ""
        )
        idx = self.combo_profile.findText(default_name)
        if idx >= 0:
            self.combo_profile.setCurrentIndex(idx)
            self._on_profile_selected(default_name)
        elif self.combo_profile.count() > 0:
            self.combo_profile.setCurrentIndex(0)
            self._on_profile_selected(self.combo_profile.currentText())

    def refresh_profiles(self) -> None:
        self._updating_ui = True
        current = self.combo_profile.currentText()
        self.combo_profile.clear()
        for prof in self._settings.list_profiles():
            self.combo_profile.addItem(prof.name)
        self.combo_profile.addItem("Custom")

        idx = self.combo_profile.findText(current)
        if idx >= 0:
            self.combo_profile.setCurrentIndex(idx)
        else:
            self.combo_profile.setCurrentText("Custom")
        self._updating_ui = False

    def select_profile(self, profile_name: str) -> bool:
        idx = self.combo_profile.findText(profile_name)
        if idx < 0:
            return False
        self.combo_profile.setCurrentIndex(idx)
        self._on_profile_selected(profile_name)
        return True

    def set_media_info(self, info: MediaInfo) -> None:
        self._media_info = info
        self._video_formats = []
        self._audio_formats = []

        if not info.is_playlist and info.formats:
            for fmt in info.formats:
                if fmt.stream_type in ("video", "video_only"):
                    self._video_formats.append(fmt)
                elif fmt.stream_type == "audio_only":
                    self._audio_formats.append(fmt)

            self._video_formats.sort(key=self._video_sort_key, reverse=True)
            self._audio_formats.sort(key=self._audio_sort_key, reverse=True)

        self._updating_ui = True
        self._populate_formats()
        prof = self.active_profile()
        if prof is not None:
            self._match_profile_format(prof)
        self._updating_ui = False
        self.update_preview()

    def active_profile(self) -> DownloadProfile | None:
        name = self.combo_profile.currentText()
        if not name or name == "Custom":
            return None
        return self._settings.get_profile(name)

    def validate_clip_inputs(self) -> tuple[bool, str]:
        """Validate optional clip timestamps and return `(is_valid, error_message)`."""
        if self._is_playlist_mode:
            return True, ""
        try:
            validate_clip_range(self.txt_clip_start.text(), self.txt_clip_end.text())
        except ValueError as exc:
            return False, str(exc)
        return True, ""

    def clear_clip_inputs(self) -> None:
        self._updating_ui = True
        self.txt_clip_start.clear()
        self.txt_clip_end.clear()
        self.lbl_clip_hint.setText("Optional (HH:MM:SS or MM:SS)")
        self._updating_ui = False

    def current_selection(self) -> FormatSelection:
        data = self.combo_format.currentData()
        fmt_dict = data if isinstance(data, dict) else {}
        media_type = MediaType.AUDIO if self.btn_mode_audio.isChecked() else MediaType.VIDEO
        return FormatSelection(
            profile_name=self.combo_profile.currentText() or "Custom",
            media_type=media_type,
            format_selector=str(fmt_dict.get("format_selector", "")),
            audio_format=str(fmt_dict.get("audio_format", "")),
            video_quality=str(fmt_dict.get("video_quality", "1080p")),
            metadata_enabled=self.chk_metadata.isChecked(),
            cover_enabled=self.chk_cover.isChecked(),
            use_playlist_as_album=self.chk_playlist_album.isChecked(),
            output_dir=self.txt_output.text().strip(),
            clip_start="" if self._is_playlist_mode else self.txt_clip_start.text().strip(),
            clip_end="" if self._is_playlist_mode else self.txt_clip_end.text().strip(),
            sponsorblock_remove=self.chk_sponsorblock.isChecked(),
            embed_chapters=self.chk_chapters.isChecked(),
            download_subtitles=self.chk_subtitles.isChecked(),
        )

    def update_preview(self) -> None:
        sel = self.current_selection()
        prof = self.active_profile()

        if prof is not None:
            storage_mode = prof.storage_mode
            folder_tmpl = prof.folder_template or str(
                self._settings.get_setting("storage", "folder_template", "")
            )
            filename_tmpl = prof.filename_template or str(
                self._settings.get_setting("storage", "filename_template", "")
            )
            root_dir = (
                sel.output_dir or prof.output_dir or self._settings.get_default_download_dir()
            )
        else:
            storage_mode = StorageMode.from_raw(
                str(self._settings.get_setting("storage", "mode", StorageMode.SINGLE_FOLDER.value))
            )
            folder_tmpl = str(self._settings.get_setting("storage", "folder_template", ""))
            filename_tmpl = str(self._settings.get_setting("storage", "filename_template", ""))
            root_dir = sel.output_dir or self._settings.get_default_download_dir()

        if root_dir:
            root_dir = os.path.normpath(root_dir)

        is_playlist = self._is_playlist_mode or (
            self._media_info is not None and self._media_info.is_playlist
        )
        first_item = (
            self._media_info.playlist_items[0]
            if (is_playlist and self._media_info is not None and self._media_info.playlist_items)
            else None
        )
        if not is_playlist and filename_tmpl:
            filename_tmpl = (
                TemplateEngine.strip_playlist_index(filename_tmpl) or "%(title)s.%(ext)s"
            )
        elif is_playlist:
            idx_num = first_item.index if (first_item is not None and first_item.index > 0) else 1
            filename_tmpl = TemplateEngine.inject_playlist_index(filename_tmpl, idx_num, pad=3)

        ext = (
            sel.audio_format
            if sel.media_type == MediaType.AUDIO and sel.audio_format
            else (prof.video_container if prof else "mp4")
        )
        if first_item is not None and self._media_info is not None:
            ctx: dict[str, object] = {
                "title": first_item.title,
                "id": first_item.media_id,
                "artist": first_item.uploader or self._media_info.artist,
                "album": (
                    self._media_info.playlist_info.title
                    if self._media_info.playlist_info
                    else self._media_info.title
                ),
                "uploader": first_item.uploader or self._media_info.uploader,
                "channel": first_item.channel or self._media_info.channel,
                "playlist_title": (
                    self._media_info.playlist_info.title if self._media_info.playlist_info else ""
                ),
                "playlist_index": first_item.index or 1,
                "ext": ext,
            }
            fallback_title = first_item.title
        elif self._media_info is not None:
            ctx = {
                "title": self._media_info.title,
                "id": self._media_info.media_id,
                "artist": self._media_info.artist,
                "album": self._media_info.album,
                "uploader": self._media_info.uploader,
                "channel": self._media_info.channel,
                "playlist_title": (
                    self._media_info.playlist_info.title if self._media_info.playlist_info else ""
                ),
                "ext": ext,
            }
            if is_playlist:
                ctx["playlist_index"] = 1
            fallback_title = self._media_info.title
        else:
            ctx = {
                "title": "Track Title",
                "artist": "Artist",
                "album": "Album",
            }
            if is_playlist:
                ctx["playlist_index"] = 1
            fallback_title = "Track Title"

        preview = TemplateEngine.resolve_preview_path(
            root_folder=root_dir,
            storage_mode=storage_mode,
            folder_template=folder_tmpl,
            filename_template=filename_tmpl,
            context=ctx,
            fallback_title=fallback_title,
            ext=ext or "m4a",
        )
        elided = self.lbl_preview.fontMetrics().elidedText(
            f"Output: {preview}",
            Qt.TextElideMode.ElideMiddle,
            max(220, self.width() - 40),
        )
        self.lbl_preview.setText(elided)
        self.lbl_preview.setToolTip(preview)

    # --- Internal Slots ---

    def _on_profile_selected(self, name: str) -> None:
        if self._updating_ui:
            return
        prof = self._settings.get_profile(name) if name and name != "Custom" else None
        if prof is not None:
            self._updating_ui = True
            if prof.media_type == MediaType.AUDIO:
                self.btn_mode_audio.setChecked(True)
            else:
                self.btn_mode_video.setChecked(True)
            self._populate_formats()
            self._match_profile_format(prof)
            self.chk_metadata.setChecked(prof.metadata_enabled)
            self.chk_cover.setChecked(prof.cover_enabled)
            self.chk_playlist_album.setChecked(
                prof.use_playlist_as_album if self._is_playlist_mode else False
            )
            self.chk_sponsorblock.setChecked(
                prof.sponsorblock_remove
                or bool(self._settings.get_setting("metadata", "sponsorblock_remove", False))
            )
            self.chk_chapters.setChecked(
                prof.embed_chapters
                or bool(self._settings.get_setting("metadata", "embed_chapters", False))
            )
            self.chk_subtitles.setChecked(
                prof.download_subtitles
                or bool(self._settings.get_setting("metadata", "download_subtitles", False))
            )
            self.txt_output.setText(os.path.normpath(prof.output_dir) if prof.output_dir else "")
            self._updating_ui = False

        self.update_preview()
        self.configuration_changed.emit()

    def _on_mode_toggled(self, _checked: bool) -> None:
        if self._updating_ui:
            return
        self._updating_ui = True
        self._populate_formats()
        if self.combo_profile.currentText() != "Custom":
            self.combo_profile.setCurrentText("Custom")
        self._updating_ui = False
        self.update_preview()
        self.configuration_changed.emit()

    def _on_clip_changed(self, *_args: object) -> None:
        if self._updating_ui:
            return
        ok, err = self.validate_clip_inputs()
        if ok:
            start = self.txt_clip_start.text().strip()
            end = self.txt_clip_end.text().strip()
            if start or end:
                self.lbl_clip_hint.setText(f"Clip: {start or '00:00'} -> {end or 'End'}")
            else:
                self.lbl_clip_hint.setText("Optional (HH:MM:SS or MM:SS)")
        else:
            self.lbl_clip_hint.setText(err)
        self.configuration_changed.emit()

    def _on_manual_change(self, *_args: object) -> None:
        if self._updating_ui:
            return
        self._updating_ui = True
        if self.combo_profile.currentText() != "Custom":
            self.combo_profile.setCurrentText("Custom")
        self._updating_ui = False
        self.update_preview()
        self.configuration_changed.emit()

    def _browse_output(self) -> None:
        start_dir = self.txt_output.text().strip() or self._settings.get_default_download_dir()
        chosen = QFileDialog.getExistingDirectory(self, "Select Output Folder", start_dir)
        if chosen:
            self.txt_output.setText(os.path.normpath(chosen))

    def _populate_formats(self) -> None:
        self.combo_format.clear()
        if self.btn_mode_audio.isChecked():
            self.combo_format.addItem(
                "M4A / AAC (Native Preferred)",
                {"format_selector": "bestaudio[ext=m4a]/bestaudio", "audio_format": "m4a"},
            )
            self.combo_format.addItem(
                "Opus (Best Audio)",
                {"format_selector": "bestaudio[ext=opus]/bestaudio", "audio_format": "opus"},
            )
            self.combo_format.addItem(
                "MP3 (FFmpeg Convert)",
                {"format_selector": "bestaudio", "audio_format": "mp3"},
            )
            if not self._is_playlist_mode:
                for fmt in self._audio_formats[:10]:
                    codec = fmt.acodec.split(".")[0] if fmt.acodec != "none" else "Audio"
                    kbps = f"{int(fmt.bitrate)} kbps" if fmt.bitrate > 0 else "Unknown kbps"
                    label = (
                        f"Native {fmt.ext.upper()}  •  {codec}  •  {kbps}"
                        f"  •  {_format_size(fmt.filesize_approx)}"
                    )
                    self.combo_format.addItem(
                        label,
                        {"format_selector": fmt.format_id, "audio_format": fmt.ext.lower()},
                    )
        else:
            if not self._is_playlist_mode and self._video_formats:
                best = self._video_formats[0]
                best_codec = best.vcodec.split(".")[0] if best.vcodec != "none" else "Video"
                self.combo_format.addItem(
                    f"Best Available: {best.resolution}  •  {best.ext.upper()}  •  {best_codec}",
                    {
                        "format_selector": best.format_id,
                        "audio_format": "",
                        "video_quality": "best",
                    },
                )
                for fmt in self._video_formats[:16]:
                    fps_str = f" {int(fmt.fps)}fps" if fmt.fps > 0 else ""
                    codec = fmt.vcodec.split(".")[0] if fmt.vcodec != "none" else "Video"
                    label = (
                        f"{fmt.resolution}{fps_str}  •  {fmt.ext.upper()}  •  {codec}"
                        f"  •  {_format_size(fmt.filesize_approx)}"
                    )
                    self.combo_format.addItem(
                        label,
                        {
                            "format_selector": fmt.format_id,
                            "audio_format": "",
                            "video_quality": fmt.resolution,
                        },
                    )
            else:
                presets = [
                    ("Best Video + Audio", "bestvideo+bestaudio/best", "best"),
                    ("1080p Full HD", "bestvideo[height<=1080]+bestaudio/best", "1080p"),
                    ("720p HD", "bestvideo[height<=720]+bestaudio/best", "720p"),
                    ("480p SD", "bestvideo[height<=480]+bestaudio/best", "480p"),
                ]
                for label, selector, quality in presets:
                    self.combo_format.addItem(
                        label,
                        {"format_selector": selector, "audio_format": "", "video_quality": quality},
                    )

    def _match_profile_format(self, prof: DownloadProfile) -> None:
        target = (
            prof.audio_format.lower()
            if prof.media_type == MediaType.AUDIO
            else prof.video_quality.lower()
        )
        for i in range(self.combo_format.count()):
            data = self.combo_format.itemData(i)
            text = self.combo_format.itemText(i).lower()
            if isinstance(data, dict):
                if prof.media_type == MediaType.AUDIO and data.get("audio_format") == target:
                    self.combo_format.setCurrentIndex(i)
                    return
                if prof.media_type == MediaType.VIDEO and (
                    data.get("video_quality") == target or target in text
                ):
                    self.combo_format.setCurrentIndex(i)
                    return

    @staticmethod
    def _video_sort_key(fmt: FormatSpec) -> tuple[int, float, int, float]:
        height = 0
        if "x" in fmt.resolution:
            try:
                height = int(fmt.resolution.split("x")[1])
            except ValueError:
                height = 0
        h264_pref = 2 if ("avc" in fmt.vcodec or "h264" in fmt.vcodec) else 1
        return (height, fmt.fps, h264_pref, fmt.bitrate)

    @staticmethod
    def _audio_sort_key(fmt: FormatSpec) -> tuple[int, float]:
        codec_pref = (
            3 if ("mp4a" in fmt.acodec or fmt.ext == "m4a") else (2 if "opus" in fmt.acodec else 1)
        )
        return (codec_pref, fmt.bitrate)
