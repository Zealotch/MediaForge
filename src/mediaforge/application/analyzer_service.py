"""Async URL metadata analysis service with automatic prior-request cancellation."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from mediaforge.application.duplicate_service import DuplicateService
from mediaforge.domain.models.enums import ErrorCategory
from mediaforge.domain.models.job import PrecheckResult
from mediaforge.domain.models.media import MediaInfo, PlaylistItem
from mediaforge.infrastructure.engine.binary_resolver import BinaryResolver
from mediaforge.infrastructure.engine.command_builder import ResolvedBinaries
from mediaforge.infrastructure.engine.ytdlp_analyzer import (
    AnalysisCancelledError,
    AnalysisError,
    YtDlpAnalyzer,
)
from mediaforge.infrastructure.process.process_runner import ProcessHandle

logger = logging.getLogger("mediaforge.application.analyzer_service")


class _AnalyzeTask(QRunnable):
    def __init__(
        self,
        request_id: int,
        url: str,
        use_cache: bool,
        binaries: ResolvedBinaries,
        handle: ProcessHandle,
        active_queue_ids: set[str],
        service: AnalyzerService,
    ) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._request_id = request_id
        self._url = url
        self._use_cache = use_cache
        self._binaries = binaries
        self._handle = handle
        self._active_queue_ids = active_queue_ids
        self._service = service

    def run(self) -> None:
        try:
            info = self._service._analyzer.analyze(
                self._url,
                self._binaries,
                use_cache=self._use_cache,
                handle=self._handle,
            )
            if self._handle.is_cancelled:
                return

            if info.is_playlist:
                prechecks = self._service._duplicate_service.bulk_precheck(
                    info.playlist_items,
                    self._active_queue_ids,
                )
            else:
                single = PlaylistItem(
                    index=1,
                    media_id=info.media_id,
                    title=info.title,
                    url=info.url,
                    duration=info.duration,
                    uploader=info.uploader,
                    channel=info.channel,
                    thumbnail=info.thumbnail,
                )
                prechecks = self._service._duplicate_service.bulk_precheck(
                    [single],
                    self._active_queue_ids,
                )

            self._service._task_finished.emit(self._request_id, info, prechecks)
        except AnalysisCancelledError:
            logger.debug("Analysis request #%d cancelled", self._request_id)
        except AnalysisError as exc:
            self._service._task_failed.emit(
                self._request_id,
                exc.short_message,
                exc.detail,
            )
        except Exception as exc:
            logger.exception("Unexpected error during analysis of %s", self._url)
            self._service._task_failed.emit(
                self._request_id,
                "Unexpected error during media analysis",
                str(exc),
            )


class AnalyzerService(QObject):
    """Coordinates off-UI-thread metadata extraction and duplicate prechecking."""

    analysis_started = Signal(str)  # url
    analysis_finished = Signal(object, object)  # (MediaInfo, dict[str, PrecheckResult])
    analysis_failed = Signal(str, str)  # (short_message, detail)

    _task_finished = Signal(int, object, object)
    _task_failed = Signal(int, str, str)

    def __init__(
        self,
        analyzer: YtDlpAnalyzer,
        binary_resolver: BinaryResolver,
        duplicate_service: DuplicateService,
        *,
        active_queue_ids_provider: Callable[[], set[str]] | None = None,
        thread_pool: QThreadPool | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._analyzer = analyzer
        self._binary_resolver = binary_resolver
        self._duplicate_service = duplicate_service
        self._active_queue_ids_provider = active_queue_ids_provider or set
        self._pool = thread_pool or QThreadPool(self)
        self._pool.setMaxThreadCount(2)

        self._lock = threading.Lock()
        self._current_request_id = 0
        self._current_handle: ProcessHandle | None = None

        self._task_finished.connect(self._on_task_finished)
        self._task_failed.connect(self._on_task_failed)

    def analyze(self, url: str, *, use_cache: bool = True) -> None:
        """Cancel any in-flight analysis and start analyzing `url` asynchronously."""
        cleaned = url.strip().replace("\n", "").replace("\r", "")
        if not cleaned:
            self.analysis_failed.emit("Please enter a URL first.", "")
            return

        ytdlp_path, _ = self._binary_resolver.resolve("yt-dlp", setting_key="ytdlp")
        if ytdlp_path is None:
            self.analysis_failed.emit(
                "yt-dlp executable not found",
                f"Category: {ErrorCategory.PERMANENT.value}",
            )
            return

        js_runtime_path, _ = self._binary_resolver.resolve_js_runtime()

        with self._lock:
            if self._current_handle is not None:
                self._current_handle.cancel()
            self._current_request_id += 1
            req_id = self._current_request_id
            handle = ProcessHandle()
            self._current_handle = handle

        self.analysis_started.emit(cleaned)
        active_ids = self._active_queue_ids_provider()
        task = _AnalyzeTask(
            request_id=req_id,
            url=cleaned,
            use_cache=use_cache,
            binaries=ResolvedBinaries(ytdlp=ytdlp_path, js_runtime=js_runtime_path),
            handle=handle,
            active_queue_ids=active_ids,
            service=self,
        )
        self._pool.start(task)

    def cancel(self) -> None:
        """Cancel the current in-flight analysis cleanly."""
        with self._lock:
            self._current_request_id += 1
            if self._current_handle is not None:
                self._current_handle.cancel()
                self._current_handle = None

    def shutdown(self, timeout_ms: int = 3000) -> bool:
        self.cancel()
        return self._pool.waitForDone(timeout_ms)

    def _on_task_finished(
        self,
        request_id: int,
        info: object,
        prechecks: object,
    ) -> None:
        with self._lock:
            if request_id != self._current_request_id:
                return
            self._current_handle = None
        if isinstance(info, MediaInfo) and isinstance(prechecks, dict):
            typed_prechecks: dict[str, PrecheckResult] = prechecks
            self.analysis_finished.emit(info, typed_prechecks)

    def _on_task_failed(self, request_id: int, short_msg: str, detail: str) -> None:
        with self._lock:
            if request_id != self._current_request_id:
                return
            self._current_handle = None
        self.analysis_failed.emit(short_msg, detail)
