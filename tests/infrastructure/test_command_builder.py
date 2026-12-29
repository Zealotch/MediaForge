"""Unit tests for YtDlpCommandBuilder."""

from __future__ import annotations

from pathlib import Path

from mediaforge.domain.models import (
    DownloadJob,
    JobConfig,
    MediaType,
    StorageMode,
    builtin_profiles,
)
from mediaforge.infrastructure.engine import (
    META_PRINT_TEMPLATE,
    POSTPROCESS_TEMPLATE,
    PROGRESS_TEMPLATE,
    ResolvedBinaries,
    YtDlpCommandBuilder,
)


def _bins(tmp_path: Path) -> ResolvedBinaries:
    bin_dir = tmp_path / "bin"
    return ResolvedBinaries(
        ytdlp=bin_dir / "yt-dlp.exe",
        ffmpeg=bin_dir / "ffmpeg.exe",
    )


def test_audio_m4a_never_emits_remux_video_or_sidecars_by_default(tmp_path: Path) -> None:
    m4a = next(p for p in builtin_profiles() if p.name == "Music M4A")
    job = DownloadJob(
        job_id="job-1",
        media_id="abc123",
        source_url="https://www.youtube.com/watch?v=abc123",
        title="Track One",
        playlist_title="Best Anime: OST",
        playlist_index=4,
        config=JobConfig.from_profile(m4a, format_selector="bestaudio[ext=m4a]/bestaudio"),
    )

    args, out_dir = YtDlpCommandBuilder.build_download_command(
        job,
        _bins(tmp_path),
        default_output_dir=tmp_path / "dl",
    )
    assert out_dir == tmp_path / "dl"
    assert "--ignore-config" in args
    assert "--continue" in args
    assert "--newline" in args
    assert "--no-color" in args
    assert PROGRESS_TEMPLATE in args
    assert POSTPROCESS_TEMPLATE in args
    assert META_PRINT_TEMPLATE in args
    assert "--ffmpeg-location" in args
    assert str(tmp_path / "bin") in args

    # Audio-only invariants
    assert "-x" in args
    assert "--audio-format" in args
    assert args[args.index("--audio-format") + 1] == "m4a"
    assert "--remux-video" not in args
    assert "--recode-video" not in args
    assert "--merge-output-format" not in args

    # Cookie-free & sidecar-free defaults
    assert "--cookies" not in args
    assert "--cookies-from-browser" not in args
    assert "--write-info-json" not in args
    assert "--write-thumbnail" not in args
    assert "--embed-metadata" in args
    assert "--embed-thumbnail" in args

    # Playlist-as-album parse-metadata (colon safely replaced)
    parse_idx = [i for i, a in enumerate(args) if a == "--parse-metadata"]
    assert len(parse_idx) == 2
    assert "Best Anime - OST" in args[parse_idx[0] + 1]
    assert "meta_track" in args[parse_idx[1] + 1]


def test_audio_postprocessor_args_channels_and_normalization(tmp_path: Path) -> None:
    job = DownloadJob(
        job_id="job-2",
        media_id="aud2",
        source_url="https://www.youtube.com/watch?v=aud2",
        title="Norm Track",
        config=JobConfig(
            media_type=MediaType.AUDIO,
            format_selector="bestaudio",
            audio_format="mp3",
            audio_bitrate="192",
            audio_channels="Mono",
            audio_normalization=True,
        ),
    )
    args, _ = YtDlpCommandBuilder.build_download_command(
        job,
        _bins(tmp_path),
        default_output_dir=tmp_path / "dl",
    )
    assert "--postprocessor-args" in args
    pp_val = args[args.index("--postprocessor-args") + 1]
    assert pp_val.startswith("ExtractAudio+ffmpeg:")
    assert "-b:a 192k" in pp_val
    assert "-ac 1" in pp_val
    assert "loudnorm" in pp_val


def test_video_mode_remux_vs_recode_and_fps(tmp_path: Path) -> None:
    remux_job = DownloadJob(
        job_id="v1",
        media_id="vid1",
        source_url="https://www.youtube.com/watch?v=vid1",
        title="Video",
        config=JobConfig(
            media_type=MediaType.VIDEO,
            format_selector="137",
            video_container="mkv",
            prefer_remux=True,
            fps="Source",
        ),
    )
    args_remux, _ = YtDlpCommandBuilder.build_download_command(
        remux_job,
        _bins(tmp_path),
        default_output_dir=tmp_path / "dl",
    )
    assert "-x" not in args_remux
    assert args_remux[args_remux.index("-f") + 1] == "137+bestaudio/best"
    assert args_remux[args_remux.index("--merge-output-format") + 1] == "mkv"
    assert args_remux[args_remux.index("--remux-video") + 1] == "mkv"
    assert "--recode-video" not in args_remux

    recode_job = DownloadJob(
        job_id="v2",
        media_id="vid2",
        source_url="https://www.youtube.com/watch?v=vid2",
        title="Video 60",
        config=JobConfig(
            media_type=MediaType.VIDEO,
            format_selector="",
            video_quality="1080p",
            video_container="mp4",
            prefer_remux=False,
            fps="60",
        ),
    )
    args_recode, _ = YtDlpCommandBuilder.build_download_command(
        recode_job,
        _bins(tmp_path),
        default_output_dir=tmp_path / "dl",
    )
    assert args_recode[args_recode.index("--recode-video") + 1] == "mp4"
    assert "--remux-video" not in args_recode
    assert "VideoConvertor+ffmpeg:-r 60" in args_recode


