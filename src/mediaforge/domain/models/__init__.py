"""Domain models public exports."""

from mediaforge.domain.models.enums import (
    DownloadStatus,
    ErrorCategory,
    FileStatus,
    MediaType,
    PrecheckState,
    StorageMode,
)
from mediaforge.domain.models.job import (
    DownloadJob,
    DownloadProgress,
    JobConfig,
    PrecheckResult,
)
from mediaforge.domain.models.media import (
    FormatSpec,
    MediaInfo,
    PlaylistItem,
    PlaylistMetadata,
)
from mediaforge.domain.models.profile import DownloadProfile, builtin_profiles

__all__ = [
    "DownloadJob",
    "DownloadProfile",
    "DownloadProgress",
    "DownloadStatus",
    "ErrorCategory",
    "FileStatus",
    "FormatSpec",
    "JobConfig",
    "MediaInfo",
    "MediaType",
    "PlaylistItem",
    "PlaylistMetadata",
    "PrecheckResult",
    "PrecheckState",
    "StorageMode",
    "builtin_profiles",
]
