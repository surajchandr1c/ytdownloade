"""Centralized DownloadTaskManager using QThreadPool, pause/resume, bulk actions, and SQLite persistence."""

from __future__ import annotations

import logging
import threading
import uuid
from copy import copy
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from app.audio import AudioDownloader
from app.config import AppSettings
from app.database import DatabaseManager, PersistedTaskRow
from app.downloader import (
    DownloadResult,
    DownloaderEngine,
    VideoMetadata,
    cleanup_partial_files,
    verify_partial_resumable,
)
from app.error_handler import (
    DownloadCancelledError,
    DownloadPausedError,
    YTDownloaderError,
    map_exception,
)
from app.playlist import PlaylistMetadata, PlaylistService, PlaylistVideoItem
from app.progress import ProgressState, TaskStatus
from app.validators import ensure_safe_subpath, sanitize_filename, validate_youtube_url

logger = logging.getLogger(__name__)

DownloadKind = Literal["video", "audio", "playlist_video"]


@dataclass
class DownloadTaskRecord:
    """Tracks full specification, progress, partial state, and selection for a download task."""

    task_id: str
    title: str
    url: str
    download_type: DownloadKind
    output_dir: Path
    video_id: str = ""
    duration_text: str = "--:--"
    thumbnail_url: str = ""
    quality: str = "best"
    output_format: str = "mp4"
    audio_quality: str = "192"
    filename_template: str = "%(title)s.%(ext)s"
    status: TaskStatus = "queued"
    percent: float = 0.0
    downloaded_bytes: int = 0
    total_bytes: Optional[int] = None
    speed_text: str = "--"
    eta_text: str = "--"
    size_text: str = "--"
    message: str = "Queued"
    filepath: str = ""
    partial_filepath: str = ""
    error_message: str = ""
    selected: bool = False
    can_resume: bool = True
    playlist_title: str = ""
    playlist_index: Optional[int] = None
    created_at: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    video_metadata: Optional[VideoMetadata] = None


@dataclass(frozen=True)
class PlaylistEnqueueSummary:
    """Result summary when queuing multiple items from a playlist."""

    task_ids: list[str]
    queued_count: int
    skipped_unavailable: list[tuple[PlaylistVideoItem, str]]
    skipped_duplicates: list[PlaylistVideoItem]


class _WorkerSignals(QObject):
    """Qt signal carrier for QRunnable worker threads."""

    progress = Signal(object)  # ProgressState
    finished = Signal(str, object)  # task_id, DownloadResult
    paused = Signal(str, object)  # task_id, dict with partial metadata
    failed = Signal(str, str)  # task_id, user_error_message
    cancelled = Signal(str)  # task_id


