import os
from typing import List, Dict, Set
from core.precheck import PrecheckState, PrecheckResult
from core.playlist_item import PlaylistItem
from database.repositories import DownloadRepository

class DuplicateService:
    def __init__(self, repository: DownloadRepository):
        self.repository = repository

    def bulk_precheck(self, items: List[PlaylistItem], active_queue_media_ids: Set[str]) -> Dict[str, PrecheckResult]:
        """
        Evaluate precheck states for a batch of items.
        Returns a mapping of media_id -> PrecheckResult.
        """
        media_ids = [item.id for item in items if item.id]
        history_records = self.repository.find_by_media_ids(media_ids)
        
        results = {}
        for item in items:
            media_id = item.id
            if not media_id:
                continue
                
            # Rule 1: Currently in active queue (Waiting, Downloading, Processing)
            if media_id in active_queue_media_ids:
                results[media_id] = PrecheckResult(
                    state=PrecheckState.ALREADY_IN_QUEUE,
                    media_id=media_id,
                    message="Already in queue"
                )
                continue
                
            # History checks
            records = history_records.get(media_id, [])
            if not records:
                results[media_id] = PrecheckResult(
                    state=PrecheckState.NEW,
                    media_id=media_id,
                    message="Ready"
                )
                continue
                
            # Evaluate history records (newest first)
            # Find the most significant state
            # Priority: Completed (Available), Completed (Missing), Failed, Cancelled, Skipped
            most_significant = None
            
            for record in records:
                if record.status == "Completed":
                    # Lazy evaluation of file existence
                    file_exists = bool(record.file_path and os.path.exists(record.file_path))
                    
                    if file_exists:
                        # Highest priority, immediately return
                        most_significant = PrecheckResult(
                            state=PrecheckState.ALREADY_DOWNLOADED,
                            media_id=media_id,
                            message="Already downloaded",
                            file_path=record.file_path,
                            history_id=record.id
                        )
                        # We can optionally update file_status to Available if it was Missing
                        if record.file_status != "Available":
                            self.repository.update_status(record.id, "Completed", file_status="Available")
                        break
                    else:
                        most_significant = PrecheckResult(
                            state=PrecheckState.FILE_MISSING,
                            media_id=media_id,
                            message="Previously Downloaded / File Missing",
                            history_id=record.id
                        )
                        if record.file_status != "Missing":
                            self.repository.update_status(record.id, "Completed", file_status="Missing")
                        break # Still highest priority outcome
                        
                elif record.status == "Failed" and not most_significant:
                    most_significant = PrecheckResult(
                        state=PrecheckState.FAILED_PREVIOUSLY,
                        media_id=media_id,
                        message="Previously Failed",
                        history_id=record.id
                    )
                elif record.status == "Cancelled" and not most_significant:
                    most_significant = PrecheckResult(
                        state=PrecheckState.CANCELLED_PREVIOUSLY,
                        media_id=media_id,
                        message="Previously Cancelled",
                        history_id=record.id
                    )
                elif record.status == "Skipped" and not most_significant:
                    most_significant = PrecheckResult(
                        state=PrecheckState.SKIPPED,
                        media_id=media_id,
                        message="Skipped",
                        history_id=record.id
                    )
                    
            if most_significant:
                results[media_id] = most_significant
            else:
                results[media_id] = PrecheckResult(
                    state=PrecheckState.NEW,
                    media_id=media_id,
                    message="Ready"
                )
                
        return results
