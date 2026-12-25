"""External binary resolver and health prober (yt-dlp, ffmpeg, ffprobe, JS runtime)."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from mediaforge.infrastructure.platform.platform_ops import PlatformOps
from mediaforge.infrastructure.storage.app_paths import AppPaths
from mediaforge.infrastructure.storage.settings_store import SettingsStore

logger = logging.getLogger("mediaforge.infrastructure.engine.binary_resolver")

_FFMPEG_VER_RE = re.compile(r"^(?:ffmpeg|ffprobe)\s+version\s+(\S+)", re.IGNORECASE)


def _clean_version_line(name: str, first_line: str) -> str:
    """Extract concise version token (e.g. stripping FFmpeg copyright banner)."""
    cleaned = first_line.strip()
    if name.lower() in ("ffmpeg", "ffprobe"):
        m = _FFMPEG_VER_RE.match(cleaned)
        if m:
            ver = m.group(1)
            return ver.split("-www.")[0]
    if len(cleaned) > 80:
        return cleaned[:77] + "..."
    return cleaned


@dataclass(frozen=True, slots=True)
class BinaryStatus:
    """Probe result for a required or optional external executable."""

    name: str
    path: Path | None
    version: str
    available: bool
    required: bool
    source: str = "missing"  # "custom", "bundled", "system", "missing"


class BinaryResolver:
    """Resolves and probes external binaries: custom setting -> bundled bin/ -> PATH."""

    def __init__(self, paths: AppPaths, settings: SettingsStore) -> None:
        self._paths = paths
        self._settings = settings

    def resolve(
        self,
        binary_name: str,
        *,
        setting_key: str | None = None,
    ) -> tuple[Path | None, str]:
        """Resolve executable path and source tag without spawning a subprocess."""
        if setting_key:
            custom_raw = str(self._settings.get("paths", setting_key, "") or "").strip()
            if custom_raw:
                custom_path = Path(custom_raw)
                if custom_path.is_file():
                    return custom_path, "custom"
                return None, "missing"

        bundled_name = PlatformOps.executable_name(binary_name)
        bundled_path = self._paths.bin_dir / bundled_name
        if bundled_path.is_file():
            return bundled_path, "bundled"

        system_hit = shutil.which(binary_name)
        if system_hit:
            return Path(system_hit), "system"

        return None, "missing"

    def resolve_js_runtime(self) -> tuple[Path | None, str]:
        """Resolve optional JS runtime (custom -> deno -> node -> bun) without spawning."""
        custom_raw = str(self._settings.get("paths", "js_runtime", "") or "").strip()
        if custom_raw:
            custom_path = Path(custom_raw)
            if custom_path.is_file():
                return custom_path, "custom"
            return None, "missing"

        for candidate in ("deno", "node", "bun"):
            hit, source = self.resolve(candidate)
            if hit is not None:
                return hit, source
        return None, "missing"

    def probe_binary(
        self,
        name: str,
        version_arg: str,
        *,
        required: bool,
        setting_key: str | None = None,
        timeout_s: float = 5.0,
    ) -> BinaryStatus:
        """Resolve and execute version probe with strict timeout."""
        exe_path, source = self.resolve(name, setting_key=setting_key)
        if exe_path is None:
            return BinaryStatus(
                name=name,
                path=None,
                version="Not Found",
                available=False,
                required=required,
                source="missing",
            )

        try:
            completed = subprocess.run(
                [str(exe_path), version_arg],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
                creationflags=PlatformOps.subprocess_creation_flags(),
                check=False,
            )
            if completed.returncode == 0:
                first_line = (
                    (completed.stdout.strip() or completed.stderr.strip()).splitlines()[0]
                    if (completed.stdout.strip() or completed.stderr.strip())
                    else "unknown"
                )
                version_str = _clean_version_line(name, first_line)
                return BinaryStatus(
                    name=name,
                    path=exe_path,
                    version=version_str,
                    available=True,
                    required=required,
                    source=source,
                )
            return BinaryStatus(
                name=name,
                path=exe_path,
                version=f"Exit code {completed.returncode}",
                available=False,
                required=required,
                source=source,
            )
        except subprocess.TimeoutExpired:
            logger.warning("Version probe timed out for %s (%s)", name, exe_path)
            return BinaryStatus(
                name=name,
                path=exe_path,
                version="Probe timed out",
                available=False,
                required=required,
                source=source,
            )
        except OSError as exc:
            logger.warning("Failed to execute %s (%s): %s", name, exe_path, exc)
            return BinaryStatus(
                name=name,
                path=exe_path,
                version=str(exc),
                available=False,
                required=required,
                source=source,
            )

    def probe_js_runtime(self, *, timeout_s: float = 5.0) -> BinaryStatus:
        """Probe optional JS runtime (custom setting -> deno -> node) for yt-dlp-ejs."""
        custom_raw = str(self._settings.get("paths", "js_runtime", "") or "").strip()
        if custom_raw:
            return self.probe_binary(
                Path(custom_raw).stem or "js_runtime",
                "--version",
                required=False,
                setting_key="js_runtime",
                timeout_s=timeout_s,
            )

        deno_status = self.probe_binary("deno", "--version", required=False, timeout_s=timeout_s)
        if deno_status.available:
            return deno_status

        node_status = self.probe_binary("node", "--version", required=False, timeout_s=timeout_s)
        if node_status.available:
            return node_status

        return BinaryStatus(
            name="js_runtime",
            path=None,
            version="Not Found (optional: deno or node)",
            available=False,
            required=False,
            source="missing",
        )

    def probe_all(self, *, timeout_s: float = 5.0) -> dict[str, BinaryStatus]:
        """Probe yt-dlp, ffmpeg, ffprobe (optional), and JS runtime (optional)."""
        return {
            "yt-dlp": self.probe_binary(
                "yt-dlp",
                "--version",
                required=True,
                setting_key="ytdlp",
                timeout_s=timeout_s,
            ),
            "ffmpeg": self.probe_binary(
                "ffmpeg",
                "-version",
                required=True,
                setting_key="ffmpeg",
                timeout_s=timeout_s,
            ),
            "ffprobe": self.probe_binary(
                "ffprobe",
                "-version",
                required=False,
                setting_key="ffprobe",
                timeout_s=timeout_s,
            ),
            "js_runtime": self.probe_js_runtime(timeout_s=timeout_s),
        }
