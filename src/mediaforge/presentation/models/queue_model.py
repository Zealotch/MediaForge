"""Virtualized Qt Model/View for active download queue with targeted single-row updates."""

from __future__ import annotations

from enum import IntEnum
from typing import Any

from PySide6.QtCore import (
    QAbstractListModel,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QSortFilterProxyModel,
    Qt,
)

from mediaforge.application.queue_engine import QueueEngine
from mediaforge.domain.models import DownloadJob, DownloadProgress, DownloadStatus

ModelIndex = QModelIndex | QPersistentModelIndex


class QueueRoles(IntEnum):
    """Custom Qt data roles for QueueListModel."""

    JOB = int(Qt.ItemDataRole.UserRole) + 1
    PROGRESS = int(Qt.ItemDataRole.UserRole) + 2
    RETRY_INFO = int(Qt.ItemDataRole.UserRole) + 3  # tuple[int, int, float] | None


class QueueListModel(QAbstractListModel):
    """Model backed by QueueEngine emitting single-row `dataChanged` on progress/status ticks."""

    def __init__(self, queue_engine: QueueEngine, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._engine = queue_engine
        self._jobs: list[DownloadJob] = []
        self._row_by_id: dict[str, int] = {}
        self._retry_info: dict[str, tuple[int, int, float]] = {}

        self._engine.queue_changed.connect(self.reload_all)
        self._engine.job_updated.connect(self._on_job_updated)
        self._engine.job_progress_updated.connect(self._on_job_progress)
        self._engine.retry_scheduled.connect(self._on_retry_scheduled)

        self.reload_all()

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
        if role == QueueRoles.JOB:
            return job
        if role == QueueRoles.PROGRESS:
            return job.progress
        if role == QueueRoles.RETRY_INFO:
            return self._retry_info.get(job.job_id)
        return None

    def job_at(self, row: int) -> DownloadJob | None:
        if 0 <= row < len(self._jobs):
            return self._jobs[row]
        return None

    def reload_all(self) -> None:
        """Full structural sync (only invoked on add/remove/reorder/clear/restore)."""
        self.beginResetModel()
        self._jobs = self._engine.jobs
        self._row_by_id = {job.job_id: idx for idx, job in enumerate(self._jobs)}
        active_ids = set(self._row_by_id)
        self._retry_info = {k: v for k, v in self._retry_info.items() if k in active_ids}
        self.endResetModel()

    def _on_job_updated(self, job_id: str) -> None:
        row = self._row_by_id.get(job_id)
        if row is None:
            self.reload_all()
            return
        job = self._engine.get_job(job_id)
        if job is None:
            self.reload_all()
            return
        self._jobs[row] = job
        if job.status != DownloadStatus.RETRYING:
            self._retry_info.pop(job_id, None)
        idx = self.index(row, 0)
        self.dataChanged.emit(
            idx,
            idx,
            [int(QueueRoles.JOB), int(QueueRoles.PROGRESS), int(QueueRoles.RETRY_INFO)],
        )

    def _on_job_progress(self, job_id: str, progress: object) -> None:
        if not isinstance(progress, DownloadProgress):
            return
        row = self._row_by_id.get(job_id)
        if row is None:
            return
        self._jobs[row].progress = progress
        idx = self.index(row, 0)
        self.dataChanged.emit(idx, idx, [int(QueueRoles.PROGRESS)])

    def _on_retry_scheduled(
        self,
        job_id: str,
        attempt: int,
        max_attempts: int,
        remaining_s: float,
    ) -> None:
        row = self._row_by_id.get(job_id)
        if row is None:
            return
        self._retry_info[job_id] = (attempt, max_attempts, remaining_s)
        idx = self.index(row, 0)
        self.dataChanged.emit(idx, idx, [int(QueueRoles.RETRY_INFO), int(QueueRoles.JOB)])


class QueueFilterProxyModel(QSortFilterProxyModel):
    """Status filter proxy for QueueListModel (All/Active/Queued/Paused/Completed/Failed)."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._status_filter = "All"

    @property
    def status_filter(self) -> str:
        return self._status_filter

    def set_status_filter(self, status: str) -> None:
        if status == self._status_filter:
            return
        if hasattr(self, "beginFilterChange") and hasattr(self, "endFilterChange"):
            self.beginFilterChange()
            self._status_filter = status
            self.endFilterChange()
        else:
            self._status_filter = status
            self.invalidateFilter()

    def filterAcceptsRow(  # noqa: N802
        self,
        source_row: int,
        source_parent: ModelIndex,
    ) -> bool:
        if self._status_filter == "All":
            return True
        model = self.sourceModel()
        if model is None:
            return True
        idx = model.index(source_row, 0, source_parent)
        job = model.data(idx, int(QueueRoles.JOB))
        if not isinstance(job, DownloadJob):
            return False

        f = self._status_filter
        if f == "Active":
            return job.status in (
                DownloadStatus.DOWNLOADING,
                DownloadStatus.POST_PROCESSING,
                DownloadStatus.RETRYING,
            )
        if f == "Queued":
            return job.status == DownloadStatus.QUEUED
        if f == "Paused":
            return job.status == DownloadStatus.PAUSED
        if f == "Completed":
            return job.status in (DownloadStatus.COMPLETED, DownloadStatus.SKIPPED)
        if f == "Failed":
            return job.status in (DownloadStatus.FAILED, DownloadStatus.CANCELLED)
        return True
