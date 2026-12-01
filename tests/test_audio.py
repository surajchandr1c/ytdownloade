"""Tests for audio extraction validation, FFmpeg dependency check, and conversion."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.audio import AudioDownloader
from app.downloader import DownloaderEngine
from app.error_handler import FFmpegNotFoundError, ValidationError
from tests.conftest import FakeYoutubeDL


def test_audio_download_requires_ffmpeg(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: None)
    audio = AudioDownloader(DownloaderEngine())
    with pytest.raises(FFmpegNotFoundError):
        audio.download_audio(
            url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            output_dir=tmp_path,
            audio_format="mp3",
        )


def test_audio_download_rejects_invalid_format(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: "ffmpeg")
    audio = AudioDownloader(DownloaderEngine())
    with pytest.raises(ValidationError):
        audio.download_audio(
            url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            output_dir=tmp_path,
            audio_format="ogg",
        )


@pytest.mark.parametrize("fmt", ["mp3", "m4a", "wav"])
def test_audio_download_saves_in_audio_subfolder(
    monkeypatch: pytest.MonkeyPatch,
    sample_video_info: dict[str, Any],
    tmp_path: Path,
    fmt: str,
) -> None:
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: "ffmpeg")
    engine = DownloaderEngine(
        ydl_factory=lambda opts: FakeYoutubeDL(
            opts, {"https://www.youtube.com/watch?v=dQw4w9WgXcQ": sample_video_info}
        )
    )
    audio = AudioDownloader(engine)
    result = audio.download_audio(
        url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        output_dir=tmp_path,
        audio_format=fmt,
        audio_quality="192",
    )

    assert result.download_type == "audio"
    assert result.file_format == fmt
    assert result.filepath.parent == (tmp_path / "Audio").resolve()
    assert result.filepath.exists()
