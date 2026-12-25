"""Duplicate and file-existence precheck service (designed to run off the UI thread)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from mediaforge.domain.models.enums import DownloadStatus, FileStatus, PrecheckState
from mediaforge.domain.models.job import PrecheckResult
from mediaforge.domain.models.media import PlaylistItem
from mediaforge.infrastructure.persistence.download_repository import DownloadRepository


class DuplicateService:
    """Evaluates precheck state for candidate media items against active queue and SQLite."""

    def __init__(self, repository: DownloadRepository) -> None:
        self._repository = repository

    def bulk_precheck(
        self,
        items: Sequence[PlaylistItem],
        active_queue_media_ids: set[str],
    ) -> dict[str, PrecheckResult]:
        """Evaluate precheck states in a single batched DB lookup."""
        media_ids = [item.media_id for item in items if item.media_id]
        history_map = self._repository.find_by_media_ids(media_ids)

        results: dict[str, PrecheckResult] = {}
        for item in items:
            mid = item.media_id
            if not mid:
                continue

            if mid in active_queue_media_ids:
                results[mid] = PrecheckResult(
                    state=PrecheckState.ALREADY_IN_QUEUE,
                    media_id=mid,
                    message="Already in queue",
                )
                continue

            records = history_map.get(mid, [])
            completed_match = next(
                (r for r in records if r.status == DownloadStatus.COMPLETED),
                None,
            )

            if completed_match is None:
                results[mid] = PrecheckResult(
                    state=PrecheckState.NEW,
                    media_id=mid,
                    message="Ready",
                )
                continue

            exists = bool(completed_match.file_path and Path(completed_match.file_path).is_file())
            if exists:
                if completed_match.file_status != FileStatus.AVAILABLE:
                    self._repository.update_fields(
                        completed_match.job_id,
                        file_status=FileStatus.AVAILABLE,
                    )
                results[mid] = PrecheckResult(
                    state=PrecheckState.ALREADY_DOWNLOADED,
                    media_id=mid,
                    message="Already downloaded",
                    file_path=completed_match.file_path,
                    history_job_id=completed_match.job_id,
                )
            else:
                if completed_match.file_status != FileStatus.MISSING:
                    self._repository.update_fields(
                        completed_match.job_id,
                        file_status=FileStatus.MISSING,
                    )
                results[mid] = PrecheckResult(
                    state=PrecheckState.FILE_MISSING,
                    media_id=mid,
                    message="Previously downloaded (file missing)",
                    file_path=completed_match.file_path or None,
                    history_job_id=completed_match.job_id,
                )

        return results
