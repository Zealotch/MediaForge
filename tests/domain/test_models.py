"""Tests for domain models serialization and legacy compatibility."""

from __future__ import annotations

from mediaforge.domain.models import (
    DownloadProfile,
    DownloadStatus,
    JobConfig,
    MediaType,
    StorageMode,
    builtin_profiles,
)


def test_download_profile_v2_round_trip() -> None:
    original = DownloadProfile(
        name="HiFi Opus",
        is_builtin=False,
        media_type=MediaType.AUDIO,
        audio_format="opus",
        audio_bitrate="192",
        audio_channels="Stereo",
        audio_normalization=True,
        metadata_enabled=True,
        cover_enabled=True,
        use_playlist_as_album=False,
        save_thumbnail_separately=False,
        write_info_json=False,
        storage_mode=StorageMode.ORGANIZE_AUTO,
        output_dir="D:/Music",
        folder_template="%(artist)s/%(album)s",
        filename_template="%(playlist_index)03d - %(title)s.%(ext)s",
        retry_count=5,
        concurrent_fragments=4,
    )
    restored = DownloadProfile.from_dict(original.to_dict())
    assert restored == original
    assert restored.expected_extension() == "opus"


def test_download_profile_migrates_legacy_v1_dict() -> None:
    legacy = {
        "name": "Legacy Custom",
        "is_builtin": False,
        "mode": "Audio",
        "audio_format": "m4a",
        "root_folder": "D:/LegacyMusic",
        "ytdlp_advanced": {
            "retry_count": "4",
            "concurrent_fragments": "2",
            "write_info_json": True,
        },
        "video_codec": "H.264",  # dead v1 field ignored cleanly
    }
    p = DownloadProfile.from_dict(legacy)
    assert p.media_type == MediaType.AUDIO
    assert p.output_dir == "D:/LegacyMusic"
    assert p.retry_count == 4
    assert p.concurrent_fragments == 2
    assert p.write_info_json is True


def test_builtin_music_m4a_invariants() -> None:
    builtins = {p.name: p for p in builtin_profiles()}
    m4a = builtins["Music M4A"]
    assert m4a.is_builtin is True
    assert m4a.media_type == MediaType.AUDIO
    assert m4a.audio_format == "m4a"
    assert m4a.metadata_enabled is True
    assert m4a.cover_enabled is True
    assert m4a.write_info_json is False
    assert m4a.save_thumbnail_separately is False
    assert m4a.expected_extension() == "m4a"


def test_job_config_json_round_trip_and_resilience() -> None:
    m4a = next(p for p in builtin_profiles() if p.name == "Music M4A")
    cfg = JobConfig.from_profile(
        m4a,
        format_selector="bestaudio[ext=m4a]/bestaudio",
        output_dir_override="D:/Audio",
    )
    raw = cfg.to_json()
    restored = JobConfig.from_json(raw)
    assert restored == cfg
    assert restored.expected_extension() == "m4a"

    # Malformed JSON falls back safely to defaults
    fallback = JobConfig.from_json("{not valid json")
    assert fallback.profile_name == "Custom"


def test_download_status_legacy_parsing() -> None:
    assert DownloadStatus.from_raw("Waiting") == DownloadStatus.QUEUED
    assert DownloadStatus.from_raw("Processing") == DownloadStatus.POST_PROCESSING
    assert DownloadStatus.from_raw("Completed") == DownloadStatus.COMPLETED
    assert DownloadStatus.from_raw("Skipped") == DownloadStatus.SKIPPED
    assert DownloadStatus.SKIPPED.is_terminal is True
    assert DownloadStatus.from_raw("Retrying") == DownloadStatus.RETRYING
