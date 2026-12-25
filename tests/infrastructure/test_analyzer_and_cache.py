"""Tests for YtDlpAnalyzer canonical URL caching, parsing, and cancellation."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from mediaforge.infrastructure.engine import (
    AnalysisCancelledError,
    ResolvedBinaries,
    YtDlpAnalyzer,
)
from mediaforge.infrastructure.process import ProcessHandle, ProcessResult
from mediaforge.infrastructure.storage import AppPaths, CacheStore


def _cache(tmp_path: Path) -> CacheStore:
    app_dir = tmp_path / "app"
    (app_dir / "data").mkdir(parents=True)
    paths = AppPaths.resolve(app_dir=app_dir, portable_override=True)
    return CacheStore(paths, ttl_seconds=1800)


def test_analyzer_canonical_url_cache_hit_and_single_media_parsing(tmp_path: Path) -> None:
    cache = _cache(tmp_path)
    analyzer = YtDlpAnalyzer(cache)

    payload = {
        "id": "abc123",
        "_type": "video",
        "title": "Sample Track",
        "webpage_url": "https://www.youtube.com/watch?v=abc123",
        "uploader": "UploaderName",
        "channel": "ChannelName",
        "artist": "Real Artist",
        "album": "Real Album",
        "duration": 180,
        "thumbnail": "https://img.example/thumb.jpg",
        "extractor": "youtube",
        "extractor_key": "Youtube",
        "formats": [
            {
                "format_id": "137",
                "ext": "mp4",
                "width": 1920,
                "height": 1080,
                "fps": 60,
                "vcodec": "avc1",
                "acodec": "none",
                "tbr": 3500,
                "filesize": 12000000,
            },
            {
                "format_id": "140",
                "ext": "m4a",
                "vcodec": "none",
                "acodec": "mp4a.40.2",
                "abr": 128,
                "filesize": 3000000,
            },
        ],
    }

    mock_res = ProcessResult(returncode=0, stdout_lines=[json.dumps(payload)])
    bins = ResolvedBinaries(ytdlp=Path("yt-dlp.exe"))

    with patch(
        "mediaforge.infrastructure.engine.ytdlp_analyzer.ProcessRunner.run_capture",
        return_value=mock_res,
    ) as spy_run:
        first = analyzer.analyze("https://youtu.be/abc123?si=tracker99", bins)
        # Second call with canonical youtube.com watch URL MUST hit cache (0 extra subprocesses!)
        second = analyzer.analyze("https://www.youtube.com/watch?v=abc123&feature=share", bins)
        assert spy_run.call_count == 1

    assert first.media_id == "abc123"
    assert first.artist == "Real Artist"
    assert first.album == "Real Album"
    assert len(first.formats) == 2
    assert first.formats[0].stream_type == "video_only"
    assert first.formats[1].stream_type == "audio_only"
    assert second.title == "Sample Track"


def test_analyzer_playlist_parsing_and_cancellation(tmp_path: Path) -> None:
    cache = _cache(tmp_path)
    analyzer = YtDlpAnalyzer(cache)
    bins = ResolvedBinaries(ytdlp=Path("yt-dlp.exe"))

    playlist_payload = {
        "id": "PL999",
        "_type": "playlist",
        "title": "My Playlist",
        "uploader": "Curator",
        "extractor": "youtube:tab",
        "entries": [
            {"id": "v1", "title": "Song 1", "duration": 120, "uploader": "Art1"},
            {"id": "v2", "title": "[Private video]", "duration": None},
            {"id": "v3", "title": "Song 3", "duration": 200, "uploader": "Art3"},
        ],
    }
    with patch(
        "mediaforge.infrastructure.engine.ytdlp_analyzer.ProcessRunner.run_capture",
        return_value=ProcessResult(returncode=0, stdout_lines=[json.dumps(playlist_payload)]),
    ):
        info = analyzer.analyze("https://www.youtube.com/playlist?list=PL999", bins)

    assert info.is_playlist is True
    assert info.playlist_info is not None
    assert info.playlist_info.playlist_id == "PL999"
    assert info.playlist_info.total_items == 3
    assert info.playlist_info.available_items == 2
    assert info.playlist_info.unavailable_items == 1
    assert info.playlist_items[1].available is False

    # Cancellation raises AnalysisCancelledError
    handle = ProcessHandle()
    handle.cancel()
    with (
        patch(
            "mediaforge.infrastructure.engine.ytdlp_analyzer.ProcessRunner.run_capture",
            return_value=ProcessResult(returncode=-1, cancelled=True),
        ),
        pytest.raises(AnalysisCancelledError),
    ):
        analyzer.analyze("https://www.youtube.com/watch?v=cancel_me", bins, handle=handle)
