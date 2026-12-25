"""Unit tests for ProgressParser."""

from __future__ import annotations

import json

from mediaforge.domain.models.job import DownloadProgress
from mediaforge.infrastructure.engine import (
    META_PREFIX,
    POSTPROCESS_PREFIX,
    PROGRESS_PREFIX,
    AlreadyDownloadedNotice,
    CompletedMediaMeta,
    ProgressParser,
)


def test_parse_download_progress_json_normal_and_hls_fragments() -> None:
    payload = json.dumps(
        {
            "status": "downloading",
            "downloaded_bytes": 5_000_000,
            "total_bytes": 10_000_000,
            "speed": 2_500_000.0,
            "eta": 2,
        }
    )
    parsed = ProgressParser.parse_line(f"{PROGRESS_PREFIX}{payload}")
    assert isinstance(parsed, DownloadProgress)
    assert parsed.percent == 50.0
    assert parsed.downloaded_bytes == 5_000_000
    assert parsed.total_bytes == 10_000_000
    assert parsed.speed_bps == 2_500_000.0
    assert parsed.eta_seconds == 2
    assert parsed.phase == "downloading"

    # HLS fragments with unknown total bytes / speed / eta
    frag_payload = json.dumps(
        {
            "status": "downloading",
            "downloaded_bytes": 120_000,
            "total_bytes": None,
            "speed": None,
            "eta": None,
            "fragment_index": 5,
            "fragment_count": 20,
        }
    )
    frag = ProgressParser.parse_line(f"{PROGRESS_PREFIX}{frag_payload}")
    assert isinstance(frag, DownloadProgress)
    assert frag.percent == 25.0
    assert frag.fragment_index == 5
    assert frag.fragment_count == 20
    assert frag.speed_bps is None
    assert frag.eta_seconds is None


def test_parse_postprocess_json() -> None:
    line = f'{POSTPROCESS_PREFIX}{{"status": "started", "postprocessor": "ExtractAudio"}}'
    parsed = ProgressParser.parse_line(line)
    assert isinstance(parsed, DownloadProgress)
    assert parsed.percent == 100.0
    assert parsed.phase == "postprocess:ExtractAudio"


def test_parse_meta_line_with_colons_quotes_tabs_and_unicode() -> None:
    fields = [
        json.dumps("abc_123"),
        json.dumps('D:\\Music\\ReoNa\\001 - R.I.P. "ED".m4a'),
        json.dumps('ReoNa「R.I.P.」: Perish "In" Frost\tMix'),
        json.dumps("ReoNa"),
        json.dumps("Arknights: Perish in Frost"),
        json.dumps("ReoNa Official"),
        json.dumps("ReoNa Channel"),
        json.dumps(245.6),
        json.dumps("m4a"),
    ]
    line = META_PREFIX + "\t".join(fields)
    parsed = ProgressParser.parse_line(line)
    assert isinstance(parsed, CompletedMediaMeta)
    assert parsed.media_id == "abc_123"
    assert parsed.file_path == 'D:\\Music\\ReoNa\\001 - R.I.P. "ED".m4a'
    assert "ReoNa「R.I.P.」" in parsed.title
    assert parsed.artist == "ReoNa"
    assert parsed.album == "Arknights: Perish in Frost"
    assert parsed.duration == 245
    assert parsed.ext == "m4a"


def test_parse_already_downloaded_and_fallback_human_progress() -> None:
    already = ProgressParser.parse_line(
        "[download] D:\\Downloads\\Track.m4a has already been downloaded"
    )
    assert isinstance(already, AlreadyDownloadedNotice)
    assert already.file_path == "D:\\Downloads\\Track.m4a"

    fb = ProgressParser.parse_line("[download]  62.5% of ~12.40MiB at 1.20MiB/s ETA 00:04")
    assert isinstance(fb, DownloadProgress)
    assert fb.percent == 62.5
