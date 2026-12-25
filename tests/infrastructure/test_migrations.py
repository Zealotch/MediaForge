"""Integration tests for SQLite migrations v1 -> v4 and real v3 DB compatibility."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from mediaforge.infrastructure.persistence import (
    SCHEMA_VERSION,
    DatabaseManager,
    DownloadRepository,
)


def _create_legacy_v3_db(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE downloads (
            id TEXT PRIMARY KEY,
            media_id TEXT,
            source_url TEXT,
            title TEXT,
            uploader TEXT,
            channel TEXT,
            artist TEXT,
            album TEXT,
            playlist_id TEXT,
            playlist_title TEXT,
            playlist_index INTEGER,
            media_type TEXT,
            format_id TEXT,
            audio_format TEXT,
            profile_name TEXT,
            file_path TEXT,
            file_size INTEGER,
            duration INTEGER,
            status TEXT,
            error_message TEXT,
            attempt_count INTEGER,
            created_at TEXT,
            started_at TEXT,
            completed_at TEXT,
            updated_at TEXT,
            file_status TEXT DEFAULT 'Unknown',
            storage_mode TEXT DEFAULT 'Single Folder',
            root_folder TEXT DEFAULT '',
            folder_template TEXT DEFAULT '',
            filename_template TEXT DEFAULT ''
        );
        CREATE INDEX idx_downloads_media_id ON downloads(media_id);
        CREATE INDEX idx_downloads_source_url ON downloads(source_url);
        CREATE INDEX idx_downloads_status ON downloads(status);
        INSERT INTO downloads (
            id, media_id, source_url, title, media_type, format_id, audio_format,
            profile_name, file_path, file_size, duration, status, error_message,
            attempt_count, created_at, updated_at, file_status
        ) VALUES (
            'legacy-1', 'vid123', 'https://youtube.com/watch?v=vid123', 'Legacy Track',
            'Audio', 'bestaudio[ext=m4a]', 'm4a', 'Music M4A', 'D:/Track.m4a',
            123456, 210, 'Completed', '', 2, '2026-08-13T10:00:00', '2026-08-13T10:01:00',
            'Available'
        );
        PRAGMA user_version = 3;
        """
    )
    conn.commit()
    conn.close()


@pytest.mark.integration
def test_fresh_database_initializes_to_v4(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "fresh.db")
    version = db.initialize()
    assert version == SCHEMA_VERSION == 4

    with db.read_connection() as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(downloads)").fetchall()}
        indexes = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='downloads'"
            ).fetchall()
        }
        journal = conn.execute("PRAGMA journal_mode").fetchone()[0]

    assert journal.lower() == "wal"
    for expected_col in (
        "job_config_json",
        "error_category",
        "error_detail",
        "total_attempts",
        "next_retry_at",
        "queue_position",
    ):
        assert expected_col in cols

    for expected_idx in (
        "idx_downloads_created_at",
        "idx_downloads_media_type",
        "idx_downloads_file_status",
        "idx_downloads_status_created",
        "idx_downloads_queue_order",
    ):
        assert expected_idx in indexes


@pytest.mark.integration
def test_v3_migrates_to_v4_preserving_rows_and_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "v3.db"
    _create_legacy_v3_db(db_path)

    db = DatabaseManager(db_path)
    assert db.initialize() == 4
    # Second run is strictly idempotent
    assert db.initialize() == 4

    repo = DownloadRepository(db)
    job = repo.get("legacy-1")
    assert job is not None
    assert job.title == "Legacy Track"
    assert job.attempt_count == 2
    assert job.total_attempts == 2
    assert job.config.audio_format == "m4a"
    assert job.config.profile_name == "Music M4A"
    ok, msg = db.integrity_check()
    assert ok is True
    assert msg == "ok"


@pytest.mark.integration
def test_real_v3_app_db_copy_migrates_losslessly(tmp_path: Path) -> None:
    real_db = Path(__file__).resolve().parents[2] / "data" / "app.db"
    if not real_db.exists():
        pytest.skip("No local data/app.db fixture present")

    # Copy to temp dir — NEVER mutate real data/app.db
    copy_db = tmp_path / "app_copy.db"
    shutil.copy2(real_db, copy_db)

    src_conn = sqlite3.connect(str(copy_db))
    original_count = src_conn.execute("SELECT COUNT(*) FROM downloads").fetchone()[0]
    src_conn.close()

    db = DatabaseManager(copy_db)
    assert db.initialize() == 4

    with db.read_connection() as conn:
        migrated_count = conn.execute("SELECT COUNT(*) FROM downloads").fetchone()[0]
    assert migrated_count == original_count

    ok, msg = db.integrity_check()
    assert ok is True
    assert msg == "ok"
