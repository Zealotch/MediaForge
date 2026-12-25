"""Pure circuit-breaker state machine protecting against repeated transient bans."""

from __future__ import annotations

import time
from collections.abc import Callable
from enum import StrEnum

from mediaforge.domain.models.enums import ErrorCategory


class CircuitState(StrEnum):
    """Operational states of the global queue circuit breaker."""

    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """Tracks consecutive transient/rate-limit failures and pauses queue dispatch.

    Invariant: ONLY actual download success resets `consecutive_failures`.
    PERMANENT, PROCESS, CANCELLED, and UNKNOWN errors neither increment nor reset
    the transient failure counter.
    """

    def __init__(
        self,
        *,
        threshold: int = 5,
        pause_seconds: float = 60.0,
        enabled: bool = True,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.threshold = max(1, threshold)
        self.pause_seconds = max(1.0, pause_seconds)
        self.enabled = enabled
        self._clock = clock

        self._consecutive_failures: int = 0
        self._state: CircuitState = CircuitState.CLOSED
        self._opened_at: float = 0.0

    @property
    def consecutive_failures(self) -> int:
        return self._consecutive_failures

    @property
    def state(self) -> CircuitState:
        self._refresh_state()
        return self._state

    def update_config(
        self,
        *,
        enabled: bool | None = None,
        threshold: int | None = None,
        pause_seconds: float | None = None,
    ) -> None:
        if enabled is not None:
            self.enabled = enabled
            if not enabled:
                self.reset()
        if threshold is not None:
            self.threshold = max(1, threshold)
        if pause_seconds is not None:
            self.pause_seconds = max(1.0, pause_seconds)

    def reset(self) -> None:
        """Reset breaker back to healthy CLOSED state."""
        self._consecutive_failures = 0
        self._state = CircuitState.CLOSED
        self._opened_at = 0.0

    def record_success(self) -> None:
        """Record a successful download — closes the breaker and resets failures."""
        self.reset()

    def record_failure(self, category: ErrorCategory) -> bool:
        """Record a failed job outcome. Returns True if this call tripped the breaker.

        Only TRANSIENT and RATE_LIMITED errors affect the breaker. PERMANENT,
        PROCESS, CANCELLED, and UNKNOWN errors leave the counter untouched.
        """
        if not self.enabled:
            return False
        if category not in (ErrorCategory.TRANSIENT, ErrorCategory.RATE_LIMITED):
            return False

        self._refresh_state()

        if self._state == CircuitState.HALF_OPEN:
            # Probe failed — immediately re-open the breaker
            self._consecutive_failures += 1
            self._state = CircuitState.OPEN
            self._opened_at = self._clock()
            return True

        self._consecutive_failures += 1
        if self._consecutive_failures >= self.threshold and self._state != CircuitState.OPEN:
            self._state = CircuitState.OPEN
            self._opened_at = self._clock()
            return True
        return False

    def is_paused(self) -> bool:
        """Return True while queue dispatch must wait for cooldown."""
        if not self.enabled:
            return False
        self._refresh_state()
        return self._state == CircuitState.OPEN

    def remaining_pause_seconds(self) -> float:
        """Return remaining cooldown seconds, or 0.0 if not paused."""
        if not self.is_paused():
            return 0.0
        elapsed = self._clock() - self._opened_at
        return max(0.0, self.pause_seconds - elapsed)

    def _refresh_state(self) -> None:
        if self._state == CircuitState.OPEN:
            elapsed = self._clock() - self._opened_at
            if elapsed >= self.pause_seconds:
                self._state = CircuitState.HALF_OPEN
