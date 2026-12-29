"""Pure timestamp clipping validation and multi-URL batch parsing utilities."""

from __future__ import annotations

import re

_TIMESTAMP_RE = re.compile(
    r"^(?:(?P<h>\d+):(?P<m>\d{1,2}):(?P<s>\d{1,2})|(?P<m2>\d+):(?P<s2>\d{1,2})|(?P<s3>\d+))(?P<frac>\.\d{1,3})?$"
)
_HTTP_URL_RE = re.compile(r"^https?://[^\s/$.?#][^\s]*$", re.IGNORECASE)


def parse_timestamp_seconds(raw: str) -> float:
    """Parse `SS`, `MM:SS`, or `HH:MM:SS` (optional `.ms`) into non-negative seconds."""
    text = raw.strip()
    if not text:
        raise ValueError("Timestamp cannot be empty.")

    match = _TIMESTAMP_RE.match(text)
    if not match:
        raise ValueError(f"Invalid timestamp '{raw}'. Use HH:MM:SS or MM:SS (e.g. 01:30).")

    frac = float(match.group("frac") or 0.0)
    if match.group("h") is not None:
        hours = int(match.group("h"))
        minutes = int(match.group("m"))
        seconds = int(match.group("s"))
        if minutes >= 60 or seconds >= 60:
            raise ValueError(f"Invalid timestamp '{raw}': minutes and seconds must be < 60.")
        return hours * 3600 + minutes * 60 + seconds + frac

    if match.group("m2") is not None:
        minutes = int(match.group("m2"))
        seconds = int(match.group("s2"))
        if seconds >= 60:
            raise ValueError(f"Invalid timestamp '{raw}': seconds must be < 60.")
        return minutes * 60 + seconds + frac

    seconds = int(match.group("s3"))
    return float(seconds) + frac


def normalize_timestamp(raw: str) -> str:
    """Validate and normalize a timestamp to canonical `MM:SS` or `HH:MM:SS` (empty stays empty)."""
    text = raw.strip()
    if not text:
        return ""

    total = parse_timestamp_seconds(text)
    whole = int(total)
    frac_str = ""
    if "." in text:
        frac_part = text.split(".", 1)[1].rstrip("0")
        if frac_part:
            frac_str = f".{frac_part}"

    hours, rem = divmod(whole, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}{frac_str}"
    return f"{minutes:02d}:{seconds:02d}{frac_str}"


def validate_clip_range(start: str, end: str) -> tuple[str, str]:
    """Validate optional clip start/end bounds; supports open-ended start or end."""
    norm_start = normalize_timestamp(start)
    norm_end = normalize_timestamp(end)

    if norm_start and norm_end:
        start_s = parse_timestamp_seconds(norm_start)
        end_s = parse_timestamp_seconds(norm_end)
        if end_s <= start_s:
            raise ValueError("End time must be greater than start time.")

    return norm_start, norm_end


def format_ytdlp_download_section(start: str, end: str) -> str:
    """Format validated clip bounds for yt-dlp `--download-sections` (empty if unset)."""
    norm_start, norm_end = validate_clip_range(start, end)
    if not norm_start and not norm_end:
        return ""
    left = norm_start or "00:00"
    right = norm_end or "inf"
    return f"*{left}-{right}"


def is_valid_http_url(raw: str) -> bool:
    """Return True if `raw` is a clean HTTP/HTTPS URL with a non-empty host."""
    text = raw.strip()
    if not text or any(ch.isspace() for ch in text):
        return False
    return bool(_HTTP_URL_RE.match(text))


def parse_batch_urls(raw_text: str) -> list[str]:
    """Extract, trim, filter, and deduplicate valid HTTP/HTTPS URLs preserving order."""
    seen: set[str] = set()
    urls: list[str] = []
    for line in raw_text.splitlines():
        candidate = line.strip()
        if not candidate or not is_valid_http_url(candidate):
            continue
        if candidate not in seen:
            seen.add(candidate)
            urls.append(candidate)
    return urls
