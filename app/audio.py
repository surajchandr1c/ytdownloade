"""Audio extraction and conversion module powered by yt-dlp and FFmpeg."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Literal, Optional

from app.downloader import (
    DownloadResult,
    DownloaderEngine,
    check_disk_space,
    cleanup_partial_files,
    resolve_unique_filepath,
)
from app.error_handler import (
    DownloadCancelledError,
    DownloadPausedError,
    FFmpegNotFoundError,
    ValidationError,
    map_exception,
)
from app.progress import ProgressCallback, ProgressReporter, ProgressState
from app.validators import ensure_safe_subpath, require_valid_url, sanitize_filename

logger = logging.getLogger(__name__)

AudioFormat = Literal["mp3", "m4a", "wav"]
AudioQuality = Literal["best", "320", "192", "128"]

SUPPORTED_AUDIO_FORMATS: tuple[str, ...] = ("mp3", "m4a", "wav")
SUPPORTED_AUDIO_QUALITIES: tuple[str, ...] = ("best", "320", "192", "128")


class AudioDownloader:
    """Extracts and converts YouTube audio streams to MP3, M4A, or WAV."""

    def __init__(self, engine: Optional[DownloaderEngine] = None) -> None:
        self.engine = engine or DownloaderEngine()

    def is_ffmpeg_ready(self) -> bool:
        """Return True if a usable FFmpeg binary is available."""
        return self.engine.get_ffmpeg_location() is not None

    def download_audio(
        self,
        url: str,
        output_dir: Path,
        audio_format: str = "mp3",
        audio_quality: str = "192",
        separate_subfolder: bool = True,
        progress_callback: Optional[ProgressCallback] = None,
        cancel_event: Optional[threading.Event] = None,
        pause_event: Optional[threading.Event] = None,
        resume_target_path: Optional[Path] = None,
        task_id: str = "audio",
    ) -> DownloadResult:
        """Download and convert a YouTube video's audio track."""
        validated = require_valid_url(url, expected_kind="video")
        fmt = (audio_format or "mp3").strip().lower()
        if fmt not in SUPPORTED_AUDIO_FORMATS:
            raise ValidationError(
                f"Unsupported audio format '{audio_format}'. Supported: {', '.join(SUPPORTED_AUDIO_FORMATS)}."
            )

        quality = (audio_quality or "192").strip().lower()
        if quality not in SUPPORTED_AUDIO_QUALITIES:
            raise ValidationError(
                f"Unsupported audio quality '{audio_quality}'. Supported: {', '.join(SUPPORTED_AUDIO_QUALITIES)}."
            )

        if not self.is_ffmpeg_ready():
            raise FFmpegNotFoundError(
                "FFmpeg is required for audio extraction and conversion (MP3/M4A/WAV), "
                "but FFmpeg was not found. Please install FFmpeg and try again."
            )

        base_dir = output_dir.expanduser().resolve()
        target_dir = ensure_safe_subpath(base_dir, base_dir / "Audio") if separate_subfolder else base_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        check_disk_space(target_dir)

        reporter = ProgressReporter(
            task_id=task_id,
            callback=progress_callback,
            cancel_event=cancel_event,
            pause_event=pause_event,
        )
        reporter.check_interrupted()

        probe_opts = self.engine._base_ydl_options()
        probe_opts["noplaylist"] = True
        probe_opts["format"] = "bestaudio/best"

        try:
            reporter.emit(
                ProgressState(
                    task_id=task_id,
                    status="fetching",
                    percent=0.0,
                    message="Fetching audio stream info...",
                )
            )
            with self.engine._ydl_factory(probe_opts) as ydl:
                info = ydl.extract_info(validated.normalized_url, download=False)
                if not info:
                    raise map_exception(Exception("Unable to extract audio metadata."))
                reporter.check_cancelled()

                raw_title = str(info.get("title") or "audio")
                safe_stem = sanitize_filename(raw_title)
                if resume_target_path is not None:
                    unique_path = ensure_safe_subpath(target_dir, resume_target_path.resolve())
                else:
                    desired_path = ensure_safe_subpath(target_dir, target_dir / f"{safe_stem}.{fmt}")
                    unique_path = resolve_unique_filepath(desired_path)
                reporter.final_filepath = str(unique_path)
                outtmpl = str(unique_path.with_suffix("")) + ".%(ext)s"

            pp_quality = "0" if fmt == "wav" else ("320" if quality == "best" else quality)
            dl_opts = self.engine._base_ydl_options()
            dl_opts.update(
                {
                    "noplaylist": True,
                    "format": "bestaudio/best",
                    "outtmpl": outtmpl,
                    "windowsfilenames": True,
                    "nopart": False,
                    "continuedl": True,
                    "overwrites": False,
                    "postprocessors": [
                        {
                            "key": "FFmpegExtractAudio",
                            "preferredcodec": fmt,
                            "preferredquality": pp_quality,
                        }
                    ],
                    "progress_hooks": [reporter.progress_hook],
                    "postprocessor_hooks": [reporter.postprocessor_hook],
                }
            )

            with self.engine._ydl_factory(dl_opts) as ydl:
                ydl.extract_info(validated.normalized_url, download=True)

            final_path = unique_path
            if not final_path.exists() and reporter.final_filepath:
                candidate = Path(reporter.final_filepath).with_suffix(f".{fmt}")
                if candidate.exists():
                    final_path = candidate

            filesize_bytes = final_path.stat().st_size if final_path.exists() else 0
            reporter.emit(
                ProgressState(
                    task_id=task_id,
                    status="completed",
                    percent=100.0,
                    downloaded_bytes=filesize_bytes,
                    total_bytes=filesize_bytes or None,
                    filename=str(final_path),
                    message=f"Audio saved as {fmt.upper()}",
                )
            )

            return DownloadResult(
                title=raw_title,
                url=validated.normalized_url,
                filepath=final_path,
                file_format=fmt,
                filesize_bytes=filesize_bytes,
                download_type="audio",
                status="completed",
            )
        except DownloadPausedError as exc:
            exc.partial_filepath = reporter.partial_filepath  # type: ignore[attr-defined]
            exc.target_filepath = reporter.final_filepath  # type: ignore[attr-defined]
            exc.downloaded_bytes = reporter.last_downloaded_bytes  # type: ignore[attr-defined]
            exc.total_bytes = reporter.last_total_bytes  # type: ignore[attr-defined]
            exc.percent = reporter.last_percent  # type: ignore[attr-defined]
            raise
        except DownloadCancelledError:
            cleanup_partial_files(reporter.partial_filepath, reporter.final_filepath)
            raise
        except Exception as exc:
            raise map_exception(exc) from exc
