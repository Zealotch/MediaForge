"""Structured logging, secret redaction, and crash log reporting."""

from __future__ import annotations

import contextlib
import logging
import platform
import re
import sys
import traceback
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType

_ROOT_LOGGER_NAME = "mediaforge"
_initialized_log_dir: Path | None = None

_REDACT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(--cookies(?:-from-browser)?\s+)(\S+)", re.IGNORECASE), r"\1***REDACTED***"),
    (re.compile(r"(cookie\s*[:=]\s*)([^\s;]+)", re.IGNORECASE), r"\1***REDACTED***"),
    (
        re.compile(r"(authorization\s*[:=]\s*(?:bearer\s+)?)(\S+)", re.IGNORECASE),
        r"\1***REDACTED***",
    ),
    (re.compile(r"((?:access_)?token\s*[:=]\s*)([^\s&;]+)", re.IGNORECASE), r"\1***REDACTED***"),
)


class SensitiveDataFormatter(logging.Formatter):
    """Logging formatter that redacts cookies, auth headers, and tokens."""

    def format(self, record: logging.LogRecord) -> str:
        rendered = super().format(record)
        for pattern, replacement in _REDACT_PATTERNS:
            rendered = pattern.sub(replacement, rendered)
        return rendered


def setup_logging(
    log_dir: Path,
    *,
    console: bool = True,
    install_excepthook: bool = True,
    level: int = logging.DEBUG,
    app_version: str = "2.0.0a0",
) -> logging.Logger:
    """Configure singleton `mediaforge` logger with rotating file output and crash hook."""
    global _initialized_log_dir

    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(_ROOT_LOGGER_NAME)
    logger.setLevel(level)

    if _initialized_log_dir == log_dir and logger.handlers:
        return logger

    # Close and replace existing handlers if re-initialized with a new directory
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        with contextlib.suppress(Exception):
            handler.close()

    formatter = SensitiveDataFormatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")

    log_file = log_dir / "app.log"
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    if console:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(logging.INFO)
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    logger.propagate = False

    if install_excepthook:

        def _handle_exception(
            exc_type: type[BaseException],
            exc_value: BaseException,
            exc_tb: TracebackType | None,
        ) -> None:
            if issubclass(exc_type, KeyboardInterrupt):
                sys.__excepthook__(exc_type, exc_value, exc_tb)
                return
            logger.error("Uncaught exception", exc_info=(exc_type, exc_value, exc_tb))
            write_crash_report(log_dir, exc_type, exc_value, exc_tb, app_version=app_version)

        sys.excepthook = _handle_exception

    _initialized_log_dir = log_dir
    logger.info("MediaForge logging initialized (dir=%s)", log_dir)
    return logger


def write_crash_report(
    log_dir: Path,
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_tb: TracebackType | None,
    *,
    app_version: str = "2.0.0a0",
) -> Path | None:
    """Write a standalone crash report file in `log_dir`."""
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        crash_file = log_dir / f"crash-{stamp}.txt"
        with crash_file.open("w", encoding="utf-8") as fh:
            fh.write("MediaForge Crash Report\n")
            fh.write(f"Version: {app_version}\n")
            fh.write(f"Time: {stamp}\n")
            fh.write(
                f"OS: {platform.system()} {platform.release()} ({platform.architecture()[0]})\n"
            )
            fh.write("-" * 48 + "\n")
            traceback.print_exception(exc_type, exc_value, exc_tb, file=fh)
        return crash_file
    except Exception:
        return None


def get_logger(name: str = _ROOT_LOGGER_NAME) -> logging.Logger:
    """Return a child logger under the `mediaforge` hierarchy."""
    if name == _ROOT_LOGGER_NAME or name.startswith(f"{_ROOT_LOGGER_NAME}."):
        return logging.getLogger(name)
    return logging.getLogger(f"{_ROOT_LOGGER_NAME}.{name}")


def clear_log_file(log_dir: Path) -> bool:
    """Truncate `app.log` safely after flushing active handlers."""
    log_file = log_dir / "app.log"
    logger = logging.getLogger(_ROOT_LOGGER_NAME)
    for handler in logger.handlers:
        with contextlib.suppress(Exception):
            handler.flush()
    try:
        log_file.write_text("", encoding="utf-8")
        return True
    except OSError as exc:
        logger.warning("Failed to clear log file %s: %s", log_file, exc)
        return False
