"""Virtualized Library list model with bounded LRU QPixmap cache and async cover art."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Sequence
from enum import IntEnum
from typing import Any

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, QPersistentModelIndex, Qt
from PySide6.QtGui import QPixmap

from mediaforge.application.library_service import LibraryService
from mediaforge.domain.models import DownloadJob, FileStatus

ModelIndex = QModelIndex | QPersistentModelIndex


class LibraryRoles(IntEnum):
    """Custom Qt data roles for LibraryListModel."""

    JOB = int(Qt.ItemDataRole.UserRole) + 1
    THUMBNAIL = int(Qt.ItemDataRole.UserRole) + 2


class LibraryListModel(QAbstractListModel):
    """Model backing Library IconMode QListView with bounded 250-entry LRU cover cache."""

    def __init__(
        self,
        library_service: LibraryService,
        *,
        max_cache_entries: int = 250,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._service = library_service
        self._max_cache = max(16, max_cache_entries)
        self._jobs: list[DownloadJob] = []
        self._rows_by_media_id: dict[str, list[int]] = {}
        self._row_by_job_id: dict[str, int] = {}
        self._thumb_cache: OrderedDict[str, QPixmap] = OrderedDict()
        self._requested_ids: set[str] = set()

        self._service.thumbnail_ready.connect(self._on_thumbnail_ready)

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
        if role == LibraryRoles.JOB:
            return job
        if role == LibraryRoles.THUMBNAIL:
            return self.get_or_request_thumbnail(job.media_id)
        return None

    def jobs(self) -> list[DownloadJob]:
        return list(self._jobs)

    def job_at(self, row: int) -> DownloadJob | None:
        if 0 <= row < len(self._jobs):
            return self._jobs[row]
        return None

    def set_jobs(self, jobs: Sequence[DownloadJob]) -> None:
        self.beginResetModel()
        self._jobs = list(jobs)
        self._rows_by_media_id.clear()
        self._row_by_job_id.clear()
        for row, job in enumerate(self._jobs):
            self._row_by_job_id[job.job_id] = row
            if job.media_id:
                self._rows_by_media_id.setdefault(job.media_id, []).append(row)
        self.endResetModel()

    def get_or_request_thumbnail(self, media_id: str) -> QPixmap | None:
        if not media_id:
            return None
        cached = self._thumb_cache.get(media_id)
        if cached is not None:
            self._thumb_cache.move_to_end(media_id)
            return cached
        if media_id not in self._requested_ids:
            self._requested_ids.add(media_id)
            self._service.request_thumbnail(media_id)
        return None

    def apply_file_status_changes(self, changes: dict[str, FileStatus]) -> None:
        for job_id, new_status in changes.items():
            row = self._row_by_job_id.get(job_id)
            if row is not None and 0 <= row < len(self._jobs):
                self._jobs[row].file_status = new_status
                idx = self.index(row, 0)
                self.dataChanged.emit(idx, idx, [int(LibraryRoles.JOB)])

    def _on_thumbnail_ready(self, media_id: str, raw_bytes: bytes) -> None:
        pixmap = QPixmap()
        if not pixmap.loadFromData(raw_bytes):
            return
        self._thumb_cache[media_id] = pixmap
        self._thumb_cache.move_to_end(media_id)
        while len(self._thumb_cache) > self._max_cache:
            evicted_id, _ = self._thumb_cache.popitem(last=False)
            self._requested_ids.discard(evicted_id)

        for row in self._rows_by_media_id.get(media_id, ()):
            idx = self.index(row, 0)
            self.dataChanged.emit(idx, idx, [int(LibraryRoles.THUMBNAIL)])
