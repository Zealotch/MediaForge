"""Managed subprocess runner with streaming output, timeouts, and process-tree kill."""

from __future__ import annotations

import contextlib
import logging
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from mediaforge.infrastructure.platform.platform_ops import PlatformOps

logger = logging.getLogger("mediaforge.infrastructure.process.runner")


@dataclass(frozen=True, slots=True)
class ProcessResult:
    """Outcome of a managed subprocess execution."""

    returncode: int
    stdout_lines: list[str] = field(default_factory=list)
    stderr_lines: list[str] = field(default_factory=list)
    cancelled: bool = False
    timed_out: bool = False
    duration_seconds: float = 0.0


class ProcessHandle:
    """Thread-safe handle enabling external cancellation of a running subprocess."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cancelled = False
        self._proc: subprocess.Popen[str] | None = None

    @property
    def is_cancelled(self) -> bool:
        with self._lock:
            return self._cancelled

    def attach(self, proc: subprocess.Popen[str]) -> bool:
        """Attach spawned Popen. Returns False (and immediately kills) if already cancelled."""
        with self._lock:
            self._proc = proc
            already_cancelled = self._cancelled
        if already_cancelled:
            PlatformOps.terminate_process_tree(proc)
            return False
        return True

    def detach(self) -> None:
        with self._lock:
            self._proc = None

    def cancel(self) -> None:
        """Signal cancellation and terminate the entire process tree immediately."""
        with self._lock:
            self._cancelled = True
            proc = self._proc
        if proc is not None:
            PlatformOps.terminate_process_tree(proc)


class ProcessRunner:
    """Executes external CLI processes with guaranteed cleanup and zero orphan children."""

    @staticmethod
    def run_streaming(
        args: Sequence[str],
        *,
        on_line: Callable[[str], None] | None = None,
        merge_stderr: bool = True,
        timeout_s: float | None = None,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        handle: ProcessHandle | None = None,
    ) -> ProcessResult:
        """Run subprocess streaming output line-by-line with cancellation and timeout support."""
        start = time.monotonic()
        active_handle = handle or ProcessHandle()
        if active_handle.is_cancelled:
            return ProcessResult(returncode=-1, cancelled=True, duration_seconds=0.0)

        stdout_lines: list[str] = []
        stderr_lines: list[str] = []
        timed_out_event = threading.Event()
        timer: threading.Timer | None = None

        popen_kwargs = PlatformOps.subprocess_popen_kwargs()
        stderr_target = subprocess.STDOUT if merge_stderr else subprocess.PIPE

        proc = subprocess.Popen(
            list(args),
            stdout=subprocess.PIPE,
            stderr=stderr_target,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(cwd) if cwd else None,
            env=env,
            **popen_kwargs,
        )

        if not active_handle.attach(proc):
            return ProcessResult(
                returncode=proc.returncode if proc.returncode is not None else -1,
                cancelled=True,
                duration_seconds=time.monotonic() - start,
            )

        def _on_timeout() -> None:
            timed_out_event.set()
            logger.warning("Subprocess timed out after %.1fs: %s", timeout_s or 0.0, args[0])
            PlatformOps.terminate_process_tree(proc)

        if timeout_s is not None and timeout_s > 0:
            timer = threading.Timer(timeout_s, _on_timeout)
            timer.daemon = True
            timer.start()

        stderr_thread: threading.Thread | None = None
        if not merge_stderr and proc.stderr is not None:

            def _drain_stderr() -> None:
                assert proc.stderr is not None
                for err_line in iter(proc.stderr.readline, ""):
                    cleaned_err = err_line.rstrip("\r\n")
                    stderr_lines.append(cleaned_err)

            stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
            stderr_thread.start()

        try:
            if proc.stdout is not None:
                for raw_line in iter(proc.stdout.readline, ""):
                    if active_handle.is_cancelled or timed_out_event.is_set():
                        break
                    line = raw_line.rstrip("\r\n")
                    stdout_lines.append(line)
                    if on_line is not None:
                        on_line(line)
        except Exception:
            PlatformOps.terminate_process_tree(proc)
            raise
        finally:
            if timer is not None:
                timer.cancel()
            if active_handle.is_cancelled or timed_out_event.is_set():
                PlatformOps.terminate_process_tree(proc)
            if proc.stdout is not None:
                with contextlib.suppress(OSError):
                    proc.stdout.close()
            if stderr_thread is not None:
                stderr_thread.join(timeout=2.0)
            if proc.stderr is not None:
                with contextlib.suppress(OSError):
                    proc.stderr.close()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                PlatformOps.terminate_process_tree(proc)
            active_handle.detach()

        return ProcessResult(
            returncode=proc.returncode if proc.returncode is not None else -1,
            stdout_lines=stdout_lines,
            stderr_lines=stderr_lines,
            cancelled=active_handle.is_cancelled,
            timed_out=timed_out_event.is_set(),
            duration_seconds=time.monotonic() - start,
        )

    @classmethod
    def run_capture(
        cls,
        args: Sequence[str],
        *,
        timeout_s: float | None = 30.0,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        handle: ProcessHandle | None = None,
    ) -> ProcessResult:
        """Run subprocess capturing stdout and stderr separately."""
        return cls.run_streaming(
            args,
            on_line=None,
            merge_stderr=False,
            timeout_s=timeout_s,
            cwd=cwd,
            env=env,
            handle=handle,
        )
