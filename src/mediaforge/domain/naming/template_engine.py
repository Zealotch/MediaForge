"""Pure output template evaluator and yt-dlp template compiler."""

from __future__ import annotations

import re
from pathlib import PurePath
from typing import Any

from mediaforge.domain.models.enums import StorageMode
from mediaforge.domain.naming.path_sanitizer import PathSanitizer

_TEMPLATE_VAR_RE = re.compile(r"%\(([^)]+)\)([0-9]*[a-zA-Z])")
_PLAYLIST_INDEX_RE = re.compile(r"%\(playlist_index(?:\|[^)]*)?\)[0-9]*[a-zA-Z]")

_YTDLP_FALLBACK_REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"%\(artist\)s"), "%(artist,uploader|Unknown Artist)s"),
    (re.compile(r"%\(album\)s"), "%(album,playlist_title|Unknown Album)s"),
    (re.compile(r"%\(channel\)s"), "%(channel,uploader|Unknown Channel)s"),
)


class TemplateEngine:
    """Pure template evaluation for UI previews and yt-dlp `-o` template generation."""

    @classmethod
    def evaluate_preview(cls, template: str, context: dict[str, Any]) -> str:
        """Evaluate a yt-dlp-style template into a sanitized relative path preview."""
        if not template:
            return ""

        def _replace(match: re.Match[str]) -> str:
            inner = match.group(1)
            fmt = match.group(2)

            parts = inner.split("|", 1)
            fields = [f.strip() for f in parts[0].split(",")]
            default = parts[1] if len(parts) > 1 else "Unknown"

            for field_name in fields:
                val = context.get(field_name)
                if val is not None and val != "":
                    try:
                        if "d" in fmt:
                            return f"%{fmt}" % int(val)
                        return f"%{fmt}" % str(val)
                    except (TypeError, ValueError):
                        return str(val)
            return default

        rendered = _TEMPLATE_VAR_RE.sub(_replace, template)
        return PathSanitizer.sanitize_relative_path(rendered)

    @classmethod
    def resolve_preview_path(
        cls,
        *,
        root_folder: str,
        storage_mode: StorageMode,
        folder_template: str,
        filename_template: str,
        context: dict[str, Any],
        fallback_title: str = "Untitled",
        ext: str = "ext",
    ) -> str:
        """Compute a pure preview output path string without touching the filesystem."""
        ctx = dict(context)
        ctx.setdefault("title", fallback_title)
        ctx.setdefault("ext", ext)

        folder_part = (
            cls.evaluate_preview(folder_template, ctx)
            if storage_mode == StorageMode.ORGANIZE_AUTO and folder_template
            else ""
        )
        if filename_template:
            filename_part = cls.evaluate_preview(filename_template, ctx)
        else:
            safe_title = PathSanitizer.sanitize_component(str(ctx.get("title") or fallback_title))
            safe_ext = PathSanitizer.sanitize_component(ext, fallback="ext")
            filename_part = f"{safe_title}.{safe_ext}"

        base = PurePath(root_folder) if root_folder else PurePath("Downloads")
        if folder_part:
            return str(base / PurePath(folder_part) / filename_part)
        return str(base / filename_part)

    @classmethod
    def translate_to_ytdlp(cls, template: str) -> str:
        """Rewrite simple template tokens into yt-dlp tokens with safe fallbacks."""
        if not template:
            return ""
        translated = template
        for pattern, replacement in _YTDLP_FALLBACK_REPLACEMENTS:
            translated = pattern.sub(replacement, translated)
        return translated

    @classmethod
    def strip_playlist_index(cls, template: str) -> str:
        """Remove `%(playlist_index)...` tokens and clean leftover separator prefixes."""
        if not template:
            return ""
        stripped = _PLAYLIST_INDEX_RE.sub("", template)
        stripped = re.sub(r"^\s*[-_.]+\s*", "", stripped)
        return stripped.strip()

    @classmethod
    def inject_playlist_index(cls, filename_template: str, index: int, *, pad: int = 3) -> str:
        """Replace or prepend a deterministic zero-padded playlist index prefix."""
        base = filename_template.strip() or "%(title)s.%(ext)s"
        if index <= 0:
            return cls.strip_playlist_index(base) or "%(title)s.%(ext)s"

        prefix = f"{index:0{pad}d}"
        if _PLAYLIST_INDEX_RE.search(base):
            return _PLAYLIST_INDEX_RE.sub(prefix, base)
        return f"{prefix} - {base}"
