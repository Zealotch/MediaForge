import sqlite3
import os
from contextlib import contextmanager
from utils.paths import get_data_dir
from database.migrations import run_migrations

def get_db_path() -> str:
    """Returns the path to the app.db file, creating the data directory if needed."""
    data_dir = get_data_dir()
    return str(data_dir / "app.db")

@contextmanager
def get_db_connection():
    """Context manager for thread-safe SQLite connections."""
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row # Allows dict-like access
    
    # Optional: Enable WAL mode for better concurrency performance
    conn.execute("PRAGMA journal_mode=WAL")
    
    try:
        yield conn
    finally:
        conn.close()

def init_db():
    """Initialize the database and run migrations."""
    with get_db_connection() as conn:
        run_migrations(conn)
