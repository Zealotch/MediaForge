"""Core domain enumerations."""

from __future__ import annotations

from enum import StrEnum


class DownloadStatus(StrEnum):
    """Lifecycle states of a queued or historical download job."""

    QUEUED = "Queued"
    DOWNLOADING = "Downloading"
    POST_PROCESSING = "PostProcessing"
    RETRYING = "Retrying"
    PAUSED = "Paused"
    COMPLETED = "Completed"
    SKIPPED = "Skipped"
    FAILED = "Failed"
    CANCELLED = "Cancelled"

    @classmethod
    def from_raw(cls, value: str) -> DownloadStatus:
        """Parse status strings including legacy v1 status names."""
        normalized = value.strip().lower()
        legacy_map = {
            "waiting": cls.QUEUED,
            "queued": cls.QUEUED,
            "downloading": cls.DOWNLOADING,
            "processing": cls.POST_PROCESSING,
            "postprocessing": cls.POST_PROCESSING,
            "post_processing": cls.POST_PROCESSING,
            "retrying": cls.RETRYING,
            "paused": cls.PAUSED,
            "completed": cls.COMPLETED,
            "skipped": cls.SKIPPED,
            "failed": cls.FAILED,
            "cancelled": cls.CANCELLED,
            "canceled": cls.CANCELLED,
        }
        return legacy_map.get(normalized, cls.QUEUED)

    @property
    def is_active(self) -> bool:
        """Return True if the job occupies an active queue slot or pending work."""
        return self in {
            DownloadStatus.QUEUED,
            DownloadStatus.DOWNLOADING,
            DownloadStatus.POST_PROCESSING,
            DownloadStatus.RETRYING,
            DownloadStatus.PAUSED,
        }

    @property
    def is_terminal(self) -> bool:
        """Return True if the job has reached a final resting state."""
        return self in {
            DownloadStatus.COMPLETED,
            DownloadStatus.SKIPPED,
            DownloadStatus.FAILED,
            DownloadStatus.CANCELLED,
        }


class MediaType(StrEnum):
    """Primary media output mode."""

    VIDEO = "Video"
    AUDIO = "Audio"

    @classmethod
    def from_raw(cls, value: str) -> MediaType:
        normalized = value.strip().lower()
        if normalized == "video":
            return cls.VIDEO
        return cls.AUDIO


class StorageMode(StrEnum):
    """Output directory organization strategy."""

    SINGLE_FOLDER = "Single Folder"
    ORGANIZE_AUTO = "Organize Automatically"

    @classmethod
    def from_raw(cls, value: str) -> StorageMode:
        normalized = value.strip().lower()
        if "organize" in normalized or normalized == "auto":
            return cls.ORGANIZE_AUTO
        return cls.SINGLE_FOLDER


class ErrorCategory(StrEnum):
    """Standardized failure classification for retry and circuit-breaker policies."""

    TRANSIENT = "transient"
    RATE_LIMITED = "rate_limited"
    PROCESS = "process"
    PERMANENT = "permanent"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"

    @classmethod
    def from_raw(cls, value: str) -> ErrorCategory:
        normalized = value.strip().lower()
        for member in cls:
            if member.value == normalized:
                return member
        return cls.UNKNOWN


class PrecheckState(StrEnum):
    """Duplicate precheck outcome before enqueuing media."""

    NEW = "NEW"
    ALREADY_IN_QUEUE = "ALREADY_IN_QUEUE"
    ALREADY_DOWNLOADED = "ALREADY_DOWNLOADED"
    FILE_MISSING = "FILE_MISSING"


class FileStatus(StrEnum):
    """On-disk verification status of a completed download."""

    AVAILABLE = "Available"
    MISSING = "Missing"
    UNKNOWN = "Unknown"

    @classmethod
    def from_raw(cls, value: str) -> FileStatus:
        normalized = value.strip().lower()
        if normalized == "available":
            return cls.AVAILABLE
        if normalized == "missing":
            return cls.MISSING
        return cls.UNKNOWN
