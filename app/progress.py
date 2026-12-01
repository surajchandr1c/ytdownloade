"""Download progress state models, formatting helpers, and yt-dlp hook builders."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Callable, Literal, Optional

from app.error_handler import DownloadCancelledError, DownloadPausedError

TaskStatus = Literal[
    "queued",
    "fetching",
    "downloading",
    "paused",
    "converting",
    "completed",
    "failed",
    "cancelled",
]


def format_bytes(num_bytes: Optional[float]) -> str:
    """Format byte counts into human-readable units."""
    if num_bytes is None or num_bytes < 0:
        return "--"
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(num_bytes)
    for unit in units:
        if value < 1024.0 or unit == units[-1]:
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.2f} {unit}"
        value /= 1024.0
    return f"{value:.2f} TB"


def format_speed(speed_bps: Optional[float]) -> str:
    """Format download speed in bytes/sec."""
    if speed_bps is None or speed_bps <= 0:
        return "--"
    return f"{format_bytes(speed_bps)}/s"


def format_eta(seconds: Optional[float]) -> str:
    """Format remaining seconds into HH:MM:SS or MM:SS."""
    if seconds is None or seconds < 0:
        return "--"
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_duration(seconds: Optional[float]) -> str:
    """Format media duration cleanly."""
    if seconds is None or seconds < 0:
        return "--:--"
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


@dataclass
class ProgressState:
    """Snapshot of a download task's current progress."""

    task_id: str
    status: TaskStatus = "queued"
    percent: float = 0.0
    speed_bytes_per_sec: Optional[float] = None
    eta_seconds: Optional[int] = None
    downloaded_bytes: int = 0
    total_bytes: Optional[int] = None
    filename: str = ""
    partial_filename: str = ""
    message: str = ""

    @property
    def speed_text(self) -> str:
        return format_speed(self.speed_bytes_per_sec)

    @property
    def eta_text(self) -> str:
        return format_eta(self.eta_seconds)

    @property
    def size_text(self) -> str:
        if self.total_bytes:
            return f"{format_bytes(self.downloaded_bytes)} / {format_bytes(self.total_bytes)}"
        if self.downloaded_bytes > 0:
            return format_bytes(self.downloaded_bytes)
        return "--"


ProgressCallback = Callable[[ProgressState], None]


class ProgressReporter:
    """Adapts yt-dlp progress and postprocessor hooks to ProgressState callbacks."""

    def __init__(
        self,
        task_id: str,
        callback: Optional[ProgressCallback] = None,
        cancel_event: Optional[threading.Event] = None,
        pause_event: Optional[threading.Event] = None,
    ) -> None:
        self.task_id = task_id
        self.callback = callback
        self.cancel_event = cancel_event or threading.Event()
        self.pause_event = pause_event or threading.Event()
        self.final_filepath: str = ""
        self.partial_filepath: str = ""
        self.last_downloaded_bytes: int = 0
        self.last_total_bytes: Optional[int] = None
        self.last_percent: float = 0.0

    def check_interrupted(self) -> None:
        """Raise cancellation or pause interruption if requested."""
        if self.cancel_event.is_set():
            raise DownloadCancelledError()
        if self.pause_event.is_set():
            raise DownloadPausedError()

    def check_cancelled(self) -> None:
        """Backward-compatible alias for checking interruption flags."""
        self.check_interrupted()

    def emit(self, state: ProgressState) -> None:
        """Forward a ProgressState snapshot to the subscriber callback."""
        if self.callback is not None:
            self.callback(state)

    def progress_hook(self, data: dict[str, Any]) -> None:
        """yt-dlp progress_hooks callback."""
        self.check_interrupted()

        status = data.get("status", "")
        filename = str(data.get("filename") or self.final_filepath or "")
        tmpfilename = str(data.get("tmpfilename") or "")
        if filename:
            self.final_filepath = filename
        if tmpfilename:
            self.partial_filepath = tmpfilename
        elif filename and not self.partial_filepath:
            self.partial_filepath = f"{filename}.part"

        if status == "downloading":
            downloaded = int(data.get("downloaded_bytes") or 0)
            total = data.get("total_bytes") or data.get("total_bytes_estimate")
            total_int = int(total) if total else None
            if total_int and total_int > 0:
                percent = min(100.0, max(0.0, (downloaded / total_int) * 100.0))
            else:
                percent = 0.0

            self.last_downloaded_bytes = downloaded
            self.last_total_bytes = total_int
            self.last_percent = percent

            speed = data.get("speed")
            eta = data.get("eta")

            self.emit(
                ProgressState(
                    task_id=self.task_id,
                    status="downloading",
                    percent=percent,
                    speed_bytes_per_sec=float(speed) if speed else None,
                    eta_seconds=int(eta) if eta is not None else None,
                    downloaded_bytes=downloaded,
                    total_bytes=total_int,
                    filename=filename,
                    partial_filename=self.partial_filepath,
                    message="Downloading...",
                )
            )
        elif status == "finished":
            downloaded = int(data.get("downloaded_bytes") or data.get("total_bytes") or 0)
            total_int = int(data.get("total_bytes") or downloaded or 0) or None
            self.last_downloaded_bytes = downloaded
            self.last_total_bytes = total_int
            self.last_percent = 100.0
            self.emit(
                ProgressState(
                    task_id=self.task_id,
                    status="converting",
                    percent=100.0,
                    speed_bytes_per_sec=None,
                    eta_seconds=0,
                    downloaded_bytes=downloaded,
                    total_bytes=total_int,
                    filename=filename,
                    partial_filename=self.partial_filepath,
                    message="Processing media...",
                )
            )

    def postprocessor_hook(self, data: dict[str, Any]) -> None:
        """yt-dlp postprocessor_hooks callback for FFmpeg merge/audio conversion."""
        if self.cancel_event.is_set():
            raise DownloadCancelledError()

        status = data.get("status", "")
        pp_name = str(data.get("postprocessor") or "Postprocessor")
        info_dict = data.get("info_dict") or {}
        filepath = str(info_dict.get("filepath") or info_dict.get("_filename") or self.final_filepath or "")
        if filepath:
            self.final_filepath = filepath

        if status in {"started", "processing"}:
            self.emit(
                ProgressState(
                    task_id=self.task_id,
                    status="converting",
                    percent=100.0,
                    filename=filepath,
                    partial_filename=self.partial_filepath,
                    message=f"Processing ({pp_name})...",
                )
            )
        elif status == "finished":
            self.emit(
                ProgressState(
                    task_id=self.task_id,
                    status="converting",
                    percent=100.0,
                    filename=filepath,
                    partial_filename=self.partial_filepath,
                    message="Finalizing file...",
                )
            )
