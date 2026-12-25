"""Integration tests for DownloadWorker using a fake Python yt-dlp script."""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from unittest.mock import patch

import pytest

from mediaforge.domain.models import (
    DownloadJob,
    DownloadStatus,
    ErrorCategory,
    JobConfig,
    MediaType,
)
from mediaforge.infrastructure.engine import (
    DownloadWorker,
    ResolvedBinaries,
    YtDlpCommandBuilder,
)


def _make_job(tmp_path: Path, *, audio_format: str = "m4a") -> DownloadJob:
    return DownloadJob(
        job_id="worker-job-1",
        media_id="vidXYZ",
        source_url="https://www.youtube.com/watch?v=vidXYZ",
        title="Test Song",
        config=JobConfig(
            profile_name="Music M4A",
            media_type=MediaType.AUDIO,
            format_selector="bestaudio[ext=m4a]/bestaudio",
            audio_format=audio_format,
            output_dir=str(tmp_path / "out"),
        ),
    )


@pytest.mark.integration
def test_download_worker_happy_path_extracts_meta_and_verifies_extension(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    target_file = out_dir / "Test Song.m4a"

    fake_script = tmp_path / "fake_ytdlp.py"
    fake_script.write_text(
        f"""
import json, pathlib
p = pathlib.Path(r"{target_file}")
p.write_bytes(b"fake m4a audio bytes")
prog = {{"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100, "speed": 1000}}
print("MF_PROGRESS::" + json.dumps(prog), flush=True)
pp = {{"status": "started", "postprocessor": "ExtractAudio"}}
print("MF_PP::" + json.dumps(pp), flush=True)
fields = [
    json.dumps("vidXYZ"),
    json.dumps(str(p)),
    json.dumps("Test Song"),
    json.dumps("Ado"),
    json.dumps("Kyougen"),
    json.dumps("Ado Official"),
    json.dumps("Ado Channel"),
    json.dumps(215),
    json.dumps("m4a"),
]
print("MF_META::" + "\\t".join(fields), flush=True)
""",
        encoding="utf-8",
    )

    job = _make_job(tmp_path)
    worker = DownloadWorker()
    seen_progress: list[float] = []
    seen_phases: list[DownloadStatus] = []

    with patch.object(
        YtDlpCommandBuilder,
        "build_download_command",
        return_value=([sys.executable, str(fake_script)], out_dir),
    ):
        outcome = worker.execute(
            job,
            ResolvedBinaries(ytdlp=Path(sys.executable)),
            default_output_dir=out_dir,
            on_progress=lambda prog: seen_progress.append(prog.percent),
            on_status_phase=seen_phases.append,
        )

    assert outcome.status == DownloadStatus.COMPLETED
    assert outcome.file_path == str(target_file)
    assert outcome.file_size > 0
    assert outcome.meta is not None
    assert outcome.meta.artist == "Ado"
    assert outcome.meta.album == "Kyougen"
    assert 50.0 in seen_progress
    assert DownloadStatus.POST_PROCESSING in seen_phases


@pytest.mark.integration
def test_download_worker_extension_mismatch_fails_as_process_error(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    wrong_file = out_dir / "Test Song.mp4"

    fake_script = tmp_path / "fake_wrong_ext.py"
    fake_script.write_text(
        f"""
import json, pathlib
p = pathlib.Path(r"{wrong_file}")
p.write_bytes(b"mp4 content instead of m4a")
fields = [
    json.dumps("vidXYZ"), json.dumps(str(p)), json.dumps("Test Song"),
    json.dumps(""), json.dumps(""), json.dumps(""), json.dumps(""),
    json.dumps(100), json.dumps("mp4"),
]
print("MF_META::" + "\\t".join(fields), flush=True)
""",
        encoding="utf-8",
    )

    job = _make_job(tmp_path, audio_format="m4a")
    worker = DownloadWorker()

    with patch.object(
        YtDlpCommandBuilder,
        "build_download_command",
        return_value=([sys.executable, str(fake_script)], out_dir),
    ):
        outcome = worker.execute(
            job,
            ResolvedBinaries(ytdlp=Path(sys.executable)),
            default_output_dir=out_dir,
        )

    assert outcome.status == DownloadStatus.FAILED
    assert outcome.error_category == ErrorCategory.PROCESS
    assert "mismatch" in outcome.error_message.lower()


@pytest.mark.integration
def test_download_worker_pause_preserves_part_and_cancel_deletes_part(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    dest = out_dir / "Track.m4a"
    part_file = out_dir / "Track.m4a.part"
    ytdl_file = out_dir / "Track.m4a.ytdl"

    slow_script = tmp_path / "fake_slow.py"
    slow_script.write_text(
        f"""
import pathlib, time
pathlib.Path(r"{part_file}").write_bytes(b"partial")
pathlib.Path(r"{ytdl_file}").write_bytes(b"ytdl")
print(r"[download] Destination: {dest}", flush=True)
prog = '{{"status":"downloading","downloaded_bytes":10,"total_bytes":100}}'
print("MF_PROGRESS::" + prog, flush=True)
time.sleep(30)
""",
        encoding="utf-8",
    )

    job = _make_job(tmp_path)

    # 1) PAUSE: preserves .part and .ytdl, returns PAUSED (never FAILED)
    pause_worker = DownloadWorker()
    got_progress = threading.Event()

    def _pause_once(_prog: object) -> None:
        if not got_progress.is_set():
            got_progress.set()
            threading.Thread(target=pause_worker.pause, daemon=True).start()

    with patch.object(
        YtDlpCommandBuilder,
        "build_download_command",
        return_value=([sys.executable, str(slow_script)], out_dir),
    ):
        pause_outcome = pause_worker.execute(
            job,
            ResolvedBinaries(ytdlp=Path(sys.executable)),
            default_output_dir=out_dir,
            on_progress=_pause_once,
        )

    assert pause_outcome.status == DownloadStatus.PAUSED
    assert pause_outcome.error_category is None
    assert part_file.exists()
    assert ytdl_file.exists()

    # 2) CANCEL: deletes .part and .ytdl, returns CANCELLED (never FAILED)
    cancel_worker = DownloadWorker()
    got_progress_2 = threading.Event()

    def _cancel_once(_prog: object) -> None:
        if not got_progress_2.is_set():
            got_progress_2.set()
            threading.Thread(target=cancel_worker.cancel, daemon=True).start()

    with patch.object(
        YtDlpCommandBuilder,
        "build_download_command",
        return_value=([sys.executable, str(slow_script)], out_dir),
    ):
        cancel_outcome = cancel_worker.execute(
            job,
            ResolvedBinaries(ytdlp=Path(sys.executable)),
            default_output_dir=out_dir,
            on_progress=_cancel_once,
        )

    assert cancel_outcome.status == DownloadStatus.CANCELLED
    assert not part_file.exists()
    assert not ytdl_file.exists()


@pytest.mark.integration
def test_download_worker_cleans_orphan_thumbnail_on_failure_without_touching_unrelated(
    tmp_path: Path,
) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    orphan_webp = out_dir / "Test Song.webp"
    unrelated_img = out_dir / "Unrelated Cover.webp"
    unrelated_img.write_bytes(b"keep-me")

    fail_script = tmp_path / "fake_403_with_thumb.py"
    fail_script.write_text(
        f"""
import pathlib, sys
pathlib.Path(r"{orphan_webp}").write_bytes(b"temp-thumb")
print(r"[info] Writing video thumbnail 41 to: {orphan_webp}", flush=True)
print("ERROR: unable to download video data: HTTP Error 403: Forbidden", flush=True)
sys.exit(1)
""",
        encoding="utf-8",
    )

    job = _make_job(tmp_path)
    worker = DownloadWorker()

    with patch.object(
        YtDlpCommandBuilder,
        "build_download_command",
        return_value=([sys.executable, str(fail_script)], out_dir),
    ):
        outcome = worker.execute(
            job,
            ResolvedBinaries(ytdlp=Path(sys.executable)),
            default_output_dir=out_dir,
        )

    assert outcome.status == DownloadStatus.FAILED
    assert outcome.error_category == ErrorCategory.TRANSIENT
    assert not orphan_webp.exists()
    assert unrelated_img.exists()
