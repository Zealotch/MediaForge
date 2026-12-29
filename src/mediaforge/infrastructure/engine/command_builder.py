"""Pure yt-dlp CLI command builder replacing legacy DownloadService & BatchDownloadService."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from mediaforge.domain.models.enums import MediaType, StorageMode
from mediaforge.domain.models.job import DownloadJob
from mediaforge.domain.naming.clip_and_urls import format_ytdlp_download_section
from mediaforge.domain.naming.template_engine import TemplateEngine

PROGRESS_PREFIX = "MF_PROGRESS::"
POSTPROCESS_PREFIX = "MF_PP::"
META_PREFIX = "MF_META::"

PROGRESS_TEMPLATE = f"download:{PROGRESS_PREFIX}%(progress)j"
POSTPROCESS_TEMPLATE = f"postprocess:{POSTPROCESS_PREFIX}%(progress)j"
META_PRINT_TEMPLATE = (
    f"after_move:{META_PREFIX}"
    "%(id)j\t%(filepath)j\t%(title)j\t%(artist)j\t%(album)j\t"
    "%(uploader)j\t%(channel)j\t%(duration)j\t%(ext)j"
)

_QUALITY_HEIGHT_MAP: dict[str, str] = {
    "2160p": "bestvideo[height<=2160]+bestaudio/best[height<=2160]/best",
    "1440p": "bestvideo[height<=1440]+bestaudio/best[height<=1440]/best",
    "1080p": "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
    "720p": "bestvideo[height<=720]+bestaudio/best[height<=720]/best",
    "480p": "bestvideo[height<=480]+bestaudio/best[height<=480]/best",
    "best": "bestvideo+bestaudio/best",
}


@dataclass(frozen=True, slots=True)
class ResolvedBinaries:
    """Resolved executable paths injected into engine commands."""

    ytdlp: Path
    ffmpeg: Path | None = None
    ffprobe: Path | None = None
    js_runtime: Path | None = None


_SUPPORTED_JS_RUNTIMES = frozenset({"deno", "node", "bun", "quickjs"})


class YtDlpCommandBuilder:
    """Pure, deterministic builder producing cookie-free yt-dlp argument vectors."""

    @staticmethod
    def _js_runtime_args(js_runtime: Path | None) -> list[str]:
        if js_runtime is None:
            return []
        runtime_name = js_runtime.stem.lower()
        if runtime_name not in _SUPPORTED_JS_RUNTIMES:
            return []
        return ["--js-runtimes", f"{runtime_name}:{js_runtime}"]

    @classmethod
    def build_analyze_command(cls, url: str, binaries: ResolvedBinaries) -> list[str]:
        """Build command to extract single media or flat-playlist JSON metadata."""
        args = [
            str(binaries.ytdlp),
            "--ignore-config",
            "--no-color",
            "--no-warnings",
            "--dump-single-json",
            "--flat-playlist",
        ]
        args.extend(cls._js_runtime_args(binaries.js_runtime))
        args.extend(["--", url])
        return args

    @classmethod
    def build_download_command(
        cls,
        job: DownloadJob,
        binaries: ResolvedBinaries,
        *,
        default_output_dir: Path,
    ) -> tuple[list[str], Path]:
        """Build complete yt-dlp download argv and resolved base output directory."""
        cfg = job.config
        out_dir = Path(cfg.output_dir.strip()) if cfg.output_dir.strip() else default_output_dir
        out_template = cls._build_output_template(job, out_dir)

        args: list[str] = [
            str(binaries.ytdlp),
            "--ignore-config",
            "--newline",
            "--no-quiet",
            "--no-color",
            "--continue",
            "--no-playlist",
            "--encoding",
            "utf-8",
            "--trim-filenames",
            "150",
            "--progress-template",
            PROGRESS_TEMPLATE,
            "--progress-template",
            POSTPROCESS_TEMPLATE,
            "--print",
            META_PRINT_TEMPLATE,
            "-o",
            out_template,
        ]

        # Existing file behavior
        if cfg.existing_file_behavior == "Overwrite":
            args.append("--force-overwrites")
        else:
            args.append("--no-overwrites")

        if binaries.ffmpeg is not None:
            args.extend(["--ffmpeg-location", str(binaries.ffmpeg.parent)])

        args.extend(cls._js_runtime_args(binaries.js_runtime))

        # Strict Audio vs. Video separation
        if cfg.media_type == MediaType.AUDIO:
            cls._append_audio_args(args, job)
        else:
            cls._append_video_args(args, job)

        # Single deterministic metadata & cover pipeline (no secondary FFmpeg pass)
        if cfg.metadata_enabled:
            args.append("--embed-metadata")
            if cfg.use_playlist_as_album and job.playlist_title:
                safe_album = job.playlist_title.replace(":", " -").replace("\n", " ").strip()
                if safe_album:
                    args.extend(
                        ["--parse-metadata", f"%(playlist_title|{safe_album})s:(?P<meta_album>.+)"]
                    )
            if job.playlist_index > 0:
                args.extend(
                    [
                        "--parse-metadata",
                        f"%(playlist_index|{job.playlist_index})s:(?P<meta_track>\\d+)",
                    ]
                )

        if cfg.cover_enabled:
            args.append("--embed-thumbnail")
        if cfg.save_thumbnail_separately:
            args.append("--write-thumbnail")
        if cfg.write_info_json:
            args.append("--write-info-json")

        # Timestamp clipping (--download-sections)
        section = format_ytdlp_download_section(cfg.clip_start, cfg.clip_end)
        if section:
            args.extend(["--download-sections", section])
            if cfg.media_type == MediaType.VIDEO:
                args.append("--force-keyframes-at-cuts")

        # SponsorBlock, Chapters & Subtitles
        if cfg.sponsorblock_remove:
            args.extend(["--sponsorblock-remove", "sponsor,selfpromo,interaction"])
        if cfg.embed_chapters:
            args.append("--embed-chapters")
        if cfg.download_subtitles:
            args.extend(
                [
                    "--write-subs",
                    "--write-auto-subs",
                    "--sub-langs",
                    "en.*,id.*",
                    "--convert-subs",
                    "srt",
                ]
            )
            if cfg.media_type == MediaType.VIDEO:
                args.append("--embed-subs")

        # Network / fragment retries
        if cfg.retry_count >= 0:
            retries = str(cfg.retry_count)
            args.extend(["--retries", retries, "--fragment-retries", retries])
        if cfg.concurrent_fragments > 1:
            args.extend(["--concurrent-fragments", str(cfg.concurrent_fragments)])

        args.extend(["--", job.source_url])
        return args, out_dir

    @classmethod
    def _build_output_template(cls, job: DownloadJob, out_dir: Path) -> str:
        cfg = job.config
        fname_tmpl = cfg.filename_template.strip() or "%(title)s.%(ext)s"

        if cfg.prepend_playlist_index and job.playlist_index > 0:
            fname_tmpl = TemplateEngine.inject_playlist_index(fname_tmpl, job.playlist_index)
        else:
            fname_tmpl = TemplateEngine.strip_playlist_index(fname_tmpl) or "%(title)s.%(ext)s"

        if cfg.existing_file_behavior == "Rename":
            suffix = job.job_id[:8] if job.job_id else "dup"
            if ".%(ext)s" in fname_tmpl:
                fname_tmpl = fname_tmpl.replace(".%(ext)s", f" [{suffix}].%(ext)s", 1)
            else:
                fname_tmpl = f"{fname_tmpl} [{suffix}].%(ext)s"

        if cfg.storage_mode == StorageMode.ORGANIZE_AUTO and cfg.folder_template.strip():
            folder_tmpl = TemplateEngine.translate_to_ytdlp(cfg.folder_template.strip())
            return os.path.join(str(out_dir), folder_tmpl, fname_tmpl)

        return os.path.join(str(out_dir), fname_tmpl)

    @classmethod
    def _append_audio_args(cls, args: list[str], job: DownloadJob) -> None:
        cfg = job.config
        audio_fmt = cfg.audio_format.strip().lower()

        selector = cfg.format_selector.strip()
        if not selector:
            if audio_fmt == "m4a":
                selector = "bestaudio[ext=m4a]/bestaudio"
            elif audio_fmt == "opus":
                selector = "bestaudio[ext=opus]/bestaudio"
            else:
                selector = "bestaudio"

        args.extend(["-f", selector, "-x"])
        if audio_fmt and audio_fmt != "best":
            args.extend(["--audio-format", audio_fmt])

        # Audio postprocessor FFmpeg args (scoped strictly to ExtractAudio)
        ff_audio_args: list[str] = []
        if cfg.audio_bitrate.isdigit():
            ff_audio_args.extend(["-b:a", f"{cfg.audio_bitrate}k"])
        if cfg.audio_channels == "Stereo":
            ff_audio_args.extend(["-ac", "2"])
        elif cfg.audio_channels == "Mono":
            ff_audio_args.extend(["-ac", "1"])
        if cfg.audio_normalization:
            ff_audio_args.extend(["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"])

        if ff_audio_args:
            args.extend(["--postprocessor-args", f"ExtractAudio+ffmpeg:{' '.join(ff_audio_args)}"])

    @classmethod
    def _append_video_args(cls, args: list[str], job: DownloadJob) -> None:
        cfg = job.config
        selector = cfg.format_selector.strip()
        if not selector:
            selector = _QUALITY_HEIGHT_MAP.get(
                cfg.video_quality.lower(), "bestvideo+bestaudio/best"
            )
        elif "+" not in selector and "/" not in selector:
            selector = f"{selector}+bestaudio/best"

        args.extend(["-f", selector])

        container = cfg.video_container.strip().lower() or "mp4"
        args.extend(["--merge-output-format", container])
        if cfg.prefer_remux:
            args.extend(["--remux-video", container])
        else:
            args.extend(["--recode-video", container])

        if cfg.fps.isdigit():
            args.extend(["--postprocessor-args", f"VideoConvertor+ffmpeg:-r {cfg.fps}"])
