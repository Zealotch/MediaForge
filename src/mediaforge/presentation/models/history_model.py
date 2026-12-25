"""Virtualized History list model supporting pagination and targeted FileStatus updates."""

from __future__ import annotations

from collections.abc import Sequence
from enum import IntEnum
from typing import Any

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, QPersistentModelIndex, Qt

from mediaforge.domain.models import DownloadJob, FileStatus

ModelIndex = QModelIndex | QPersistentModelIndex


class HistoryRoles(IntEnum):
    """Custom Qt roles for HistoryListModel."""

    JOB = int(Qt.ItemDataRole.UserRole) + 1


class HistoryListModel(QAbstractListModel):
    """Model backing History QListView with zero UI-thread DB/file I/O."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._jobs: list[DownloadJob] = []
        self._row_by_id: dict[str, int] = {}

    def rowCount(self, parent: ModelIndex = QModelIndex()) -> int:  # noqa: N802, B008
        if parent.isValid():
            return 0
        return len(self._jobs)

    def data(self, index: ModelIndex, role: int = int(Qt.ItemDataRole.DisplayRole)) -> Any:
        if not index.isValid():
            return None
        row = index.row()
        if row < 0 or row >= len(self._jobs):
            return None
        job = self._jobs[row]
        if role == Qt.ItemDataRole.DisplayRole:
            return job.title
        if role == HistoryRoles.JOB:
            return job
        return None

    def jobs(self) -> list[DownloadJob]:
        return list(self._jobs)

    def set_jobs(self, jobs: Sequence[DownloadJob], *, append: bool = False) -> None:
        if not append:
            self.beginResetModel()
            self._jobs = list(jobs)
            self._row_by_id = {j.job_id: idx for idx, j in enumerate(self._jobs)}
            self.endResetModel()
            return

        new_items = [j for j in jobs if j.job_id not in self._row_by_id]
        if not new_items:
            return
        start = len(self._jobs)
        end = start + len(new_items) - 1
        self.beginInsertRows(QModelIndex(), start, end)
        for offset, job in enumerate(new_items):
            self._row_by_id[job.job_id] = start + offset
            self._jobs.append(job)
        self.endInsertRows()

    def apply_file_status_changes(self, changes: dict[str, FileStatus]) -> None:
        for job_id, status in changes.items():
            row = self._row_by_id.get(job_id)
            if row is not None and 0 <= row < len(self._jobs):
                self._jobs[row].file_status = status
                idx = self.index(row, 0)
                self.dataChanged.emit(idx, idx, [int(HistoryRoles.JOB)])
