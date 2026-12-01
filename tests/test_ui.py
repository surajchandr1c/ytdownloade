"""UI smoke and integration tests for MainWindow, Download Manager bulk controls, and Playlist Browser."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication

from app.config import AppSettings
from app.database import DatabaseManager
from app.downloader import DownloaderEngine
from app.manager import DownloadManager
from app.playlist import PlaylistMetadata, PlaylistVideoItem
from tests.conftest import FakeYoutubeDL
from ui.main_window import MainWindow

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def window(tmp_path: Path, sample_video_info: dict[str, Any]) -> MainWindow:
    QApplication.instance() or QApplication([])
    db = DatabaseManager(tmp_path / "ui_test.db")
    settings = AppSettings(download_directory=tmp_path / "downloads")
    engine = DownloaderEngine(
        ydl_factory=lambda opts: FakeYoutubeDL(
            opts,
            {"https://www.youtube.com/watch?v=dQw4w9WgXcQ": sample_video_info},
            simulate_chunks=4,
        )
    )
    manager = DownloadManager(settings=settings, db=db, engine=engine)
    win = MainWindow(db=db, manager=manager)
    yield win
    manager.shutdown()
    win.close()


def test_all_sidebar_pages_navigate_cleanly(window: MainWindow) -> None:
    for key in ("home", "video", "playlist", "audio", "history", "settings", "about"):
        window.navigate_to(key)
        assert window.stack.currentWidget() is window._pages[key]


def test_video_page_rejects_invalid_url_gracefully(window: MainWindow) -> None:
    window.navigate_to("video")
    window.video_page.url_input.setText("https://not-youtube.com/watch?v=123")
    window.video_page._on_fetch_clicked()
    assert window.video_page.error_label.text() != ""


def test_playlist_page_rejects_invalid_url_gracefully(window: MainWindow) -> None:
    window.navigate_to("playlist")
    window.playlist_page.url_input.setText("not a url")
    window.playlist_page._on_fetch_clicked()
    assert window.playlist_page.error_label.text() != ""


def test_settings_page_validates_bad_template(window: MainWindow, tmp_path: Path) -> None:
    window.navigate_to("settings")
    window.settings_page.dir_input.setText(str(tmp_path / "dl"))
    window.settings_page.template_input.setText("../%(title)s.%(ext)s")
    window.settings_page._on_save()
    assert "Invalid settings" in window.settings_page.feedback_label.text()


def test_playlist_browser_lazy_loads_and_controls_selection(window: MainWindow) -> None:
    window.navigate_to("playlist")
    items = [
        PlaylistVideoItem(
            index=i,
            video_id=f"vid{i:08d}",
            title=f"Lecture {i:03d}" if i != 2 else "[Private video]",
            url=f"https://www.youtube.com/watch?v=vid{i:08d}" if i != 2 else "",
            duration_seconds=300 if i != 2 else None,
            duration_text="05:00" if i != 2 else "--:--",
            is_available=(i != 2),
            unavailable_reason="" if i != 2 else "Private video",
        )
        for i in range(1, 76)  # >50 to exercise lazy batch pagination
    ]
    meta = PlaylistMetadata(
        playlist_id="PL9999999999",
        title="Large DSA Course",
        url="https://www.youtube.com/playlist?list=PL9999999999",
        channel="Instructor",
        thumbnail_url="",
        items=items,
    )
    window.playlist_page._on_playlist_loaded(meta)

    # First batch renders 50 items, remaining 25 via load_more_btn
    assert window.playlist_page._rendered_count == 50
    assert not window.playlist_page.load_more_btn.isHidden()
    assert "Selected videos: 74" in window.playlist_page.pl_counts_lbl.text()

    window.playlist_page.deselect_all_videos()
    assert "Selected videos: 0" in window.playlist_page.pl_counts_lbl.text()
    assert not window.playlist_page.dl_selected_btn.isEnabled()

    window.playlist_page.select_all_videos()
    assert "Selected videos: 74" in window.playlist_page.pl_counts_lbl.text()
    assert window.playlist_page.dl_selected_btn.isEnabled()


def test_history_page_selection_counter_and_delete_confirmation(
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window.navigate_to("history")
    tid = window.manager.enqueue_video(
        url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        title="UI Task",
    )
    QApplication.processEvents()

    assert "Selected: 0 of 1" in window.history_page.selected_counter_lbl.text()
    window.history_page._on_select_all_clicked(True)
    QApplication.processEvents()
    assert "Selected: 1 of 1" in window.history_page.selected_counter_lbl.text()
    assert not window.history_page.bulk_bar.isHidden()

    # Cancel confirmation -> task must NOT be deleted
    monkeypatch.setattr("ui.history_page.prompt_delete_confirmation", lambda *a, **k: "cancel")
    window.history_page._on_delete_selected_clicked()
    assert window.manager.get_task(tid) is not None

    # History-only confirmation -> task deleted
    monkeypatch.setattr("ui.history_page.prompt_delete_confirmation", lambda *a, **k: "history_only")
    window.history_page._on_delete_selected_clicked()
    assert window.manager.get_task(tid) is None


def test_all_enabled_buttons_use_pointing_hand_cursor(window: MainWindow) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPushButton

    buttons = window.findChildren(QPushButton)
    assert len(buttons) > 10
    for btn in buttons:
        if btn.isEnabled():
            assert btn.cursor().shape() == Qt.CursorShape.PointingHandCursor


def test_responsive_window_resize_and_card_grid(window: MainWindow) -> None:
    from ui.components.layouts import ResponsiveCardGrid

    window.show()
    for w, h in ((780, 560), (1024, 720), (1440, 900)):
        window.resize(w, h)
        for key in ("home", "video", "playlist", "audio", "history", "settings", "about"):
            window.navigate_to(key)
            QApplication.processEvents()

    grids = window.home_page.findChildren(ResponsiveCardGrid)
    assert len(grids) == 2
    stat_grid = grids[1]

    window.navigate_to("home")
    window.resize(780, 560)
    QApplication.processEvents()
    assert stat_grid._current_cols in (1, 2)

    window.resize(1440, 900)
    QApplication.processEvents()
    assert stat_grid._current_cols == 4


def test_retry_updates_same_task_row_without_duplicating(
    tmp_path: Path,
    sample_video_info: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time

    QApplication.instance() or QApplication([])
    monkeypatch.setattr("app.downloader.resolve_ffmpeg_executable", lambda _p=None: "ffmpeg")
    should_fail = {"flag": True}

    def _factory(opts: dict[str, Any]) -> FakeYoutubeDL:
        err = (
            Exception("[download] Got error: Remote end closed connection without response. Giving up after 3 retries")
            if should_fail["flag"]
            else None
        )
        return FakeYoutubeDL(
            opts,
            {"https://www.youtube.com/watch?v=dQw4w9WgXcQ": sample_video_info},
            raise_on_extract=err,
            simulate_chunks=2,
        )

    db = DatabaseManager(tmp_path / "ui_retry.db")
    settings = AppSettings(download_directory=tmp_path / "dl")
    manager = DownloadManager(settings=settings, db=db, engine=DownloaderEngine(ydl_factory=_factory))
    win = MainWindow(db=db, manager=manager)

    try:
        win.navigate_to("history")
        tid = manager.enqueue_video("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "Same Row Retry")

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            QApplication.processEvents()
            if manager.get_task(tid).status == "failed":
                break
            time.sleep(0.02)

        assert len(win.history_page._task_rows) == 1
        original_row = win.history_page._task_rows[tid]
        assert original_row.status_label.text() == "Failed"

        # Click Retry button directly on the row -> must reuse same widget & task_id
        should_fail["flag"] = False
        original_row.retry_btn.click()

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            QApplication.processEvents()
            if manager.get_task(tid).status == "completed":
                break
            time.sleep(0.02)

        assert len(win.history_page._task_rows) == 1
        assert win.history_page._task_rows[tid] is original_row
        assert original_row.status_label.text() == "Completed"
    finally:
        manager.shutdown()
        win.close()

