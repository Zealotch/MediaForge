"""SQLite repository for DownloadJob persistence with allowlisted updates and batch inserts."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from mediaforge.domain.models.enums import (
    DownloadStatus,
    ErrorCategory,
    FileStatus,
    MediaType,
    StorageMode,
)
from mediaforge.domain.models.job import DownloadJob, JobConfig
from mediaforge.infrastructure.persistence.database import DatabaseManager

logger = logging.getLogger("mediaforge.infrastructure.persistence.repository")

_ALLOWED_UPDATE_COLUMNS: frozenset[str] = frozenset(
    {
        "title",
        "uploader",
        "channel",
        "artist",
        "album",
        "playlist_id",
        "playlist_title",
        "playlist_index",
        "media_type",
        "format_id",
        "audio_format",
        "profile_name",
        "file_path",
        "file_size",
        "duration",
        "status",
        "file_status",
        "error_category",
        "error_message",
        "error_detail",
        "attempt_count",
        "total_attempts",
        "next_retry_at",
        "queue_position",
        "started_at",
        "completed_at",
        "updated_at",
        "storage_mode",
        "root_folder",
        "folder_template",
        "filename_template",
        "job_config_json",
    }
)

_SORT_CLAUSES: dict[str, str] = {
    "recent": "datetime(created_at) DESC",
    "Recently Added": "datetime(created_at) DESC",
    "Newest": "datetime(created_at) DESC",
    "oldest": "datetime(created_at) ASC",
    "Oldest": "datetime(created_at) ASC",
    "title_asc": "title COLLATE NOCASE ASC",
    "Title": "title COLLATE NOCASE ASC",
    "Title A-Z": "title COLLATE NOCASE ASC",
    "Size": "COALESCE(file_size, 0) DESC",
    "title_desc": "title COLLATE NOCASE DESC",
    "Title Z-A": "title COLLATE NOCASE DESC",
    "artist_asc": "artist COLLATE NOCASE ASC, uploader COLLATE NOCASE ASC",
    "Artist A-Z": "artist COLLATE NOCASE ASC, uploader COLLATE NOCASE ASC",
    "album_asc": "album COLLATE NOCASE ASC",
    "Album A-Z": "album COLLATE NOCASE ASC",
    "largest": "COALESCE(file_size, 0) DESC",
    "Largest": "COALESCE(file_size, 0) DESC",
    "smallest": "COALESCE(file_size, 0) ASC",
    "Smallest": "COALESCE(file_size, 0) ASC",
}

_ACTIVE_DB_STATUSES: tuple[str, ...] = (
    DownloadStatus.QUEUED.value,
    DownloadStatus.DOWNLOADING.value,
    DownloadStatus.POST_PROCESSING.value,
    DownloadStatus.RETRYING.value,
    DownloadStatus.PAUSED.value,
    "Waiting",
    "Processing",
)

_INTERRUPTED_DB_STATUSES: tuple[str, ...] = (
    DownloadStatus.DOWNLOADING.value,
    DownloadStatus.POST_PROCESSING.value,
    DownloadStatus.RETRYING.value,
    "Processing",
)

_INSERT_SQL = """
INSERT INTO downloads (
    id, media_id, source_url, title, uploader, channel, artist, album,
    playlist_id, playlist_title, playlist_index, media_type, format_id,
    audio_format, profile_name, file_path, file_size, duration, status,
    file_status, error_category, error_message, error_detail,
    attempt_count, total_attempts, next_retry_at, queue_position,
    created_at, started_at, completed_at, updated_at,
    storage_mode, root_folder, folder_template, filename_template,
    job_config_json
) VALUES (
    :id, :media_id, :source_url, :title, :uploader, :channel, :artist, :album,
    :playlist_id, :playlist_title, :playlist_index, :media_type, :format_id,
    :audio_format, :profile_name, :file_path, :file_size, :duration, :status,
    :file_status, :error_category, :error_message, :error_detail,
    :attempt_count, :total_attempts, :next_retry_at, :queue_position,
    :created_at, :started_at, :completed_at, :updated_at,
    :storage_mode, :root_folder, :folder_template, :filename_template,
    :job_config_json
)
"""


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class DownloadRepository:
    """Data-access repository for the `downloads` SQLite table (schema v4)."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> DownloadJob:
        d = dict(row)
        raw_cfg = d.get("job_config_json") or ""
        if raw_cfg and raw_cfg != "{}":
            cfg = JobConfig.from_json(raw_cfg)
        else:
            # Backward-compatible hydration for rows migrated from v3
            cfg = JobConfig(
                profile_name=str(d.get("profile_name") or "Custom"),
                media_type=MediaType.from_raw(str(d.get("media_type") or "Audio")),
                format_selector=str(d.get("format_id") or ""),
                audio_format=str(d.get("audio_format") or ""),
                storage_mode=StorageMode.from_raw(str(d.get("storage_mode") or "Single Folder")),
                output_dir=str(d.get("root_folder") or ""),
                folder_template=str(d.get("folder_template") or ""),
                filename_template=str(d.get("filename_template") or ""),
            )

        err_cat_raw = str(d.get("error_category") or "").strip()
        err_cat = ErrorCategory.from_raw(err_cat_raw) if err_cat_raw else None

        return DownloadJob(
            job_id=str(d["id"]),
            media_id=str(d.get("media_id") or ""),
            source_url=str(d.get("source_url") or ""),
            title=str(d.get("title") or ""),
            config=cfg,
            uploader=str(d.get("uploader") or ""),
            channel=str(d.get("channel") or ""),
            artist=str(d.get("artist") or ""),
            album=str(d.get("album") or ""),
            playlist_id=str(d.get("playlist_id") or ""),
            playlist_title=str(d.get("playlist_title") or ""),
            playlist_index=int(d.get("playlist_index") or 0),
            duration=int(d.get("duration") or 0),
            status=DownloadStatus.from_raw(str(d.get("status") or "Queued")),
            file_path=str(d.get("file_path") or ""),
            file_size=int(d.get("file_size") or 0),
            file_status=FileStatus.from_raw(str(d.get("file_status") or "Unknown")),
            error_category=err_cat,
            error_message=str(d.get("error_message") or ""),
            error_detail=str(d.get("error_detail") or ""),
            attempt_count=int(d.get("attempt_count") or 0),
            total_attempts=int(d.get("total_attempts") or 0),
            next_retry_at=d.get("next_retry_at"),
            queue_position=int(d.get("queue_position") or 0),
            created_at=str(d.get("created_at") or ""),
            started_at=d.get("started_at"),
            completed_at=d.get("completed_at"),
            updated_at=str(d.get("updated_at") or ""),
        )

    @staticmethod
    def _job_to_params(job: DownloadJob) -> dict[str, Any]:
        return {
            "id": job.job_id,
            "media_id": job.media_id,
            "source_url": job.source_url,
            "title": job.title,
            "uploader": job.uploader,
            "channel": job.channel,
            "artist": job.artist,
            "album": job.album,
            "playlist_id": job.playlist_id,
            "playlist_title": job.playlist_title,
            "playlist_index": job.playlist_index,
            "media_type": job.config.media_type.value,
            "format_id": job.config.format_selector,
            "audio_format": job.config.audio_format,
            "profile_name": job.config.profile_name,
            "file_path": job.file_path,
            "file_size": job.file_size,
            "duration": job.duration,
            "status": job.status.value,
            "file_status": job.file_status.value,
            "error_category": job.error_category.value if job.error_category else "",
            "error_message": job.error_message,
            "error_detail": job.error_detail,
            "attempt_count": job.attempt_count,
            "total_attempts": job.total_attempts,
            "next_retry_at": job.next_retry_at,
            "queue_position": job.queue_position,
            "created_at": job.created_at,
            "started_at": job.started_at,
            "completed_at": job.completed_at,
            "updated_at": job.updated_at,
            "storage_mode": job.config.storage_mode.value,
            "root_folder": job.config.output_dir,
            "folder_template": job.config.folder_template,
            "filename_template": job.config.filename_template,
            "job_config_json": job.config.to_json(),
        }

    def add(self, job: DownloadJob) -> None:
        """Insert a single DownloadJob."""
        self.add_many([job])

    def add_many(self, jobs: Sequence[DownloadJob]) -> int:
        """Insert multiple DownloadJobs atomically in a single transaction."""
        if not jobs:
            return 0
        now = _now_iso()
        with self._db.write_transaction() as conn:
            row = conn.execute("SELECT COALESCE(MAX(queue_position), 0) FROM downloads").fetchone()
            next_pos = int(row[0]) + 1 if row else 1

            params_list: list[dict[str, Any]] = []
            for job in jobs:
                if not job.created_at:
                    job.created_at = now
                job.updated_at = now
                if job.queue_position <= 0:
                    job.queue_position = next_pos
                    next_pos += 1
                params_list.append(self._job_to_params(job))

            conn.executemany(_INSERT_SQL, params_list)
            return len(params_list)

    def get(self, job_id: str) -> DownloadJob | None:
        with self._db.read_connection() as conn:
            row = conn.execute("SELECT * FROM downloads WHERE id = ?", (job_id,)).fetchone()
            return self._row_to_job(row) if row is not None else None

    def update_status(
        self,
        job_id: str,
        status: DownloadStatus,
        **fields: Any,
    ) -> None:
        """Update job status and optional allowlisted fields atomically."""
        now = _now_iso()
        normalized: dict[str, Any] = {
            "status": status.value,
            "updated_at": now,
        }
        if status == DownloadStatus.DOWNLOADING and "started_at" not in fields:
            normalized["started_at"] = now
        if status == DownloadStatus.COMPLETED and "completed_at" not in fields:
            normalized["completed_at"] = now

        for key, value in fields.items():
            if key not in _ALLOWED_UPDATE_COLUMNS:
                raise ValueError(f"Disallowed update column: '{key}'")
            if isinstance(
                value, (DownloadStatus, ErrorCategory, FileStatus, MediaType, StorageMode)
            ):
                normalized[key] = value.value
            else:
                normalized[key] = value

        self._execute_allowlisted_update(job_id, normalized)

    def update_fields(self, job_id: str, **fields: Any) -> None:
        """Update allowlisted columns without altering status."""
        if not fields:
            return
        normalized: dict[str, Any] = {"updated_at": _now_iso()}
        for key, value in fields.items():
            if key not in _ALLOWED_UPDATE_COLUMNS:
                raise ValueError(f"Disallowed update column: '{key}'")
            if isinstance(
                value, (DownloadStatus, ErrorCategory, FileStatus, MediaType, StorageMode)
            ):
                normalized[key] = value.value
            else:
                normalized[key] = value
        self._execute_allowlisted_update(job_id, normalized)

    def _execute_allowlisted_update(self, job_id: str, values: dict[str, Any]) -> None:
        set_clauses = [f"{col} = :{col}" for col in values]
        params = dict(values)
        params["id"] = job_id
        sql = f"UPDATE downloads SET {', '.join(set_clauses)} WHERE id = :id"
        with self._db.write_transaction() as conn:
            conn.execute(sql, params)

    def recover_interrupted_jobs(self) -> int:
        """Recover orphaned Downloading/PostProcessing/Retrying rows back to Queued on boot."""
        now = _now_iso()
        interrupted_placeholders = ",".join("?" for _ in _INTERRUPTED_DB_STATUSES)
        with self._db.write_transaction() as conn:
            # Normalize legacy 'Waiting' rows to 'Queued'
            conn.execute(
                "UPDATE downloads SET status = ?, updated_at = ? WHERE status = 'Waiting'",
                (DownloadStatus.QUEUED.value, now),
            )
            cursor = conn.execute(
                f"UPDATE downloads "
                f"SET status = ?, next_retry_at = NULL, "
                f"error_message = 'Recovered after unexpected shutdown', updated_at = ? "
                f"WHERE status IN ({interrupted_placeholders})",
                (DownloadStatus.QUEUED.value, now, *_INTERRUPTED_DB_STATUSES),
            )
            recovered = cursor.rowcount if cursor.rowcount > 0 else 0
            if recovered:
                logger.info("Recovered %d interrupted jobs back to Queued", recovered)
            return recovered

    def list_queue(self) -> list[DownloadJob]:
        """Return active queue jobs in deterministic `(queue_position, created_at)` order."""
        placeholders = ",".join("?" for _ in _ACTIVE_DB_STATUSES)
        sql = (
            f"SELECT * FROM downloads WHERE status IN ({placeholders}) "
            f"ORDER BY queue_position ASC, created_at ASC"
        )
        with self._db.read_connection() as conn:
            rows = conn.execute(sql, _ACTIVE_DB_STATUSES).fetchall()
            return [self._row_to_job(r) for r in rows]

    def reorder_queue(self, ordered_job_ids: Sequence[str]) -> None:
        """Persist new deterministic queue ordering in a single transaction."""
        now = _now_iso()
        with self._db.write_transaction() as conn:
            conn.executemany(
                "UPDATE downloads SET queue_position = ?, updated_at = ? WHERE id = ?",
                [(idx + 1, now, job_id) for idx, job_id in enumerate(ordered_job_ids)],
            )

    def list_history(
        self,
        *,
        query: str = "",
        status: DownloadStatus | None = None,
        sort_by: str = "recent",
        limit: int = 100,
        offset: int = 0,
    ) -> list[DownloadJob]:
        """Query terminal/historical records with search, filter, sort, and pagination."""
        active_placeholders = ",".join("?" for _ in _ACTIVE_DB_STATUSES)
        sql = f"SELECT * FROM downloads WHERE status NOT IN ({active_placeholders})"
        params: list[Any] = list(_ACTIVE_DB_STATUSES)

        if status is not None:
            sql += " AND status = ?"
            params.append(status.value)

        if query.strip():
            like = f"%{query.strip()}%"
            sql += (
                " AND (title LIKE ? OR artist LIKE ? OR album LIKE ? OR uploader LIKE ? "
                "OR channel LIKE ? OR source_url LIKE ? OR playlist_title LIKE ?)"
            )
            params.extend([like] * 7)

        order_clause = _SORT_CLAUSES.get(sort_by, _SORT_CLAUSES["recent"])
        sql += f" ORDER BY {order_clause} LIMIT ? OFFSET ?"
        params.extend([max(1, limit), max(0, offset)])

        with self._db.read_connection() as conn:
            return [self._row_to_job(r) for r in conn.execute(sql, params).fetchall()]

    def list_library(
        self,
        *,
        query: str = "",
        media_type: MediaType | None = None,
        format_filter: str | None = None,
        sort_by: str = "recent",
        limit: int = 100,
        offset: int = 0,
    ) -> list[DownloadJob]:
        """Query completed local library records with optional type/format filtering."""
        sql = "SELECT * FROM downloads WHERE status = ?"
        params: list[Any] = [DownloadStatus.COMPLETED.value]

        if media_type is not None:
            sql += " AND media_type = ?"
            params.append(media_type.value)

        if format_filter and format_filter.lower() != "all":
            ext = format_filter.strip().lower().lstrip(".")
            sql += " AND (LOWER(audio_format) = ? OR LOWER(file_path) LIKE ?)"
            params.extend([ext, f"%.{ext}"])

        if query.strip():
            like = f"%{query.strip()}%"
            sql += (
                " AND (title LIKE ? OR artist LIKE ? OR album LIKE ? "
                "OR uploader LIKE ? OR channel LIKE ? OR playlist_title LIKE ?)"
            )
            params.extend([like] * 6)

        order_clause = _SORT_CLAUSES.get(sort_by, _SORT_CLAUSES["recent"])
        sql += f" ORDER BY {order_clause} LIMIT ? OFFSET ?"
        params.extend([max(1, limit), max(0, offset)])

        with self._db.read_connection() as conn:
            return [self._row_to_job(r) for r in conn.execute(sql, params).fetchall()]

    def find_by_media_ids(self, media_ids: Sequence[str]) -> dict[str, list[DownloadJob]]:
        """Lookup matching records for a batch of media IDs (chunked for SQLite param limits)."""
        unique_ids = [mid for mid in dict.fromkeys(media_ids) if mid]
        if not unique_ids:
            return {}

        result: dict[str, list[DownloadJob]] = {}
        chunk_size = 500
        with self._db.read_connection() as conn:
            for idx in range(0, len(unique_ids), chunk_size):
                chunk = unique_ids[idx : idx + chunk_size]
                placeholders = ",".join("?" for _ in chunk)
                sql = (
                    f"SELECT * FROM downloads WHERE media_id IN ({placeholders}) "
                    f"ORDER BY datetime(created_at) DESC"
                )
                for row in conn.execute(sql, chunk).fetchall():
                    job = self._row_to_job(row)
                    result.setdefault(job.media_id, []).append(job)
        return result

    def delete(self, job_id: str) -> bool:
        with self._db.write_transaction() as conn:
            cur = conn.execute("DELETE FROM downloads WHERE id = ?", (job_id,))
            return cur.rowcount > 0

    def delete_many(self, job_ids: Sequence[str]) -> int:
        ids = [jid for jid in job_ids if jid]
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        with self._db.write_transaction() as conn:
            cur = conn.execute(f"DELETE FROM downloads WHERE id IN ({placeholders})", ids)
            return cur.rowcount

    def clear_history(self) -> int:
        """Delete all terminal history rows while keeping active queue items intact."""
        placeholders = ",".join("?" for _ in _ACTIVE_DB_STATUSES)
        with self._db.write_transaction() as conn:
            cur = conn.execute(
                f"DELETE FROM downloads WHERE status NOT IN ({placeholders})",
                _ACTIVE_DB_STATUSES,
            )
            return cur.rowcount
