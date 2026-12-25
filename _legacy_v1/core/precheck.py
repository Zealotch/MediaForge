from enum import Enum
from dataclasses import dataclass
from typing import Optional

class PrecheckState(str, Enum):
    NEW = "NEW"
    ALREADY_DOWNLOADED = "ALREADY_DOWNLOADED"
    FILE_MISSING = "FILE_MISSING"
    FAILED_PREVIOUSLY = "FAILED_PREVIOUSLY"
    CANCELLED_PREVIOUSLY = "CANCELLED_PREVIOUSLY"
    SKIPPED = "SKIPPED"
    ALREADY_IN_QUEUE = "ALREADY_IN_QUEUE"

@dataclass
class PrecheckResult:
    state: PrecheckState
    media_id: str
    message: str
    file_path: Optional[str] = None
    history_id: Optional[str] = None
