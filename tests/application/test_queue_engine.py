"""Integration tests for QueueEngine using pytest-qt and deterministic fake workers."""

from __future__ import annotations

import contextlib
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from mediaforge.application import DuplicateService, QueueEngine
from mediaforge.domain.models import (
    DownloadJob,
    DownloadProgress,
    DownloadStatus,
    ErrorCategory,
    JobConfig,
    MediaType,
    StorageMode,
)
from mediaforge.infrastructure.engine import (
    BinaryResolver,
    CompletedMediaMeta,
    DownloadWorker,
    ResolvedBinaries,
    WorkerOutcome,
)
from mediaforge.infrastructure.persistence import DatabaseManager, DownloadRepository
from mediaforge.infrastructure.storage import AppPaths, SettingsStore


def _setup_env(
    tmp_path: Path,
) -> tuple[AppPaths, SettingsStore, DatabaseManager, DownloadRepository, BinaryResolver]:
    app_dir = tmp_path / "app"
    (app_dir / "data").mkdir(parents=True)
    paths = AppPaths.resolve(app_dir=app_dir, portable_override=True)
    settings = SettingsStore(paths)
    settings.set("paths", "ytdlp", sys.executable)
    settings.set("general", "queue_mode", "fast")
    settings.set("general", "max_concurrency", 2)

    db = DatabaseManager(paths.db_path)
    db.initialize()
    repo = DownloadRepository(db)
    resolver = BinaryResolver(paths, settings)
    return paths, settings, db, repo, resolver


def _make_job(job_id: str, media_id: str, *, title: str = "Track") -> DownloadJob:
    return DownloadJob(
        job_id=job_id,
        media_id=media_id,
        source_url=f"https://www.youtube.com/watch?v={media_id}",
        title=title,
        config=JobConfig(
            profile_name="Music M4A",
            media_type=MediaType.AUDIO,
            format_selector="bestaudio[ext=m4a]/bestaudio",
            audio_format="m4a",
            storage_mode=StorageMode.ORGANIZE_AUTO,
            folder_template="Music/%(artist)s",
            retry_count=4,
        ),
    )


class _FakeWorker(DownloadWorker):
    """Controllable in-process fake worker for deterministic QueueEngine tests."""

    def __init__(
        self,
        behavior: Callable[[DownloadJob, _FakeWorker], WorkerOutcome],
    ) -> None:
        super().__init__()
        self._behavior = behavior
        self.stop_event = threading.Event()
        self.started_event = threading.Event()

    def pause(self) -> None:
        with self._lock:
            if self._stop_mode == "none":
                self._stop_mode = "pause"
        self.stop_event.set()

    def cancel(self) -> None:
        with self._lock:
            self._stop_mode = "cancel"
        self.stop_event.set()

    def execute(
        self,
        job: DownloadJob,
        binaries: ResolvedBinaries,
        *,
        default_output_dir: Path,
        on_progress: Callable[[DownloadProgress], None] | None = None,
        on_status_phase: Callable[[DownloadStatus], None] | None = None,
    ) -> WorkerOutcome:
        self.started_event.set()
        if on_progress is not None:
            on_progress(DownloadProgress(percent=45.0, downloaded_bytes=45, total_bytes=100))
        return self._behavior(job, self)


@pytest.mark.ui
@pytest.mark.integration
def test_batch_enqueue_dedupe_and_concurrent_execution(qtbot: Any, tmp_path: Path) -> None:
    _, settings, _, repo, resolver = _setup_env(tmp_path)
    dup = DuplicateService(repo)

    active_lock = threading.Lock()
    current_active = 0
    peak_active = 0
    barrier = threading.Barrier(2, timeout=5.0)

    def _behavior(job: DownloadJob, _w: _FakeWorker) -> WorkerOutcome:
        nonlocal current_active, peak_active
        with active_lock:
            current_active += 1
            peak_active = max(peak_active, current_active)
        with contextlib.suppress(threading.BrokenBarrierError):
            barrier.wait()
        time.sleep(0.05)
        with active_lock:
            current_active -= 1
        out_file = tmp_path / f"{job.job_id}.m4a"
        out_file.write_bytes(b"audio")
        return WorkerOutcome(
            status=DownloadStatus.COMPLETED,
            file_path=str(out_file),
            file_size=5,
            meta=CompletedMediaMeta(
                media_id=job.media_id,
                file_path=str(out_file),
                title=job.title,
                artist="Ado",
                album="Best",
                uploader="Ado",
                channel="Ado",
                duration=200,
                ext="m4a",
            ),
        )

    engine = QueueEngine(
        repo,
        settings,
        resolver,
        dup,
        worker_factory=lambda: _FakeWorker(_behavior),
    )
    try:
        queue_changed_count = 0
        engine.queue_changed.connect(lambda: None)

        def _inc() -> None:
            nonlocal queue_changed_count
            queue_changed_count += 1

        engine.queue_changed.connect(_inc)

        # Enqueue 2 distinct + 1 duplicate inside same batch -> 1 single queue_changed signal!
        report = engine.enqueue_jobs(
            [
                _make_job("j1", "m1", title="One"),
                _make_job("j2", "m2", title="Two"),
                _make_job("j_dup", "m1", title="Dup"),
            ]
        )
        assert report.added_ids == ["j1", "j2"]
        assert report.skipped_duplicate_ids == ["j_dup"]
        assert queue_changed_count == 1

        with qtbot.waitSignal(engine.queue_completed, timeout=5000):
            engine.start()

        assert peak_active == 2
        saved = repo.get("j1")
        assert saved is not None
        assert saved.status == DownloadStatus.COMPLETED
        assert saved.artist == "Ado"
        assert saved.album == "Best"
    finally:
        engine.shutdown()


