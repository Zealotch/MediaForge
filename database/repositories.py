from typing import List, Optional
from datetime import datetime
import sqlite3
from database.models import DownloadRecord
from database.db import get_db_connection

class DownloadRepository:
    """Repository for managing DownloadRecord persistence."""
    
    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> DownloadRecord:
        d = dict(row)
        return DownloadRecord(**d)

    def add_download(self, record: DownloadRecord) -> None:
        """Insert a new download record."""
        record.created_at = datetime.now().isoformat()
        record.updated_at = record.created_at
        
        query = '''
        INSERT INTO downloads (
            id, media_id, source_url, title, uploader, channel, artist, album,
            playlist_id, playlist_title, playlist_index, media_type, format_id,
            audio_format, profile_name, file_path, file_size, duration, status,
            file_status, error_message, attempt_count, created_at, started_at, completed_at, updated_at,
            storage_mode, root_folder, folder_template, filename_template
        ) VALUES (
            :id, :media_id, :source_url, :title, :uploader, :channel, :artist, :album,
            :playlist_id, :playlist_title, :playlist_index, :media_type, :format_id,
            :audio_format, :profile_name, :file_path, :file_size, :duration, :status,
            :file_status, :error_message, :attempt_count, :created_at, :started_at, :completed_at, :updated_at,
            :storage_mode, :root_folder, :folder_template, :filename_template
        )
        '''
        with get_db_connection() as conn:
            conn.execute(query, record.__dict__)
            conn.commit()

    def update_download(self, record: DownloadRecord) -> None:
        """Update an existing download record entirely."""
        record.updated_at = datetime.now().isoformat()
        query = '''
        UPDATE downloads SET
            media_id = :media_id, source_url = :source_url, title = :title, 
            uploader = :uploader, channel = :channel, artist = :artist, album = :album,
            playlist_id = :playlist_id, playlist_title = :playlist_title, 
            playlist_index = :playlist_index, media_type = :media_type, 
            format_id = :format_id, audio_format = :audio_format, profile_name = :profile_name,
            file_path = :file_path, file_size = :file_size, duration = :duration,
            status = :status, file_status = :file_status, error_message = :error_message, attempt_count = :attempt_count,
            started_at = :started_at, completed_at = :completed_at, updated_at = :updated_at,
            storage_mode = :storage_mode, root_folder = :root_folder, 
            folder_template = :folder_template, filename_template = :filename_template
        WHERE id = :id
        '''
        with get_db_connection() as conn:
            conn.execute(query, record.__dict__)
            conn.commit()

    def update_status(self, queue_id: str, status: str, **kwargs) -> None:
        """Update just the status and optionally other fields (like file_path, error_message)."""
        updated_at = datetime.now().isoformat()
        
        # Build dynamic query
        fields = ["status = :status", "updated_at = :updated_at"]
        params = {"id": queue_id, "status": status, "updated_at": updated_at}
        
        if status == "Downloading" and "started_at" not in kwargs:
            # Only set started_at if not explicitly provided
            fields.append("started_at = :started_at")
            params["started_at"] = updated_at
            
        if status == "Completed" and "completed_at" not in kwargs:
            fields.append("completed_at = :completed_at")
            params["completed_at"] = updated_at
            
        for k, v in kwargs.items():
            fields.append(f"{k} = :{k}")
            params[k] = v
            
        query = f"UPDATE downloads SET {', '.join(fields)} WHERE id = :id"
        
        with get_db_connection() as conn:
            conn.execute(query, params)
            conn.commit()

    def get_download(self, queue_id: str) -> Optional[DownloadRecord]:
        with get_db_connection() as conn:
            cursor = conn.execute("SELECT * FROM downloads WHERE id = ?", (queue_id,))
            row = cursor.fetchone()
            if row:
                return self._row_to_model(row)
        return None

    def search_downloads(self, query: str = "", filter_status: str = "All", 
                         exclude_statuses: Optional[List[str]] = None,
                         sort_by: str = "Recently Added",
                         limit: int = 100, offset: int = 0) -> List[DownloadRecord]:
        """Search and filter downloads."""
        sql = "SELECT * FROM downloads WHERE 1=1"
        params = []
        
        if filter_status and filter_status != "All":
            sql += " AND status = ?"
            params.append(filter_status)
            
        if exclude_statuses:
            placeholders = ','.join('?' * len(exclude_statuses))
            sql += f" AND status NOT IN ({placeholders})"
            params.extend(exclude_statuses)
            
        if query:
            # Case insensitive search on multiple fields
            query = f"%{query}%"
            sql += """ AND (
                title LIKE ? OR 
                artist LIKE ? OR 
                album LIKE ? OR 
                uploader LIKE ? OR 
                channel LIKE ? OR 
                source_url LIKE ? OR 
                playlist_title LIKE ?
            )"""
            params.extend([query] * 7)
            
        if sort_by == "Recently Added":
            sql += " ORDER BY datetime(created_at) DESC"
        elif sort_by == "Title A-Z":
            sql += " ORDER BY title ASC"
        elif sort_by == "Title Z-A":
            sql += " ORDER BY title DESC"
        elif sort_by == "Artist A-Z":
            sql += " ORDER BY artist ASC"
        elif sort_by == "Album A-Z":
            sql += " ORDER BY album ASC"
        elif sort_by == "Largest":
            sql += " ORDER BY file_size DESC"
        elif sort_by == "Smallest":
            sql += " ORDER BY file_size ASC"
        else:
            sql += " ORDER BY datetime(created_at) DESC"
            
        sql += " LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        
        results = []
        with get_db_connection() as conn:
            for row in conn.execute(sql, params):
                results.append(self._row_to_model(row))
                
        return results

    def find_by_media_ids(self, media_ids: list[str]) -> dict[str, list[DownloadRecord]]:
        """Returns a dict mapping media_id to all matching DownloadRecords (newest first)."""
        if not media_ids:
            return {}
            
        # SQLite has a limit on the number of host parameters (typically 999 or 32766 depending on version)
        # We will batch them in chunks of 500 to be safe
        result = {}
        chunk_size = 500
        for i in range(0, len(media_ids), chunk_size):
            chunk = media_ids[i:i + chunk_size]
            placeholders = ','.join('?' * len(chunk))
            sql = f"SELECT * FROM downloads WHERE media_id IN ({placeholders}) ORDER BY created_at DESC"
            with get_db_connection() as conn:
                cursor = conn.execute(sql, chunk)
                for row in cursor.fetchall():
                    record = self._row_to_model(row)
                    if record.media_id not in result:
                        result[record.media_id] = []
                    result[record.media_id].append(record)
        return result

    def delete_history(self, queue_id: str) -> None:
        """Remove a record from the database (does not delete the physical file)."""
        with get_db_connection() as conn:
            conn.execute("DELETE FROM downloads WHERE id = ?", (queue_id,))
            conn.commit()
            
    def clear_history(self) -> None:
        """Remove all history records except active queue items."""
        with get_db_connection() as conn:
            conn.execute("DELETE FROM downloads WHERE status NOT IN ('Waiting', 'Downloading', 'Processing')")
            conn.commit()
            
    def find_completed_by_identity(self, media_id: str, source_url: str) -> Optional[DownloadRecord]:
        """Check for completed duplicates based on media_id or source_url."""
        sql = "SELECT * FROM downloads WHERE status = 'Completed' AND ("
        params = []
        
        conditions = []
        if media_id:
            conditions.append("media_id = ?")
            params.append(media_id)
        if source_url:
            conditions.append("source_url = ?")
            params.append(source_url)
            
        if not conditions:
            return None
            
        sql += " OR ".join(conditions) + ") ORDER BY datetime(completed_at) DESC LIMIT 1"
        
        with get_db_connection() as conn:
            cursor = conn.execute(sql, params)
            row = cursor.fetchone()
            if row:
                return self._row_to_model(row)
        return None
