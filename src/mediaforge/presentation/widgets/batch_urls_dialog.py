"""Modal dialog for pasting and enqueueing multiple newline-separated media URLs."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from mediaforge.domain.naming import parse_batch_urls
from mediaforge.presentation.widgets.common import StatusPill


class BatchUrlsDialog(QDialog):
    """Allows pasting multiple media links (5-20+) and enqueueing them in one click."""

    def __init__(
        self,
        profile_names: Sequence[str],
        *,
        default_profile: str = "",
        initial_text: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.urls: list[str] = []
        self.selected_profile_name: str = default_profile
        self.start_immediately: bool = False

        self.setWindowTitle("Batch Add URLs")
        self.setMinimumSize(540, 380)
        self._build_ui(profile_names, default_profile, initial_text)

    def _build_ui(
        self,
        profile_names: Sequence[str],
        default_profile: str,
        initial_text: str,
    ) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        header = QHBoxLayout()
        lbl_title = QLabel("Batch Add Media URLs", self)
        lbl_title.setProperty("role", "section")
        self.pill_count = StatusPill("0 valid URLs", variant="neutral", parent=self)
        header.addWidget(lbl_title, stretch=1)
        header.addWidget(self.pill_count)
        root.addLayout(header)

        lbl_hint = QLabel(
            "Paste one HTTP/HTTPS media link per line. "
            "Blank lines, notes, and duplicates are ignored.",
            self,
        )
        lbl_hint.setProperty("role", "subtitle")
        lbl_hint.setWordWrap(True)
        root.addWidget(lbl_hint)

        self.txt_urls = QPlainTextEdit(self)
        self.txt_urls.setPlaceholderText(
            "https://www.youtube.com/watch?v=...\nhttps://music.youtube.com/watch?v=..."
        )
        self.txt_urls.textChanged.connect(self._on_text_changed)
        root.addWidget(self.txt_urls, stretch=1)

        prof_row = QHBoxLayout()
        prof_row.setSpacing(10)
        lbl_prof = QLabel("Profile:", self)
        lbl_prof.setProperty("role", "subtitle")
        self.cmb_profile = QComboBox(self)
        for name in profile_names:
            self.cmb_profile.addItem(name)
        idx = self.cmb_profile.findText(default_profile)
        if idx >= 0:
            self.cmb_profile.setCurrentIndex(idx)
        prof_row.addWidget(lbl_prof)
        prof_row.addWidget(self.cmb_profile, stretch=1)
        root.addLayout(prof_row)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.setProperty("variant", "ghost")
        self.btn_cancel.clicked.connect(self.reject)

        self.btn_add_queue = QPushButton("Add All to Queue", self)
        self.btn_add_queue.setProperty("variant", "secondary")
        self.btn_add_queue.clicked.connect(lambda: self._accept_with(start_now=False))

        self.btn_download_now = QPushButton("Download All Now", self)
        self.btn_download_now.setProperty("variant", "primary")
        self.btn_download_now.clicked.connect(lambda: self._accept_with(start_now=True))

        actions.addWidget(self.btn_cancel)
        actions.addStretch()
        actions.addWidget(self.btn_add_queue)
        actions.addWidget(self.btn_download_now)
        root.addLayout(actions)

        if initial_text:
            self.txt_urls.setPlainText(initial_text)
        self._on_text_changed()

    def _on_text_changed(self) -> None:
        parsed = parse_batch_urls(self.txt_urls.toPlainText())
        count = len(parsed)
        label = f"{count} valid URL" if count == 1 else f"{count} valid URLs"
        self.pill_count.set_status(label, variant="accent" if count > 0 else "neutral")
        self.btn_add_queue.setEnabled(count > 0)
        self.btn_download_now.setEnabled(count > 0)

    def _accept_with(self, *, start_now: bool) -> None:
        self.urls = parse_batch_urls(self.txt_urls.toPlainText())
        if not self.urls:
            return
        self.selected_profile_name = self.cmb_profile.currentText()
        self.start_immediately = start_now
        self.accept()
