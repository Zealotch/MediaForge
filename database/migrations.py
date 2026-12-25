import sqlite3

def run_migrations(conn: sqlite3.Connection):
    """Run all necessary migrations based on the current user_version."""
    cursor = conn.cursor()
    
    # Get current version
    cursor.execute("PRAGMA user_version;")
    current_version = cursor.fetchone()[0]
    
    # Migration 1: Initial schema
    if current_version < 1:
        cursor.execute('''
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
        ''')
        
        # Create indexes for search performance
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_downloads_media_id ON downloads(media_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_downloads_source_url ON downloads(source_url)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_downloads_status ON downloads(status)")
        
        cursor.execute("PRAGMA user_version = 1;")
        
    # Migration 2: Add file_status
    if current_version < 2:
        cursor.execute("ALTER TABLE downloads ADD COLUMN file_status TEXT DEFAULT 'Unknown'")
        # Backfill: assume completed files are available for now, Library will verify
        cursor.execute("UPDATE downloads SET file_status = 'Available' WHERE status = 'Completed'")
        
        cursor.execute("PRAGMA user_version = 2;")
        
    # Migration 3: Add storage configurations
    if current_version < 3:
        cursor.execute("ALTER TABLE downloads ADD COLUMN storage_mode TEXT DEFAULT 'Single Folder'")
        cursor.execute("ALTER TABLE downloads ADD COLUMN root_folder TEXT DEFAULT ''")
        cursor.execute("ALTER TABLE downloads ADD COLUMN folder_template TEXT DEFAULT ''")
        cursor.execute("ALTER TABLE downloads ADD COLUMN filename_template TEXT DEFAULT ''")
        
        cursor.execute("PRAGMA user_version = 3;")
        
    conn.commit()
