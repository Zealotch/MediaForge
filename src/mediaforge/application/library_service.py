"""Async History & Local Library service (off-UI-thread SQLite, file verify, thumbnails)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from mediaforge.domain.models.enums import DownloadStatus, FileStatus, MediaType
from mediaforge.domain.models.job import DownloadJob
from mediaforge.infrastructure.engine.thumbnail_fetcher import ThumbnailFetcher
from mediaforge.infrastructure.persistence.download_repository import DownloadRepository
from mediaforge.infrastructure.platform.platform_ops import PlatformOps

logger = logging.getLogger("mediaforge.application.library_service")


class _CallableTask(QRunnable):
    def __init__(self, fn: Callable[[], None]) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._fn = fn

    def run(self) -> None:
        try:
            self._fn()
        except Exception:
            logger.exception("Unhandled error in LibraryService worker task")


class LibraryService(QObject):
    """Off-UI-thread queries, lazy file verification, thumbnail loading, and shell open."""

    history_loaded = Signal(object)  # list[DownloadJob]
    library_loaded = Signal(object)  # list[DownloadJob]
    files_verified = Signal(object)  # dict[str, FileStatus] (changed job_id -> status)
    thumbnail_ready = Signal(str, bytes)  # (media_id, image_bytes)

    _history_raw = Signal(int, object)
    _library_raw = Signal(int, object)
    _verified_raw = Signal(object)
    _thumb_raw = Signal(str, bytes)

    def __init__(
        self,
        repository: DownloadRepository,
        thumbnail_fetcher: ThumbnailFetcher,
        *,
        thread_pool: QThreadPool | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._repository = repository
        self._thumbnail_fetcher = thumbnail_fetcher
        self._pool = thread_pool or QThreadPool(self)
        self._pool.setMaxThreadCount(4)

        self._lock = threading.Lock()
        self._history_req_id = 0
        self._library_req_id = 0
        self._cancel_event = threading.Event()

        self._history_raw.connect(self._on_history_raw)
        self._library_raw.connect(self._on_library_raw)
        self._verified_raw.connect(self.files_verified.emit)
        self._thumb_raw.connect(self.thumbnail_ready.emit)

    def query_history_async(
        self,
        *,
        query: str = "",
        status: DownloadStatus | None = None,
        sort_by: str = "recent",
        limit: int = 100,
        offset: int = 0,
    ) -> None:
        with self._lock:
            self._history_req_id += 1
            req_id = self._history_req_id

        def _work() -> None:
            rows = self._repository.list_history(
                query=query,
                status=status,
                sort_by=sort_by,
                limit=limit,
                offset=offset,
            )
            self._history_raw.emit(req_id, rows)

        self._pool.start(_CallableTask(_work))

    def query_library_async(
        self,
        *,
        query: str = "",
        media_type: MediaType | None = None,
        format_filter: str | None = None,
        sort_by: str = "recent",
        limit: int = 100,
        offset: int = 0,
    ) -> None:
        with self._lock:
            self._library_req_id += 1
            req_id = self._library_req_id

        def _work() -> None:
            rows = self._repository.list_library(
                query=query,
                media_type=media_type,
                format_filter=format_filter,
                sort_by=sort_by,
                limit=limit,
                offset=offset,
            )
            self._library_raw.emit(req_id, rows)

        self._pool.start(_CallableTask(_work))

    def verify_files_async(self, jobs: Sequence[DownloadJob]) -> None:
        """Check file existence off-thread and update changed `file_status` in SQLite."""
        snapshot = [
            (j.job_id, j.file_path, j.file_status)
            for j in jobs
            if j.status == DownloadStatus.COMPLETED
        ]
        if not snapshot:
            self.files_verified.emit({})
            return

        def _work() -> None:
            changes: dict[str, FileStatus] = {}
            for job_id, file_path, current_status in snapshot:
                if self._cancel_event.is_set():
                    return
                exists = bool(file_path and Path(file_path).is_file())
                expected = FileStatus.AVAILABLE if exists else FileStatus.MISSING
                if current_status != expected:
                    self._repository.update_fields(job_id, file_status=expected)
                    changes[job_id] = expected
            self._verified_raw.emit(changes)

        self._pool.start(_CallableTask(_work))

    def request_thumbnail(self, media_id: str, url: str = "") -> None:
        """Load cached thumbnail (or download if `url` provided) off-thread."""
        if not media_id:
            return

        def _work() -> None:
            data = (
                self._thumbnail_fetcher.fetch(
                    media_id,
                    url,
                    cancel_event=self._cancel_event,
                )
                if url
                else self._thumbnail_fetcher.get_cached_bytes(media_id)
            )
            if data is not None and not self._cancel_event.is_set():
                self._thumb_raw.emit(media_id, data)

        self._pool.start(_CallableTask(_work))

    def fetch_thumbnail_async(self, media_id: str, url: str) -> None:
        self.request_thumbnail(media_id, url)

    def delete_history_item(self, job_id: str) -> bool:
        return self._repository.delete(job_id)

    def clear_history(self) -> int:
        return self._repository.clear_history()

    def relocate_file(self, job_id: str, new_path: Path) -> bool:
        if not new_path.is_file():
            return False
        self._repository.update_status(
            job_id,
            DownloadStatus.COMPLETED,
            file_path=str(new_path),
            file_size=new_path.stat().st_size,
            file_status=FileStatus.AVAILABLE,
        )
        return True

    @staticmethod
    def open_file(file_path: str) -> bool:
        return bool(file_path) and PlatformOps.open_file(Path(file_path))

    @staticmethod
    def reveal_in_folder(file_path: str) -> bool:
        return bool(file_path) and PlatformOps.reveal_in_file_manager(Path(file_path))

    def shutdown(self, timeout_ms: int = 3000) -> bool:
        self._cancel_event.set()
        return self._pool.waitForDone(timeout_ms)

    def _on_history_raw(self, req_id: int, rows: object) -> None:
        with self._lock:
            if req_id != self._history_req_id:
                return
        self.history_loaded.emit(rows)

    def _on_library_raw(self, req_id: int, rows: object) -> None:
        with self._lock:
            if req_id != self._library_req_id:
                return
        self.library_loaded.emit(rows)