def test_organize_auto_folder_and_filename_templates(tmp_path: Path) -> None:
    job = DownloadJob(
        job_id="org12345-abcd",
        media_id="m1",
        source_url="https://www.youtube.com/watch?v=m1",
        title="Song",
        playlist_index=3,
        config=JobConfig(
            media_type=MediaType.AUDIO,
            audio_format="m4a",
            storage_mode=StorageMode.ORGANIZE_AUTO,
            output_dir=str(tmp_path / "custom_root"),
            folder_template="Music/%(artist)s/%(album)s",
            filename_template="%(playlist_index)s - %(title)s.%(ext)s",
            prepend_playlist_index=True,
            existing_file_behavior="Rename",
        ),
    )
    args, out_dir = YtDlpCommandBuilder.build_download_command(
        job,
        _bins(tmp_path),
        default_output_dir=tmp_path / "dl",
    )
    assert out_dir == tmp_path / "custom_root"
    out_tmpl = args[args.index("-o") + 1]
    assert "%(artist,uploader|Unknown Artist)s" in out_tmpl
    assert "%(album,playlist_title|Unknown Album)s" in out_tmpl
    assert "003 - %(title)s [org12345].%(ext)s" in out_tmpl


def test_js_runtime_flag_injected_for_analyze_and_download(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    deno_path = bin_dir / "deno.exe"
    node_path = bin_dir / "node.exe"

    deno_bins = ResolvedBinaries(
        ytdlp=bin_dir / "yt-dlp.exe",
        ffmpeg=bin_dir / "ffmpeg.exe",
        js_runtime=deno_path,
    )
    analyze_args = YtDlpCommandBuilder.build_analyze_command(
        "https://music.youtube.com/watch?v=HszXyiAtBwo", deno_bins
    )
    assert "--js-runtimes" in analyze_args
    assert analyze_args[analyze_args.index("--js-runtimes") + 1] == f"deno:{deno_path}"

    node_bins = ResolvedBinaries(
        ytdlp=bin_dir / "yt-dlp.exe",
        ffmpeg=bin_dir / "ffmpeg.exe",
        js_runtime=node_path,
    )
    job = DownloadJob(
        job_id="js1",
        media_id="HszXyiAtBwo",
        source_url="https://music.youtube.com/watch?v=HszXyiAtBwo",
        title="Track",
        config=JobConfig(media_type=MediaType.AUDIO, audio_format="m4a"),
    )
    dl_args, _ = YtDlpCommandBuilder.build_download_command(
        job,
        node_bins,
        default_output_dir=tmp_path / "dl",
    )
    assert "--js-runtimes" in dl_args
    assert dl_args[dl_args.index("--js-runtimes") + 1] == f"node:{node_path}"


def test_timestamp_clipping_args_for_video_and_audio(tmp_path: Path) -> None:
    video_job = DownloadJob(
        job_id="clip-v",
        media_id="vidclip",
        source_url="https://www.youtube.com/watch?v=vidclip",
        title="Clip Video",
        config=JobConfig(
            media_type=MediaType.VIDEO,
            video_quality="1080p",
            clip_start="00:30",
            clip_end="01:45",
        ),
    )
    v_args, _ = YtDlpCommandBuilder.build_download_command(
        video_job,
        _bins(tmp_path),
        default_output_dir=tmp_path / "dl",
    )
    assert "--download-sections" in v_args
    assert v_args[v_args.index("--download-sections") + 1] == "*00:30-01:45"
    assert "--force-keyframes-at-cuts" in v_args

    audio_job = DownloadJob(
        job_id="clip-a",
        media_id="audclip",
        source_url="https://music.youtube.com/watch?v=audclip",
        title="Clip Audio",
        config=JobConfig(
            media_type=MediaType.AUDIO,
            audio_format="m4a",
            clip_start="00:15",
            clip_end="",
        ),
    )
    a_args, _ = YtDlpCommandBuilder.build_download_command(
        audio_job,
        _bins(tmp_path),
        default_output_dir=tmp_path / "dl",
    )
    assert "--download-sections" in a_args
    assert a_args[a_args.index("--download-sections") + 1] == "*00:15-inf"
    assert "--force-keyframes-at-cuts" not in a_args


def test_sponsorblock_chapters_and_subtitles_flags(tmp_path: Path) -> None:
    video_job = DownloadJob(
        job_id="feat-v",
        media_id="vidfeat",
        source_url="https://www.youtube.com/watch?v=vidfeat",
        title="Feature Video",
        config=JobConfig(
            media_type=MediaType.VIDEO,
            video_quality="1080p",
            sponsorblock_remove=True,
            embed_chapters=True,
            download_subtitles=True,
        ),
    )
    v_args, _ = YtDlpCommandBuilder.build_download_command(
        video_job,
        _bins(tmp_path),
        default_output_dir=tmp_path / "dl",
    )
    assert "--sponsorblock-remove" in v_args
    assert v_args[v_args.index("--sponsorblock-remove") + 1] == "sponsor,selfpromo,interaction"
    assert "--embed-chapters" in v_args
    assert "--write-subs" in v_args
    assert "--write-auto-subs" in v_args
    assert v_args[v_args.index("--sub-langs") + 1] == "en.*,id.*"
    assert v_args[v_args.index("--convert-subs") + 1] == "srt"
    assert "--embed-subs" in v_args

    audio_job = DownloadJob(
        job_id="feat-a",
        media_id="audfeat",
        source_url="https://music.youtube.com/watch?v=audfeat",
        title="Feature Audio",
        config=JobConfig(
            media_type=MediaType.AUDIO,
            audio_format="m4a",
            download_subtitles=True,
        ),
    )
    a_args, _ = YtDlpCommandBuilder.build_download_command(
        audio_job,
        _bins(tmp_path),
        default_output_dir=tmp_path / "dl",
    )
    assert "--write-subs" in a_args
    assert "--embed-subs" not in a_args
