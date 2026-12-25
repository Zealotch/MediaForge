"""Rule-based error classifier for yt-dlp, FFmpeg, and output verification failures."""

from __future__ import annotations

import re
from dataclasses import dataclass

from mediaforge.domain.models.enums import ErrorCategory

_RETRY_AFTER_RE = re.compile(r"retry[-_\s]after\s*[:=]\s*(\d+)", re.IGNORECASE)
_MIN_RETRY_AFTER = 1
_MAX_RETRY_AFTER = 3600


@dataclass(frozen=True, slots=True)
class ClassifiedError:
    """Normalized classification result for a download or processing failure."""

    category: ErrorCategory
    short_reason: str
    retry_after_seconds: int | None = None


class ErrorClassifier:
    """Pure, stateless classifier mapping raw stderr/exit info to domain categories.

    MediaForge is permanently cookie-free: authentication errors never suggest
    enabling browser cookies or cookie extraction.
    """

    _TRANSIENT_NETWORK_PATTERNS: tuple[str, ...] = (
        "timed out",
        "timeout",
        "connection reset",
        "connection aborted",
        "connection refused",
        "temporary name resolution failure",
        "temporary failure in name resolution",
        "name or service not known",
        "getaddrinfo failed",
        "server unavailable",
        "http error 500",
        "500 internal server error",
        "http error 502",
        "502 bad gateway",
        "http error 503",
        "503 service unavailable",
        "http error 504",
        "504 gateway timeout",
        "network is unreachable",
        "no route to host",
        "remote end closed connection",
        "unexpected eof",
        "ssl: eof occurred",
        "broken pipe",
    )

    _PERMANENT_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
        (
            ("no space left on device", "disk full", "insufficient disk space", "errno 28"),
            "Insufficient disk space",
        ),
        (
            ("permission denied", "access is denied", "errno 13", "read-only file system"),
            "Output folder permission denied",
        ),
        (
            ("requested format is not available", "no video formats found"),
            "Requested format unavailable",
        ),
        (
            (
                "sign in to confirm you're not a bot",
                "sign in to confirm your age",
                "login_required",
                "authentication required",
                "this video requires payment",
                "cookies are needed",
            ),
            "Authentication required for this media",
        ),
        (
            ("members-only content", "join this channel to get access", "premium content"),
            "Members-only or premium content",
        ),
        (
            ("private video",),
            "Private video",
        ),
        (
            (
                "copyright claim",
                "copyright grounds",
                "blocked it in your country",
                "geo-restricted",
            ),
            "Content blocked or region-restricted",
        ),
        (
            (
                "video unavailable",
                "this video is unavailable",
                "http error 404",
                "404 not found",
                "has been removed",
                "deleted video",
            ),
            "Media unavailable or removed",
        ),
        (
            ("unsupported url", "is not a valid url", "invalid url"),
            "Invalid or unsupported URL",
        ),
    )

    _OUTPUT_VERIFICATION_PATTERNS: tuple[str, ...] = (
        "output verification failed",
        "output file was not created",
        "output file is 0 bytes",
        "file not found after download",
        "format mismatch",
        "output format mismatch",
        "exited before finalizing output path",
    )

    @classmethod
    def parse_retry_after(cls, text: str) -> int | None:
        """Extract a clamped Retry-After delay in seconds if present in stderr."""
        match = _RETRY_AFTER_RE.search(text)
        if not match:
            return None
        try:
            seconds = int(match.group(1))
        except ValueError:
            return None
        if seconds <= 0:
            return None
        return max(_MIN_RETRY_AFTER, min(_MAX_RETRY_AFTER, seconds))

    @classmethod
    def classify(
        cls,
        error_text: str,
        *,
        exit_code: int | None = None,
        cancelled: bool = False,
    ) -> ClassifiedError:
        """Classify raw stderr/error message into `(category, short_reason, retry_after)`."""
        text = (error_text or "").strip()
        lower = text.lower()

        if (
            cancelled
            or "user cancelled" in lower
            or "user requested cancellation" in lower
            or "interrupted by user" in lower
            or "download cancelled" in lower
        ):
            return ClassifiedError(ErrorCategory.CANCELLED, "Download cancelled by user", None)

        retry_after = cls.parse_retry_after(text)

        # Rate limiting (429) — separated from generic transient errors
        if (
            "http error 429" in lower
            or "429 too many requests" in lower
            or "too many requests" in lower
        ):
            return ClassifiedError(
                ErrorCategory.RATE_LIMITED,
                "HTTP 429 Too Many Requests",
                retry_after,
            )

        # HTTP 403 Forbidden (often transient YouTube signature/CDN rejection)
        if "http error 403" in lower or "403 forbidden" in lower:
            return ClassifiedError(
                ErrorCategory.TRANSIENT,
                "HTTP 403 Forbidden",
                retry_after,
            )

        # Transient network / upstream 5xx errors
        if any(pat in lower for pat in cls._TRANSIENT_NETWORK_PATTERNS):
            return ClassifiedError(
                ErrorCategory.TRANSIENT,
                "Temporary network or server error",
                retry_after,
            )

        # Output verification / format mismatch -> PROCESS
        if any(pat in lower for pat in cls._OUTPUT_VERIFICATION_PATTERNS):
            if "format mismatch" in lower:
                return ClassifiedError(ErrorCategory.PROCESS, "Output format mismatch", None)
            return ClassifiedError(ErrorCategory.PROCESS, "Output verification failed", None)

        # Permanent errors (never auto-retried)
        for patterns, reason in cls._PERMANENT_RULES:
            if any(pat in lower for pat in patterns):
                return ClassifiedError(ErrorCategory.PERMANENT, reason, None)

        # Process / FFmpeg / crash failures
        if "ffmpeg" in lower and ("error" in lower or "failed" in lower or "invalid" in lower):
            return ClassifiedError(ErrorCategory.PROCESS, "FFmpeg processing error", None)
        if (
            "yt-dlp crashed" in lower
            or "traceback (most recent call last)" in lower
            or "postprocessing:" in lower
            or (exit_code is not None and exit_code < 0)
        ):
            return ClassifiedError(ErrorCategory.PROCESS, "Downloader process crashed", None)

        return ClassifiedError(ErrorCategory.UNKNOWN, "Unexpected download error", None)
