"""Unit tests for timestamp clipping validation and multi-URL batch parsing."""

from __future__ import annotations

import pytest

from mediaforge.domain.naming import (
    format_ytdlp_download_section,
    is_valid_http_url,
    normalize_timestamp,
    parse_batch_urls,
    parse_timestamp_seconds,
    validate_clip_range,
)


def test_timestamp_parsing_and_normalization() -> None:
    assert parse_timestamp_seconds("45") == 45.0
    assert parse_timestamp_seconds("01:30") == 90.0
    assert parse_timestamp_seconds("1:02:03") == 3723.0
    assert parse_timestamp_seconds("00:12.5") == 12.5

    assert normalize_timestamp("") == ""
    assert normalize_timestamp("  ") == ""
    assert normalize_timestamp("90") == "01:30"
    assert normalize_timestamp("1:5") == "01:05"
    assert normalize_timestamp("1:02:03") == "01:02:03"
    assert normalize_timestamp("00:12.50") == "00:12.5"


@pytest.mark.parametrize("bad", ["abc", "01:60", "01:60:00", "-00:10", "1:2:3:4", "12:"])
def test_invalid_timestamps_raise(bad: str) -> None:
    with pytest.raises(ValueError, match="Invalid timestamp"):
        parse_timestamp_seconds(bad)


def test_clip_range_validation_and_open_ended_bounds() -> None:
    assert validate_clip_range("", "") == ("", "")
    assert format_ytdlp_download_section("", "") == ""

    assert validate_clip_range("00:30", "01:45") == ("00:30", "01:45")
    assert format_ytdlp_download_section("00:30", "01:45") == "*00:30-01:45"

    # Open-ended start (beginning -> end)
    assert format_ytdlp_download_section("", "01:30") == "*00:00-01:30"

    # Open-ended end (start -> inf)
    assert format_ytdlp_download_section("00:45", "") == "*00:45-inf"


@pytest.mark.parametrize(("start", "end"), [("01:00", "01:00"), ("02:00", "01:30")])
def test_clip_range_rejects_end_before_or_equal_start(start: str, end: str) -> None:
    with pytest.raises(ValueError, match="End time must be greater than start time"):
        validate_clip_range(start, end)


def test_parse_batch_urls_trims_filters_and_deduplicates() -> None:
    raw = """
        https://www.youtube.com/watch?v=aaa111

        not a url
        ftp://example.com/file.mp4
        javascript:alert(1)
        http://
        https://music.youtube.com/watch?v=bbb222
        https://www.youtube.com/watch?v=aaa111
        HTTP://example.org/clip
        https://example.org/with space
    """
    urls = parse_batch_urls(raw)
    assert urls == [
        "https://www.youtube.com/watch?v=aaa111",
        "https://music.youtube.com/watch?v=bbb222",
        "HTTP://example.org/clip",
    ]
    assert is_valid_http_url("https://youtu.be/abc123")
    assert not is_valid_http_url("https://")
    assert not is_valid_http_url("file:///C:/test.mp4")
