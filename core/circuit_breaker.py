import time
from utils.config import get_setting

class CircuitBreaker:
    """Tracks global consecutive transient failures and pauses the queue to prevent bans."""

    def __init__(self):
        self.consecutive_failures = 0
        self.is_tripped = False
        self.trip_time = 0.0
        
    def record_success(self):
        """Called when any item downloads successfully."""
        self.consecutive_failures = 0
        self.is_tripped = False
        
    def record_failure(self):
        """Called when a transient error occurs."""
        enabled = get_setting("reliability", "circuit_breaker", True)
        if not enabled:
            return
            
        self.consecutive_failures += 1
        threshold = get_setting("reliability", "circuit_breaker_threshold", 5)
        
        if self.consecutive_failures >= threshold and not self.is_tripped:
            self.is_tripped = True
            self.trip_time = time.time()
            
    def is_paused(self) -> bool:
        if not self.is_tripped:
            return False
            
        pause_duration = get_setting("reliability", "pause_duration", 60)
        elapsed = time.time() - self.trip_time
        
        if elapsed >= pause_duration:
            # Half-open state: allow next attempt
            self.is_tripped = False
            # We don't reset consecutive_failures to 0 here.
            # If the next attempt succeeds, record_success() resets it.
            # If it fails, record_failure() will immediately trip it again.
            self.consecutive_failures = get_setting("reliability", "circuit_breaker_threshold", 5) - 1
            return False
            
        return True
        
    def get_remaining_pause(self) -> int:
        if not self.is_tripped:
            return 0
        pause_duration = get_setting("reliability", "pause_duration", 60)
        elapsed = time.time() - self.trip_time
        remaining = int(pause_duration - elapsed)
        return max(0, remaining)
