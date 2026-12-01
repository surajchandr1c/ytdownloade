"""Unit tests for Pydantic configuration and featured playlists."""

from pathlib import Path

import pytest
from pydantic import ValidationError as PydanticValidationError

from app.config import (
    AppSettings,
    load_featured_playlists,
    load_settings,
    save_settings,
)


def test_default_settings_valid(tmp_path: Path) -> None:
    dl_dir = tmp_path / "downloads"
    settings = AppSettings(download_directory=dl_dir)
    assert settings.max_concurrent_downloads == 2
    assert settings.default_video_quality == "best"
    assert settings.default_audio_format == "mp3"
    assert settings.theme == "dark"
    assert settings.download_directory == dl_dir


def test_settings_validation_rejects_invalid_concurrency(tmp_path: Path) -> None:
    with pytest.raises(PydanticValidationError):
        AppSettings(download_directory=tmp_path, max_concurrent_downloads=0)
    with pytest.raises(PydanticValidationError):
        AppSettings(download_directory=tmp_path, max_concurrent_downloads=99)


def test_settings_validation_rejects_path_traversal_template(tmp_path: Path) -> None:
    with pytest.raises(Exception):
        AppSettings(download_directory=tmp_path, filename_template="../%(title)s.%(ext)s")


def test_save_and_load_settings_roundtrip(tmp_path: Path) -> None:
    cfg = tmp_path / "config.json"
    dl_dir = tmp_path / "my_videos"
    settings = AppSettings(
        download_directory=dl_dir,
        default_video_quality="1080p",
        default_audio_format="m4a",
        max_concurrent_downloads=3,
        notifications_enabled=False,
    )
    save_settings(settings, cfg)
    loaded = load_settings(cfg)
    assert loaded.download_directory == dl_dir
    assert loaded.default_video_quality == "1080p"
    assert loaded.default_audio_format == "m4a"
    assert loaded.max_concurrent_downloads == 3
    assert loaded.notifications_enabled is False


def test_featured_playlist_preloaded_in_config(tmp_path: Path) -> None:
    playlists = load_featured_playlists(tmp_path / "nonexistent.json")
    assert len(playlists) >= 1
    dsa = playlists[0]
    assert dsa.title == "DSA Learning Playlist"
    assert dsa.url == "https://youtube.com/playlist?list=PLDzeHZWIZsTryvtXdMr6rPh4IDexB5NIA"
