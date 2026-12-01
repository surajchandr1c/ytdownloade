"""Integration tests for DownloadTaskManager: pause/resume, bulk actions, selection, deletion, and persistence."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication

from app.config import AppSettings
from app.database import DatabaseManager
from app.downloader import DownloaderEngine
from app.manager import DownloadManager, DownloadTaskManager
from app.playlist import PlaylistMetadata, PlaylistVideoItem
from tests.conftest import FakeYoutubeDL


def _process_until(condition: Any, timeout_ms: int = 4000) -> bool:
    import time

    app = QApplication.instance() or QApplication([])
    deadline = time.monotonic() + (timeout_ms / 1000.0)
    while time.monotonic() < deadline:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    return condition()


def test_manager_enqueues_completes_and_logs_to_db(
    monkeypatch: pytest.MonkeyPatch,
    sample_video_info: dict[str, Any],
    tmp_path: Path,
) -> None:
    QApplication.instance() or QApplication([])
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: "ffmpeg")
    db = DatabaseManager(tmp_path / "mgr.db")
    settings = AppSettings(download_directory=tmp_path / "dl", max_concurrent_downloads=1)
    engine = DownloaderEngine(
        ydl_factory=lambda opts: FakeYoutubeDL(
            opts, {"https://www.youtube.com/watch?v=dQw4w9WgXcQ": sample_video_info}
        )
    )
    manager = DownloadManager(settings=settings, db=db, engine=engine)

    task_id = manager.enqueue_video(
        url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        title="Sample Tech Lecture",
        quality="720p",
        output_format="mp4",
    )

    assert _process_until(
        lambda: (t := manager.get_task(task_id)) is not None and t.status == "completed"
    )

    history = db.get_history()
    assert len(history) == 1
    assert history[0].status == "completed"
    assert Path(history[0].file_location).exists()
    manager.shutdown()


def test_manager_records_failure_and_supports_retry(
    monkeypatch: pytest.MonkeyPatch,
    sample_video_info: dict[str, Any],
    tmp_path: Path,
) -> None:
    QApplication.instance() or QApplication([])
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: "ffmpeg")

    should_fail = {"flag": True}

    def _factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        err = Exception("ERROR: Unable to download webpage: timed out") if should_fail["flag"] else None
        return FakeYoutubeDL(
            opts,
            {"https://www.youtube.com/watch?v=dQw4w9WgXcQ": sample_video_info},
            raise_on_extract=err,
        )

    db = DatabaseManager(tmp_path / "retry.db")
    settings = AppSettings(download_directory=tmp_path / "dl")
    manager = DownloadManager(settings=settings, db=db, engine=DownloaderEngine(ydl_factory=_factory))

    task_id = manager.enqueue_video(
        url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        title="Retry Video",
    )
    assert _process_until(lambda: manager.get_task(task_id).status == "failed") is True

    should_fail["flag"] = False
    retry_id = manager.retry_task(task_id)
    assert retry_id == task_id
    assert len(manager.get_all_tasks()) == 1
    assert _process_until(lambda: manager.get_task(retry_id).status == "completed") is True
    assert len(manager.get_all_tasks()) == 1
    manager.shutdown()


def test_individual_pause_and_resume_preserves_partial_file(
    monkeypatch: pytest.MonkeyPatch,
    sample_video_info: dict[str, Any],
    tmp_path: Path,
) -> None:
    QApplication.instance() or QApplication([])
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: "ffmpeg")

    db = DatabaseManager(tmp_path / "pause.db")
    settings = AppSettings(download_directory=tmp_path / "dl", max_concurrent_downloads=1)
    engine = DownloaderEngine(
        ydl_factory=lambda opts: FakeYoutubeDL(
            opts,
            {"https://www.youtube.com/watch?v=dQw4w9WgXcQ": sample_video_info},
            simulate_chunks=10,
            chunk_delay_sec=0.05,
        )
    )
    manager = DownloadTaskManager(settings=settings, db=db, engine=engine)

    task_id = manager.enqueue_video(
        url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        title="Pausable Video",
        quality="720p",
        output_format="mp4",
    )

    assert _process_until(
        lambda: (t := manager.get_task(task_id)) is not None
        and t.status == "downloading"
        and t.downloaded_bytes > 0
    )
    assert manager.pause_task(task_id) is True
    assert _process_until(lambda: manager.get_task(task_id).status == "paused") is True

    paused_task = manager.get_task(task_id)
    assert paused_task is not None
    assert paused_task.status == "paused"  # Never marked cancelled
    assert paused_task.can_resume is True
    assert paused_task.partial_filepath
    assert Path(paused_task.partial_filepath).exists()

    # Pausing an already paused download is a safe no-op
    assert manager.pause_task(task_id) is False

    # Resume and verify completion at the exact target path (not duplicated)
    assert manager.resume_task(task_id) is True
    assert _process_until(lambda: manager.get_task(task_id).status == "completed") is True
    completed_task = manager.get_task(task_id)
    assert completed_task is not None
    assert Path(completed_task.filepath).exists()
    assert "(1)" not in Path(completed_task.filepath).name

    # Resuming a completed download is a safe no-op
    assert manager.resume_task(task_id) is False
    manager.shutdown()


def test_bulk_selection_pause_resume_cancel_and_delete(
    monkeypatch: pytest.MonkeyPatch,
    sample_video_info: dict[str, Any],
    tmp_path: Path,
) -> None:
    QApplication.instance() or QApplication([])
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: "ffmpeg")

    info_map = {
        "https://www.youtube.com/watch?v=vid11111111": {**sample_video_info, "id": "vid11111111", "title": "Vid One"},
        "https://www.youtube.com/watch?v=vid22222222": {**sample_video_info, "id": "vid22222222", "title": "Vid Two"},
    }
    db = DatabaseManager(tmp_path / "bulk.db")
    settings = AppSettings(download_directory=tmp_path / "dl", max_concurrent_downloads=2)
    engine = DownloaderEngine(
        ydl_factory=lambda opts: FakeYoutubeDL(
            opts, info_map, simulate_chunks=10, chunk_delay_sec=0.05
        )
    )
    manager = DownloadTaskManager(settings=settings, db=db, engine=engine)

    t1 = manager.enqueue_video("https://www.youtube.com/watch?v=vid11111111", "Vid One")
    t2 = manager.enqueue_video("https://www.youtube.com/watch?v=vid22222222", "Vid Two")

    assert _process_until(
        lambda: manager.get_task(t1).status == "downloading"
        and manager.get_task(t2).status == "downloading"
    )

    # Select All & Deselect All
    manager.select_all()
    assert len(manager.get_selected_tasks()) == 2
    manager.deselect_all()
    assert len(manager.get_selected_tasks()) == 0

    # Bulk pause
    manager.select_all()
    assert manager.pause_selected() == 2
    assert _process_until(
        lambda: manager.get_task(t1).status == "paused" and manager.get_task(t2).status == "paused"
    )

    # Bulk resume
    assert manager.resume_selected() == 2
    assert _process_until(
        lambda: manager.get_task(t1).status == "completed"
        and manager.get_task(t2).status == "completed"
    )

    f1 = Path(manager.get_task(t1).filepath)
    f2 = Path(manager.get_task(t2).filepath)
    assert f1.exists() and f2.exists()

    # Delete t1 history-only -> physical file stays
    manager.deselect_all()
    manager.set_task_selected(t1, True)
    assert manager.delete_selected(delete_files=False) == 1
    assert manager.get_task(t1) is None
    assert f1.exists()

    # Delete t2 with delete_files=True -> physical file removed
    manager.set_task_selected(t2, True)
    assert manager.delete_selected(delete_files=True) == 1
    assert manager.get_task(t2) is None
    assert not f2.exists()
    manager.shutdown()


def test_delete_active_download_stops_worker_safely(
    monkeypatch: pytest.MonkeyPatch,
    sample_video_info: dict[str, Any],
    tmp_path: Path,
) -> None:
    QApplication.instance() or QApplication([])
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: "ffmpeg")

    db = DatabaseManager(tmp_path / "del_active.db")
    settings = AppSettings(download_directory=tmp_path / "dl", max_concurrent_downloads=1)
    engine = DownloaderEngine(
        ydl_factory=lambda opts: FakeYoutubeDL(
            opts,
            {"https://www.youtube.com/watch?v=dQw4w9WgXcQ": sample_video_info},
            simulate_chunks=15,
            chunk_delay_sec=0.04,
        )
    )
    manager = DownloadTaskManager(settings=settings, db=db, engine=engine)
    tid = manager.enqueue_video("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "Active Del")

    assert _process_until(lambda: manager.get_task(tid).status == "downloading")
    assert manager.delete_task(tid, delete_file=True) is True
    assert manager.get_task(tid) is None
    manager.shutdown()


def test_duplicate_prevention_and_playlist_enqueue(
    monkeypatch: pytest.MonkeyPatch,
    sample_video_info: dict[str, Any],
    tmp_path: Path,
) -> None:
    QApplication.instance() or QApplication([])
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: "ffmpeg")

    info_map = {
        "https://www.youtube.com/watch?v=vid11111111": {**sample_video_info, "id": "vid11111111", "title": "Intro"},
        "https://www.youtube.com/watch?v=vid33333333": {**sample_video_info, "id": "vid33333333", "title": "Arrays"},
    }
    db = DatabaseManager(tmp_path / "pl_q.db")
    settings = AppSettings(download_directory=tmp_path / "dl", max_concurrent_downloads=2)
    engine = DownloaderEngine(
        ydl_factory=lambda opts: FakeYoutubeDL(opts, info_map, simulate_chunks=2, chunk_delay_sec=0.03)
    )
    manager = DownloadTaskManager(settings=settings, db=db, engine=engine)

    # Single video duplicate prevention while active
    t_first = manager.enqueue_video("https://www.youtube.com/watch?v=vid11111111", "Intro")
    t_dup = manager.enqueue_video("https://www.youtube.com/watch?v=vid11111111", "Intro")
    assert t_first == t_dup

    assert _process_until(lambda: manager.get_task(t_first).status == "completed")

    playlist = PlaylistMetadata(
        playlist_id="PL1234567890",
        title="DSA Learning Playlist",
        url="https://www.youtube.com/playlist?list=PL1234567890",
        channel="Instructor",
        thumbnail_url="",
        items=[
            PlaylistVideoItem(1, "vid11111111", "Intro", "https://www.youtube.com/watch?v=vid11111111", 120, "02:00", is_available=True),
            PlaylistVideoItem(2, "vid22222222", "[Private video]", "", None, "--:--", is_available=False, unavailable_reason="Private video"),
            PlaylistVideoItem(3, "vid33333333", "Arrays", "https://www.youtube.com/watch?v=vid33333333", 180, "03:00", is_available=True),
        ],
    )

    # Duplicate items in same selection + unavailable item
    summary = manager.enqueue_playlist(
        playlist=playlist,
        selected_items=[playlist.items[0], playlist.items[0], playlist.items[1], playlist.items[2]],
        output_dir=tmp_path / "dl",
    )
    assert summary.queued_count == 2
    assert len(summary.skipped_duplicates) == 1
    assert len(summary.skipped_unavailable) == 1

    assert _process_until(
        lambda: all(manager.get_task(tid).status == "completed" for tid in summary.task_ids)
    )
    first_pl_file = Path(manager.get_task(summary.task_ids[0]).filepath)
    assert first_pl_file.parent.name == "DSA Learning Playlist"
    assert first_pl_file.name.startswith("001 - ")
    manager.shutdown()


def test_task_persistence_and_partial_verification_after_restart(tmp_path: Path) -> None:
    QApplication.instance() or QApplication([])
    db_path = tmp_path / "restart.db"
    db = DatabaseManager(db_path)

    part_file = tmp_path / "dl" / "Video.mp4.part"
    part_file.parent.mkdir(parents=True, exist_ok=True)
    part_file.write_bytes(b"partial-bytes")

    # Simulate an interrupted active task with intact .part and one with missing .part
    db.upsert_task(
        task_id="t_intact",
        video_id="dQw4w9WgXcQ",
        video_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        title="Intact Interrupted Video",
        duration_text="03:05",
        thumbnail_url="",
        download_type="video",
        output_dir=str(tmp_path / "dl"),
        quality="720p",
        output_format="mp4",
        audio_quality="192",
        filename_template="%(title)s.%(ext)s",
        status="downloading",
        percent=45.0,
        downloaded_bytes=450,
        total_bytes=1000,
        filepath=str(tmp_path / "dl" / "Video.mp4"),
        partial_filepath=str(part_file),
        error_message="",
        playlist_title="",
        playlist_index=None,
        created_at="2026-12-01 12:00:00",
    )
    db.upsert_task(
        task_id="t_missing",
        video_id="abc12345678",
        video_url="https://www.youtube.com/watch?v=abc12345678",
        title="Missing Partial Video",
        duration_text="02:00",
        thumbnail_url="",
        download_type="video",
        output_dir=str(tmp_path / "dl"),
        quality="720p",
        output_format="mp4",
        audio_quality="192",
        filename_template="%(title)s.%(ext)s",
        status="downloading",
        percent=60.0,
        downloaded_bytes=600,
        total_bytes=1000,
        filepath=str(tmp_path / "dl" / "Missing.mp4"),
        partial_filepath=str(tmp_path / "dl" / "Missing.mp4.part"),
        error_message="",
        playlist_title="",
        playlist_index=None,
        created_at="2026-12-01 12:01:00",
    )

    settings = AppSettings(download_directory=tmp_path / "dl")
    restored_mgr = DownloadTaskManager(settings=settings, db=db)

    intact = restored_mgr.get_task("t_intact")
    missing = restored_mgr.get_task("t_missing")
    assert intact is not None and intact.status == "paused" and intact.can_resume is True
    assert missing is not None and missing.status == "paused" and missing.can_resume is False
    assert restored_mgr.resume_task("t_missing") is False
    restored_mgr.shutdown()