class _DownloadWorker(QRunnable):
    """Executes a single video or audio download task off the GUI thread."""

    def __init__(
        self,
        record: DownloadTaskRecord,
        engine: DownloaderEngine,
        audio_downloader: AudioDownloader,
        cancel_event: threading.Event,
        pause_event: threading.Event,
        done_event: threading.Event,
    ) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self.record = record
        self.engine = engine
        self.audio_downloader = audio_downloader
        self.cancel_event = cancel_event
        self.pause_event = pause_event
        self.done_event = done_event
        self.signals = _WorkerSignals()

    def run(self) -> None:
        task_id = self.record.task_id
        try:
            if self.cancel_event.is_set():
                self.signals.cancelled.emit(task_id)
                return
            if self.pause_event.is_set():
                self.signals.paused.emit(
                    task_id,
                    {
                        "partial_filepath": self.record.partial_filepath,
                        "target_filepath": self.record.filepath,
                        "downloaded_bytes": self.record.downloaded_bytes,
                        "total_bytes": self.record.total_bytes,
                        "percent": self.record.percent,
                    },
                )
                return

            def _on_progress(state: ProgressState) -> None:
                self.signals.progress.emit(state)

            resume_path = Path(self.record.filepath) if self.record.filepath else None

            if self.record.download_type in {"video", "playlist_video"}:
                result = self.engine.download_video(
                    url=self.record.url,
                    output_dir=self.record.output_dir,
                    quality=self.record.quality,
                    output_format=self.record.output_format,
                    filename_template=self.record.filename_template,
                    metadata=self.record.video_metadata,
                    progress_callback=_on_progress,
                    cancel_event=self.cancel_event,
                    pause_event=self.pause_event,
                    resume_target_path=resume_path,
                    task_id=task_id,
                )
                result.download_type = self.record.download_type
                self.signals.finished.emit(task_id, result)
            elif self.record.download_type == "audio":
                result = self.audio_downloader.download_audio(
                    url=self.record.url,
                    output_dir=self.record.output_dir,
                    audio_format=self.record.output_format,
                    audio_quality=self.record.audio_quality,
                    progress_callback=_on_progress,
                    cancel_event=self.cancel_event,
                    pause_event=self.pause_event,
                    resume_target_path=resume_path,
                    task_id=task_id,
                )
                self.signals.finished.emit(task_id, result)
        except DownloadPausedError as exc:
            self.signals.paused.emit(
                task_id,
                {
                    "partial_filepath": getattr(exc, "partial_filepath", self.record.partial_filepath),
                    "target_filepath": getattr(exc, "target_filepath", self.record.filepath),
                    "downloaded_bytes": getattr(exc, "downloaded_bytes", self.record.downloaded_bytes),
                    "total_bytes": getattr(exc, "total_bytes", self.record.total_bytes),
                    "percent": getattr(exc, "percent", self.record.percent),
                },
            )
        except DownloadCancelledError:
            self.signals.cancelled.emit(task_id)
        except YTDownloaderError as exc:
            self.signals.failed.emit(task_id, exc.user_message)
        except Exception as exc:
            mapped = map_exception(exc)
            self.signals.failed.emit(task_id, mapped.user_message)
        finally:
            self.done_event.set()


