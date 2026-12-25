"""Integration tests for DownloadRepository and DatabaseManager."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from mediaforge.domain.models import (
    DownloadJob,
    DownloadStatus,
    ErrorCategory,
    FileStatus,
    JobConfig,
    MediaType,
    StorageMode,
)
from mediaforge.infrastructure.persistence import DatabaseManager, DownloadRepository


def _make_job(
    job_id: str,
    *,
    media_id: str | None = None,
    title: str = "Track",
    status: DownloadStatus = DownloadStatus.QUEUED,
    media_type: MediaType = MediaType.AUDIO,
    audio_format: str = "m4a",
    artist: str = "Artist",
    album: str = "Album",
) -> DownloadJob:
    return DownloadJob(
        job_id=job_id,
        media_id=media_id or f"mid_{job_id}",
        source_url=f"https://www.youtube.com/watch?v={media_id or job_id}",
        title=title,
        artist=artist,
        album=album,
        playlist_id="PL_TEST",
        playlist_title="Test Playlist",
        status=status,
        config=JobConfig(
            profile_name="Music M4A" if media_type == MediaType.AUDIO else "Video 1080p",
            media_type=media_type,
            format_selector="bestaudio[ext=m4a]/bestaudio",
            audio_format=audio_format,
            storage_mode=StorageMode.ORGANIZE_AUTO,
            output_dir="D:/Music",
            folder_template="%(artist)s/%(album)s",
            filename_template="%(playlist_index)03d - %(title)s.%(ext)s",
            retry_count=4,
            concurrent_fragments=2,
        ),
    )


@pytest.mark.integration
def test_batch_insert_ordering_and_config_roundtrip(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "repo.db")
    db.initialize()
    repo = DownloadRepository(db)

    jobs = [_make_job(f"j{i}", title=f"Song {i}") for i in range(1, 6)]
    assert repo.add_many(jobs) == 5

    queued = repo.list_queue()
    assert [j.job_id for j in queued] == ["j1", "j2", "j3", "j4", "j5"]
    assert [j.queue_position for j in queued] == [1, 2, 3, 4, 5]
    assert queued[0].artist == "Artist"
    assert queued[0].album == "Album"
    assert queued[0].playlist_id == "PL_TEST"
    assert queued[0].config.storage_mode == StorageMode.ORGANIZE_AUTO
    assert queued[0].config.concurrent_fragments == 2

    # Reorder persists cleanly
    repo.reorder_queue(["j5", "j3", "j1", "j4", "j2"])
    assert [j.job_id for j in repo.list_queue()] == ["j5", "j3", "j1", "j4", "j2"]


@pytest.mark.integration
def test_allowlist_blocks_disallowed_update_columns(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "allowlist.db")
    db.initialize()
    repo = DownloadRepository(db)
    repo.add(_make_job("j1"))

    with pytest.raises(ValueError, match="Disallowed update column"):
        repo.update_status("j1", DownloadStatus.FAILED, injected_col="boom")

    with pytest.raises(ValueError, match="Disallowed update column"):
        repo.update_fields("j1", **{"status = 'Hacked'; --": "x"})

    # Valid allowlisted update succeeds
    repo.update_status(
        "j1",
        DownloadStatus.FAILED,
        error_category=ErrorCategory.TRANSIENT,
        error_message="HTTP 403 Forbidden",
        attempt_count=1,
        total_attempts=1,
    )
    loaded = repo.get("j1")
    assert loaded is not None
    assert loaded.status == DownloadStatus.FAILED
    assert loaded.error_category == ErrorCategory.TRANSIENT
    assert loaded.attempt_count == 1
    assert loaded.total_attempts == 1


@pytest.mark.integration
def test_recover_interrupted_jobs_on_startup(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "recovery.db")
    db.initialize()
    repo = DownloadRepository(db)

    repo.add_many(
        [
            _make_job("dl", status=DownloadStatus.DOWNLOADING),
            _make_job("pp", status=DownloadStatus.POST_PROCESSING),
            _make_job("rt", status=DownloadStatus.RETRYING),
            _make_job("done", status=DownloadStatus.COMPLETED),
            _make_job("fail", status=DownloadStatus.FAILED),
            _make_job("canc", status=DownloadStatus.CANCELLED),
        ]
    )

    recovered = repo.recover_interrupted_jobs()
    assert recovered == 3

    for jid in ("dl", "pp", "rt"):
        job = repo.get(jid)
        assert job is not None
        assert job.status == DownloadStatus.QUEUED
        assert "Recovered" in job.error_message

    assert repo.get("done").status == DownloadStatus.COMPLETED  # type: ignore[union-attr]
    assert repo.get("fail").status == DownloadStatus.FAILED  # type: ignore[union-attr]
    assert repo.get("canc").status == DownloadStatus.CANCELLED  # type: ignore[union-attr]


@pytest.mark.integration
def test_history_library_chunked_lookup_clear_and_backup(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "full.db")
    db.initialize()
    repo = DownloadRepository(db)

    active = _make_job("active1", media_id="m_active", status=DownloadStatus.QUEUED)
    comp_audio = _make_job("c1", media_id="m_c1", title="Ado Song", status=DownloadStatus.COMPLETED)
    comp_audio.file_path = "D:/Music/Ado.m4a"
    comp_audio.file_size = 5_000_000
    comp_audio.file_status = FileStatus.AVAILABLE

    comp_video = _make_job(
        "c2",
        media_id="m_c2",
        title="Clip",
        status=DownloadStatus.COMPLETED,
        media_type=MediaType.VIDEO,
        audio_format="",
    )
    comp_video.file_path = "D:/Video/Clip.mp4"
    comp_video.file_size = 50_000_000

    failed = _make_job("f1", media_id="m_f1", title="Broken", status=DownloadStatus.FAILED)
    repo.add_many([active, comp_audio, comp_video, failed])

    # History excludes active queue
    hist = repo.list_history()
    assert {j.job_id for j in hist} == {"c1", "c2", "f1"}
    assert [j.job_id for j in repo.list_history(query="Ado")] == ["c1"]
    assert [j.job_id for j in repo.list_history(status=DownloadStatus.FAILED)] == ["f1"]

    # Library filters by media type & format
    assert [j.job_id for j in repo.list_library(media_type=MediaType.AUDIO)] == ["c1"]
    assert [j.job_id for j in repo.list_library(format_filter="mp4")] == ["c2"]

    # Chunked lookup handles >500 IDs cleanly
    many_ids = [f"nonexistent_{i}" for i in range(600)] + ["m_c1", "m_c2"]
    found = repo.find_by_media_ids(many_ids)
    assert set(found.keys()) == {"m_c1", "m_c2"}

    # WAL-safe backup & integrity check
    backup_path = tmp_path / "backup" / "snapshot.db"
    db.backup_to(backup_path)
    assert backup_path.exists()
    bconn = sqlite3.connect(str(backup_path))
    assert bconn.execute("SELECT COUNT(*) FROM downloads").fetchone()[0] == 4
    bconn.close()

    ok, msg = db.integrity_check()
    assert ok is True
    assert msg == "ok"

    # clear_history preserves active queue
    removed = repo.clear_history()
    assert removed == 3
    assert [j.job_id for j in repo.list_queue()] == ["active1"]
