"""SQLite database persistence for download history, settings, and featured playlists."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

from app.config import (
    DEFAULT_DB_PATH,
    AppSettings,
    FeaturedPlaylistConfig,
    load_featured_playlists,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DownloadHistoryRecord:
    """Represents a row in the download_history table."""

    id: int
    video_title: str
    video_url: str
    download_type: str
    file_location: str
    file_format: str
    filesize_bytes: int
    download_date: str
    status: str
    error_details: str = ""


@dataclass(frozen=True)
class PersistedTaskRow:
    """Represents a row in the download_tasks table for restart persistence."""

    task_id: str
    video_id: str
    video_url: str
    title: str
    duration_text: str
    thumbnail_url: str
    download_type: str
    output_dir: str
    quality: str
    output_format: str
    audio_quality: str
    filename_template: str
    status: str
    percent: float
    downloaded_bytes: int
    total_bytes: Optional[int]
    filepath: str
    partial_filepath: str
    error_message: str
    playlist_title: str
    playlist_index: Optional[int]
    created_at: str
    updated_at: str


class DatabaseManager:
    """Thread-safe SQLite manager using parameterized queries."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self._lock = threading.RLock()
        self.initialize()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self) -> None:
        """Create required tables and seed initial featured playlists."""
        with self._lock, self._connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS download_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    video_title TEXT NOT NULL,
                    video_url TEXT NOT NULL,
                    download_type TEXT NOT NULL,
                    file_location TEXT NOT NULL,
                    file_format TEXT NOT NULL,
                    filesize_bytes INTEGER NOT NULL DEFAULT 0,
                    download_date TEXT NOT NULL,
                    status TEXT NOT NULL,
                    error_details TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS download_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS featured_playlists (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL UNIQUE,
                    description TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT 'Featured',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS download_tasks (
                    task_id TEXT PRIMARY KEY,
                    video_id TEXT NOT NULL DEFAULT '',
                    video_url TEXT NOT NULL,
                    title TEXT NOT NULL,
                    duration_text TEXT NOT NULL DEFAULT '--:--',
                    thumbnail_url TEXT NOT NULL DEFAULT '',
                    download_type TEXT NOT NULL,
                    output_dir TEXT NOT NULL,
                    quality TEXT NOT NULL DEFAULT 'best',
                    output_format TEXT NOT NULL DEFAULT 'mp4',
                    audio_quality TEXT NOT NULL DEFAULT '192',
                    filename_template TEXT NOT NULL DEFAULT '%(title)s.%(ext)s',
                    status TEXT NOT NULL,
                    percent REAL NOT NULL DEFAULT 0.0,
                    downloaded_bytes INTEGER NOT NULL DEFAULT 0,
                    total_bytes INTEGER,
                    filepath TEXT NOT NULL DEFAULT '',
                    partial_filepath TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    playlist_title TEXT NOT NULL DEFAULT '',
                    playlist_index INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

        self.seed_featured_playlists(load_featured_playlists())

    @staticmethod
    def _utc_now_iso() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    def add_history_record(
        self,
        video_title: str,
        video_url: str,
        download_type: str,
        file_location: str,
        file_format: str,
        status: str,
        filesize_bytes: int = 0,
        error_details: str = "",
        download_date: Optional[str] = None,
    ) -> int:
        """Insert a new download history row and return its ID."""
        timestamp = download_date or self._utc_now_iso()
        with self._lock, self._connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO download_history (
                    video_title, video_url, download_type, file_location,
                    file_format, filesize_bytes, download_date, status, error_details
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    video_title,
                    video_url,
                    download_type,
                    file_location,
                    file_format,
                    int(filesize_bytes),
                    timestamp,
                    status,
                    error_details or "",
                ),
            )
            return int(cursor.lastrowid or 0)

    def get_history(
        self,
        limit: int = 200,
        status_filter: Optional[str] = None,
        search: str = "",
    ) -> list[DownloadHistoryRecord]:
        """Query download history ordered newest-first with optional filtering."""
        clauses: list[str] = []
        params: list[object] = []

        if status_filter and status_filter.lower() != "all":
            clauses.append("status = ?")
            params.append(status_filter.lower())

        if search.strip():
            pattern = f"%{search.strip()}%"
            clauses.append("(video_title LIKE ? OR video_url LIKE ? OR file_format LIKE ?)")
            params.extend([pattern, pattern, pattern])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT id, video_title, video_url, download_type, file_location,
                   file_format, filesize_bytes, download_date, status, error_details
            FROM download_history
            {where_sql}
            ORDER BY id DESC
            LIMIT ?
        """
        params.append(int(limit))

        with self._lock, self._connection() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()

        return [
            DownloadHistoryRecord(
                id=int(row["id"]),
                video_title=str(row["video_title"]),
                video_url=str(row["video_url"]),
                download_type=str(row["download_type"]),
                file_location=str(row["file_location"]),
                file_format=str(row["file_format"]),
                filesize_bytes=int(row["filesize_bytes"] or 0),
                download_date=str(row["download_date"]),
                status=str(row["status"]),
                error_details=str(row["error_details"] or ""),
            )
            for row in rows
        ]

    def get_stats(self) -> dict[str, int]:
        """Compute aggregate download counts for the dashboard."""
        with self._lock, self._connection() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END), 0) AS completed,
                    COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed
                FROM download_history
                """
            ).fetchone()

            completed_paths = conn.execute(
                "SELECT file_location FROM download_history WHERE status = 'completed'"
            ).fetchall()

        existing_files = 0
        for p_row in completed_paths:
            loc = str(p_row["file_location"] or "")
            if loc and Path(loc).exists():
                existing_files += 1

        return {
            "total": int(row["total"]) if row else 0,
            "completed": int(row["completed"]) if row else 0,
            "failed": int(row["failed"]) if row else 0,
            "total_files": existing_files,
        }

    def delete_history_record(self, record_id: int) -> None:
        """Delete a single download history row by primary key."""
        with self._lock, self._connection() as conn:
            conn.execute("DELETE FROM download_history WHERE id = ?", (int(record_id),))

    def clear_history(self) -> None:
        """Remove all rows from download_history."""
        with self._lock, self._connection() as conn:
            conn.execute("DELETE FROM download_history")

    def save_settings(self, settings: AppSettings) -> None:
        """Persist validated settings key/value pairs into SQLite."""
        now = self._utc_now_iso()
        data = settings.model_dump(mode="json")
        with self._lock, self._connection() as conn:
            for key, value in data.items():
                conn.execute(
                    """
                    INSERT INTO download_settings (key, value, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        value = excluded.value,
                        updated_at = excluded.updated_at
                    """,
                    (key, json.dumps(value), now),
                )

    def load_settings(self) -> Optional[AppSettings]:
        """Reconstruct AppSettings from SQLite if stored, else return None."""
        with self._lock, self._connection() as conn:
            rows = conn.execute("SELECT key, value FROM download_settings").fetchall()
        if not rows:
            return None

        raw: dict[str, object] = {}
        for row in rows:
            raw[str(row["key"])] = json.loads(str(row["value"]))
        return AppSettings.model_validate(raw)

    def seed_featured_playlists(self, playlists: list[FeaturedPlaylistConfig]) -> None:
        """Upsert configured featured playlists into SQLite."""
        now = self._utc_now_iso()
        with self._lock, self._connection() as conn:
            for pl in playlists:
                conn.execute(
                    """
                    INSERT INTO featured_playlists (title, url, description, category, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(url) DO UPDATE SET
                        title = excluded.title,
                        description = excluded.description,
                        category = excluded.category
                    """,
                    (pl.title, pl.url, pl.description, pl.category, now),
                )

    def get_featured_playlists(self) -> list[FeaturedPlaylistConfig]:
        """Return featured playlists stored in the database."""
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                "SELECT title, url, description, category FROM featured_playlists ORDER BY id ASC"
            ).fetchall()
        return [
            FeaturedPlaylistConfig(
                title=str(row["title"]),
                url=str(row["url"]),
                description=str(row["description"] or ""),
                category=str(row["category"] or "Featured"),
            )
            for row in rows
        ]

    def upsert_task(
        self,
        *,
        task_id: str,
        video_id: str,
        video_url: str,
        title: str,
        duration_text: str,
        thumbnail_url: str,
        download_type: str,
        output_dir: str,
        quality: str,
        output_format: str,
        audio_quality: str,
        filename_template: str,
        status: str,
        percent: float,
        downloaded_bytes: int,
        total_bytes: Optional[int],
        filepath: str,
        partial_filepath: str,
        error_message: str,
        playlist_title: str,
        playlist_index: Optional[int],
        created_at: str,
    ) -> None:
        """Insert or update a download task snapshot for restart persistence."""
        now = self._utc_now_iso()
        with self._lock, self._connection() as conn:
            conn.execute(
                """
                INSERT INTO download_tasks (
                    task_id, video_id, video_url, title, duration_text, thumbnail_url,
                    download_type, output_dir, quality, output_format, audio_quality,
                    filename_template, status, percent, downloaded_bytes, total_bytes,
                    filepath, partial_filepath, error_message, playlist_title,
                    playlist_index, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    video_id = excluded.video_id,
                    title = excluded.title,
                    duration_text = excluded.duration_text,
                    thumbnail_url = excluded.thumbnail_url,
                    status = excluded.status,
                    percent = excluded.percent,
                    downloaded_bytes = excluded.downloaded_bytes,
                    total_bytes = excluded.total_bytes,
                    filepath = excluded.filepath,
                    partial_filepath = excluded.partial_filepath,
                    error_message = excluded.error_message,
                    updated_at = excluded.updated_at
                """,
                (
                    task_id,
                    video_id,
                    video_url,
                    title,
                    duration_text,
                    thumbnail_url,
                    download_type,
                    output_dir,
                    quality,
                    output_format,
                    audio_quality,
                    filename_template,
                    status,
                    float(percent),
                    int(downloaded_bytes),
                    int(total_bytes) if total_bytes is not None else None,
                    filepath,
                    partial_filepath,
                    error_message,
                    playlist_title,
                    playlist_index,
                    created_at,
                    now,
                ),
            )

    def get_all_persisted_tasks(self) -> list[PersistedTaskRow]:
        """Return all persisted tasks ordered newest-first by rowid."""
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                """
                SELECT task_id, video_id, video_url, title, duration_text, thumbnail_url,
                       download_type, output_dir, quality, output_format, audio_quality,
                       filename_template, status, percent, downloaded_bytes, total_bytes,
                       filepath, partial_filepath, error_message, playlist_title,
                       playlist_index, created_at, updated_at
                FROM download_tasks
                ORDER BY rowid ASC
                """
            ).fetchall()

        return [
            PersistedTaskRow(
                task_id=str(row["task_id"]),
                video_id=str(row["video_id"] or ""),
                video_url=str(row["video_url"]),
                title=str(row["title"]),
                duration_text=str(row["duration_text"] or "--:--"),
                thumbnail_url=str(row["thumbnail_url"] or ""),
                download_type=str(row["download_type"]),
                output_dir=str(row["output_dir"]),
                quality=str(row["quality"] or "best"),
                output_format=str(row["output_format"] or "mp4"),
                audio_quality=str(row["audio_quality"] or "192"),
                filename_template=str(row["filename_template"] or "%(title)s.%(ext)s"),
                status=str(row["status"]),
                percent=float(row["percent"] or 0.0),
                downloaded_bytes=int(row["downloaded_bytes"] or 0),
                total_bytes=int(row["total_bytes"]) if row["total_bytes"] is not None else None,
                filepath=str(row["filepath"] or ""),
                partial_filepath=str(row["partial_filepath"] or ""),
                error_message=str(row["error_message"] or ""),
                playlist_title=str(row["playlist_title"] or ""),
                playlist_index=int(row["playlist_index"]) if row["playlist_index"] is not None else None,
                created_at=str(row["created_at"]),
                updated_at=str(row["updated_at"]),
            )
            for row in rows
        ]

    def delete_task_record(self, task_id: str) -> None:
        """Delete a persisted task from download_tasks."""
        with self._lock, self._connection() as conn:
            conn.execute("DELETE FROM download_tasks WHERE task_id = ?", (task_id,))

    def delete_history_matching(self, video_url: str, file_location: str = "", video_title: str = "") -> None:
        """Delete matching download_history records when a managed task is deleted."""
        with self._lock, self._connection() as conn:
            if file_location:
                conn.execute(
                    "DELETE FROM download_history WHERE video_url = ? AND file_location = ?",
                    (video_url, file_location),
                )
            elif video_title:
                conn.execute(
                    "DELETE FROM download_history WHERE video_url = ? AND video_title = ?",
                    (video_url, video_title),
                )
            else:
                conn.execute("DELETE FROM download_history WHERE video_url = ?", (video_url,))
