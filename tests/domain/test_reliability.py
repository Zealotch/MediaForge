"""Tests for domain reliability: ErrorClassifier, RetryPolicy, and CircuitBreaker."""

from __future__ import annotations

import pytest

from mediaforge.domain.models.enums import ErrorCategory
from mediaforge.domain.reliability import (
    CircuitBreaker,
    CircuitState,
    ErrorClassifier,
    RetryConfig,
    RetryPolicy,
)


class TestErrorClassifier:
    def test_http_403_is_transient(self) -> None:
        res = ErrorClassifier.classify(
            "ERROR: unable to download video data: HTTP Error 403: Forbidden"
        )
        assert res.category == ErrorCategory.TRANSIENT
        assert "403" in res.short_reason
        assert "cookie" not in res.short_reason.lower()

    def test_http_429_is_rate_limited_with_retry_after(self) -> None:
        res = ErrorClassifier.classify("ERROR: HTTP Error 429: Too Many Requests (Retry-After: 45)")
        assert res.category == ErrorCategory.RATE_LIMITED
        assert res.retry_after_seconds == 45

    def test_retry_after_is_clamped(self) -> None:
        assert ErrorClassifier.parse_retry_after("Retry-After: 99999") == 3600
        assert ErrorClassifier.parse_retry_after("Retry-After: 0") is None

    @pytest.mark.parametrize(
        "msg",
        [
            "ERROR: Read timed out",
            "Connection reset by peer",
            "HTTP Error 503: Service Unavailable",
            "Temporary failure in name resolution",
        ],
    )
    def test_network_errors_are_transient(self, msg: str) -> None:
        res = ErrorClassifier.classify(msg)
        assert res.category == ErrorCategory.TRANSIENT

    @pytest.mark.parametrize(
        "msg",
        [
            "Output verification failed: missing file",
            "Output file was not created correctly.",
            "Output file is 0 bytes.",
            "Format mismatch: expected .m4a got .mp4",
            "ERROR: Postprocessing: ffmpeg error",
            "Traceback (most recent call last):\n  RuntimeError: boom",
        ],
    )
    def test_process_and_verification_errors(self, msg: str) -> None:
        res = ErrorClassifier.classify(msg)
        assert res.category == ErrorCategory.PROCESS

    def test_negative_exit_code_is_process(self) -> None:
        res = ErrorClassifier.classify("abrupt exit", exit_code=-9)
        assert res.category == ErrorCategory.PROCESS

    @pytest.mark.parametrize(
        "msg",
        [
            "ERROR: Video unavailable",
            "ERROR: Private video",
            "ERROR: Requested format is not available",
            "ERROR: Sign in to confirm you're not a bot",
            "ERROR: No space left on device",
            "Permission denied: D:\\locked",
            "ERROR: Unsupported URL: https://example.invalid",
        ],
    )
    def test_permanent_errors_never_suggest_cookies(self, msg: str) -> None:
        res = ErrorClassifier.classify(msg)
        assert res.category == ErrorCategory.PERMANENT
        assert "cookie" not in res.short_reason.lower()

    def test_cancelled_takes_precedence(self) -> None:
        res = ErrorClassifier.classify("HTTP Error 403", cancelled=True)
        assert res.category == ErrorCategory.CANCELLED

    def test_unknown_error(self) -> None:
        res = ErrorClassifier.classify("some completely unrecognized diagnostic")
        assert res.category == ErrorCategory.UNKNOWN


