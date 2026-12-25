"""Tests for AppPaths, SettingsStore, ProfileStore migration, and CacheStore."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from mediaforge.domain.models import DownloadProfile, MediaType
from mediaforge.infrastructure.storage import (
    AppPaths,
    CacheStore,
    ProfileStore,
    SettingsStore,
    canonicalize_url,
    deep_merge,
)


def test_app_paths_resolves_once_without_repeated_write_probes(tmp_path: Path) -> None:
    app_dir = tmp_path / "portable_app"
    app_dir.mkdir()
    (app_dir / ".portable").write_text("", encoding="utf-8")

    with patch(
        "mediaforge.infrastructure.storage.app_paths._is_writable_dir",
        wraps=lambda d: d.mkdir(parents=True, exist_ok=True) or True,
    ) as spy_probe:
        paths = AppPaths.resolve(app_dir=app_dir)
        assert spy_probe.call_count == 1
        assert paths.is_portable is True
        assert paths.data_dir == app_dir / "data"

        # Repeated property accesses must NEVER re-run writability probes
        for _ in range(25):
            _ = paths.db_path
            _ = paths.config_path
            _ = paths.profiles_path
            _ = paths.thumbnails_dir
        assert spy_probe.call_count == 1


def test_settings_store_deep_merge_and_legacy_sanitization(tmp_path: Path) -> None:
    app_dir = tmp_path / "app"
    (app_dir / "data").mkdir(parents=True)
    paths = AppPaths.resolve(app_dir=app_dir, portable_override=True)

    # Seed corrupted legacy v1 config
    legacy_cfg = {
        "general": {
            "download_folder": "C:\\PROJECT\\PersonalMediaDownloader\\data\\downloads",
            "queue_mode": "Fast (Batch)",
            "max_concurrency": 99,
        },
        "auth": {
            "use_cookies": True,
            "browser": "firefox",
        },
        "reliability": {
            "max_retries": 5,
        },
    }
    paths.config_path.write_text(json.dumps(legacy_cfg), encoding="utf-8")

    store = SettingsStore(paths)
    assert store.get("general", "queue_mode") == "fast"
    assert store.get("general", "max_concurrency") == 4
    assert store.get("general", "download_folder") == str(paths.default_downloads_dir)
    # Deep-merged defaults preserved alongside custom value
    assert store.get("reliability", "max_retries") == 5
    assert store.get("reliability", "circuit_breaker_threshold") == 5
    # Legacy cookie section stripped permanently
    assert "auth" not in store.snapshot()

    # Atomic write round-trip
    store.set("general", "queue_mode", "Safe (Sequential)")
    assert store.get("general", "queue_mode") == "safe"
    reloaded = SettingsStore(paths)
    assert reloaded.get("general", "queue_mode") == "safe"


def test_deep_merge_does_not_mutate_inputs() -> None:
    defaults = {"a": {"x": 1, "y": 2}, "b": 3}
    override = {"a": {"y": 99}}
    merged = deep_merge(defaults, override)
    assert merged == {"a": {"x": 1, "y": 99}, "b": 3}
    assert defaults["a"]["y"] == 2


def test_profile_store_migrates_legacy_root_profiles_once(tmp_path: Path) -> None:
    app_dir = tmp_path / "app"
    (app_dir / "data").mkdir(parents=True)
    legacy_profiles = {
        "Music M4A": {
            "name": "Music M4A",
            "is_builtin": True,
            "mode": "Audio",
            "audio_format": "m4a",
        },
        "Podcast MP3": {
            "name": "Podcast MP3",
            "is_builtin": False,
            "mode": "Audio",
            "audio_format": "mp3",
            "root_folder": "D:/Podcasts",
        },
    }
    (app_dir / "profiles.json").write_text(json.dumps(legacy_profiles), encoding="utf-8")

    paths = AppPaths.resolve(app_dir=app_dir, portable_override=True)
    store = ProfileStore(paths)

    assert paths.profiles_path.exists()
    migrated_custom = store.get("Podcast MP3")
    assert migrated_custom is not None
    assert migrated_custom.audio_format == "mp3"
    assert migrated_custom.output_dir == "D:/Podcasts"

    # Built-ins cannot be deleted or overwritten as custom
    assert store.delete("Music M4A") is False
    with pytest.raises(ValueError, match="built-in"):
        store.save(DownloadProfile(name="Music M4A", is_builtin=False, media_type=MediaType.VIDEO))

    # Custom profile deletion works
    assert store.delete("Podcast MP3") is True
    assert store.get("Podcast MP3") is None


def test_cache_store_canonicalization_ttl_and_thumbnail_cleanup(tmp_path: Path) -> None:
    app_dir = tmp_path / "app"
    (app_dir / "data").mkdir(parents=True)
    paths = AppPaths.resolve(app_dir=app_dir, portable_override=True)

    url_short = "https://youtu.be/dQw4w9WgXcQ?si=track123&t=42"
    url_full = "https://m.youtube.com/watch?v=dQw4w9WgXcQ&feature=share"
    assert canonicalize_url(url_short) == canonicalize_url(url_full)

    now = [1_000_000.0]
    cache = CacheStore(paths, ttl_seconds=300, clock=lambda: now[0])
    cache.set_analysis(url_short, {"id": "dQw4w9WgXcQ", "title": "Test"})

    # Hit via canonicalized equivalent URL
    hit = cache.get_analysis(url_full)
    assert hit is not None
    assert hit["id"] == "dQw4w9WgXcQ"

    # Expire via clock advance past file mtime + ttl
    now[0] = (paths.cache_dir / f"{cache._url_hash(url_short)}.json").stat().st_mtime + 400
    assert cache.get_analysis(url_full) is None

    # URL history dedupe & order
    cache.add_url_history("https://example.com/1")
    cache.add_url_history("https://example.com/2")
    cache.add_url_history("https://example.com/1")
    assert cache.get_url_history() == ["https://example.com/1", "https://example.com/2"]

    # Thumbnail clear only removes thumbnails, not JSON caches
    cache.set_analysis("https://example.com/keep", {"id": "keep"})
    thumb = cache.thumbnail_path("abc123", ".jpg")
    thumb.write_bytes(b"img")
    assert cache.find_cached_thumbnail("abc123") == thumb
    assert cache.clear_thumbnails() == 1
    assert not thumb.exists()
    assert len(list(paths.cache_dir.glob("*.json"))) == 1
