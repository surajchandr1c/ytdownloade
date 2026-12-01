"""Unit tests for URL validation, filename sanitization, and path safety."""

from pathlib import Path

import pytest

from app.error_handler import PathSecurityError, ValidationError
from app.validators import (
    ensure_safe_subpath,
    require_valid_url,
    sanitize_filename,
    validate_output_template,
    validate_youtube_url,
)


class TestValidateYouTubeUrl:
    @pytest.mark.parametrize(
        "url,expected_kind,expected_vid",
        [
            ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "video", "dQw4w9WgXcQ"),
            ("https://youtu.be/dQw4w9WgXcQ", "video", "dQw4w9WgXcQ"),
            ("https://m.youtube.com/watch?v=dQw4w9WgXcQ", "video", "dQw4w9WgXcQ"),
            ("https://youtube.com/shorts/dQw4w9WgXcQ", "video", "dQw4w9WgXcQ"),
            ("https://www.youtube.com/live/dQw4w9WgXcQ", "video", "dQw4w9WgXcQ"),
            ("https://music.youtube.com/watch?v=dQw4w9WgXcQ", "video", "dQw4w9WgXcQ"),
        ],
    )
    def test_valid_video_urls(self, url: str, expected_kind: str, expected_vid: str) -> None:
        result = validate_youtube_url(url, expected_kind="video")
        assert result.is_valid is True
        assert result.kind == expected_kind
        assert result.video_id == expected_vid
        assert result.normalized_url == f"https://www.youtube.com/watch?v={expected_vid}"

    def test_valid_playlist_url(self) -> None:
        url = "https://youtube.com/playlist?list=PLDzeHZWIZsTryvtXdMr6rPh4IDexB5NIA"
        result = validate_youtube_url(url, expected_kind="playlist")
        assert result.is_valid is True
        assert result.kind == "playlist"
        assert result.playlist_id == "PLDzeHZWIZsTryvtXdMr6rPh4IDexB5NIA"
        assert (
            result.normalized_url
            == "https://www.youtube.com/playlist?list=PLDzeHZWIZsTryvtXdMr6rPh4IDexB5NIA"
        )

    def test_video_url_with_list_accepted_as_playlist_when_requested(self) -> None:
        url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLDzeHZWIZsTryvtXdMr6rPh4IDexB5NIA"
        res_pl = validate_youtube_url(url, expected_kind="playlist")
        assert res_pl.is_valid is True
        assert res_pl.playlist_id == "PLDzeHZWIZsTryvtXdMr6rPh4IDexB5NIA"

        res_vid = validate_youtube_url(url, expected_kind="video")
        assert res_vid.is_valid is True
        assert res_vid.video_id == "dQw4w9WgXcQ"

    @pytest.mark.parametrize(
        "bad_url",
        [
            "",
            "   ",
            "not a url",
            "ftp://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "javascript:alert(1)",
            "file:///etc/passwd",
            "https://vimeo.com/123456",
            "https://evil-youtube.com/watch?v=dQw4w9WgXcQ",
            "https://www.youtube.com/watch?v=short",
            "https://www.youtube.com/playlist",
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ; rm -rf /",
        ],
    )
    def test_invalid_urls_rejected(self, bad_url: str) -> None:
        result = validate_youtube_url(bad_url)
        assert result.is_valid is False
        assert result.kind == "invalid"
        assert result.error_message

    def test_require_valid_url_raises(self) -> None:
        with pytest.raises(ValidationError):
            require_valid_url("https://example.com/video", expected_kind="video")


class TestFilenameAndPathSafety:
    def test_sanitize_filename_removes_illegal_chars(self) -> None:
        cleaned = sanitize_filename('Lecture 01: Intro <C++> | "Test"? *')
        assert "<" not in cleaned
        assert ">" not in cleaned
        assert ":" not in cleaned
        assert "?" not in cleaned
        assert "*" not in cleaned
        assert "|" not in cleaned

    def test_sanitize_filename_handles_reserved_windows_names(self) -> None:
        assert sanitize_filename("CON") == "_CON"
        assert sanitize_filename("nul") == "_nul"
        assert sanitize_filename("...") == "download"

    def test_validate_output_template_valid(self) -> None:
        assert validate_output_template("%(title)s.%(ext)s") == "%(title)s.%(ext)s"
        assert (
            validate_output_template("%(playlist_title)s/%(playlist_index)s - %(title)s.%(ext)s")
            == "%(playlist_title)s/%(playlist_index)s - %(title)s.%(ext)s"
        )

    @pytest.mark.parametrize(
        "bad_template",
        [
            "",
            "../%(title)s.%(ext)s",
            "sub/../../%(title)s.%(ext)s",
            "/etc/%(title)s.%(ext)s",
            "C:/temp/%(title)s.%(ext)s",
            "sub\\%(title)s.%(ext)s",
            "%(title)s",
        ],
    )
    def test_validate_output_template_rejects_unsafe(self, bad_template: str) -> None:
        with pytest.raises(PathSecurityError):
            validate_output_template(bad_template)

    def test_ensure_safe_subpath_blocks_traversal(self, tmp_path: Path) -> None:
        base = tmp_path / "downloads"
        base.mkdir()
        safe = base / "video.mp4"
        assert ensure_safe_subpath(base, safe) == safe.resolve()

        outside = tmp_path / "outside.mp4"
        with pytest.raises(PathSecurityError):
            ensure_safe_subpath(base, outside)