class TestRetryPolicy:
    def test_permanent_and_cancelled_never_retryable(self) -> None:
        policy = RetryPolicy()
        assert policy.get_max_retries(ErrorCategory.PERMANENT) == 0
        assert policy.get_max_retries(ErrorCategory.CANCELLED) == 0
        assert policy.is_retryable(ErrorCategory.PERMANENT, 0) is False
        assert policy.is_retryable(ErrorCategory.CANCELLED, 0) is False

    def test_retry_limits_per_category(self) -> None:
        policy = RetryPolicy(RetryConfig(max_transient_retries=3, max_process_retries=1))
        assert policy.is_retryable(ErrorCategory.TRANSIENT, 0) is True
        assert policy.is_retryable(ErrorCategory.TRANSIENT, 2) is True
        assert policy.is_retryable(ErrorCategory.TRANSIENT, 3) is False
        assert policy.is_retryable(ErrorCategory.PROCESS, 0) is True
        assert policy.is_retryable(ErrorCategory.PROCESS, 1) is False

    def test_403_and_429_schedules_and_retry_after_override(self) -> None:
        policy = RetryPolicy(RetryConfig(max_retry_after_seconds=180))
        assert (
            policy.compute_backoff_seconds(ErrorCategory.TRANSIENT, "HTTP 403 Forbidden", 1) == 3.0
        )
        assert (
            policy.compute_backoff_seconds(ErrorCategory.TRANSIENT, "HTTP 403 Forbidden", 2) == 8.0
        )
        assert (
            policy.compute_backoff_seconds(ErrorCategory.TRANSIENT, "HTTP 403 Forbidden", 3) == 15.0
        )

        assert policy.compute_backoff_seconds(ErrorCategory.RATE_LIMITED, "HTTP 429", 1) == 30.0
        assert policy.compute_backoff_seconds(ErrorCategory.RATE_LIMITED, "HTTP 429", 2) == 60.0
        assert policy.compute_backoff_seconds(ErrorCategory.RATE_LIMITED, "HTTP 429", 3) == 120.0

        # Server Retry-After honored and capped
        assert (
            policy.compute_backoff_seconds(
                ErrorCategory.RATE_LIMITED, "HTTP 429", 1, retry_after_seconds=75
            )
            == 75.0
        )
        assert (
            policy.compute_backoff_seconds(
                ErrorCategory.RATE_LIMITED, "HTTP 429", 1, retry_after_seconds=900
            )
            == 180.0
        )

    def test_deterministic_jitter(self) -> None:
        policy = RetryPolicy(RetryConfig(jitter_ratio=0.2), rng=lambda: 1.0)
        assert policy.compute_backoff_seconds(ErrorCategory.TRANSIENT, "HTTP 403", 1) == 3.6


class TestCircuitBreaker:
    def test_trips_on_threshold_and_recovers_after_pause(self) -> None:
        now = [100.0]
        cb = CircuitBreaker(threshold=3, pause_seconds=60.0, clock=lambda: now[0])

        assert cb.record_failure(ErrorCategory.TRANSIENT) is False
        assert cb.record_failure(ErrorCategory.RATE_LIMITED) is False
        assert cb.is_paused() is False

        assert cb.record_failure(ErrorCategory.TRANSIENT) is True
        assert cb.state == CircuitState.OPEN
        assert cb.is_paused() is True
        assert cb.remaining_pause_seconds() == 60.0

        now[0] += 25.0
        assert cb.remaining_pause_seconds() == 35.0

        # Cooldown elapsed -> HALF_OPEN
        now[0] += 35.0
        assert cb.is_paused() is False
        assert cb.state == CircuitState.HALF_OPEN

        # Probe failure immediately re-trips
        assert cb.record_failure(ErrorCategory.TRANSIENT) is True
        assert cb.state == CircuitState.OPEN

        # Cooldown again -> HALF_OPEN -> probe success closes breaker
        now[0] += 60.0
        assert cb.state == CircuitState.HALF_OPEN
        cb.record_success()
        assert cb.state == CircuitState.CLOSED
        assert cb.consecutive_failures == 0

    def test_regression_permanent_and_unknown_errors_do_not_reset_transient_counter(self) -> None:
        """v1 bug regression: non-transient failures must NOT reset consecutive transient count."""
        now = [10.0]
        cb = CircuitBreaker(threshold=3, pause_seconds=60.0, clock=lambda: now[0])

        cb.record_failure(ErrorCategory.TRANSIENT)
        cb.record_failure(ErrorCategory.TRANSIENT)
        assert cb.consecutive_failures == 2

        # Permanent, process, cancelled, unknown errors must neither increment nor reset
        for non_transient in (
            ErrorCategory.PERMANENT,
            ErrorCategory.PROCESS,
            ErrorCategory.CANCELLED,
            ErrorCategory.UNKNOWN,
        ):
            assert cb.record_failure(non_transient) is False
            assert cb.consecutive_failures == 2

        # Next transient failure trips at 3
        assert cb.record_failure(ErrorCategory.TRANSIENT) is True
        assert cb.state == CircuitState.OPEN
