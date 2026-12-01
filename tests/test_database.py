"""Tests for SQLite database operations, parameterized queries, and persistence."""

from __future__ import annotations

from pathlib import Path

from app.config import AppSettings
from app.database import DatabaseManager


def test_database_initializes_tables_and_featured_playlists(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "test.db")
    featured = db.get_featured_playlists()
    assert len(featured) >= 1
    assert featured[0].title == "DSA Learning Playlist"
    assert "PLDzeHZWIZsTryvtXdMr6rPh4IDexB5NIA" in featured[0].url


def test_database_history_crud_and_stats(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "test.db")
    f1 = tmp_path / "lecture1.mp4"
    f1.write_bytes(b"video")

    rec_id = db.add_history_record(
        video_title="Lecture 1",
        video_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        download_type="video",
        file_location=str(f1),
        file_format="mp4",
        filesize_bytes=5,
        status="completed",
    )
    assert rec_id > 0

    db.add_history_record(
        video_title="Private Video",
        video_url="https://www.youtube.com/watch?v=abc12345678",
        download_type="video",
        file_location="",
        file_format="mp4",
        status="failed",
        error_details="Video is private",
    )

    all_rows = db.get_history()
    assert len(all_rows) == 2
    assert all_rows[0].video_title == "Private Video"

    completed_rows = db.get_history(status_filter="completed")
    assert len(completed_rows) == 1
    assert completed_rows[0].video_title == "Lecture 1"

    # Parameterized search safely handles SQL-like input
    search_rows = db.get_history(search="'; DROP TABLE download_history; --")
    assert search_rows == []
    assert len(db.get_history()) == 2

    stats = db.get_stats()
    assert stats["total"] == 2
    assert stats["completed"] == 1
    assert stats["failed"] == 1
    assert stats["total_files"] == 1

    db.delete_history_record(rec_id)
    assert len(db.get_history()) == 1

    db.clear_history()
    assert db.get_history() == []


def test_database_settings_roundtrip(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "test.db")
    settings = AppSettings(
        download_directory=tmp_path / "dl",
        default_video_quality="720p",
        default_audio_format="wav",
        max_concurrent_downloads=4,
        notifications_enabled=False,
    )
    db.save_settings(settings)
    loaded = db.load_settings()
    assert loaded is not None
    assert loaded.default_video_quality == "720p"
    assert loaded.default_audio_format == "wav"
    assert loaded.max_concurrent_downloads == 4
    assert loaded.notifications_enabled is False
