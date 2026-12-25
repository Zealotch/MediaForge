"""Modal dialog displaying classified error category, summary, and copyable stderr log."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from mediaforge.domain.models import DownloadJob
from mediaforge.presentation.widgets.common import StatusPill


class ErrorDetailDialog(QDialog):
    """Clean diagnostic dialog showing structured error metadata and raw stderr."""

    copied = Signal(str)

    def __init__(self, job: DownloadJob, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._job = job
        self.setWindowTitle("Download Error Details")
        self.resize(620, 420)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(10)
        lbl_title = QLabel(job.title or "Download Error", self)
        lbl_title.setProperty("role", "section")
        lbl_title.setWordWrap(True)

        cat_label = job.error_category.value.upper() if job.error_category else "UNKNOWN"
        pill = StatusPill(cat_label, variant="danger", parent=self)

        header.addWidget(lbl_title, stretch=1)
        header.addWidget(pill)
        root.addLayout(header)

        lbl_summary = QLabel(
            f"{job.error_message or 'Unexpected error'}  •  "
            f"Attempts: {job.attempt_count} (lifetime: {job.total_attempts})",
            self,
        )
        lbl_summary.setProperty("role", "subtitle")
        lbl_summary.setWordWrap(True)
        root.addWidget(lbl_summary)

        self.txt_log = QPlainTextEdit(self)
        self.txt_log.setReadOnly(True)
        self.txt_log.setPlainText(
            job.error_detail or "No detailed stderr output was captured for this failure."
        )
        root.addWidget(self.txt_log, stretch=1)

        actions = QHBoxLayout()
        actions.addStretch()
        self.btn_copy = QPushButton("Copy Log", self)
        self.btn_copy.setProperty("variant", "secondary")
        self.btn_copy.clicked.connect(self._copy_log)

        btn_close = QPushButton("Close", self)
        btn_close.setProperty("variant", "primary")
        btn_close.clicked.connect(self.accept)

        actions.addWidget(self.btn_copy)
        actions.addWidget(btn_close)
        root.addLayout(actions)

    def _copy_log(self) -> None:
        cb = QApplication.clipboard()
        text = self.txt_log.toPlainText()
        if cb is not None:
            cb.setText(text)
        self.copied.emit("Error log copied to clipboard.")
