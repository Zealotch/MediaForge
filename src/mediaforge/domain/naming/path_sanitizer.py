"""Cross-platform, Windows-safe filename and path component sanitization."""

from __future__ import annotations

import re

_ILLEGAL_CHARS_RE = re.compile(r'[<>:"/\\|?*]')
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_MULTI_SPACE_RE = re.compile(r"\s+")

_WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


class PathSanitizer:
    """Pure path/filename sanitizer enforcing Windows NTFS & POSIX safety rules."""

    DEFAULT_MAX_COMPONENT_LEN = 150
    DEFAULT_MAX_PATH_LEN = 250

    @classmethod
    def sanitize_component(
        cls,
        name: str,
        *,
        replacement: str = "_",
        max_length: int = DEFAULT_MAX_COMPONENT_LEN,
        fallback: str = "Unknown",
    ) -> str:
        """Sanitize a single path component (directory name or filename without slashes)."""
        if not name:
            return fallback

        cleaned = _CONTROL_CHARS_RE.sub("", name)
        cleaned = _ILLEGAL_CHARS_RE.sub(replacement, cleaned)
        cleaned = _MULTI_SPACE_RE.sub(" ", cleaned).strip()
        cleaned = cleaned.rstrip(" .")

        if not cleaned or cleaned in (".", ".."):
            return fallback

        # Guard Windows reserved device names (e.g., CON, NUL, CON.txt, lpt1.mp3)
        stem, dot, ext = cleaned.partition(".")
        if stem.rstrip(" ").upper() in _WINDOWS_RESERVED_NAMES:
            cleaned = f"_{stem}{dot}{ext}"

        if max_length > 0 and len(cleaned) > max_length:
            cleaned = cls._trim_preserving_extension(cleaned, max_length)

        cleaned = cleaned.rstrip(" .")
        return cleaned or fallback

    @classmethod
    def sanitize_relative_path(
        cls,
        rel_path: str,
        *,
        replacement: str = "_",
        max_component_length: int = DEFAULT_MAX_COMPONENT_LEN,
    ) -> str:
        """Sanitize each segment of a slash-delimited relative path."""
        if not rel_path:
            return ""
        normalized = rel_path.replace("\\", "/")
        parts: list[str] = []
        for raw_part in normalized.split("/"):
            part = raw_part.strip()
            if not part or part in (".", ".."):
                continue
            parts.append(
                cls.sanitize_component(
                    part,
                    replacement=replacement,
                    max_length=max_component_length,
                )
            )
        return "/".join(parts)

    @classmethod
    def is_path_too_long(cls, full_path: str, *, limit: int = DEFAULT_MAX_PATH_LEN) -> bool:
        """Return True if path exceeds safe Windows MAX_PATH threshold."""
        return len(full_path) > limit

    @staticmethod
    def _trim_preserving_extension(name: str, max_length: int) -> str:
        dot_idx = name.rfind(".")
        if 0 < dot_idx < len(name) - 1:
            ext = name[dot_idx:]
            if len(ext) <= 12 and len(ext) < max_length:
                stem = name[:dot_idx][: max_length - len(ext)].rstrip(" .")
                if stem:
                    return f"{stem}{ext}"
        return name[:max_length].rstrip(" .")