@pytest.mark.ui
@pytest.mark.integration
def test_pause_resume_cancel_and_retry_preserves_job_config(qtbot: Any, tmp_path: Path) -> None:
    _, settings, _, repo, resolver = _setup_env(tmp_path)
    settings.set("general", "max_concurrency", 1)
    dup = DuplicateService(repo)

    started_pause = threading.Event()
    call_counts: dict[str, int] = {}

    def _behavior(job: DownloadJob, w: _FakeWorker) -> WorkerOutcome:
        call_counts[job.job_id] = call_counts.get(job.job_id, 0) + 1
        if job.job_id == "p1" and call_counts["p1"] == 1:
            started_pause.set()
            w.stop_event.wait(timeout=5.0)
            if w.stop_mode == "pause":
                return WorkerOutcome(status=DownloadStatus.PAUSED)
            return WorkerOutcome(status=DownloadStatus.CANCELLED)

        if job.job_id == "c1":
            w.stop_event.wait(timeout=5.0)
            return WorkerOutcome(status=DownloadStatus.CANCELLED)

        if job.job_id == "r1" and call_counts["r1"] == 1:
            return WorkerOutcome(
                status=DownloadStatus.FAILED,
                error_category=ErrorCategory.PERMANENT,
                error_message="Forced failure for manual retry test",
            )

        out_file = tmp_path / f"{job.job_id}.m4a"
        out_file.write_bytes(b"ok")
        return WorkerOutcome(status=DownloadStatus.COMPLETED, file_path=str(out_file), file_size=2)

    engine = QueueEngine(
        repo,
        settings,
        resolver,
        dup,
        worker_factory=lambda: _FakeWorker(_behavior),
    )
    try:
        engine.enqueue_jobs(
            [_make_job("p1", "mp1"), _make_job("c1", "mc1"), _make_job("r1", "mr1")]
        )
        engine.start()
        assert started_pause.wait(timeout=3.0)

        # Pause p1
        engine.pause_job("p1")
        qtbot.waitUntil(
            lambda: engine.get_job("p1").status == DownloadStatus.PAUSED,  # type: ignore[union-attr]
            timeout=3000,
        )

        # Cancel c1 while active or queued -> stays CANCELLED (never FAILED)
        engine.cancel_job("c1")
        qtbot.waitUntil(
            lambda: engine.get_job("c1").status == DownloadStatus.CANCELLED,  # type: ignore[union-attr]
            timeout=3000,
        )

        # r1 runs and hits permanent failure
        qtbot.waitUntil(
            lambda: engine.get_job("r1").status == DownloadStatus.FAILED,  # type: ignore[union-attr]
            timeout=3000,
        )

        # Resume p1 -> completes cleanly
        engine.resume_job("p1")
        qtbot.waitUntil(
            lambda: engine.get_job("p1").status == DownloadStatus.COMPLETED,  # type: ignore[union-attr]
            timeout=3000,
        )

        # Retry r1 from SQLite after clearing from RAM -> preserves full JobConfig snapshot!
        engine._jobs = [j for j in engine._jobs if j.job_id != "r1"]
        assert engine.retry_job("r1") is True
        qtbot.waitUntil(
            lambda: (
                engine.get_job("r1") is not None
                and engine.get_job("r1").status == DownloadStatus.COMPLETED
            ),  # type: ignore[union-attr]
            timeout=3000,
        )
        retried = engine.get_job("r1")
        assert retried is not None
        assert retried.attempt_count == 0
        assert retried.total_attempts >= 1
        assert retried.config.storage_mode == StorageMode.ORGANIZE_AUTO
        assert retried.config.folder_template == "Music/%(artist)s"
        assert retried.config.retry_count == 4

        # c1 stayed CANCELLED throughout
        assert repo.get("c1").status == DownloadStatus.CANCELLED  # type: ignore[union-attr]
    finally:
        engine.shutdown()


