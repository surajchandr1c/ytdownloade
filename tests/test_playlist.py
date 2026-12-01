"""Tests for playlist metadata extraction, featured playlist, and selective download."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.downloader import DownloaderEngine
from app.error_handler import EmptyPlaylistError
from app.playlist import PlaylistService
from tests.conftest import FakeYoutubeDL


@pytest.fixture
def sample_playlist_info() -> dict[str, Any]:
    return {
        "id": "PLDzeHZWIZsTryvtXdMr6rPh4IDexB5NIA",
        "title": "DSA Learning Playlist",
        "uploader": "CodeHelp",
        "entries": [
            {
                "id": "vid11111111",
                "title": "Lecture 1: Intro to C++",
                "duration": 600,
                "url": "https://www.youtube.com/watch?v=vid11111111",
            },
            {
                "id": "vid22222222",
                "title": "[Private video]",
                "duration": None,
                "availability": "private",
            },
            {
                "id": "vid33333333",
                "title": "Lecture 3: Arrays",
                "duration": 900,
                "url": "https://www.youtube.com/watch?v=vid33333333",
            },
        ],
    }


def test_fetch_playlist_detects_available_and_private_items(
    monkeypatch: pytest.MonkeyPatch,
    sample_playlist_info: dict[str, Any],
) -> None:
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: "ffmpeg")
    pl_url = "https://www.youtube.com/playlist?list=PLDzeHZWIZsTryvtXdMr6rPh4IDexB5NIA"
    engine = DownloaderEngine(
        ydl_factory=lambda opts: FakeYoutubeDL(opts, {pl_url: sample_playlist_info})
    )
    service = PlaylistService(engine)
    meta = service.fetch_playlist_metadata(pl_url)

    assert meta.title == "DSA Learning Playlist"
    assert meta.total_count == 3
    assert meta.available_count == 2
    assert meta.unavailable_count == 1
    assert meta.items[0].is_available is True
    assert meta.items[1].is_available is False
    assert "private" in meta.items[1].unavailable_reason.lower()


def test_empty_playlist_raises_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: "ffmpeg")
    pl_url = "https://www.youtube.com/playlist?list=PL1234567890"
    engine = DownloaderEngine(
        ydl_factory=lambda opts: FakeYoutubeDL(opts, {pl_url: {"id": "PL1234567890", "entries": []}})
    )
    service = PlaylistService(engine)
    with pytest.raises(EmptyPlaylistError):
        service.fetch_playlist_metadata(pl_url)


def test_selective_playlist_download_creates_folder_and_reports_errors(
    monkeypatch: pytest.MonkeyPatch,
    sample_playlist_info: dict[str, Any],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: "ffmpeg")
    pl_url = "https://www.youtube.com/playlist?list=PLDzeHZWIZsTryvtXdMr6rPh4IDexB5NIA"

    info_map = {
        pl_url: sample_playlist_info,
        "https://www.youtube.com/watch?v=vid11111111": {
            "id": "vid11111111",
            "title": "Lecture 1: Intro to C++",
            "ext": "mp4",
            "formats": [],
        },
        "https://www.youtube.com/watch?v=vid33333333": {
            "id": "vid33333333",
            "title": "Lecture 3: Arrays",
            "ext": "mp4",
            "formats": [],
        },
    }

    engine = DownloaderEngine(ydl_factory=lambda opts: FakeYoutubeDL(opts, info_map))
    service = PlaylistService(engine)
    meta = service.fetch_playlist_metadata(pl_url)

    # Select item 1 (available) and item 2 (private -> must be reported, not silent!)
    report = service.download_playlist_items(
        playlist=meta,
        selected_items=[meta.items[0], meta.items[1]],
        output_dir=tmp_path,
        quality="best",
        output_format="mp4",
    )

    assert report.playlist_dir == (tmp_path / "DSA Learning Playlist").resolve()
    assert len(report.completed) == 1
    assert report.completed[0].filepath.name.startswith("001 - ")
    assert report.completed[0].filepath.exists()
    assert len(report.failed) == 1
    assert len(report.skipped_unavailable) == 1
