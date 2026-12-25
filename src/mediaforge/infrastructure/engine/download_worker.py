"""Single-job download worker with disk precheck, extension validation, and pause/cancel policy."""

from __future__ import annotations

import logging
import shutil
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from mediaforge.domain.models.enums import DownloadStatus, ErrorCategory
from mediaforge.domain.models.job import DownloadJob, DownloadProgress
from mediaforge.domain.naming.path_sanitizer import PathSanitizer
from mediaforge.domain.reliability.error_classifier import ErrorClassifier
from mediaforge.infrastructure.engine.command_builder import ResolvedBinaries, YtDlpCommandBuilder
from mediaforge.infrastructure.engine.progress_parser import (
    AlreadyDownloadedNotice,
    CompletedMediaMeta,
    DestinationNotice,
    ProgressParser,
    ThumbnailWrittenNotice,
)
from mediaforge.infrastructure.process.process_runner import ProcessHandle, ProcessRunner

logger = logging.getLogger("mediaforge.infrastructure.engine.download_worker")

MIN_FREE_DISK_BYTES = 50 * 1024 * 1024  # 50 MiB safety floor
_TEMP_SUFFIXES = (".part", ".ytdl", ".info.json")
_THUMBNAIL_SUFFIXES = (".webp", ".jpg", ".jpeg", ".png")


@dataclass(frozen=True, slots=True)
class WorkerOutcome:
    """Result returned by `DownloadWorker.execute()`."""

    status: DownloadStatus
    file_path: str = ""
    file_size: int = 0
    meta: CompletedMediaMeta | None = None
    error_category: ErrorCategory | None = None
    error_message: str = ""
    error_detail: str = ""
    retry_after_seconds: int | None = None


