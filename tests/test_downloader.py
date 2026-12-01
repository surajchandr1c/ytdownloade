"""Tests for video metadata extraction, downloading, progress, cancellation, and error handling."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from app.downloader import DownloaderEngine, resolve_unique_filepath
from app.error_handler import DownloadCancelledError, FFmpegNotFoundError, YTDownloaderError
from app.progress import ProgressState
from tests.conftest import FakeYoutubeDL


def test_fetch_video_metadata_exposes_only_real_resolutions(
    monkeypatch: pytest.MonkeyPatch,
    sample_video_info: dict[str, Any],
) -> None:
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: "ffmpeg")
    engine = DownloaderEngine(
        ydl_factory=lambda opts: FakeYoutubeDL(
            opts, {"https://www.youtube.com/watch?v=dQw4w9WgXcQ": sample_video_info}
        )
    )
    meta = engine.fetch_video_metadata("https://youtu.be/dQw4w9WgXcQ")
    assert meta.title == "Sample Tech Lecture: Python Architecture"
    assert meta.duration_text == "03:05"
    assert meta.available_qualities == ["Best available", "360p", "720p"]
    # 1080p was NOT in formats, so it must NOT be promised
    assert "1080p" not in meta.available_qualities


def test_download_video_rejects_unavailable_quality(
    monkeypatch: pytest.MonkeyPatch,
    sample_video_info: dict[str, Any],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: "ffmpeg")
    engine = DownloaderEngine(
        ydl_factory=lambda opts: FakeYoutubeDL(
            opts, {"https://www.youtube.com/watch?v=dQw4w9WgXcQ": sample_video_info}
        )
    )
    meta = engine.fetch_video_metadata("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    with pytest.raises(YTDownloaderError, match="1080p"):
        engine.download_video(
            url=meta.url,
            output_dir=tmp_path,
            quality="1080p",
            metadata=meta,
        )


def test_download_video_without_ffmpeg_rejects_dash_only_quality(
    monkeypatch: pytest.MonkeyPatch,
    sample_video_info: dict[str, Any],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: None)
    engine = DownloaderEngine(
        ydl_factory=lambda opts: FakeYoutubeDL(
            opts, {"https://www.youtube.com/watch?v=dQw4w9WgXcQ": sample_video_info}
        )
    )
    meta = engine.fetch_video_metadata("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    # Without FFmpeg, only progressive 360p should be listed
    assert meta.available_qualities == ["Best available", "360p"]

    with pytest.raises(FFmpegNotFoundError):
        engine.download_video(
            url=meta.url,
            output_dir=tmp_path,
            quality="720p",
            metadata=meta,
        )


def test_download_video_reports_real_progress_and_creates_file(
    monkeypatch: pytest.MonkeyPatch,
    sample_video_info: dict[str, Any],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: "ffmpeg")
    engine = DownloaderEngine(
        ydl_factory=lambda opts: FakeYoutubeDL(
            opts, {"https://www.youtube.com/watch?v=dQw4w9WgXcQ": sample_video_info}
        )
    )
    seen_states: list[ProgressState] = []
    result = engine.download_video(
        url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        output_dir=tmp_path,
        quality="720p",
        output_format="mp4",
        progress_callback=seen_states.append,
        task_id="t1",
    )

    assert result.status == "completed"
    assert result.filepath.exists()
    assert result.filesize_bytes > 0
    assert any(s.status == "downloading" and s.percent > 0 for s in seen_states)
    assert seen_states[-1].status == "completed"
    assert seen_states[-1].percent == 100.0


def test_download_video_cancellation_raises_cancelled(
    monkeypatch: pytest.MonkeyPatch,
    sample_video_info: dict[str, Any],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: "ffmpeg")
    cancel_event = threading.Event()

    def _cancel_on_first_chunk(state: ProgressState) -> None:
        if state.status == "downloading":
            cancel_event.set()

    engine = DownloaderEngine(
        ydl_factory=lambda opts: FakeYoutubeDL(
            opts,
            {"https://www.youtube.com/watch?v=dQw4w9WgXcQ": sample_video_info},
            simulate_chunks=5,
        )
    )
    with pytest.raises(DownloadCancelledError):
        engine.download_video(
            url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            output_dir=tmp_path,
            progress_callback=_cancel_on_first_chunk,
            cancel_event=cancel_event,
        )


def test_resolve_unique_filepath_handles_duplicates(tmp_path: Path) -> None:
    first = tmp_path / "video.mp4"
    first.write_bytes(b"1")
    second = resolve_unique_filepath(first)
    assert second.name == "video (1).mp4"
    second.write_bytes(b"2")
    third = resolve_unique_filepath(first)
    assert third.name == "video (2).mp4"