@pytest.mark.ui
@pytest.mark.integration
def test_startup_recovery_and_circuit_breaker_pause_resume(qtbot: Any, tmp_path: Path) -> None:
    _, settings, _, repo, resolver = _setup_env(tmp_path)
    settings.set("general", "max_concurrency", 1)
    settings.set("reliability", "automatic_retry", False)
    settings.set("reliability", "circuit_breaker", True)
    settings.set("reliability", "circuit_breaker_threshold", 2)
    settings.set("reliability", "pause_duration", 10)
    dup = DuplicateService(repo)

    # Seed crashed Downloading job in SQLite before creating engine
    crashed = _make_job("rec1", "mrec1")
    crashed.status = DownloadStatus.DOWNLOADING
    repo.add(crashed)

    now = [100.0]
    fail_first_two = [0]

    def _behavior(job: DownloadJob, _w: _FakeWorker) -> WorkerOutcome:
        if fail_first_two[0] < 2:
            fail_first_two[0] += 1
            return WorkerOutcome(
                status=DownloadStatus.FAILED,
                error_category=ErrorCategory.TRANSIENT,
                error_message="HTTP 403 Forbidden",
            )
        out = tmp_path / f"{job.job_id}.m4a"
        out.write_bytes(b"ok")
        return WorkerOutcome(status=DownloadStatus.COMPLETED, file_path=str(out), file_size=2)

    engine = QueueEngine(
        repo,
        settings,
        resolver,
        dup,
        worker_factory=lambda: _FakeWorker(_behavior),
        clock=lambda: now[0],
    )
    try:
        restored = engine.restore_persisted_queue()
        assert restored == 1
        assert engine.get_job("rec1").status == DownloadStatus.QUEUED  # type: ignore[union-attr]

        engine.enqueue_jobs([_make_job("t2", "mt2"), _make_job("t3", "mt3")])

        breaker_events: list[tuple[bool, float]] = []
        engine.circuit_breaker_changed.connect(lambda p, r: breaker_events.append((p, r)))

        engine.start()
        # First 2 jobs hit 403 -> circuit breaker trips BEFORE t3 runs
        qtbot.waitUntil(lambda: engine.circuit_breaker.is_paused(), timeout=3000)
        assert any(paused for paused, _ in breaker_events)
        assert engine.get_job("t3").status == DownloadStatus.QUEUED  # type: ignore[union-attr]

        # Advance virtual clock past pause_duration -> reliability tick resumes t3!
        now[0] += 11.0
        qtbot.waitUntil(
            lambda: engine.get_job("t3").status == DownloadStatus.COMPLETED,  # type: ignore[union-attr]
            timeout=3000,
        )
        assert engine.circuit_breaker.is_paused() is False
    finally:
        engine.shutdown()


@pytest.mark.ui
@pytest.mark.integration
def test_circuit_breaker_clamps_retrying_countdown_and_default_threshold(
    qtbot: Any,
    tmp_path: Path,
) -> None:
    _, settings, _, repo, resolver = _setup_env(tmp_path)
    # Default threshold must be >= 4 so a 2-item concurrent burst never freezes the queue
    assert int(settings.get("reliability", "circuit_breaker_threshold", 0)) >= 4

    settings.set("general", "max_concurrency", 1)
    settings.set("reliability", "automatic_retry", True)
    settings.set("reliability", "max_retries", 3)
    settings.set("reliability", "circuit_breaker", True)
    settings.set("reliability", "circuit_breaker_threshold", 2)
    settings.set("reliability", "pause_duration", 60)
    dup = DuplicateService(repo)

    now = [200.0]

    def _always_403(_job: DownloadJob, _w: _FakeWorker) -> WorkerOutcome:
        return WorkerOutcome(
            status=DownloadStatus.FAILED,
            error_category=ErrorCategory.TRANSIENT,
            error_message="HTTP 403 Forbidden",
        )

    engine = QueueEngine(
        repo,
        settings,
        resolver,
        dup,
        worker_factory=lambda: _FakeWorker(_always_403),
        clock=lambda: now[0],
    )
    try:
        retry_events: list[tuple[str, float]] = []
        engine.retry_scheduled.connect(lambda jid, _a, _m, rem: retry_events.append((jid, rem)))

        engine.enqueue_jobs([_make_job("cb1", "mcb1"), _make_job("cb2", "mcb2")])
        engine.start()
        qtbot.waitUntil(lambda: engine.circuit_breaker.is_paused(), timeout=3000)

        # Once circuit breaker trips for 60s, EVERY retrying job must sync to >= 55s (not 3s/12s!)
        latest_by_job: dict[str, float] = {}
        for jid, rem in retry_events:
            latest_by_job[jid] = rem
        assert latest_by_job.get("cb1", 0.0) >= 55.0
        assert latest_by_job.get("cb2", 0.0) >= 55.0
    finally:
        engine.shutdown()
