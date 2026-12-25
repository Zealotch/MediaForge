import re
from enum import Enum, auto

class ErrorCategory(Enum):
    TRANSIENT = auto()
    PERMANENT = auto()
    PROCESS = auto()
    CANCEL = auto()
    UNKNOWN = auto()

class ErrorClassifier:
    """Classifies raw error messages from yt-dlp or ffmpeg into standardized categories."""

    @staticmethod
    def classify(error_msg: str) -> tuple[ErrorCategory, str]:
        """
        Returns (ErrorCategory, StandardizedReason)
        """
        error_msg_lower = error_msg.lower()

        # CANCEL
        if "cancelled" in error_msg_lower or "interrupted by user" in error_msg_lower:
            return ErrorCategory.CANCEL, "User Cancelled"

        # TRANSIENT - Access Restrictions
        if "http error 403" in error_msg_lower or "403 forbidden" in error_msg_lower:
            return ErrorCategory.TRANSIENT, "HTTP 403 Forbidden"
        
        if "http error 429" in error_msg_lower or "too many requests" in error_msg_lower:
            return ErrorCategory.TRANSIENT, "HTTP 429 Too Many Requests"

        # TRANSIENT - Network/Server
        transient_keywords = [
            "timeout", "connection reset", "connection aborted", 
            "temporary name resolution failure", "name or service not known",
            "server unavailable", "500 internal server error", "502 bad gateway", 
            "503 service unavailable", "504 gateway timeout", "connection refused",
            "network is unreachable", "no route to host"
        ]
        if any(keyword in error_msg_lower for keyword in transient_keywords):
            return ErrorCategory.TRANSIENT, "Network/Temporary Error"

        # PERMANENT - Video/Format
        if "video unavailable" in error_msg_lower or "this video is unavailable" in error_msg_lower:
            return ErrorCategory.PERMANENT, "Video Unavailable"
        if "requested format is not available" in error_msg_lower:
            return ErrorCategory.PERMANENT, "Format Unavailable"
        if "sign in to confirm you're not a bot" in error_msg_lower or "sign in to confirm your age" in error_msg_lower:
            return ErrorCategory.PERMANENT, "Authentication Required"
        if "members-only content" in error_msg_lower or "premium content" in error_msg_lower:
            return ErrorCategory.PERMANENT, "Premium/Members Only"
        if "private video" in error_msg_lower:
            return ErrorCategory.PERMANENT, "Private Video"
        if "copyright claim" in error_msg_lower:
            return ErrorCategory.PERMANENT, "Copyright Blocked"

        # PERMANENT - System
        if "no space left on device" in error_msg_lower or "disk full" in error_msg_lower:
            return ErrorCategory.PERMANENT, "Disk Full"
        if "permission denied" in error_msg_lower or "access is denied" in error_msg_lower:
            return ErrorCategory.PERMANENT, "Permission Denied"
            
        if "invalid url" in error_msg_lower or "unsupported url" in error_msg_lower:
            return ErrorCategory.PERMANENT, "Invalid URL"

        # PROCESS
        if "ffmpeg" in error_msg_lower and ("failed" in error_msg_lower or "error" in error_msg_lower):
            return ErrorCategory.PROCESS, "FFmpeg Error"
        if "yt-dlp crashed" in error_msg_lower or "traceback" in error_msg_lower:
            return ErrorCategory.PROCESS, "Downloader Crashed"

        # Output Verification
        if "output verification failed" in error_msg_lower or "file not found after download" in error_msg_lower:
            return ErrorCategory.PROCESS, "Output Verification Failed"

        return ErrorCategory.UNKNOWN, "Unknown Error"
