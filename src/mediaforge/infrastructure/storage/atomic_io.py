"""Atomic file writing helpers preventing truncated/corrupted JSON on crash."""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any


def atomic_write_text(path: Path, content: str, *, encoding: str = "utf-8") -> None:
    """Write text atomically to `path` via same-directory temp file + `os.replace()`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding=encoding,
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            with contextlib.suppress(OSError):
                tmp_path.unlink()
        raise


def atomic_write_json(path: Path, payload: Any, *, indent: int = 4) -> None:
    """Serialize `payload` as UTF-8 JSON and atomically replace `path`."""
    serialized = json.dumps(payload, indent=indent, ensure_ascii=False)
    atomic_write_text(path, serialized + "\n")
