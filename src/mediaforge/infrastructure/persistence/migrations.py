"""Transactional SQLite schema migrations (v1 -> v4) preserving legacy v3 databases."""

from __future__ import annotations

import logging
import sqlite3

logger = logging.getLogger("mediaforge.infrastructure.persistence.migrations")

SCHEMA_VERSION = 4


def _existing_columns(cursor: sqlite3.Cursor, table: str) -> set[str]:
    cursor.execute(f"PRAGMA table_info({table});")
    return {str(row[1]) for row in cursor.fetchall()}


def _add_column_if_missing(
    cursor: sqlite3.Cursor,
    existing: set[str],
    table: str,
    column: str,
    definition: str,
) -> None:
    if column not in existing:
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        existing.add(column)


def run_migrations(conn: sqlite3.Connection) -> int:
    """Apply all pending migrations atomically and return the resulting schema version."""
    cursor = conn.cursor()
    cursor.execute("PRAGMA user_version;")
    row = cursor.fetchone()
    current_version = int(row[0]) if row else 0

    if current_version > SCHEMA_VERSION:
        raise RuntimeError(
            f"Database schema version {current_version} is newer than supported {SCHEMA_VERSION}."
        )

    if current_version == SCHEMA_VERSION:
        return current_version

    logger.info("Running SQLite migrations from v%d to v%d", current_version, SCHEMA_VERSION)

    # Migration 1: Initial downloads table (matches legacy v1)
    if current_version < 1:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS downloads (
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
                updated_at TEXT
            )
            """
        )
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_downloads_media_id ON downloads(media_id)")
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_downloads_source_url ON downloads(source_url)"
        )
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_downloads_status ON downloads(status)")
        cursor.execute("PRAGMA user_version = 1;")
        current_version = 1

    cols = _existing_columns(cursor, "downloads")

    # Migration 2: File existence verification status (matches legacy v2)
    if current_version < 2:
        _add_column_if_missing(cursor, cols, "downloads", "file_status", "TEXT DEFAULT 'Unknown'")
        cursor.execute(
            "UPDATE downloads SET file_status = 'Available' "
            "WHERE status = 'Completed' AND (file_status IS NULL OR file_status = 'Unknown')"
        )
        cursor.execute("PRAGMA user_version = 2;")
        current_version = 2

    # Migration 3: Storage organization columns (matches legacy v3)
    if current_version < 3:
        _add_column_if_missing(
            cursor, cols, "downloads", "storage_mode", "TEXT DEFAULT 'Single Folder'"
        )
        _add_column_if_missing(cursor, cols, "downloads", "root_folder", "TEXT DEFAULT ''")
        _add_column_if_missing(cursor, cols, "downloads", "folder_template", "TEXT DEFAULT ''")
        _add_column_if_missing(cursor, cols, "downloads", "filename_template", "TEXT DEFAULT ''")
        cursor.execute("PRAGMA user_version = 3;")
        current_version = 3

    # Migration 4: v2 full job snapshot, reliability fields, queue ordering, and indexes
    if current_version < 4:
        _add_column_if_missing(
            cursor, cols, "downloads", "job_config_json", "TEXT NOT NULL DEFAULT '{}'"
        )
        _add_column_if_missing(
            cursor, cols, "downloads", "error_category", "TEXT NOT NULL DEFAULT ''"
        )
        _add_column_if_missing(
            cursor, cols, "downloads", "error_detail", "TEXT NOT NULL DEFAULT ''"
        )
        _add_column_if_missing(
            cursor, cols, "downloads", "total_attempts", "INTEGER NOT NULL DEFAULT 0"
        )
        _add_column_if_missing(cursor, cols, "downloads", "next_retry_at", "TEXT")
        _add_column_if_missing(
            cursor, cols, "downloads", "queue_position", "INTEGER NOT NULL DEFAULT 0"
        )

        # Backfill cumulative lifetime attempts from legacy attempt_count
        cursor.execute(
            "UPDATE downloads SET total_attempts = COALESCE(attempt_count, 0) "
            "WHERE total_attempts = 0 AND COALESCE(attempt_count, 0) > 0"
        )

        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_downloads_created_at ON downloads(created_at DESC)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_downloads_media_type ON downloads(media_type)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_downloads_file_status ON downloads(file_status)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_downloads_status_created "
            "ON downloads(status, created_at DESC)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_downloads_queue_order "
            "ON downloads(status, queue_position ASC, created_at ASC)"
        )

        cursor.execute("PRAGMA user_version = 4;")
        current_version = 4

    conn.commit()
    logger.info("SQLite schema ready at v%d", current_version)
    return current_version
