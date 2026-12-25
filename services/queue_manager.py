from PySide6.QtCore import QObject, Signal, QTimer
from typing import List, Optional
import time
from core.queue_item import QueueItem
from core.media_info import MediaInfo
from services.download_service import DownloadService
from services.batch_download_service import BatchDownloadService
from utils.config import get_setting
from database.repositories import DownloadRepository
from database.models import DownloadRecord
from services.duplicate_service import DuplicateService
from core.error_classifier import ErrorClassifier, ErrorCategory
from core.retry_policy import RetryPolicy
from core.circuit_breaker import CircuitBreaker
import os

class QueueManager(QObject):
    # Signals to update UI
    queue_updated = Signal() # Emitted when queue structure changes (add/remove)
    item_updated = Signal(str) # Emitted when a specific item updates (progress/state change), passes queue_id
    item_finished = Signal(str, str, bool) # Emitted when an item completes or fails (title, status, success)
    queue_completed = Signal() # Emitted when the entire queue finishes
    
    def __init__(self):
        super().__init__()
        self.queue: List[QueueItem] = []
        self.active_item: Optional[QueueItem] = None
        self.active_service: Optional[DownloadService] = None
        
        self.active_batch_service: Optional[BatchDownloadService] = None
        
        self.is_running = False
        self.queue_start_time = 0.0
        self.repository = DownloadRepository()
        self.duplicate_service = DuplicateService(self.repository)
        self.circuit_breaker = CircuitBreaker()
        
        self.retry_timer = QTimer(self)
        self.retry_timer.setSingleShot(True)
        
    def add_item(self, item: QueueItem) -> bool:
        """Add item to queue if not duplicate"""
        # 1. Use DuplicateService for precheck
        from core.playlist_item import PlaylistItem
        # Mock PlaylistItem for precheck
        p_item = PlaylistItem(
            index=item.playlist_index,
            id=item.media_id,
            title=item.title,
            url=item.source_url,
            duration=item.duration,
            uploader=item.uploader,
            thumbnail=""
        )
        active_ids = set([q.media_id for q in self.queue if q.status in ["Waiting", "Downloading", "Processing", "Retrying"]])
        results = self.duplicate_service.bulk_precheck([p_item], active_ids)
        
        if item.media_id in results:
            state = results[item.media_id].state.value
            if state in ["ALREADY_DOWNLOADED", "ALREADY_IN_QUEUE"]:
                print(f"[QUEUE] Skipped duplicate ({state}): {item.title}")
                return False
                
        self.queue.append(item)
        
        # 3. Save to database
        record = DownloadRecord(
            id=item.queue_id,
            media_id=item.media_id,
            source_url=item.source_url,
            title=item.title,
            uploader=item.uploader,
            channel=item.channel,
            artist="",
            album="",
            playlist_id="",
            playlist_title=item.playlist_title,
            playlist_index=item.playlist_index,
            media_type=item.mode,
            format_id=item.format_id,
            audio_format=item.audio_format,
            profile_name=item.profile_name,
            file_path="",
            file_size=0,
            duration=item.duration,
            status=item.status,
            error_message="",
            attempt_count=item.attempt_count,
            created_at="" # handled by repo
        )
        self.repository.add_download(record)
        
        self.queue_updated.emit()
        return True
        
    def start_queue(self):
        if self.is_running:
            return
        self.is_running = True
        self.queue_start_time = time.time()
        self.process_next()
        
    def stop_queue(self):
        self.is_running = False
        if self.active_service:
            self.active_service.cancel()
        if self.active_batch_service:
            self.active_batch_service.cancel()
            
    def process_next(self):
        if not self.is_running:
            return
            
        if self.active_item is not None or self.active_batch_service is not None:
            return # Currently processing
            
        # Collect waiting items
        waiting = [item for item in self.queue if item.status == "Waiting"]
        
        if not waiting:
            # Queue finished
            elapsed = time.time() - self.queue_start_time if self.queue_start_time else 0
            completed = sum(1 for q in self.queue if q.status == "Completed")
            print(f"[QUEUE TIMING] Queue finished: {completed} completed in {elapsed:.1f}s")
            self.is_running = False
            self.queue_completed.emit()
            return
            
        if self.circuit_breaker.is_paused():
            # Broadcast paused state instead of starting download
            # Wait for remaining pause time and try again
            delay_sec = self.circuit_breaker.get_remaining_pause()
            if delay_sec > 0:
                print(f"[CIRCUIT BREAKER] Queue paused for {delay_sec}s")
                self.item_updated.emit("CIRCUIT_BREAKER_TRIPPED")
                try:
                    self.retry_timer.timeout.disconnect()
                except Exception:
                    pass
                self.retry_timer.timeout.connect(self.process_next)
                self.retry_timer.start(delay_sec * 1000)
                return
            
        queue_mode = get_setting("general", "queue_mode", "fast")
        
        if queue_mode == "fast" and len(waiting) > 1:
            # Group items by config compatibility
            groups = self._group_items_by_config(waiting)
            # Use the largest homogeneous group for batch
            largest_group = max(groups, key=len)
            
            if len(largest_group) > 1:
                self._start_batch(largest_group)
                return
                
        # Safe mode or single item: process one at a time
        self.start_download(waiting[0])
        
    def _group_items_by_config(self, items: list[QueueItem]) -> list[list[QueueItem]]:
        """Group items that share the same download config (mode, format, audio_format, output_dir)."""
        groups: dict[tuple, list[QueueItem]] = {}
        for item in items:
            key = (item.mode, item.format_id, item.audio_format, item.output_dir)
            if key not in groups:
                groups[key] = []
            groups[key].append(item)
        return list(groups.values())
        
    def _start_batch(self, items: list[QueueItem]):
        """Start a batch download for a group of homogeneous items."""
        print(f"[BATCH] Starting Fast Mode batch: {len(items)} items")
        
        for item in items:
            item.status = "Waiting"  # Will be set to Downloading as each starts
            
        self.active_batch_service = BatchDownloadService(items)
        self.active_batch_service.item_progress.connect(self._on_batch_progress)
        self.active_batch_service.item_state.connect(self._on_batch_state)
        self.active_batch_service.item_finished.connect(self._on_batch_finished)
        self.active_batch_service.item_error.connect(self._on_batch_error)
        self.active_batch_service.batch_completed.connect(self._on_batch_completed)
        self.active_batch_service.start()
        
    def start_download(self, item: QueueItem):
        """Safe mode: one item at a time."""
        # Final precheck
        from core.playlist_item import PlaylistItem
        p_item = PlaylistItem(
            index=item.playlist_index, id=item.media_id, title=item.title, url=item.source_url,
            duration=item.duration, uploader=item.uploader, thumbnail=""
        )
        results = self.duplicate_service.bulk_precheck([p_item], set()) # no active queue needed here, we're it
        if item.media_id in results:
            state = results[item.media_id].state.value
            if state == "ALREADY_DOWNLOADED":
                print(f"[QUEUE] Final precheck skipped duplicate: {item.title}")
                item.status = "Skipped"
                self.repository.update_status(item.queue_id, "Skipped")
                self.item_updated.emit(item.queue_id)
                QTimer.singleShot(0, self.process_next)
                return
                
        item_start = time.time()
        self.active_item = item
        item.status = "Processing"
        self.item_updated.emit(item.queue_id)
        
        media_info = MediaInfo(
            id=item.media_id,
            title=item.title,
            url=item.source_url,
            uploader="", channel="", duration=0, thumbnail="",
            extractor="", extractor_key="", is_live=False, is_playlist=False
        )
        
        self.active_service = DownloadService(
            media_info=media_info,
            format_id=item.format_id,
            is_audio=(item.mode == "Audio"),
            audio_format=item.audio_format,
            playlist_index=item.playlist_index,
            queue_item=item
        )
        
        self.active_service.progress_signal.connect(self._on_progress)
        self.active_service.state_signal.connect(self._on_state)
        self.active_service.finished_signal.connect(self._on_finished)
        self.active_service.error_signal.connect(self._on_error)
        
        self.active_service.start()
        
    def retry_item(self, queue_id: str):
        item_found_in_queue = False
        for item in self.queue:
            if item.queue_id == queue_id:
                item_found_in_queue = True
                if item.status != "Completed":
                    item.attempt_count = 0
                    item.status = "Waiting"
                    item.error_message = ""
                    item.error_detail = ""
                    item.progress = 0.0
                    self.repository.update_status(queue_id, "Waiting", attempt_count=0, error_message="")
                    self.item_updated.emit(queue_id)
                    
        if not item_found_in_queue:
            record = self.repository.get_download(queue_id)
            if record and record.status != "Completed":
                q_item = QueueItem(
                    queue_id=record.id,
                    media_id=record.media_id,
                    title=record.title,
                    source_url=record.source_url,
                    uploader=record.uploader,
                    channel=record.channel,
                    duration=record.duration,
                    mode=record.media_type,
                    format_id=record.format_id,
                    audio_format=record.audio_format,
                    profile_name=record.profile_name,
                    playlist_title=record.playlist_title,
                    playlist_index=record.playlist_index,
                    status="Waiting",
                    attempt_count=0
                )
                self.queue.append(q_item)
                self.repository.update_status(queue_id, "Waiting", attempt_count=0, error_message="")
                self.queue_updated.emit()
        
        if not self.is_running:
            self.start_queue()
            
    def retry_failed(self):
        has_retried = False
        for item in self.queue:
            if item.status == "Failed":
                item.attempt_count = 0
                item.status = "Waiting"
                item.error_message = ""
                item.error_detail = ""
                item.progress = 0.0
                self.repository.update_status(item.queue_id, "Waiting", attempt_count=0, error_message="")
                self.item_updated.emit(item.queue_id)
                has_retried = True
                
        if has_retried and not self.is_running:
            self.start_queue()
            
    def retry_cancelled(self):
        has_retried = False
        for item in self.queue:
            if item.status == "Cancelled":
                item.attempt_count = 0
                item.status = "Waiting"
                item.error_message = ""
                item.error_detail = ""
                item.progress = 0.0
                self.repository.update_status(item.queue_id, "Waiting", attempt_count=0, error_message="")
                self.item_updated.emit(item.queue_id)
                has_retried = True
                
        if has_retried and not self.is_running:
            self.start_queue()
            
    def cancel_current(self):
        if self.active_service:
            self.active_service.cancel()
        if self.active_batch_service:
            self.active_batch_service.cancel()
            
    def clear_completed(self):
        self.queue = [q for q in self.queue if q.status not in ["Completed", "Skipped", "Cancelled"]]
        self.queue_updated.emit()
        
    def clear_waiting(self):
        # Only clear items that haven't started or are failed (not currently downloading)
        to_remove = [q.queue_id for q in self.queue if q.status in ["Waiting", "Failed"]]
        if to_remove:
            self.queue = [q for q in self.queue if q.queue_id not in to_remove]
            for q_id in to_remove:
                self.repository.delete_history(q_id)
            self.queue_updated.emit()
        
    # --- Safe Mode Slot Handlers ---
    def _on_progress(self, status, filename, pct, speed, eta, size):
        if self.active_item:
            self.active_item.progress = pct
            self.active_item.speed = speed
            self.active_item.eta = eta
            self.active_item.size = size
            
            if status == "Skipped (Already exists)":
                self.active_item.status = "Skipped"
                self.repository.update_status(self.active_item.queue_id, "Skipped")
            elif self.active_item.status not in ["Downloading", "Skipped"]:
                self.active_item.status = "Downloading"
                self.repository.update_status(self.active_item.queue_id, "Downloading")
                
            self.item_updated.emit(self.active_item.queue_id)
            
    def _on_state(self, state):
        if self.active_item:
            if state not in ["Completed", "Failed", "Skipped"]:
                if self.active_item.status != "Skipped":
                    self.active_item.status = state
                    self.repository.update_status(self.active_item.queue_id, state)
                self.item_updated.emit(self.active_item.queue_id)
                
    def _on_finished(self, actual_path):
        if self.active_item:
            self.circuit_breaker.record_success()
            self.active_item.status = "Completed"
            self.active_item.file_size = os.path.getsize(actual_path) if os.path.exists(actual_path) else 0
            # Update DB
            self.repository.update_status(self.active_item.queue_id, "Completed", file_path=actual_path, file_size=self.active_item.file_size)
            self.item_updated.emit(self.active_item.queue_id)
            self.item_finished.emit(self.active_item.title, "Completed", True)
            
        if self.active_service:
            self.active_service.deleteLater()
        self.active_item = None
        self.active_service = None
        QTimer.singleShot(500, self.process_next)
        
    def _on_error(self, msg, detailed_log):
        if self.active_item:
            category, standard_reason = ErrorClassifier.classify(detailed_log)
            item = self.active_item
            item.error_message = standard_reason
            item.error_detail = detailed_log
            
            # Circuit breaker tracking
            if category == ErrorCategory.TRANSIENT:
                self.circuit_breaker.record_failure()
            else:
                self.circuit_breaker.record_success()
                
            if RetryPolicy.is_retryable(category, item.attempt_count):
                item.attempt_count += 1
                backoff = RetryPolicy.get_backoff_seconds(category, standard_reason, item.attempt_count)
                
                item.status = "Retrying"
                self.repository.update_status(item.queue_id, "Retrying", attempt_count=item.attempt_count, error_message=standard_reason)
                self.item_updated.emit(item.queue_id)
                
                print(f"[QUEUE] Item {item.title} failed: {standard_reason}. Retry {item.attempt_count}/{RetryPolicy.get_max_retries(category)} in {backoff}s")
                
                # Cleanup active service but KEEP active_item so it holds the queue
                if self.active_service:
                    self.active_service.deleteLater()
                self.active_service = None
                
                # Start retry after backoff
                try:
                    self.retry_timer.timeout.disconnect()
                except Exception:
                    pass
                self.retry_timer.timeout.connect(lambda: self.start_download(item))
                self.retry_timer.start(backoff * 1000)
                return
            else:
                item.status = "Failed"
                self.repository.update_status(item.queue_id, "Failed", error_message=standard_reason)
                self.item_updated.emit(item.queue_id)
                self.item_finished.emit(item.title, "Failed", False)
            
        if self.active_service:
            self.active_service.deleteLater()
        self.active_item = None
        self.active_service = None
        QTimer.singleShot(500, self.process_next)
        
    # --- Batch Mode Slot Handlers ---
    def _on_batch_progress(self, queue_id, status, filename, pct, speed, eta, size):
        item = self._find_item(queue_id)
        if item:
            item.progress = pct
            item.speed = speed
            item.eta = eta
            item.size = size
            if status == "Skipped":
                item.status = "Skipped"
                self.repository.update_status(queue_id, "Skipped")
            elif item.status not in ["Downloading", "Skipped"]:
                item.status = "Downloading"
                self.repository.update_status(queue_id, "Downloading")
            self.item_updated.emit(queue_id)
            
    def _on_batch_state(self, queue_id, state):
        item = self._find_item(queue_id)
        if item:
            item.status = state
            self.repository.update_status(queue_id, state)
            self.item_updated.emit(queue_id)
            
    def _on_batch_finished(self, queue_id, final_path):
        item = self._find_item(queue_id)
        if item:
            self.circuit_breaker.record_success()
            item.output_path = final_path
            item.status = "Completed"
            sz = os.path.getsize(final_path) if os.path.exists(final_path) else 0
            item.file_size = sz
            self.repository.update_status(queue_id, "Completed", file_path=final_path, file_size=sz)
            self.item_updated.emit(queue_id)
            self.item_finished.emit(item.title, "Completed", True)
            
    def _on_batch_error(self, queue_id, msg, detailed_log):
        item = self._find_item(queue_id)
        if item:
            category, standard_reason = ErrorClassifier.classify(detailed_log)
            item.error_message = standard_reason
            item.error_detail = detailed_log
            
            if category == ErrorCategory.TRANSIENT:
                self.circuit_breaker.record_failure()
            else:
                self.circuit_breaker.record_success()
                
            if RetryPolicy.is_retryable(category, item.attempt_count):
                item.attempt_count += 1
                backoff = RetryPolicy.get_backoff_seconds(category, standard_reason, item.attempt_count)
                
                item.status = "Retrying"
                self.repository.update_status(item.queue_id, "Retrying", attempt_count=item.attempt_count, error_message=standard_reason)
                self.item_updated.emit(item.queue_id)
                
                print(f"[BATCH] Item {item.title} failed: {standard_reason}. Retry {item.attempt_count}/{RetryPolicy.get_max_retries(category)} in {backoff}s")
                
                # Push back to Waiting after backoff
                def make_waiting(q_id=item.queue_id):
                    it = self._find_item(q_id)
                    if it and it.status == "Retrying":
                        it.status = "Waiting"
                        self.repository.update_status(q_id, "Waiting")
                        self.item_updated.emit(q_id)
                        self.process_next()
                        
                QTimer.singleShot(backoff * 1000, make_waiting)
            else:
                item.status = "Failed"
                self.repository.update_status(queue_id, "Failed", error_message=standard_reason)
                self.item_updated.emit(queue_id)
                self.item_finished.emit(item.title, "Failed", False)
            
    def _on_batch_completed(self):
        self.active_batch_service = None
        QTimer.singleShot(500, self.process_next)
        
    def _find_item(self, queue_id: str) -> Optional[QueueItem]:
        for item in self.queue:
            if item.queue_id == queue_id:
                return item
        return None