class DownloadWorker:
    """Executes one DownloadJob cleanly with Pause (keep .part) vs. Cancel (delete .part)."""

    def __init__(self, *, min_free_bytes: int = MIN_FREE_DISK_BYTES) -> None:
        self._min_free_bytes = min_free_bytes
        self._lock = threading.Lock()
        self._stop_mode: Literal["none", "pause", "cancel"] = "none"
        self._handle = ProcessHandle()

    @property
    def stop_mode(self) -> Literal["none", "pause", "cancel"]:
        with self._lock:
            return self._stop_mode

    def pause(self) -> None:
        """Pause download cleanly: kill process tree and KEEP `.part`/`.ytdl` for `--continue`."""
        with self._lock:
            if self._stop_mode == "none":
                self._stop_mode = "pause"
        self._handle.cancel()

    def cancel(self) -> None:
        """Cancel download cleanly: kill process tree and DELETE leftover partial artifacts."""
        with self._lock:
            self._stop_mode = "cancel"
        self._handle.cancel()

    def execute(
        self,
        job: DownloadJob,
        binaries: ResolvedBinaries,
        *,
        default_output_dir: Path,
        on_progress: Callable[[DownloadProgress], None] | None = None,
        on_status_phase: Callable[[DownloadStatus], None] | None = None,
    ) -> WorkerOutcome:
        """Run a single job end-to-end and return a deterministic `WorkerOutcome`."""
        args, out_dir = YtDlpCommandBuilder.build_download_command(
            job,
            binaries,
            default_output_dir=default_output_dir,
        )

        # Ensure output directory exists and is writable
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return WorkerOutcome(
                status=DownloadStatus.FAILED,
                error_category=ErrorCategory.PERMANENT,
                error_message="Output folder is inaccessible or read-only",
                error_detail=str(exc),
            )

        # Real disk-space precheck
        try:
            usage = shutil.disk_usage(out_dir)
            if usage.free < self._min_free_bytes:
                free_mb = usage.free / (1024 * 1024)
                return WorkerOutcome(
                    status=DownloadStatus.FAILED,
                    error_category=ErrorCategory.PERMANENT,
                    error_message="Insufficient disk space",
                    error_detail=f"Available free space in {out_dir}: {free_mb:.1f} MiB",
                )
        except OSError as exc:
            logger.warning("Could not query disk usage for %s: %s", out_dir, exc)

        logger.info("Starting job %s (%s) -> %s", job.job_id, job.title, out_dir)
        logger.debug("yt-dlp command: %s", args)

        completed_meta: CompletedMediaMeta | None = None
        skipped_path: str = ""
        tracked_destinations: set[Path] = set()
        tracked_thumbnails: set[Path] = set()
        error_lines: list[str] = []
        entered_postprocess = False

        safe_title = PathSanitizer.sanitize_component(job.title) if job.title else ""
        preexisting_thumbs: set[Path] = set()
        if safe_title and not job.config.save_thumbnail_separately:
            for ext in _THUMBNAIL_SUFFIXES:
                cand = out_dir / f"{safe_title}{ext}"
                if cand.is_file():
                    preexisting_thumbs.add(cand)

        def _handle_line(line: str) -> None:
            nonlocal completed_meta, skipped_path, entered_postprocess
            if "ERROR:" in line:
                error_lines.append(line)

            parsed = ProgressParser.parse_line(line)
            if parsed is None:
                return

            if isinstance(parsed, DownloadProgress):
                if parsed.phase.startswith("postprocess") and not entered_postprocess:
                    entered_postprocess = True
                    if on_status_phase is not None:
                        on_status_phase(DownloadStatus.POST_PROCESSING)
                if on_progress is not None:
                    on_progress(parsed)
            elif isinstance(parsed, CompletedMediaMeta):
                completed_meta = parsed
                if parsed.file_path:
                    tracked_destinations.add(Path(parsed.file_path))
            elif isinstance(parsed, AlreadyDownloadedNotice):
                skipped_path = parsed.file_path
            elif isinstance(parsed, DestinationNotice):
                tracked_destinations.add(Path(parsed.file_path))
            elif isinstance(parsed, ThumbnailWrittenNotice):
                tracked_thumbnails.add(Path(parsed.file_path))

        result = ProcessRunner.run_streaming(
            args,
            on_line=_handle_line,
            merge_stderr=True,
            handle=self._handle,
        )

        # Handle explicit pause/cancel cleanly — NEVER emit Failed
        mode = self.stop_mode
        if mode == "pause":
            logger.info("Job %s paused (preserving .part files for resume)", job.job_id)
            return WorkerOutcome(status=DownloadStatus.PAUSED)

        if mode == "cancel" or result.cancelled:
            self._cleanup_partial_artifacts(
                out_dir,
                tracked_destinations,
                job,
                tracked_thumbnails=tracked_thumbnails,
                preexisting_thumbs=preexisting_thumbs,
                clean_partial=True,
            )
            logger.info("Job %s cancelled and partial artifacts cleaned", job.job_id)
            return WorkerOutcome(status=DownloadStatus.CANCELLED)

        if result.returncode != 0:
            self._cleanup_partial_artifacts(
                out_dir,
                tracked_destinations,
                job,
                tracked_thumbnails=tracked_thumbnails,
                preexisting_thumbs=preexisting_thumbs,
                clean_partial=False,
            )
            raw_detail = "\n".join(error_lines or result.stdout_lines[-15:])
            classified = ErrorClassifier.classify(raw_detail, exit_code=result.returncode)
            logger.warning(
                "Job %s failed (exit=%d, category=%s): %s",
                job.job_id,
                result.returncode,
                classified.category.value,
                classified.short_reason,
            )
            return WorkerOutcome(
                status=DownloadStatus.FAILED,
                error_category=classified.category,
                error_message=classified.short_reason,
                error_detail=raw_detail,
                retry_after_seconds=classified.retry_after_seconds,
            )

        # Already downloaded / skipped
        if skipped_path and completed_meta is None:
            skip_file = Path(skipped_path)
            size = skip_file.stat().st_size if skip_file.exists() else 0
            return WorkerOutcome(
                status=DownloadStatus.SKIPPED,
                file_path=str(skip_file),
                file_size=size,
            )

        # Strict output verification (existence, non-zero size, extension match)
        final_path_str = completed_meta.file_path if completed_meta else skipped_path
        if not final_path_str:
            classified = ErrorClassifier.classify("Output verification failed: missing final path")
            return WorkerOutcome(
                status=DownloadStatus.FAILED,
                error_category=classified.category,
                error_message=classified.short_reason,
                error_detail="yt-dlp exited with code 0 but did not emit MF_META final path.",
            )

        final_file = Path(final_path_str)
        if not final_file.is_file():
            classified = ErrorClassifier.classify(
                f"Output verification failed: file not found at {final_file}"
            )
            return WorkerOutcome(
                status=DownloadStatus.FAILED,
                error_category=classified.category,
                error_message=classified.short_reason,
                error_detail=f"Expected output file missing: {final_file}",
            )

        file_size = final_file.stat().st_size
        if file_size <= 0:
            classified = ErrorClassifier.classify(f"Output file is 0 bytes: {final_file}")
            return WorkerOutcome(
                status=DownloadStatus.FAILED,
                error_category=classified.category,
                error_message=classified.short_reason,
                error_detail=f"Output file is 0 bytes: {final_file}",
            )

        expected_ext = job.config.expected_extension()
        actual_ext = final_file.suffix.lstrip(".").lower()
        if expected_ext and actual_ext != expected_ext:
            detail = (
                f"Output format mismatch for profile '{job.config.profile_name}': "
                f"expected '.{expected_ext}', got '.{actual_ext}' ({final_file.name})"
            )
            classified = ErrorClassifier.classify(detail)
            logger.error("Job %s %s", job.job_id, detail)
            return WorkerOutcome(
                status=DownloadStatus.FAILED,
                file_path=str(final_file),
                file_size=file_size,
                meta=completed_meta,
                error_category=classified.category,
                error_message=classified.short_reason,
                error_detail=detail,
            )

        status = DownloadStatus.SKIPPED if skipped_path else DownloadStatus.COMPLETED
        logger.info(
            "Job %s finished (%s): %s (%d bytes)", job.job_id, status.value, final_file, file_size
        )
        return WorkerOutcome(
            status=status,
            file_path=str(final_file),
            file_size=file_size,
            meta=completed_meta,
        )

    @staticmethod
    def _cleanup_partial_artifacts(
        out_dir: Path,
        tracked_destinations: set[Path],
        job: DownloadJob,
        *,
        tracked_thumbnails: set[Path] | None = None,
        preexisting_thumbs: set[Path] | None = None,
        clean_partial: bool = True,
    ) -> None:
        """Delete leftover partial files and orphan thumbnail sidecars safely."""
        candidates: set[Path] = set()
        preserved = preexisting_thumbs or set()

        if clean_partial:
            for dest in tracked_destinations:
                parent = dest.parent if dest.parent.exists() else out_dir
                stem = dest.stem
                name = dest.name
                for pattern in (
                    f"{name}.part*",
                    f"{name}.ytdl",
                    f"{stem}.*.part*",
                    f"{stem}.ytdl",
                    f"{stem}.tmp.*",
                    f"{stem}.info.json",
                ):
                    candidates.update(parent.glob(pattern))

            if job.media_id:
                for suffix in _TEMP_SUFFIXES:
                    candidates.update(out_dir.glob(f"*{job.media_id}*{suffix}*"))

        # Clean orphan thumbnail sidecars created by failed/cancelled runs
        if not job.config.save_thumbnail_separately:
            for thumb in tracked_thumbnails or set():
                if thumb.suffix.lower() in _THUMBNAIL_SUFFIXES and thumb not in preserved:
                    candidates.add(thumb)

            for dest in tracked_destinations:
                parent = dest.parent if dest.parent.exists() else out_dir
                for ext in _THUMBNAIL_SUFFIXES:
                    cand = parent / f"{dest.stem}{ext}"
                    if cand not in preserved:
                        candidates.add(cand)

            if job.title:
                safe_title = PathSanitizer.sanitize_component(job.title)
                for ext in _THUMBNAIL_SUFFIXES:
                    cand = out_dir / f"{safe_title}{ext}"
                    if cand not in preserved:
                        candidates.add(cand)

        for artifact in candidates:
            if artifact.is_file():
                try:
                    artifact.unlink()
                    logger.debug("Cleaned leftover artifact: %s", artifact)
                except OSError as exc:
                    logger.debug("Could not delete artifact %s: %s", artifact, exc)