class DownloadTaskManager(QObject):
    """Thread-safe centralized manager for queueing, pause/resume, selection, bulk actions, and persistence."""

    task_added = Signal(object)  # DownloadTaskRecord
    task_updated = Signal(object)  # DownloadTaskRecord
    task_paused = Signal(object)  # DownloadTaskRecord
    task_completed = Signal(object)  # DownloadTaskRecord
    task_failed = Signal(object)  # DownloadTaskRecord
    task_cancelled = Signal(object)  # DownloadTaskRecord
    task_deleted = Signal(str)  # task_id
    selection_changed = Signal(int, int)  # selected_count, total_count
    stats_changed = Signal()

    def __init__(
        self,
        settings: AppSettings,
        db: DatabaseManager,
        engine: Optional[DownloaderEngine] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.db = db
        self.engine = engine or DownloaderEngine(ffmpeg_path=settings.ffmpeg_path)
        self.playlist_service = PlaylistService(self.engine)
        self.audio_downloader = AudioDownloader(self.engine)

        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(settings.max_concurrent_downloads)

        self._tasks: dict[str, DownloadTaskRecord] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._pause_events: dict[str, threading.Event] = {}
        self._done_events: dict[str, threading.Event] = {}
        self._lock = threading.RLock()

        self._restore_persisted_tasks()

    def apply_settings(self, settings: AppSettings) -> None:
        """Apply updated user settings to the download engine and concurrency pool."""
        self.settings = settings
        self.engine.ffmpeg_path = settings.ffmpeg_path
        self._pool.setMaxThreadCount(settings.max_concurrent_downloads)

    def _restore_persisted_tasks(self) -> None:
        """Restore persisted tasks from SQLite and verify partial-file resume eligibility."""
        rows: list[PersistedTaskRow] = self.db.get_all_persisted_tasks()
        for row in rows:
            status: TaskStatus = row.status  # type: ignore[assignment]
            can_resume = False
            message = row.error_message or row.status.capitalize()

            if row.status in {"queued", "fetching", "downloading", "converting", "paused"}:
                status = "paused"
                resumable, reason = verify_partial_resumable(
                    partial_filepath=row.partial_filepath,
                    target_filepath=row.filepath,
                    downloaded_bytes=row.downloaded_bytes,
                )
                can_resume = resumable
                if resumable:
                    message = (
                        "Interrupted on restart — ready to resume"
                        if row.status != "paused"
                        else "Paused — partial data preserved"
                    )
                else:
                    message = reason

            rec = DownloadTaskRecord(
                task_id=row.task_id,
                video_id=row.video_id,
                title=row.title,
                url=row.video_url,
                duration_text=row.duration_text,
                thumbnail_url=row.thumbnail_url,
                download_type=row.download_type,  # type: ignore[arg-type]
                output_dir=Path(row.output_dir),
                quality=row.quality,
                output_format=row.output_format,
                audio_quality=row.audio_quality,
                filename_template=row.filename_template,
                status=status,
                percent=row.percent,
                downloaded_bytes=row.downloaded_bytes,
                total_bytes=row.total_bytes,
                filepath=row.filepath,
                partial_filepath=row.partial_filepath,
                error_message=row.error_message,
                message=message,
                can_resume=can_resume,
                playlist_title=row.playlist_title,
                playlist_index=row.playlist_index,
                created_at=row.created_at,
            )
            self._tasks[rec.task_id] = rec
            if status == "paused" and row.status != "paused":
                self._persist_task(rec)

    def _persist_task(self, rec: DownloadTaskRecord) -> None:
        self.db.upsert_task(
            task_id=rec.task_id,
            video_id=rec.video_id,
            video_url=rec.url,
            title=rec.title,
            duration_text=rec.duration_text,
            thumbnail_url=rec.thumbnail_url,
            download_type=rec.download_type,
            output_dir=str(rec.output_dir),
            quality=rec.quality,
            output_format=rec.output_format,
            audio_quality=rec.audio_quality,
            filename_template=rec.filename_template,
            status=rec.status,
            percent=rec.percent,
            downloaded_bytes=rec.downloaded_bytes,
            total_bytes=rec.total_bytes,
            filepath=rec.filepath,
            partial_filepath=rec.partial_filepath,
            error_message=rec.error_message,
            playlist_title=rec.playlist_title,
            playlist_index=rec.playlist_index,
            created_at=rec.created_at,
        )

    @staticmethod
    def _extract_video_id(url: str, fallback: str = "") -> str:
        if fallback:
            return fallback
        res = validate_youtube_url(url, expected_kind="any")
        return res.video_id or ""

    def _find_duplicate_active_task(
        self,
        url: str,
        video_id: str,
        download_type: DownloadKind,
        output_dir: Path,
        quality: str,
        output_format: str,
    ) -> Optional[DownloadTaskRecord]:
        resolved_dir = str(output_dir.expanduser().resolve())
        for rec in self._tasks.values():
            if rec.status not in {"queued", "fetching", "downloading", "paused", "converting"}:
                continue
            same_target = (video_id and rec.video_id == video_id) or (rec.url == url)
            if (
                same_target
                and rec.download_type == download_type
                and str(rec.output_dir.expanduser().resolve()) == resolved_dir
                and rec.quality == quality
                and rec.output_format == output_format
            ):
                return rec
        return None

    def add_task(self, record: DownloadTaskRecord, allow_duplicate: bool = False) -> tuple[str, bool]:
        """Add and schedule a download task. Returns (task_id, was_added)."""
        with self._lock:
            if not allow_duplicate:
                dup = self._find_duplicate_active_task(
                    url=record.url,
                    video_id=record.video_id,
                    download_type=record.download_type,
                    output_dir=record.output_dir,
                    quality=record.quality,
                    output_format=record.output_format,
                )
                if dup is not None:
                    logger.info("Duplicate task prevented for %s (%s)", record.title, dup.task_id)
                    return dup.task_id, False

            self._tasks[record.task_id] = record
            self._persist_task(record)

        self._launch_worker(record)
        self.task_added.emit(copy(record))
        self.selection_changed.emit(*self._selection_counts())
        self.stats_changed.emit()
        return record.task_id, True

    def enqueue_video(
        self,
        url: str,
        title: str,
        output_dir: Optional[Path] = None,
        quality: Optional[str] = None,
        output_format: Optional[str] = None,
        metadata: Optional[VideoMetadata] = None,
        duration_text: Optional[str] = None,
        thumbnail_url: Optional[str] = None,
        video_id: Optional[str] = None,
    ) -> str:
        """Queue a single video download task and return its task_id."""
        vid = self._extract_video_id(url, video_id or (metadata.video_id if metadata else ""))
        record = DownloadTaskRecord(
            task_id=uuid.uuid4().hex[:10],
            video_id=vid,
            title=title or (metadata.title if metadata else url),
            url=url,
            duration_text=duration_text or (metadata.duration_text if metadata else "--:--"),
            thumbnail_url=thumbnail_url or (metadata.thumbnail_url if metadata else ""),
            download_type="video",
            output_dir=output_dir or self.settings.download_directory,
            quality=quality or self.settings.default_video_quality,
            output_format=output_format or self.settings.default_video_format,
            filename_template=self.settings.filename_template,
            video_metadata=metadata,
        )
        task_id, _ = self.add_task(record)
        return task_id

    def enqueue_audio(
        self,
        url: str,
        title: str,
        output_dir: Optional[Path] = None,
        audio_format: Optional[str] = None,
        audio_quality: Optional[str] = None,
        duration_text: Optional[str] = None,
        thumbnail_url: Optional[str] = None,
        video_id: Optional[str] = None,
    ) -> str:
        """Queue an audio extraction task and return its task_id."""
        fmt = audio_format or self.settings.default_audio_format
        qual = audio_quality or self.settings.default_audio_quality
        record = DownloadTaskRecord(
            task_id=uuid.uuid4().hex[:10],
            video_id=self._extract_video_id(url, video_id or ""),
            title=title or url,
            url=url,
            duration_text=duration_text or "--:--",
            thumbnail_url=thumbnail_url or "",
            download_type="audio",
            output_dir=output_dir or self.settings.download_directory,
            quality=f"{qual}kbps" if fmt != "wav" else "Lossless",
            output_format=fmt,
            audio_quality=qual,
        )
        task_id, _ = self.add_task(record)
        return task_id

    def enqueue_playlist(
        self,
        playlist: PlaylistMetadata,
        selected_items: list[PlaylistVideoItem],
        output_dir: Optional[Path] = None,
        quality: Optional[str] = None,
        output_format: Optional[str] = None,
    ) -> PlaylistEnqueueSummary:
        """Enqueue each available selected playlist video as an individually manageable task."""
        base_dir = (output_dir or self.settings.download_directory).expanduser().resolve()
        safe_pl_folder = sanitize_filename(playlist.title)
        playlist_dir = ensure_safe_subpath(base_dir, base_dir / safe_pl_folder)
        playlist_dir.mkdir(parents=True, exist_ok=True)

        chosen_quality = quality or self.settings.default_video_quality
        chosen_format = output_format or self.settings.default_video_format

        task_ids: list[str] = []
        skipped_unavailable: list[tuple[PlaylistVideoItem, str]] = []
        skipped_duplicates: list[PlaylistVideoItem] = []

        for item in selected_items:
            if not item.is_available or not item.url:
                reason = item.unavailable_reason or "Video unavailable or deleted"
                skipped_unavailable.append((item, reason))
                self.db.add_history_record(
                    video_title=item.title,
                    video_url=item.url or "N/A",
                    download_type="playlist_video",
                    file_location="",
                    file_format="-",
                    status="failed",
                    error_details=reason,
                )
                continue

            safe_title = sanitize_filename(item.title)
            # Matches %(playlist_title)s/%(playlist_index)s - %(title)s.%(ext)s inside playlist_dir
            item_template = f"{item.index:03d} - {safe_title}.%(ext)s"

            record = DownloadTaskRecord(
                task_id=uuid.uuid4().hex[:10],
                video_id=item.video_id or self._extract_video_id(item.url),
                title=f"{item.index:02d} - {item.title}",
                url=item.url,
                duration_text=item.duration_text,
                thumbnail_url=item.thumbnail_url,
                download_type="playlist_video",
                output_dir=playlist_dir,
                quality=chosen_quality,
                output_format=chosen_format,
                filename_template=item_template,
                playlist_title=playlist.title,
                playlist_index=item.index,
            )
            tid, added = self.add_task(record, allow_duplicate=False)
            if added:
                task_ids.append(tid)
            else:
                skipped_duplicates.append(item)

        self.stats_changed.emit()
        return PlaylistEnqueueSummary(
            task_ids=task_ids,
            queued_count=len(task_ids),
            skipped_unavailable=skipped_unavailable,
            skipped_duplicates=skipped_duplicates,
        )

    def _launch_worker(self, record: DownloadTaskRecord) -> None:
        cancel_event = threading.Event()
        pause_event = threading.Event()
        done_event = threading.Event()

        with self._lock:
            self._cancel_events[record.task_id] = cancel_event
            self._pause_events[record.task_id] = pause_event
            self._done_events[record.task_id] = done_event

        worker = _DownloadWorker(
            record=record,
            engine=self.engine,
            audio_downloader=self.audio_downloader,
            cancel_event=cancel_event,
            pause_event=pause_event,
            done_event=done_event,
        )
        worker.signals.progress.connect(self._on_worker_progress)
        worker.signals.finished.connect(self._on_worker_finished)
        worker.signals.paused.connect(self._on_worker_paused)
        worker.signals.failed.connect(self._on_worker_failed)
        worker.signals.cancelled.connect(self._on_worker_cancelled)
        self._pool.start(worker)

    def pause_task(self, task_id: str) -> bool:
        """Pause an active or queued download while preserving partial data."""
        with self._lock:
            record = self._tasks.get(task_id)
            if not record:
                return False
            if record.status in {"paused", "completed", "failed", "cancelled", "converting"}:
                return False

            pause_ev = self._pause_events.get(task_id)
            if pause_ev:
                pause_ev.set()

            if record.status == "queued":
                record.status = "paused"
                record.speed_text = "--"
                record.eta_text = "--"
                record.can_resume = True
                record.message = "Paused (queued)"
                self._persist_task(record)
                snapshot = copy(record)
                emit_paused = True
            else:
                record.message = "Pausing..."
                snapshot = copy(record)
                emit_paused = False

        if emit_paused:
            self.task_paused.emit(snapshot)
            self.task_updated.emit(snapshot)
            self.stats_changed.emit()
        else:
            self.task_updated.emit(snapshot)
        return True

    def resume_task(self, task_id: str) -> bool:
        """Resume a paused download after verifying partial data integrity."""
        with self._lock:
            record = self._tasks.get(task_id)
            if not record or record.status != "paused":
                return False

            resumable, reason = verify_partial_resumable(
                partial_filepath=record.partial_filepath,
                target_filepath=record.filepath,
                downloaded_bytes=record.downloaded_bytes,
                is_live=bool(record.video_metadata and record.video_metadata.is_live),
            )
            if not resumable:
                record.can_resume = False
                record.error_message = reason
                record.message = reason
                self._persist_task(record)
                snapshot = copy(record)
                can_go = False
            else:
                record.status = "queued"
                record.can_resume = True
                record.error_message = ""
                record.message = "Resuming download..."
                self._persist_task(record)
                snapshot = copy(record)
                can_go = True

        if not can_go:
            self.task_updated.emit(snapshot)
            return False

        self._launch_worker(record)
        self.task_updated.emit(snapshot)
        self.stats_changed.emit()
        return True

    def cancel_task(self, task_id: str) -> bool:
        """Safely cancel a queued, active, or paused task (never marks cancelled as paused)."""
        with self._lock:
            record = self._tasks.get(task_id)
            if not record or record.status in {"completed", "failed", "cancelled"}:
                return False

            if record.status == "paused":
                cleanup_partial_files(record.partial_filepath, record.filepath)
                record.status = "cancelled"
                record.speed_text = "--"
                record.eta_text = "--"
                record.can_resume = False
                record.message = "Cancelled"
                self._persist_task(record)
                snapshot = copy(record)
                direct_cancel = True
            else:
                event = self._cancel_events.get(task_id)
                if event:
                    event.set()
                record.message = "Cancelling..."
                snapshot = copy(record)
                direct_cancel = False

        if direct_cancel:
            self.db.add_history_record(
                video_title=snapshot.title,
                video_url=snapshot.url,
                download_type=snapshot.download_type,
                file_location="",
                file_format=snapshot.output_format,
                status="cancelled",
                error_details="Cancelled by user",
            )
            self.task_cancelled.emit(snapshot)
            self.task_updated.emit(snapshot)
            self.stats_changed.emit()
        else:
            self.task_updated.emit(snapshot)
        return True

    def retry_task(self, task_id: str) -> Optional[str]:
        """Retry a failed, cancelled, or non-resumable paused task in-place on the same row."""
        with self._lock:
            record = self._tasks.get(task_id)
            if not record or record.status not in {"failed", "cancelled", "paused"}:
                return None

            resumable, _reason = verify_partial_resumable(
                partial_filepath=record.partial_filepath,
                target_filepath=record.filepath,
                downloaded_bytes=record.downloaded_bytes,
                is_live=bool(record.video_metadata and record.video_metadata.is_live),
            )
            has_intact_partial = bool(
                resumable and record.partial_filepath and Path(record.partial_filepath).exists()
            )
            if not has_intact_partial:
                record.percent = 0.0
                record.downloaded_bytes = 0
                record.size_text = "--"
                record.filepath = ""
                record.partial_filepath = ""

            record.status = "queued"
            record.speed_text = "--"
            record.eta_text = "--"
            record.error_message = ""
            record.can_resume = True
            record.message = "Retrying download..."
            self._persist_task(record)
            snapshot = copy(record)

        self._launch_worker(record)
        self.task_updated.emit(snapshot)
        self.stats_changed.emit()
        return record.task_id

    def delete_task(self, task_id: str, delete_file: bool = False) -> bool:
        """Delete a task from the manager and SQLite, optionally deleting its physical file."""
        done_ev: Optional[threading.Event] = None
        with self._lock:
            record = self._tasks.get(task_id)
            if not record:
                return False

            if record.status in {"queued", "fetching", "downloading", "converting"}:
                cancel_ev = self._cancel_events.get(task_id)
                if cancel_ev:
                    cancel_ev.set()
                done_ev = self._done_events.get(task_id)

        # Wait outside the lock for active worker to exit before touching any files
        if done_ev is not None:
            done_ev.wait(timeout=3.0)

        with self._lock:
            record = self._tasks.pop(task_id, None)
            self._cancel_events.pop(task_id, None)
            self._pause_events.pop(task_id, None)
            self._done_events.pop(task_id, None)
            if not record:
                return False

        self.db.delete_task_record(task_id)
        self.db.delete_history_matching(
            video_url=record.url,
            file_location=record.filepath,
            video_title=record.title,
        )

        if delete_file:
            cleanup_partial_files(record.partial_filepath, record.filepath)
            if record.filepath:
                target = Path(record.filepath)
                try:
                    if target.exists() and target.is_file():
                        ensure_safe_subpath(record.output_dir.resolve(), target)
                        target.unlink()
                except Exception:
                    logger.warning("Failed to delete file %s", target, exc_info=True)

        self.task_deleted.emit(task_id)
        self.selection_changed.emit(*self._selection_counts())
        self.stats_changed.emit()
        return True

    def set_task_selected(self, task_id: str, selected: bool) -> None:
        with self._lock:
            rec = self._tasks.get(task_id)
            if not rec or rec.selected == selected:
                return
            rec.selected = selected
            snapshot = copy(rec)
            counts = self._selection_counts()
        self.task_updated.emit(snapshot)
        self.selection_changed.emit(*counts)

    def select_all(self) -> None:
        snapshots: list[DownloadTaskRecord] = []
        with self._lock:
            for rec in self._tasks.values():
                if not rec.selected:
                    rec.selected = True
                    snapshots.append(copy(rec))
            counts = self._selection_counts()
        for snap in snapshots:
            self.task_updated.emit(snap)
        self.selection_changed.emit(*counts)

    def deselect_all(self) -> None:
        snapshots: list[DownloadTaskRecord] = []
        with self._lock:
            for rec in self._tasks.values():
                if rec.selected:
                    rec.selected = False
                    snapshots.append(copy(rec))
            counts = self._selection_counts()
        for snap in snapshots:
            self.task_updated.emit(snap)
        self.selection_changed.emit(*counts)

    def get_selected_tasks(self) -> list[DownloadTaskRecord]:
        with self._lock:
            return [copy(rec) for rec in reversed(list(self._tasks.values())) if rec.selected]

    def pause_selected(self) -> int:
        selected = self.get_selected_tasks()
        return sum(1 for rec in selected if self.pause_task(rec.task_id))

    def resume_selected(self) -> int:
        selected = self.get_selected_tasks()
        return sum(1 for rec in selected if self.resume_task(rec.task_id))

    def cancel_selected(self) -> int:
        selected = self.get_selected_tasks()
        return sum(1 for rec in selected if self.cancel_task(rec.task_id))

    def delete_selected(self, delete_files: bool = False) -> int:
        selected = self.get_selected_tasks()
        return sum(1 for rec in selected if self.delete_task(rec.task_id, delete_file=delete_files))

    def clear_completed(self) -> int:
        """Remove completed, failed, and cancelled tasks from the live queue list."""
        with self._lock:
            to_remove = [
                tid
                for tid, rec in self._tasks.items()
                if rec.status in {"completed", "failed", "cancelled"}
            ]
            for tid in to_remove:
                self._tasks.pop(tid, None)
                self._cancel_events.pop(tid, None)
                self._pause_events.pop(tid, None)
                self._done_events.pop(tid, None)
                self.db.delete_task_record(tid)
            counts = self._selection_counts()

        for tid in to_remove:
            self.task_deleted.emit(tid)
        self.selection_changed.emit(*counts)
        self.stats_changed.emit()
        return len(to_remove)

    def clear_finished_tasks(self) -> int:
        """Backward-compatible alias for clear_completed."""
        return self.clear_completed()

    def _selection_counts(self) -> tuple[int, int]:
        total = len(self._tasks)
        selected = sum(1 for rec in self._tasks.values() if rec.selected)
        return selected, total

    def active_count(self) -> int:
        """Return number of queued, fetching, downloading, or converting tasks."""
        with self._lock:
            return sum(
                1
                for rec in self._tasks.values()
                if rec.status in {"queued", "fetching", "downloading", "converting"}
            )

    def get_all_tasks(self) -> list[DownloadTaskRecord]:
        """Return snapshots of all tracked tasks in newest-first order."""
        with self._lock:
            return [copy(rec) for rec in reversed(list(self._tasks.values()))]

    def all_tasks(self) -> list[DownloadTaskRecord]:
        """Backward-compatible alias for get_all_tasks."""
        return self.get_all_tasks()

    def get_task(self, task_id: str) -> Optional[DownloadTaskRecord]:
        with self._lock:
            rec = self._tasks.get(task_id)
            return copy(rec) if rec else None

    def _on_worker_progress(self, state: ProgressState) -> None:
        with self._lock:
            record = self._tasks.get(state.task_id)
            if not record or record.status in {"cancelled", "failed", "completed", "paused"}:
                return
            record.status = state.status
            record.percent = state.percent
            record.downloaded_bytes = state.downloaded_bytes
            record.total_bytes = state.total_bytes
            record.speed_text = state.speed_text
            record.eta_text = state.eta_text
            record.size_text = state.size_text
            record.message = state.message
            if state.filename:
                record.filepath = state.filename
            if state.partial_filename:
                record.partial_filepath = state.partial_filename
            snapshot = copy(record)
        self.task_updated.emit(snapshot)

    def _on_worker_paused(self, task_id: str, meta: dict[str, object]) -> None:
        with self._lock:
            record = self._tasks.get(task_id)
            if not record:
                return
            record.status = "paused"
            record.speed_text = "--"
            record.eta_text = "--"
            record.partial_filepath = str(meta.get("partial_filepath") or record.partial_filepath or "")
            if meta.get("target_filepath"):
                record.filepath = str(meta["target_filepath"])
            record.downloaded_bytes = int(meta.get("downloaded_bytes") or record.downloaded_bytes or 0)
            if meta.get("total_bytes") is not None:
                record.total_bytes = int(meta["total_bytes"])  # type: ignore[arg-type]
            if meta.get("percent") is not None:
                record.percent = float(meta["percent"])  # type: ignore[arg-type]

            resumable, reason = verify_partial_resumable(
                partial_filepath=record.partial_filepath,
                target_filepath=record.filepath,
                downloaded_bytes=record.downloaded_bytes,
            )
            record.can_resume = resumable
            record.message = f"Paused ({reason})" if resumable else f"Paused — {reason}"
            self._persist_task(record)
            snapshot = copy(record)

        self.task_paused.emit(snapshot)
        self.task_updated.emit(snapshot)
        self.stats_changed.emit()

    def _on_worker_finished(self, task_id: str, result: object) -> None:
        with self._lock:
            record = self._tasks.get(task_id)
            if not record:
                return
            if isinstance(result, DownloadResult):
                record.status = "completed"
                record.percent = 100.0
                record.downloaded_bytes = result.filesize_bytes
                record.total_bytes = result.filesize_bytes or record.total_bytes
                record.speed_text = "--"
                record.eta_text = "00:00"
                record.filepath = str(result.filepath)
                record.partial_filepath = ""
                record.can_resume = False
                record.message = "Completed"
                self._persist_task(record)
                self.db.add_history_record(
                    video_title=record.title,
                    video_url=result.url,
                    download_type=record.download_type,
                    file_location=str(result.filepath),
                    file_format=result.file_format,
                    filesize_bytes=result.filesize_bytes,
                    status="completed",
                )
                snapshot = copy(record)

        self.task_completed.emit(snapshot)
        self.task_updated.emit(snapshot)
        self.stats_changed.emit()

    def _on_worker_failed(self, task_id: str, error_msg: str) -> None:
        with self._lock:
            record = self._tasks.get(task_id)
            if not record:
                return
            record.status = "failed"
            record.speed_text = "--"
            record.eta_text = "--"
            record.can_resume = False
            record.error_message = error_msg
            record.message = error_msg
            self._persist_task(record)
            snapshot = copy(record)

        self.db.add_history_record(
            video_title=record.title,
            video_url=record.url,
            download_type=record.download_type,
            file_location="",
            file_format=record.output_format,
            status="failed",
            error_details=error_msg,
        )
        self.task_failed.emit(snapshot)
        self.task_updated.emit(snapshot)
        self.stats_changed.emit()

    def _on_worker_cancelled(self, task_id: str) -> None:
        with self._lock:
            record = self._tasks.get(task_id)
            if not record:
                return
            record.status = "cancelled"
            record.speed_text = "--"
            record.eta_text = "--"
            record.can_resume = False
            record.message = "Cancelled"
            self._persist_task(record)
            snapshot = copy(record)

        self.db.add_history_record(
            video_title=record.title,
            video_url=record.url,
            download_type=record.download_type,
            file_location="",
            file_format=record.output_format,
            status="cancelled",
            error_details="Cancelled by user",
        )
        self.task_cancelled.emit(snapshot)
        self.task_updated.emit(snapshot)
        self.stats_changed.emit()

    def shutdown(self) -> None:
        """Pause/interrupt running downloads cleanly and persist state before exit."""
        with self._lock:
            for tid, rec in self._tasks.items():
                if rec.status in {"queued", "fetching", "downloading"}:
                    ev = self._pause_events.get(tid)
                    if ev:
                        ev.set()
                    self._persist_task(rec)
                elif rec.status == "converting":
                    ev_c = self._cancel_events.get(tid)
                    if ev_c:
                        ev_c.set()
        self._pool.waitForDone(3000)


# Backward compatibility alias
DownloadManager = DownloadTaskManager
