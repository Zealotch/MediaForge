"""Integration tests for ProcessRunner (process-tree cancellation, timeout) and BinaryResolver."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from mediaforge.infrastructure.engine import BinaryResolver
from mediaforge.infrastructure.platform import PlatformOps
from mediaforge.infrastructure.process import ProcessHandle, ProcessRunner
from mediaforge.infrastructure.storage import AppPaths, SettingsStore


def _pid_is_alive(pid: int) -> bool:
    if sys.platform == "win32":
        res = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            creationflags=PlatformOps.subprocess_creation_flags(),
            check=False,
        )
        return str(pid) in res.stdout
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


@pytest.mark.integration
def test_process_runner_streaming_and_capture() -> None:
    seen: list[str] = []
    res = ProcessRunner.run_streaming(
        [sys.executable, "-c", "print('line1'); print('line2')"],
        on_line=seen.append,
        timeout_s=10.0,
    )
    assert res.returncode == 0
    assert res.cancelled is False
    assert res.timed_out is False
    assert seen == ["line1", "line2"]

    cap = ProcessRunner.run_capture(
        [sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr)"],
        timeout_s=10.0,
    )
    assert cap.returncode == 0
    assert cap.stdout_lines == ["out"]
    assert cap.stderr_lines == ["err"]


@pytest.mark.integration
def test_process_runner_timeout_kills_process() -> None:
    res = ProcessRunner.run_streaming(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        timeout_s=0.4,
    )
    assert res.timed_out is True
    assert res.duration_seconds < 5.0


@pytest.mark.integration
def test_process_runner_cancel_kills_entire_process_tree(tmp_path: Path) -> None:
    """Spawn a parent Python process that spawns a sleeping grandchild, then cancel()."""
    pid_file = tmp_path / "grandchild.pid"
    parent_script = (
        "import subprocess, sys, time; "
        f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
        f"open(r'{pid_file}', 'w').write(str(p.pid)); "
        "print('READY', flush=True); "
        "time.sleep(60)"
    )

    handle = ProcessHandle()
    ready = threading.Event()

    def _on_line(line: str) -> None:
        if line == "READY":
            ready.set()

    def _canceller() -> None:
        assert ready.wait(timeout=5.0)
        handle.cancel()

    canceller_thread = threading.Thread(target=_canceller, daemon=True)
    canceller_thread.start()

    res = ProcessRunner.run_streaming(
        [sys.executable, "-c", parent_script],
        on_line=_on_line,
        timeout_s=15.0,
        handle=handle,
    )
    canceller_thread.join(timeout=5.0)

    assert res.cancelled is True
    assert pid_file.exists()
    grandchild_pid = int(pid_file.read_text(encoding="utf-8").strip())

    # Allow brief OS cleanup window and assert grandchild is truly terminated
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and _pid_is_alive(grandchild_pid):
        time.sleep(0.1)
    assert _pid_is_alive(grandchild_pid) is False


@pytest.mark.integration
def test_binary_resolver_precedence_and_probe(tmp_path: Path) -> None:
    app_dir = tmp_path / "app"
    (app_dir / "data").mkdir(parents=True)
    (app_dir / "bin").mkdir(parents=True)

    paths = AppPaths.resolve(app_dir=app_dir, portable_override=True)
    settings = SettingsStore(paths)
    # Point custom ytdlp setting at sys.executable to test custom precedence + real probe
    settings.set("paths", "ytdlp", sys.executable)

    resolver = BinaryResolver(paths, settings)
    status = resolver.probe_binary(
        "yt-dlp",
        "--version",
        required=True,
        setting_key="ytdlp",
        timeout_s=5.0,
    )
    assert status.available is True
    assert status.source == "custom"
    assert "Python" in status.version

    missing = resolver.probe_binary(
        "nonexistent_binary_xyz",
        "--version",
        required=False,
        timeout_s=2.0,
    )
    assert missing.available is False
    assert missing.source == "missing"
