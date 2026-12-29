"""Thread-safe SQLite database manager with single WAL init, backup, and integrity checks."""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from mediaforge.infrastructure.persistence.migrations import run_migrations

logger = logging.getLogger("mediaforge.infrastructure.persistence.database")


class DatabaseManager:
    """Manages SQLite connections, serialized write transactions, migrations, and backups."""

    def __init__(self, db_path: Path, *, busy_timeout_ms: int = 5000) -> None:
        self._db_path = db_path
        self._busy_timeout_ms = busy_timeout_ms
        self._write_lock = threading.RLock()
        self._initialized = False

    @property
    def db_path(self) -> Path:
        return self._db_path

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self._db_path),
            timeout=max(5.0, self._busy_timeout_ms / 1000.0),
        )
        conn.row_factory = sqlite3.Row
        conn.execute(f"PRAGMA busy_timeout = {self._busy_timeout_ms};")
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA temp_store = MEMORY;")
        conn.execute("PRAGMA cache_size = -16000;")
        return conn

    def initialize(self) -> int:
        """Create DB if absent, configure WAL once, and execute pending schema migrations."""
        with self._write_lock:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = self._connect()
            try:
                conn.execute("PRAGMA journal_mode = WAL;")
                conn.execute("PRAGMA synchronous = NORMAL;")
                version = run_migrations(conn)
                self._initialized = True
                return version
            finally:
                conn.close()

    @contextmanager
    def read_connection(self) -> Iterator[sqlite3.Connection]:
        """Yield a read-ready SQLite connection (does not re-run journal_mode WAL)."""
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def write_transaction(self) -> Iterator[sqlite3.Connection]:
        """Serialize write transactions across threads with automatic commit/rollback."""
        with self._write_lock:
            conn = self._connect()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def backup_to(self, dest_path: Path) -> None:
        """Create a consistent online backup using SQLite's native backup API (WAL-safe)."""
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with self._write_lock:
            src = self._connect()
            dst = sqlite3.connect(str(dest_path))
            try:
                src.backup(dst)
                dst.commit()
                logger.info("Database backed up cleanly to %s", dest_path)
            finally:
                dst.close()
                src.close()

    def integrity_check(self) -> tuple[bool, str]:
        """Run `PRAGMA quick_check` and return `(is_healthy, message)`."""
        with self.read_connection() as conn:
            cursor = conn.execute("PRAGMA quick_check;")
            rows = [str(r[0]) for r in cursor.fetchall()]
            summary = "; ".join(rows) if rows else "empty"
            is_ok = len(rows) == 1 and rows[0].lower() == "ok"
            return is_ok, summary

    def optimize(self) -> None:
        """Run `PRAGMA optimize` cleanly on shutdown to keep query planner stats fresh."""
        if not self._initialized or not self._db_path.exists():
            return
        try:
            with self.write_transaction() as conn:
                conn.execute("PRAGMA optimize;")
        except sqlite3.Error as exc:
            logger.debug("Skipping SQLite PRAGMA optimize: %s", exc)
