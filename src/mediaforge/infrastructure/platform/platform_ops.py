"""OS-specific platform abstraction (Windows-first v2.0, Linux-ready POSIX fallback)."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger("mediaforge.infrastructure.platform")


class PlatformOps:
    """Encapsulates all OS-specific calls behind a single cross-platform interface."""

    @staticmethod
    def is_windows() -> bool:
        return sys.platform == "win32"

    @staticmethod
    def executable_name(base_name: str) -> str:
        """Append `.exe` on Windows if not already present."""
        if sys.platform == "win32" and not base_name.lower().endswith(".exe"):
            return f"{base_name}.exe"
        return base_name

    @staticmethod
    def subprocess_creation_flags() -> int:
        """Return OS-appropriate subprocess creation flags (hides console on Windows)."""
        if sys.platform == "win32":
            return int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
        return 0

    @classmethod
    def subprocess_popen_kwargs(cls) -> dict[str, Any]:
        """Return keyword arguments for `subprocess.Popen` supporting process-tree isolation."""
        if sys.platform == "win32":
            return {"creationflags": cls.subprocess_creation_flags()}
        return {"start_new_session": True}

    @classmethod
    def terminate_process_tree(
        cls,
        proc: subprocess.Popen[Any],
        *,
        timeout_s: float = 3.0,
    ) -> None:
        """Forcefully terminate a subprocess and all of its descendant processes.

        Uses `taskkill /F /T /PID` with `CREATE_NO_WINDOW` on Windows so termination
        works reliably even in `--noconsole` PyInstaller builds where
        `GenerateConsoleCtrlEvent` silently fails. Uses `os.killpg` on POSIX.
        """
        if proc.poll() is not None:
            return

        pid = proc.pid
        if sys.platform == "win32":
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=max(2.0, timeout_s),
                    creationflags=cls.subprocess_creation_flags(),
                    check=False,
                )
            except Exception as exc:
                logger.warning("taskkill failed for PID %s: %s", pid, exc)
            try:
                proc.wait(timeout=timeout_s)
                return
            except subprocess.TimeoutExpired:
                logger.warning("Process %s still alive after taskkill; falling back to kill()", pid)
            try:
                proc.kill()
                proc.wait(timeout=2.0)
            except Exception as exc:
                logger.debug("Fallback proc.kill() error for PID %s: %s", pid, exc)
            return

        # POSIX path (Linux/macOS)
        import signal

        try:
            pgid = os.getpgid(pid)
            os.killpg(pgid, signal.SIGTERM)
            proc.wait(timeout=timeout_s)
            return
        except ProcessLookupError:
            return
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(pid), signal.SIGKILL)
                proc.wait(timeout=2.0)
            except Exception as exc:
                logger.debug("POSIX SIGKILL fallback error for PID %s: %s", pid, exc)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=2.0)
            except Exception as exc:
                logger.debug("Fallback proc.kill() error for PID %s: %s", pid, exc)

    @classmethod
    def open_file(cls, path: Path) -> bool:
        """Open a file with the OS default application without blocking the caller."""
        if not path.exists():
            return False
        try:
            if sys.platform == "win32":
                os.startfile(str(path))
                return True
            opener = "open" if sys.platform == "darwin" else "xdg-open"
            subprocess.Popen(
                [opener, str(path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except Exception as exc:
            logger.warning("Failed to open file %s: %s", path, exc)
            return False

    @classmethod
    def reveal_in_file_manager(cls, path: Path) -> bool:
        """Reveal a file or directory in the OS file manager (non-blocking)."""
        if not path.exists():
            return False
        try:
            if sys.platform == "win32":
                norm = os.path.normpath(str(path))
                if path.is_dir():
                    subprocess.Popen(["explorer", norm])
                else:
                    subprocess.Popen(["explorer", "/select,", norm])
                return True
            target = path if path.is_dir() else path.parent
            opener = "open" if sys.platform == "darwin" else "xdg-open"
            subprocess.Popen(
                [opener, str(target)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except Exception as exc:
            logger.warning("Failed to reveal path %s: %s", path, exc)
            return False

    @staticmethod
    def set_app_user_model_id(app_id: str) -> None:
        """Set Windows taskbar grouping AppUserModelID; no-op on non-Windows."""
        if sys.platform != "win32":
            return
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
        except Exception as exc:
            logger.debug("Failed to set AppUserModelID %s: %s", app_id, exc)

    @staticmethod
    def apply_window_theme(hwnd: int, is_dark: bool) -> None:
        """Best-effort Windows DWM immersive dark/light titlebar sync; no-op on non-Windows."""
        if sys.platform != "win32" or hwnd <= 0:
            return
        try:
            import ctypes

            dwmapi = ctypes.windll.dwmapi
            value = ctypes.c_int(1 if is_dark else 0)
            size = ctypes.sizeof(value)
            # DWMWA_USE_IMMERSIVE_DARK_MODE: 20 on Win10 20H1+/Win11, fallback 19 on older Win10
            res = dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 20, ctypes.byref(value), size)
            if res != 0:
                dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 19, ctypes.byref(value), size)
        except Exception as exc:
            logger.debug("Could not apply DWM window theme (hwnd=%s): %s", hwnd, exc)
