"""Authoritative factory building validated DownloadJob instances with frozen JobConfig."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

from mediaforge.application.settings_service import SettingsService
from mediaforge.domain.models.enums import DownloadStatus, MediaType, StorageMode
from mediaforge.domain.models.job import DownloadJob, JobConfig
from mediaforge.domain.models.media import MediaInfo, PlaylistItem
from mediaforge.domain.models.profile import DownloadProfile
from mediaforge.domain.naming.clip_and_urls import validate_clip_range


@dataclass(frozen=True, slots=True)
class FormatSelection:
    """User-selected download configuration captured from FormatPanel."""

    profile_name: str = "Custom"
    media_type: MediaType = MediaType.AUDIO
    format_selector: str = "bestaudio[ext=m4a]/bestaudio"
    audio_format: str = "m4a"
    video_quality: str = "1080p"
    metadata_enabled: bool = True
    cover_enabled: bool = True
    use_playlist_as_album: bool = True
    output_dir: str = ""
    clip_start: str = ""
    clip_end: str = ""
    sponsorblock_remove: bool = False
    embed_chapters: bool = False
    download_subtitles: bool = False


class JobFactory:
    """Builds DownloadJob entities with complete, self-contained JobConfig snapshots."""

    @staticmethod
    def default_selector_for_profile(profile: DownloadProfile) -> str:
        """Compute canonical yt-dlp format selector for a profile."""
        if profile.media_type == MediaType.AUDIO:
            fmt = profile.audio_format.strip().lower()
            if fmt == "m4a":
                return "bestaudio[ext=m4a]/bestaudio"
            if fmt == "opus":
                return "bestaudio[ext=opus]/bestaudio"
            return "bestaudio"
        quality = profile.video_quality.strip().lower()
        height_map = {
            "2160p": "bestvideo[height<=2160]+bestaudio/best[height<=2160]/best",
            "1440p": "bestvideo[height<=1440]+bestaudio/best[height<=1440]/best",
            "1080p": "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
            "720p": "bestvideo[height<=720]+bestaudio/best[height<=720]/best",
            "480p": "bestvideo[height<=480]+bestaudio/best[height<=480]/best",
        }
        return height_map.get(quality, "bestvideo+bestaudio/best")

    @classmethod
    def build_job_config(
        cls,
        selection: FormatSelection,
        *,
        profile: DownloadProfile | None,
        settings: SettingsService,
    ) -> JobConfig:
        """Combine profile defaults, UI overrides, and global settings into a frozen JobConfig."""
        prepend_idx = bool(settings.get_setting("general", "prepend_playlist_index", True))
        existing_behavior = str(settings.get_setting("general", "existing_file_behavior", "Skip"))
        global_storage_mode = StorageMode.from_raw(
            str(settings.get_setting("storage", "mode", StorageMode.SINGLE_FOLDER.value))
        )
        global_folder_tmpl = str(settings.get_setting("storage", "folder_template", ""))
        global_filename_tmpl = str(settings.get_setting("storage", "filename_template", ""))
        default_dl = settings.get_default_download_dir()
        clip_start, clip_end = validate_clip_range(selection.clip_start, selection.clip_end)

        if profile is not None:
            storage_mode = profile.storage_mode
            folder_tmpl = profile.folder_template or global_folder_tmpl
            filename_tmpl = profile.filename_template or global_filename_tmpl
            output_dir = selection.output_dir.strip() or profile.output_dir or default_dl
            return JobConfig(
                profile_name=selection.profile_name or profile.name,
                media_type=selection.media_type,
                format_selector=selection.format_selector.strip()
                or cls.default_selector_for_profile(profile),
                audio_format=selection.audio_format.strip().lower(),
                audio_bitrate=profile.audio_bitrate,
                audio_channels=profile.audio_channels,
                audio_normalization=profile.audio_normalization,
                video_quality=selection.video_quality or profile.video_quality,
                video_container=profile.video_container,
                fps=profile.fps,
                prefer_remux=profile.prefer_remux,
                metadata_enabled=selection.metadata_enabled,
                cover_enabled=selection.cover_enabled,
                use_playlist_as_album=selection.use_playlist_as_album,
                save_thumbnail_separately=profile.save_thumbnail_separately,
                write_info_json=profile.write_info_json,
                clip_start=clip_start,
                clip_end=clip_end,
                sponsorblock_remove=selection.sponsorblock_remove,
                embed_chapters=selection.embed_chapters,
                download_subtitles=selection.download_subtitles,
                storage_mode=storage_mode,
                output_dir=output_dir,
                folder_template=folder_tmpl,
                filename_template=filename_tmpl,
                prepend_playlist_index=prepend_idx,
                existing_file_behavior=existing_behavior,
                retry_count=profile.retry_count,
                concurrent_fragments=profile.concurrent_fragments,
            )

        output_dir = selection.output_dir.strip() or default_dl
        return JobConfig(
            profile_name=selection.profile_name or "Custom",
            media_type=selection.media_type,
            format_selector=selection.format_selector.strip(),
            audio_format=selection.audio_format.strip().lower(),
            video_quality=selection.video_quality or "1080p",
            metadata_enabled=selection.metadata_enabled,
            cover_enabled=selection.cover_enabled,
            use_playlist_as_album=selection.use_playlist_as_album,
            clip_start=clip_start,
            clip_end=clip_end,
            sponsorblock_remove=selection.sponsorblock_remove,
            embed_chapters=selection.embed_chapters,
            download_subtitles=selection.download_subtitles,
            storage_mode=global_storage_mode,
            output_dir=output_dir,
            folder_template=global_folder_tmpl,
            filename_template=global_filename_tmpl,
            prepend_playlist_index=prepend_idx,
            existing_file_behavior=existing_behavior,
        )

    @classmethod
    def from_media_info(
        cls,
        media: MediaInfo,
        selection: FormatSelection,
        *,
        profile: DownloadProfile | None,
        settings: SettingsService,
    ) -> DownloadJob:
        """Create a single-media DownloadJob."""
        cfg = cls.build_job_config(selection, profile=profile, settings=settings)
        return DownloadJob(
            job_id=str(uuid.uuid4()),
            media_id=media.media_id,
            source_url=media.url,
            title=media.title,
            config=cfg,
            uploader=media.uploader,
            channel=media.channel,
            artist=media.artist,
            album=media.album,
            duration=media.duration,
            status=DownloadStatus.QUEUED,
        )

    @classmethod
    def from_profile_for_media(
        cls,
        media: MediaInfo,
        profile: DownloadProfile,
        *,
        settings: SettingsService,
    ) -> DownloadJob:
        """Create a Quick Download job directly from a profile without manual format edits."""
        selection = FormatSelection(
            profile_name=profile.name,
            media_type=profile.media_type,
            format_selector=cls.default_selector_for_profile(profile),
            audio_format=profile.audio_format,
            video_quality=profile.video_quality,
            metadata_enabled=profile.metadata_enabled,
            cover_enabled=profile.cover_enabled,
            use_playlist_as_album=profile.use_playlist_as_album,
            output_dir=profile.output_dir,
            sponsorblock_remove=profile.sponsorblock_remove
            or bool(settings.get_setting("metadata", "sponsorblock_remove", False)),
            embed_chapters=profile.embed_chapters
            or bool(settings.get_setting("metadata", "embed_chapters", False)),
            download_subtitles=profile.download_subtitles
            or bool(settings.get_setting("metadata", "download_subtitles", False)),
        )
        return cls.from_media_info(media, selection, profile=profile, settings=settings)

    @staticmethod
    def _derive_media_id(url: str) -> str:
        parsed = urlparse(url)
        host = parsed.netloc.lower()
        if "youtube.com" in host or "youtu.be" in host:
            if "youtu.be" in host:
                vid = parsed.path.strip("/").split("/")[0]
                if vid:
                    return vid
            qs = parse_qs(parsed.query)
            if qs.get("v"):
                return qs["v"][0]
        return hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]

    @classmethod
    def from_batch_urls(
        cls,
        urls: Sequence[str],
        selection: FormatSelection,
        *,
        profile: DownloadProfile | None,
        settings: SettingsService,
    ) -> list[DownloadJob]:
        """Build DownloadJobs directly from a batch of raw HTTP/HTTPS URLs."""
        cfg = cls.build_job_config(selection, profile=profile, settings=settings)
        jobs: list[DownloadJob] = []
        for raw_url in urls:
            url = raw_url.strip()
            if not url:
                continue
            media_id = cls._derive_media_id(url)
            jobs.append(
                DownloadJob(
                    job_id=str(uuid.uuid4()),
                    media_id=media_id,
                    source_url=url,
                    title=url,
                    config=cfg,
                    status=DownloadStatus.QUEUED,
                )
            )
        return jobs

    @classmethod
    def from_playlist_items(
        cls,
        media: MediaInfo,
        items: Sequence[PlaylistItem],
        selection: FormatSelection,
        *,
        profile: DownloadProfile | None,
        settings: SettingsService,
    ) -> list[DownloadJob]:
        """Create DownloadJobs for a batch of selected playlist items sharing one JobConfig."""
        cfg = cls.build_job_config(selection, profile=profile, settings=settings)
        pl_id = media.playlist_info.playlist_id if media.playlist_info else media.media_id
        pl_title = media.playlist_info.title if media.playlist_info else media.title

        jobs: list[DownloadJob] = []
        for item in items:
            jobs.append(
                DownloadJob(
                    job_id=str(uuid.uuid4()),
                    media_id=item.media_id,
                    source_url=item.url,
                    title=item.title,
                    config=cfg,
                    uploader=item.uploader,
                    channel=item.channel,
                    playlist_id=pl_id,
                    playlist_title=pl_title,
                    playlist_index=item.index,
                    duration=item.duration,
                    status=DownloadStatus.QUEUED,
                )
            )
        return jobs
