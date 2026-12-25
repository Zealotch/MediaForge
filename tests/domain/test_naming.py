"""Tests for PathSanitizer and TemplateEngine."""

from __future__ import annotations

import pytest

from mediaforge.domain.models.enums import StorageMode
from mediaforge.domain.naming import PathSanitizer, TemplateEngine


class TestPathSanitizer:
    def test_removes_illegal_and_control_characters(self) -> None:
        raw = 'Ado: "Gira/Gira" <Live>?*\x00\x1f  '
        cleaned = PathSanitizer.sanitize_component(raw)
        assert all(ch not in cleaned for ch in '<>:"/\\|?*\x00\x1f')
        assert not cleaned.endswith((" ", "."))

    @pytest.mark.parametrize("reserved", ["CON", "prn", "Aux.txt", "NUL.mp3", "COM1", "lpt9.m4a"])
    def test_guards_windows_reserved_device_names(self, reserved: str) -> None:
        cleaned = PathSanitizer.sanitize_component(reserved)
        assert cleaned.startswith("_")

    def test_trims_long_filename_preserving_extension(self) -> None:
        long_name = ("a" * 200) + ".m4a"
        cleaned = PathSanitizer.sanitize_component(long_name, max_length=60)
        assert len(cleaned) <= 60
        assert cleaned.endswith(".m4a")

    def test_sanitize_relative_path_strips_traversal(self) -> None:
        rel = "../Music/Artist:Name/../../Album./"
        assert PathSanitizer.sanitize_relative_path(rel) == "Music/Artist_Name/Album"

    def test_is_path_too_long(self) -> None:
        assert PathSanitizer.is_path_too_long("C:\\" + "x" * 260) is True
        assert PathSanitizer.is_path_too_long("C:\\short\\file.m4a") is False


class TestTemplateEngine:
    def test_evaluate_preview_with_fallbacks_and_padding(self) -> None:
        ctx = {"uploader": "Ado", "title": "Gira:Gira", "playlist_index": 7, "ext": "m4a"}
        tmpl = "Music/%(artist,uploader|Unknown Artist)s/%(playlist_index)03d - %(title)s.%(ext)s"
        assert TemplateEngine.evaluate_preview(tmpl, ctx) == "Music/Ado/007 - Gira_Gira.m4a"

    def test_resolve_preview_path_single_vs_auto(self) -> None:
        ctx = {"artist": "ReoNa", "album": "Perish", "title": "R.I.P.", "ext": "m4a"}
        single = TemplateEngine.resolve_preview_path(
            root_folder="D:/Downloads",
            storage_mode=StorageMode.SINGLE_FOLDER,
            folder_template="Music/%(artist)s/%(album)s/",
            filename_template="%(title)s.%(ext)s",
            context=ctx,
            ext="m4a",
        )
        auto = TemplateEngine.resolve_preview_path(
            root_folder="D:/Downloads",
            storage_mode=StorageMode.ORGANIZE_AUTO,
            folder_template="Music/%(artist)s/%(album)s/",
            filename_template="%(title)s.%(ext)s",
            context=ctx,
            ext="m4a",
        )
        assert "ReoNa" not in single
        assert "ReoNa" in auto
        assert "Perish" in auto

    def test_translate_to_ytdlp_adds_fallbacks(self) -> None:
        out = TemplateEngine.translate_to_ytdlp("Music/%(artist)s/%(album)s/%(channel)s")
        assert "%(artist,uploader|Unknown Artist)s" in out
        assert "%(album,playlist_title|Unknown Album)s" in out
        assert "%(channel,uploader|Unknown Channel)s" in out

    def test_strip_and_inject_playlist_index(self) -> None:
        assert (
            TemplateEngine.strip_playlist_index("%(playlist_index)02d - %(title)s.%(ext)s")
            == "%(title)s.%(ext)s"
        )
        assert (
            TemplateEngine.inject_playlist_index("%(playlist_index)s - %(title)s.%(ext)s", 5)
            == "005 - %(title)s.%(ext)s"
        )
        assert (
            TemplateEngine.inject_playlist_index("%(title)s.%(ext)s", 12)
            == "012 - %(title)s.%(ext)s"
        )
        assert (
            TemplateEngine.inject_playlist_index("%(playlist_index)s - %(title)s.%(ext)s", 0)
            == "%(title)s.%(ext)s"
        )
