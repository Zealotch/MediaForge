"""Pure retry policy and exponential/jittered backoff calculations."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from mediaforge.domain.models.enums import ErrorCategory


@dataclass(frozen=True, slots=True)
class RetryConfig:
    """Configuration parameters governing automatic retries and backoffs."""

    enabled: bool = True
    max_transient_retries: int = 3
    max_rate_limit_retries: int = 3
    max_process_retries: int = 1
    max_unknown_retries: int = 1
    backoff_403_auto: bool = True
    backoff_429_auto: bool = True
    backoff_403_schedule: tuple[int, ...] = (3, 8, 15)
    backoff_429_schedule: tuple[int, ...] = (30, 60, 120)
    generic_transient_base_seconds: int = 5
    process_backoff_seconds: int = 3
    max_retry_after_seconds: int = 300
    jitter_ratio: float = 0.0  # e.g., 0.15 adds +/-15% jitter when > 0


class RetryPolicy:
    """Stateless retry decision and backoff calculator."""

    def __init__(
        self,
        config: RetryConfig | None = None,
        rng: Callable[[], float] | None = None,
    ) -> None:
        self.config = config or RetryConfig()
        self._rng = rng

    def get_max_retries(self, category: ErrorCategory) -> int:
        """Return max automatic retry attempts allowed for an error category."""
        if category in (ErrorCategory.PERMANENT, ErrorCategory.CANCELLED):
            return 0
        if not self.config.enabled:
            return 0
        if category == ErrorCategory.TRANSIENT:
            return max(0, self.config.max_transient_retries)
        if category == ErrorCategory.RATE_LIMITED:
            return max(0, self.config.max_rate_limit_retries)
        if category == ErrorCategory.PROCESS:
            return max(0, self.config.max_process_retries)
        return max(0, self.config.max_unknown_retries)

    def is_retryable(self, category: ErrorCategory, current_attempt_count: int) -> bool:
        """Return True if another automatic retry is permitted in the current cycle."""
        if category in (ErrorCategory.PERMANENT, ErrorCategory.CANCELLED):
            return False
        return current_attempt_count < self.get_max_retries(category)

    def compute_backoff_seconds(
        self,
        category: ErrorCategory,
        short_reason: str,
        next_attempt: int,
        *,
        retry_after_seconds: int | None = None,
    ) -> float:
        """Compute delay in seconds before executing `next_attempt` (1-indexed)."""
        attempt_idx = max(1, next_attempt)

        if retry_after_seconds is not None and retry_after_seconds > 0:
            base = float(min(retry_after_seconds, self.config.max_retry_after_seconds))
            return self._apply_jitter(base)

        reason_lower = short_reason.lower()

        if category == ErrorCategory.RATE_LIMITED or "429" in reason_lower:
            if not self.config.backoff_429_auto:
                return float(self.config.process_backoff_seconds)
            schedule = self.config.backoff_429_schedule
            base = float(schedule[min(attempt_idx - 1, len(schedule) - 1)])
            return self._apply_jitter(base)

        if "403" in reason_lower:
            if not self.config.backoff_403_auto:
                return float(self.config.process_backoff_seconds)
            schedule = self.config.backoff_403_schedule
            base = float(schedule[min(attempt_idx - 1, len(schedule) - 1)])
            return self._apply_jitter(base)

        if category == ErrorCategory.TRANSIENT:
            # Exponential backoff: base * 2^(attempt-1), capped at max_retry_after_seconds
            base = float(
                min(
                    self.config.generic_transient_base_seconds * (2 ** (attempt_idx - 1)),
                    self.config.max_retry_after_seconds,
                )
            )
            return self._apply_jitter(base)

        return float(self.config.process_backoff_seconds)

    def _apply_jitter(self, base_seconds: float) -> float:
        ratio = self.config.jitter_ratio
        if ratio <= 0.0 or self._rng is None:
            return base_seconds
        # Map rng() in [0.0, 1.0] to [-ratio, +ratio]
        offset = (self._rng() * 2.0 - 1.0) * ratio
        return max(1.0, round(base_seconds * (1.0 + offset), 2))
