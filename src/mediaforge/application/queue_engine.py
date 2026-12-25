"""Concurrent queue orchestration engine with persistence, reliability, and throttled progress."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

from mediaforge.application.duplicate_service import DuplicateService
from mediaforge.domain.models.enums import (
    DownloadStatus,
    ErrorCategory,
    FileStatus,
    PrecheckState,
)
from mediaforge.domain.models.job import DownloadJob, DownloadProgress
from mediaforge.domain.models.media import PlaylistItem
from mediaforge.domain.reliability.circuit_breaker import CircuitBreaker
from mediaforge.domain.reliability.retry_policy import RetryConfig, RetryPolicy
from mediaforge.infrastructure.engine.binary_resolver import BinaryResolver
from mediaforge.infrastructure.engine.command_builder import ResolvedBinaries
from mediaforge.infrastructure.engine.download_worker import DownloadWorker, WorkerOutcome
from mediaforge.infrastructure.persistence.download_repository import DownloadRepository
from mediaforge.infrastructure.storage.settings_store import SettingsStore

logger = logging.getLogger("mediaforge.application.queue_engine")

PROGRESS_FLUSH_INTERVAL_MS = 80  # ~12.5 FPS coalesced UI progress updates


@dataclass(frozen=True, slots=True)
class EnqueueReport:
    """Summary of a batch enqueue operation."""

    added_ids: list[str]
    skipped_duplicate_ids: list[str]


class _DownloadTask(QRunnable):
    """QRunnable executing a DownloadWorker and forwarding results via Qt queued signals."""

    def __init__(
        self,
        job: DownloadJob,
        worker: DownloadWorker,
        binaries: ResolvedBinaries,
        default_output_dir: Path,
        engine: QueueEngine,
    ) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._job = job
        self._worker = worker
        self._binaries = binaries
        self._default_output_dir = default_output_dir
        self._engine = engine

    def run(self) -> None:
        try:
            outcome = self._worker.execute(
                self._job,
                self._binaries,
                default_output_dir=self._default_output_dir,
                on_progress=lambda prog: self._engine._worker_progress_raw.emit(
                    self._job.job_id, prog
                ),
                on_status_phase=lambda status: self._engine._worker_phase_raw.emit(
                    self._job.job_id, status
                ),
            )
        except Exception as exc:
            logger.exception("Unhandled error in download worker for %s", self._job.job_id)
            outcome = WorkerOutcome(
                status=DownloadStatus.FAILED,
                error_category=ErrorCategory.UNKNOWN,
                error_message="Unexpected worker failure",
                error_detail=str(exc),
            )
        self._engine._worker_finished_raw.emit(self._job.job_id, outcome)


class QueueEngine(QObject):
    """Application-layer queue orchestrator owning worker pool, persistence, and reliability."""

    # Public UI signal contracts
    queue_changed = Signal()
    job_updated = Signal(str)  # job_id
    job_progress_updated = Signal(str, object)  # (job_id, DownloadProgress)
    job_finished = Signal(str, str, bool)  # (job_id, title, success)
    retry_scheduled = Signal(str, int, int, float)  # (job_id, attempt, max_attempts, remaining_s)
    circuit_breaker_changed = Signal(bool, float)  # (is_paused, remaining_seconds)
    queue_completed = Signal()

    # Internal thread-safe bridge signals (worker thread -> Qt main thread)
    _worker_progress_raw = Signal(str, object)
    _worker_phase_raw = Signal(str, object)
    _worker_finished_raw = Signal(str, object)

    def __init__(
        self,
        repository: DownloadRepository,
        settings: SettingsStore,
        binary_resolver: BinaryResolver,
        duplicate_service: DuplicateService,
        *,
        worker_factory: Callable[[], DownloadWorker] = DownloadWorker,
        thread_pool: QThreadPool | None = None,
        clock: Callable[[], float] = time.monotonic,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._repository = repository
        self._settings = settings
        self._binary_resolver = binary_resolver
        self._duplicate_service = duplicate_service
        self._worker_factory = worker_factory
        self._clock = clock

        self._pool = thread_pool or QThreadPool(self)
        self._pool.setMaxThreadCount(4)

        self._jobs: list[DownloadJob] = []
        self._active_workers: dict[str, DownloadWorker] = {}
        self._retry_deadlines: dict[str, tuple[float, int, int]] = {}  # id -> (due, att, max)
        self._pending_progress: dict[str, DownloadProgress] = {}

        self._is_running = False
        self._shutting_down = False
        self._circuit_notified_open = False

        self._circuit_breaker = CircuitBreaker(
            threshold=int(settings.get("reliability", "circuit_breaker_threshold", 5)),
            pause_seconds=float(settings.get("reliability", "pause_duration", 60)),
            enabled=bool(settings.get("reliability", "circuit_breaker", True)),
            clock=clock,
        )

        # Connect internal worker bridge signals
        self._worker_progress_raw.connect(self._on_worker_progress_raw)
        self._worker_phase_raw.connect(self._on_worker_phase_raw)
        self._worker_finished_raw.connect(self._on_worker_finished_raw)

        # Throttled progress flush timer (~12.5 FPS)
        self._progress_timer = QTimer(self)
        self._progress_timer.setInterval(PROGRESS_FLUSH_INTERVAL_MS)
        self._progress_timer.timeout.connect(self._flush_progress)

        # 1-second reliability tick timer (retry countdowns + circuit breaker cooldown)
        self._reliability_timer = QTimer(self)
        self._reliability_timer.setInterval(250)
        self._reliability_timer.timeout.connect(self._on_reliability_tick)

    @property
    def jobs(self) -> list[DownloadJob]:
        return list(self._jobs)

    @property
    def is_running(self) -> bool:
        return self._is_running

    @property
    def active_count(self) -> int:
        return len(self._active_workers)

    def has_active_workers(self) -> bool:
        """Return True if any download subprocess worker is currently running."""
        return bool(self._active_workers)

    @property
    def circuit_breaker(self) -> CircuitBreaker:
        return self._circuit_breaker

    def get_job(self, job_id: str) -> DownloadJob | None:
        for job in self._jobs:
            if job.job_id == job_id:
                return job
        return None

    def max_concurrency(self) -> int:
        mode = str(self._settings.get("general", "queue_mode", "fast")).lower()
        if mode == "safe":
            return 1
        try:
            val = int(self._settings.get("general", "max_concurrency", 2))
        except (TypeError, ValueError):
            val = 2
        return max(1, min(4, val))

    def _build_retry_policy(self) -> RetryPolicy:
        return RetryPolicy(
            RetryConfig(
                enabled=bool(self._settings.get("reliability", "automatic_retry", True)),
                max_transient_retries=int(self._settings.get("reliability", "max_retries", 3)),
                max_rate_limit_retries=int(self._settings.get("reliability", "max_retries", 3)),
                backoff_403_auto=str(self._settings.get("reliability", "backoff_403", "Auto"))
                == "Auto",
                backoff_429_auto=str(self._settings.get("reliability", "backoff_429", "Auto"))
                == "Auto",
            )
        )

    def _sync_circuit_breaker_settings(self) -> None:
        self._circuit_breaker.update_config(
            enabled=bool(self._settings.get("reliability", "circuit_breaker", True)),
            threshold=int(self._settings.get("reliability", "circuit_breaker_threshold", 5)),
            pause_seconds=float(self._settings.get("reliability", "pause_duration", 60)),
        )

    def restore_persisted_queue(self) -> int:
        """Recover interrupted jobs and hydrate active queue from SQLite on startup."""
        self._repository.recover_interrupted_jobs()
        restored = self._repository.list_queue()
        self._jobs = restored
        self.queue_changed.emit()
        logger.info("Restored %d active jobs from SQLite", len(restored))
        return len(restored)

    def enqueue_jobs(self, candidates: Sequence[DownloadJob]) -> EnqueueReport:
        """Deduplicate and persist a batch of jobs in one SQLite transaction + 1 UI signal."""
        if not candidates:
            return EnqueueReport(added_ids=[], skipped_duplicate_ids=[])

        active_ids = {j.media_id for j in self._jobs if j.status.is_active and j.media_id}
        probe_items = [
            PlaylistItem(
                index=j.playlist_index,
                media_id=j.media_id,
                title=j.title,
                url=j.source_url,
                duration=j.duration,
                uploader=j.uploader,
                channel=j.channel,
            )
            for j in candidates
        ]
        prechecks = self._duplicate_service.bulk_precheck(probe_items, active_ids)

        accepted: list[DownloadJob] = []
        skipped_ids: list[str] = []
        seen_batch_media: set[str] = set()

        for job in candidates:
            mid = job.media_id
            if mid:
                if mid in seen_batch_media:
                    skipped_ids.append(job.job_id)
                    continue
                check = prechecks.get(mid)
                if check is not None and check.state in (
                    PrecheckState.ALREADY_IN_QUEUE,
                    PrecheckState.ALREADY_DOWNLOADED,
                ):
                    skipped_ids.append(job.job_id)
                    continue
                seen_batch_media.add(mid)

            job.status = DownloadStatus.QUEUED
            accepted.append(job)

        if accepted:
            self._repository.add_many(accepted)
            self._jobs.extend(accepted)
            self.queue_changed.emit()
            if self._is_running:
                self._dispatch()

        return EnqueueReport(
            added_ids=[j.job_id for j in accepted],
            skipped_duplicate_ids=skipped_ids,
        )

    def start(self) -> None:
        """Start processing queued items."""
        if self._shutting_down:
            return
        self._is_running = True
        self._dispatch()

    def start_job(self, job_id: str) -> None:
        """Prioritize and immediately start a specific queued or paused job."""
        job = self.get_job(job_id)
        if job is None or job.job_id in self._active_workers:
            return
        if job.status == DownloadStatus.PAUSED:
            job.status = DownloadStatus.QUEUED
            self._repository.update_status(job_id, DownloadStatus.QUEUED)
            self.job_updated.emit(job_id)
        if job.status == DownloadStatus.QUEUED:
            self.reorder_job(job_id, 0)
            self._is_running = True
            self._dispatch()

    def reset_circuit_breaker(self) -> None:
        """Manually reset a tripped circuit breaker and resume queue dispatch immediately."""
        self._circuit_breaker.reset()
        self._circuit_notified_open = False
        self.circuit_breaker_changed.emit(False, 0.0)

        for jid in list(self._retry_deadlines):
            self._retry_deadlines.pop(jid, None)
            job = self.get_job(jid)
            if job is not None and job.status == DownloadStatus.RETRYING:
                job.status = DownloadStatus.QUEUED
                job.next_retry_at = None
                self._repository.update_status(jid, DownloadStatus.QUEUED, next_retry_at=None)
                self.job_updated.emit(jid)

        self._is_running = True
        self._dispatch()

    def pause_job(self, job_id: str) -> None:
        """Pause a single active, queued, or retrying job (preserving `.part` files)."""
        job = self.get_job(job_id)
        if job is None:
            return

        self._retry_deadlines.pop(job_id, None)
        worker = self._active_workers.get(job_id)
        if worker is not None:
            worker.pause()
            return

        if job.status in (DownloadStatus.QUEUED, DownloadStatus.RETRYING):
            job.status = DownloadStatus.PAUSED
            job.next_retry_at = None
            self._repository.update_status(job_id, DownloadStatus.PAUSED, next_retry_at=None)
            self.job_updated.emit(job_id)

    def resume_job(self, job_id: str) -> None:
        """Resume a paused job back into `QUEUED` and start dispatch."""
        job = self.get_job(job_id)
        if job is None or job.status != DownloadStatus.PAUSED:
            return
        job.status = DownloadStatus.QUEUED
        self._repository.update_status(job_id, DownloadStatus.QUEUED)
        self.job_updated.emit(job_id)
        if not self._is_running:
            self._is_running = True
        self._dispatch()

    def pause_all(self) -> None:
        """Pause queue dispatch and pause all active/retrying jobs."""
        self._is_running = False
        for jid in list(self._retry_deadlines):
            self._retry_deadlines.pop(jid, None)
            job = self.get_job(jid)
            if job is not None and job.status == DownloadStatus.RETRYING:
                job.status = DownloadStatus.PAUSED
                job.next_retry_at = None
                self._repository.update_status(jid, DownloadStatus.PAUSED, next_retry_at=None)
                self.job_updated.emit(jid)

        for worker in list(self._active_workers.values()):
            worker.pause()

    def resume_all(self) -> None:
        """Resume all paused jobs and restart queue dispatch."""
        changed = False
        for job in self._jobs:
            if job.status == DownloadStatus.PAUSED:
                job.status = DownloadStatus.QUEUED
                self._repository.update_status(job.job_id, DownloadStatus.QUEUED)
                self.job_updated.emit(job.job_id)
                changed = True
        self._is_running = True
        if changed or any(j.status == DownloadStatus.QUEUED for j in self._jobs):
            self._dispatch()

    def cancel_job(self, job_id: str) -> None:
        """Cancel a job cleanly (deletes partial files; never marked Failed)."""
        job = self.get_job(job_id)
        if job is None:
            return

        self._retry_deadlines.pop(job_id, None)
        worker = self._active_workers.get(job_id)
        if worker is not None:
            worker.cancel()
            return

        if not job.status.is_terminal:
            job.status = DownloadStatus.CANCELLED
            job.next_retry_at = None
            job.error_category = ErrorCategory.CANCELLED
            job.error_message = "Download cancelled by user"
            self._repository.update_status(
                job_id,
                DownloadStatus.CANCELLED,
                error_category=ErrorCategory.CANCELLED,
                error_message=job.error_message,
                next_retry_at=None,
            )
            self.job_updated.emit(job_id)

    def cancel_all(self) -> None:
        """Stop queue and cancel all active, retrying, paused, and queued jobs."""
        self._is_running = False
        self._retry_deadlines.clear()

        for worker in list(self._active_workers.values()):
            worker.cancel()

        for job in self._jobs:
            if job.job_id in self._active_workers:
                continue
            if job.status.is_active:
                job.status = DownloadStatus.CANCELLED
                job.next_retry_at = None
                job.error_category = ErrorCategory.CANCELLED
                job.error_message = "Download cancelled by user"
                self._repository.update_status(
                    job.job_id,
                    DownloadStatus.CANCELLED,
                    error_category=ErrorCategory.CANCELLED,
                    error_message=job.error_message,
                    next_retry_at=None,
                )
                self.job_updated.emit(job.job_id)

    def retry_job(self, job_id: str) -> bool:
        """Start a fresh retry cycle (`attempt_count=0`, keeping `total_attempts` & `JobConfig`)."""
        job = self.get_job(job_id)
        added_to_ram = False
        if job is None:
            job = self._repository.get(job_id)
            if job is None:
                return False
            added_to_ram = True

        if job.status == DownloadStatus.COMPLETED:
            return False

        self._retry_deadlines.pop(job_id, None)
        job.attempt_count = 0
        job.status = DownloadStatus.QUEUED
        job.error_category = None
        job.error_message = ""
        job.error_detail = ""
        job.next_retry_at = None
        job.progress = DownloadProgress()

        self._repository.update_status(
            job_id,
            DownloadStatus.QUEUED,
            attempt_count=0,
            error_category="",
            error_message="",
            error_detail="",
            next_retry_at=None,
        )

        if added_to_ram:
            self._jobs.append(job)
            self.queue_changed.emit()
        else:
            self.job_updated.emit(job_id)

        if not self._is_running:
            self._is_running = True
        self._dispatch()
        return True

    def retry_failed(self) -> int:
        """Retry only retry-eligible failed jobs (skips PERMANENT failures)."""
        policy = self._build_retry_policy()
        retried = 0
        for job in self._jobs:
            if job.status != DownloadStatus.FAILED:
                continue
            cat = job.error_category or ErrorCategory.UNKNOWN
            if policy.get_max_retries(cat) <= 0:
                continue
            job.attempt_count = 0
            job.status = DownloadStatus.QUEUED
            job.error_category = None
            job.error_message = ""
            job.error_detail = ""
            job.next_retry_at = None
            job.progress = DownloadProgress()
            self._repository.update_status(
                job.job_id,
                DownloadStatus.QUEUED,
                attempt_count=0,
                error_category="",
                error_message="",
                error_detail="",
                next_retry_at=None,
            )
            self.job_updated.emit(job.job_id)
            retried += 1

        if retried > 0:
            self._is_running = True
            self._dispatch()
        return retried

    def remove_job(self, job_id: str) -> bool:
        """Cancel if active, remove from in-memory queue and SQLite."""
        job = self.get_job(job_id)
        if job is None:
            return False
        self._retry_deadlines.pop(job_id, None)
        worker = self._active_workers.get(job_id)
        if worker is not None:
            worker.cancel()
        self._jobs = [j for j in self._jobs if j.job_id != job_id]
        self._repository.delete(job_id)
        self.queue_changed.emit()
        return True

    def reorder_job(self, job_id: str, new_index: int) -> bool:
        """Move `job_id` to `new_index` and persist deterministic `queue_position`."""
        old_index = next((i for i, j in enumerate(self._jobs) if j.job_id == job_id), -1)
        if old_index < 0:
            return False
        clamped = max(0, min(len(self._jobs) - 1, new_index))
        if clamped == old_index:
            return True
        job = self._jobs.pop(old_index)
        self._jobs.insert(clamped, job)
        for idx, item in enumerate(self._jobs, start=1):
            item.queue_position = idx
        self._repository.reorder_queue([j.job_id for j in self._jobs])
        self.queue_changed.emit()
        return True

    def clear_completed(self) -> int:
        """Clear terminal jobs (Completed/Skipped/Cancelled) from active view, preserving DB."""
        before = len(self._jobs)
        self._jobs = [
            j
            for j in self._jobs
            if j.status
            not in (DownloadStatus.COMPLETED, DownloadStatus.SKIPPED, DownloadStatus.CANCELLED)
        ]
        removed = before - len(self._jobs)
        if removed > 0:
            self.queue_changed.emit()
        return removed

    def shutdown(self, timeout_ms: int = 5000) -> bool:
        """Stop all timers, pause active workers, and wait for pool exit cleanly."""
        self._shutting_down = True
        self._is_running = False
        self._progress_timer.stop()
        self._reliability_timer.stop()
        self._retry_deadlines.clear()

        for worker in list(self._active_workers.values()):
            worker.pause()

        done = self._pool.waitForDone(timeout_ms)
        self._active_workers.clear()
        logger.info("QueueEngine shutdown complete (all_done=%s)", done)
        return done

    # --- Internal Scheduling & Event Handlers ---

    def _resolve_binaries(self) -> ResolvedBinaries | None:
        ytdlp_path, _ = self._binary_resolver.resolve("yt-dlp", setting_key="ytdlp")
        if ytdlp_path is None:
            return None
        ffmpeg_path, _ = self._binary_resolver.resolve("ffmpeg", setting_key="ffmpeg")
        ffprobe_path, _ = self._binary_resolver.resolve("ffprobe", setting_key="ffprobe")
        js_runtime_path, _ = self._binary_resolver.resolve_js_runtime()
        return ResolvedBinaries(
            ytdlp=ytdlp_path,
            ffmpeg=ffmpeg_path,
            ffprobe=ffprobe_path,
            js_runtime=js_runtime_path,
        )

    def _dispatch(self) -> None:
        if self._shutting_down or not self._is_running:
            return

        self._sync_circuit_breaker_settings()

        if self._circuit_breaker.is_paused():
            rem = self._circuit_breaker.remaining_pause_seconds()
            if not self._circuit_notified_open:
                self._circuit_notified_open = True
                self.circuit_breaker_changed.emit(True, rem)
            self._ensure_reliability_timer()
            return

        if self._circuit_notified_open:
            self._circuit_notified_open = False
            self.circuit_breaker_changed.emit(False, 0.0)

        limit = self.max_concurrency()
        queued_jobs = [
            j
            for j in self._jobs
            if j.status == DownloadStatus.QUEUED and j.job_id not in self._active_workers
        ]

        if not queued_jobs:
            if not self._active_workers and not self._retry_deadlines:
                self._is_running = False
                self._progress_timer.stop()
                self.queue_completed.emit()
            return

        binaries = self._resolve_binaries()
        if binaries is None:
            logger.error("Cannot dispatch downloads: yt-dlp binary not found")
            for job in queued_jobs:
                job.status = DownloadStatus.FAILED
                job.error_category = ErrorCategory.PERMANENT
                job.error_message = "yt-dlp executable not found"
                self._repository.update_status(
                    job.job_id,
                    DownloadStatus.FAILED,
                    error_category=ErrorCategory.PERMANENT,
                    error_message=job.error_message,
                )
                self.job_updated.emit(job.job_id)
                self.job_finished.emit(job.job_id, job.title, False)
            self._is_running = False
            self.queue_completed.emit()
            return

        default_dl = Path(str(self._settings.get("general", "download_folder", "") or "") or ".")

        for job in queued_jobs:
            if len(self._active_workers) >= limit:
                break
            worker = self._worker_factory()
            self._active_workers[job.job_id] = worker
            job.status = DownloadStatus.DOWNLOADING
            job.next_retry_at = None
            self._repository.update_status(
                job.job_id, DownloadStatus.DOWNLOADING, next_retry_at=None
            )
            self.job_updated.emit(job.job_id)

            task = _DownloadTask(job, worker, binaries, default_dl, self)
            self._pool.start(task)

        if self._active_workers and not self._progress_timer.isActive():
            self._progress_timer.start()

    def _on_worker_progress_raw(self, job_id: str, progress: object) -> None:
        if not isinstance(progress, DownloadProgress):
            return
        self._pending_progress[job_id] = progress

    def _flush_progress(self) -> None:
        if not self._pending_progress:
            if not self._active_workers:
                self._progress_timer.stop()
            return
        batch = self._pending_progress
        self._pending_progress = {}
        for job_id, prog in batch.items():
            job = self.get_job(job_id)
            if job is not None:
                job.progress = prog
                self.job_progress_updated.emit(job_id, prog)

    def _on_worker_phase_raw(self, job_id: str, status: object) -> None:
        if not isinstance(status, DownloadStatus):
            return
        job = self.get_job(job_id)
        if job is None or job.status.is_terminal:
            return
        if job.status != status:
            job.status = status
            self._repository.update_status(job_id, status)
            self.job_updated.emit(job_id)

    def _on_worker_finished_raw(self, job_id: str, outcome_obj: object) -> None:
        self._active_workers.pop(job_id, None)
        self._flush_progress()

        if not isinstance(outcome_obj, WorkerOutcome):
            return
        job = self.get_job(job_id)
        if job is None:
            self._dispatch()
            return

        if outcome_obj.status in (DownloadStatus.COMPLETED, DownloadStatus.SKIPPED):
            self._handle_job_success(job, outcome_obj)
        elif outcome_obj.status == DownloadStatus.PAUSED:
            job.status = DownloadStatus.PAUSED
            self._repository.update_status(job.job_id, DownloadStatus.PAUSED)
            self.job_updated.emit(job.job_id)
        elif outcome_obj.status == DownloadStatus.CANCELLED:
            job.status = DownloadStatus.CANCELLED
            job.error_category = ErrorCategory.CANCELLED
            job.error_message = "Download cancelled by user"
            self._repository.update_status(
                job.job_id,
                DownloadStatus.CANCELLED,
                error_category=ErrorCategory.CANCELLED,
                error_message=job.error_message,
                next_retry_at=None,
            )
            self.job_updated.emit(job.job_id)
        else:
            self._handle_job_failure(job, outcome_obj)

        self._dispatch()

    def _handle_job_success(self, job: DownloadJob, outcome: WorkerOutcome) -> None:
        was_open = self._circuit_notified_open
        self._circuit_breaker.record_success()
        if was_open:
            self._circuit_notified_open = False
            self.circuit_breaker_changed.emit(False, 0.0)

        job.status = outcome.status
        job.file_path = outcome.file_path
        job.file_size = outcome.file_size
        job.file_status = FileStatus.AVAILABLE if outcome.file_path else FileStatus.UNKNOWN
        job.error_category = None
        job.error_message = ""
        job.error_detail = ""
        job.next_retry_at = None
        job.progress = DownloadProgress(percent=100.0, phase="finished")

        update_fields: dict[str, object] = {
            "file_path": job.file_path,
            "file_size": job.file_size,
            "file_status": job.file_status,
            "error_category": "",
            "error_message": "",
            "error_detail": "",
            "next_retry_at": None,
        }

        if outcome.meta is not None:
            meta = outcome.meta
            if meta.artist:
                job.artist = meta.artist
                update_fields["artist"] = meta.artist
            if meta.album:
                job.album = meta.album
                update_fields["album"] = meta.album
            if meta.uploader:
                job.uploader = meta.uploader
                update_fields["uploader"] = meta.uploader
            if meta.channel:
                job.channel = meta.channel
                update_fields["channel"] = meta.channel
            if meta.duration > 0:
                job.duration = meta.duration
                update_fields["duration"] = meta.duration

        self._repository.update_status(job.job_id, job.status, **update_fields)
        self.job_updated.emit(job.job_id)
        self.job_finished.emit(job.job_id, job.title, True)

    def _handle_job_failure(self, job: DownloadJob, outcome: WorkerOutcome) -> None:
        category = outcome.error_category or ErrorCategory.UNKNOWN
        policy = self._build_retry_policy()

        tripped = self._circuit_breaker.record_failure(category)
        cb_paused = self._circuit_breaker.is_paused()
        cb_remaining = self._circuit_breaker.remaining_pause_seconds() if cb_paused else 0.0
        if tripped:
            self._circuit_notified_open = True
            self.circuit_breaker_changed.emit(True, cb_remaining)
            self._sync_retrying_deadlines_with_circuit_breaker(cb_remaining)

        job.error_category = category
        job.error_message = outcome.error_message
        job.error_detail = outcome.error_detail

        if policy.is_retryable(category, job.attempt_count):
            job.attempt_count += 1
            job.total_attempts += 1
            max_retries = policy.get_max_retries(category)
            backoff_s = policy.compute_backoff_seconds(
                category,
                outcome.error_message,
                job.attempt_count,
                retry_after_seconds=outcome.retry_after_seconds,
            )
            effective_backoff = max(backoff_s, cb_remaining) if cb_paused else backoff_s
            due_mono = self._clock() + effective_backoff
            next_iso = (datetime.now() + timedelta(seconds=effective_backoff)).isoformat(
                timespec="seconds"
            )

            job.status = DownloadStatus.RETRYING
            job.next_retry_at = next_iso
            self._retry_deadlines[job.job_id] = (due_mono, job.attempt_count, max_retries)

            self._repository.update_status(
                job.job_id,
                DownloadStatus.RETRYING,
                error_category=category,
                error_message=job.error_message,
                error_detail=job.error_detail,
                attempt_count=job.attempt_count,
                total_attempts=job.total_attempts,
                next_retry_at=next_iso,
            )
            self.job_updated.emit(job.job_id)
            self.retry_scheduled.emit(job.job_id, job.attempt_count, max_retries, effective_backoff)
            self._ensure_reliability_timer()
            return

        # Terminal failure
        job.total_attempts += 1
        job.status = DownloadStatus.FAILED
        job.next_retry_at = None
        self._repository.update_status(
            job.job_id,
            DownloadStatus.FAILED,
            error_category=category,
            error_message=job.error_message,
            error_detail=job.error_detail,
            attempt_count=job.attempt_count,
            total_attempts=job.total_attempts,
            next_retry_at=None,
        )
        self.job_updated.emit(job.job_id)
        self.job_finished.emit(job.job_id, job.title, False)

    def _sync_retrying_deadlines_with_circuit_breaker(self, cb_remaining: float) -> None:
        """Clamp active retry countdowns to at least the circuit-breaker pause window."""
        if cb_remaining <= 0.0:
            return
        now = self._clock()
        cb_due = now + cb_remaining
        for jid, (due, attempt, max_att) in list(self._retry_deadlines.items()):
            if due < cb_due:
                self._retry_deadlines[jid] = (cb_due, attempt, max_att)
                self.retry_scheduled.emit(jid, attempt, max_att, cb_remaining)

    def _ensure_reliability_timer(self) -> None:
        if not self._reliability_timer.isActive():
            self._reliability_timer.start()

    def _on_reliability_tick(self) -> None:
        if self._shutting_down:
            self._reliability_timer.stop()
            return

        now = self._clock()
        cb_paused = self._circuit_breaker.is_paused()
        cb_remaining = self._circuit_breaker.remaining_pause_seconds() if cb_paused else 0.0
        ready_ids: list[str] = []

        for job_id, (due, attempt, max_att) in list(self._retry_deadlines.items()):
            remaining = max(due - now, cb_remaining) if cb_paused else (due - now)
            if remaining <= 0.0 and not cb_paused:
                ready_ids.append(job_id)
            else:
                self.retry_scheduled.emit(job_id, attempt, max_att, max(0.0, remaining))

        for job_id in ready_ids:
            self._retry_deadlines.pop(job_id, None)
            job = self.get_job(job_id)
            if job is not None and job.status == DownloadStatus.RETRYING:
                job.status = DownloadStatus.QUEUED
                job.next_retry_at = None
                self._repository.update_status(job_id, DownloadStatus.QUEUED, next_retry_at=None)
                self.job_updated.emit(job_id)

        if cb_paused:
            self.circuit_breaker_changed.emit(True, cb_remaining)
        elif self._circuit_notified_open:
            self._circuit_notified_open = False
            self.circuit_breaker_changed.emit(False, 0.0)
            self._dispatch()

        if ready_ids and self._is_running:
            self._dispatch()

        if not self._retry_deadlines and not cb_paused:
            self._reliability_timer.stop()
