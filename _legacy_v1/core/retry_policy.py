from core.error_classifier import ErrorCategory
from utils.config import get_setting

class RetryPolicy:
    """Centralized policy for handling automatic retries and backoff."""

    @staticmethod
    def get_max_retries(category: ErrorCategory) -> int:
        if category == ErrorCategory.PERMANENT:
            return 0
        if category == ErrorCategory.CANCEL:
            return 0
        if category == ErrorCategory.PROCESS:
            return 1
            
        # TRANSIENT and UNKNOWN
        enabled = get_setting("reliability", "automatic_retry", True)
        if not enabled:
            return 0
            
        max_retries = get_setting("reliability", "max_retries", 3)
        
        if category == ErrorCategory.UNKNOWN:
            return min(1, max_retries) # max 1 for unknown
            
        return max_retries

    @staticmethod
    def is_retryable(category: ErrorCategory, attempt_count: int) -> bool:
        """Determines if an error should be retried based on category and attempt count."""
        max_allowed = RetryPolicy.get_max_retries(category)
        return attempt_count < max_allowed

    @staticmethod
    def get_backoff_seconds(category: ErrorCategory, standard_reason: str, attempt_count: int) -> int:
        """Returns the delay in seconds before the next retry."""
        # attempts are 0-indexed before this is called for the next attempt.
        # i.e., attempt_count = 1 means this is the 1st retry (failed once).
        
        if standard_reason == "HTTP 403 Forbidden":
            mode = get_setting("reliability", "backoff_403", "Auto")
            if mode == "Auto":
                # 3s, 8s, 15s
                if attempt_count == 1: return 3
                if attempt_count == 2: return 8
                return 15
        
        if standard_reason == "HTTP 429 Too Many Requests":
            mode = get_setting("reliability", "backoff_429", "Auto")
            if mode == "Auto":
                # 30s, 60s, 120s
                if attempt_count == 1: return 30
                if attempt_count == 2: return 60
                return 120
                
        # Default transient backoff
        if category == ErrorCategory.TRANSIENT:
            return attempt_count * 5 # 5s, 10s, 15s
            
        return 3 # Default small backoff for unknown/process
