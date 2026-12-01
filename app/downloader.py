"""Core yt-dlp video metadata extraction and downloading engine."""

from __future__ import annotations

import logging
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import yt_dlp

from app.config import resolve_ffmpeg_executable
from app.error_handler import (
    DownloadCancelledError,
    DownloadPausedError,
    FFmpegNotFoundError,
    InsufficientDiskSpaceError,
    YTDownloaderError,
    map_exception,
)
from app.progress import ProgressCallback, ProgressReporter, ProgressState, format_duration
from app.validators import (
    ensure_safe_subpath,
    require_valid_url,
    sanitize_filename,
    validate_output_template,
)

logger = logging.getLogger(__name__)

STANDARD_RESOLUTIONS = (144, 240, 360, 480, 720, 1080, 1440, 2160, 4320)
MIN_FREE_SPACE_BYTES = 20 * 1024 * 1024  # 20 MB floor


class _YtDlpLogAdapter:
    """Routes yt-dlp internal log output to Python logging."""

    def __init__(self) -> None:
        self.last_error: str = ""

    def debug(self, msg: str) -> None:
        if msg.startswith("[debug] "):
            logger.debug("yt-dlp: %s", msg)
        else:
            logger.info("yt-dlp: %s", msg)

    def info(self, msg: str) -> None:
        logger.info("yt-dlp: %s", msg)

    def warning(self, msg: str) -> None:
        logger.warning("yt-dlp: %s", msg)

    def error(self, msg: str) -> None:
        self.last_error = msg
        logger.error("yt-dlp: %s", msg)


@dataclass(frozen=True)
class VideoFormatOption:
    """Represents a single downloadable format advertised by the source."""

    format_id: str
    ext: str
    resolution_label: str
    height: int
    width: int
    fps: Optional[int]
    vcodec: str
    acodec: str
    has_video: bool
    has_audio: bool
    filesize: Optional[int]
    note: str = ""
    requires_ffmpeg: bool = False


@dataclass
class VideoMetadata:
    """Normalized metadata for a single YouTube video."""

    video_id: str
    title: str
    url: str
    channel: str
    duration_seconds: Optional[int]
    duration_text: str
    thumbnail_url: str
    view_count: Optional[int] = None
    upload_date: Optional[str] = None
    is_live: bool = False
    formats: list[VideoFormatOption] = field(default_factory=list)
    available_qualities: list[str] = field(default_factory=lambda: ["Best available"])
    available_output_formats: list[str] = field(default_factory=lambda: ["mp4"])


@dataclass
class DownloadResult:
    """Outcome record of a single completed download."""

    title: str
    url: str
    filepath: Path
    file_format: str
    filesize_bytes: int = 0
    download_type: str = "video"
    status: str = "completed"
    error_message: str = ""


def resolve_unique_filepath(target_path: Path) -> Path:
    """Return a non-colliding filepath by appending ' (N)' if target_path exists."""
    if not target_path.exists():
        return target_path

    stem = target_path.stem
    suffix = target_path.suffix
    parent = target_path.parent
    counter = 1
    while True:
        candidate = parent / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def verify_partial_resumable(
    partial_filepath: Optional[str],
    target_filepath: Optional[str],
    downloaded_bytes: int,
    is_live: bool = False,
) -> tuple[bool, str]:
    """Verify whether a paused/interrupted download has intact partial data to resume."""
    if is_live:
        return False, "Live streams cannot be reliably paused and resumed."

    candidates: list[Path] = []
    if partial_filepath:
        candidates.append(Path(partial_filepath))
    if target_filepath:
        tp = Path(target_filepath)
        candidates.append(Path(f"{tp}.part"))
        if tp.parent.exists() and tp.stem:
            candidates.extend(tp.parent.glob(f"{tp.stem}*.part"))

    for cand in candidates:
        if cand.exists() and cand.is_file() and cand.stat().st_size > 0:
            return True, f"Partial data verified ({cand.stat().st_size} bytes)"

    if downloaded_bytes <= 0:
        return True, "Ready to start download"

    return False, "Partial file is missing from disk; restart required."


def cleanup_partial_files(partial_filepath: Optional[str], target_filepath: Optional[str]) -> None:
    """Remove leftover .part files when a download is cancelled or deleted."""
    candidates: set[Path] = set()
    if partial_filepath:
        p = Path(partial_filepath)
        if p.name.endswith(".part"):
            candidates.add(p)
    if target_filepath:
        tp = Path(target_filepath)
        candidates.add(Path(f"{tp}.part"))
        if tp.parent.exists() and tp.stem:
            candidates.update(tp.parent.glob(f"{tp.stem}*.part"))

    for cand in candidates:
        try:
            if cand.exists() and cand.is_file():
                cand.unlink()
        except OSError:
            logger.debug("Could not remove partial file %s", cand, exc_info=True)


def _normalize_quality_height(height: int) -> str:
    """Map an exact pixel height to a clean resolution label."""
    if height <= 0:
        return "audio"
    for std in STANDARD_RESOLUTIONS:
        if abs(height - std) <= 12:
            return f"{std}p"
    return f"{height}p"


def parse_quality_height(quality_label: str) -> Optional[int]:
    """Parse a quality string like '1080p' or 'best' into an integer height or None."""
    cleaned = (quality_label or "").strip().lower()
    if cleaned in {"", "best", "best available"}:
        return None
    if cleaned.endswith("p") and cleaned[:-1].isdigit():
        return int(cleaned[:-1])
    return None


def check_disk_space(target_dir: Path, estimated_bytes: Optional[int] = None) -> None:
    """Verify sufficient free disk space exists before starting a download."""
    target_dir.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(target_dir)
    required = max(MIN_FREE_SPACE_BYTES, int((estimated_bytes or 0) * 1.05))
    if usage.free < required:
        raise InsufficientDiskSpaceError(
            f"Insufficient disk space in {target_dir}. "
            f"Available: {usage.free // (1024 * 1024)} MB, "
            f"required: {required // (1024 * 1024)} MB.",
            f"free={usage.free}, required={required}",
        )


def _extract_formats_and_qualities(
    raw_formats: list[dict[str, Any]],
    ffmpeg_available: bool,
) -> tuple[list[VideoFormatOption], list[str], list[str]]:
    """Build verified format list, available qualities, and supported output containers."""
    parsed_formats: list[VideoFormatOption] = []
    video_heights: set[int] = set()
    progressive_heights: set[int] = set()
    native_exts: set[str] = set()

    for fmt in raw_formats or []:
        format_id = str(fmt.get("format_id") or "")
        ext = str(fmt.get("ext") or "")
        vcodec = str(fmt.get("vcodec") or "none")
        acodec = str(fmt.get("acodec") or "none")
        has_video = vcodec != "none"
        has_audio = acodec != "none"
        if not format_id or (not has_video and not has_audio):
            continue
        if ext == "mhtml":
            continue

        height = int(fmt.get("height") or 0)
        width = int(fmt.get("width") or 0)
        fps = int(fmt["fps"]) if fmt.get("fps") else None
        filesize = fmt.get("filesize") or fmt.get("filesize_approx")
        filesize_int = int(filesize) if filesize else None
        res_label = _normalize_quality_height(height) if has_video and height > 0 else "Audio only"
        requires_ffmpeg = has_video and not has_audio

        option = VideoFormatOption(
            format_id=format_id,
            ext=ext,
            resolution_label=res_label,
            height=height,
            width=width,
            fps=fps,
            vcodec=vcodec,
            acodec=acodec,
            has_video=has_video,
            has_audio=has_audio,
            filesize=filesize_int,
            note=str(fmt.get("format_note") or ""),
            requires_ffmpeg=requires_ffmpeg,
        )
        parsed_formats.append(option)

        if has_video and height > 0:
            norm_h = int(_normalize_quality_height(height)[:-1])
            video_heights.add(norm_h)
            if has_audio:
                progressive_heights.add(norm_h)
            native_exts.add(ext)

    usable_heights = video_heights if ffmpeg_available else (progressive_heights or video_heights)
    sorted_heights = sorted(usable_heights)
    qualities = ["Best available", *(f"{h}p" for h in sorted_heights)]

    if ffmpeg_available:
        output_formats = ["mp4", "mkv", "webm"]
    else:
        preferred_native = [e for e in ("mp4", "webm", "mkv") if e in native_exts]
        output_formats = preferred_native or ["mp4"]

    return parsed_formats, qualities, output_formats


class DownloaderEngine:
    """Encapsulates yt-dlp metadata extraction and media downloading."""

    def __init__(
        self,
        ffmpeg_path: Optional[str] = None,
        ydl_factory: Optional[Callable[[dict[str, Any]], Any]] = None,
    ) -> None:
        self.ffmpeg_path = ffmpeg_path
        self._ydl_factory = ydl_factory or yt_dlp.YoutubeDL

    def get_ffmpeg_location(self) -> Optional[str]:
        """Return resolved FFmpeg executable path if available."""
        return resolve_ffmpeg_executable(self.ffmpeg_path)

    def _base_ydl_options(self) -> dict[str, Any]:
        log_adapter = _YtDlpLogAdapter()
        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "logger": log_adapter,
            "nocheckcertificate": False,
            "retries": 10,
            "fragment_retries": 10,
            "extractor_retries": 5,
            "file_access_retries": 3,
            "socket_timeout": 30,
            "http_chunk_size": 10 * 1024 * 1024,
            "retry_sleep_functions": {
                "http": lambda n: min(8.0, 1.5**n),
                "fragment": lambda n: min(8.0, 1.5**n),
                "extractor": lambda n: min(6.0, 1.5**n),
            },
        }
        ffmpeg_loc = self.get_ffmpeg_location()
        if ffmpeg_loc:
            opts["ffmpeg_location"] = ffmpeg_loc

        js_runtimes: dict[str, dict[str, str]] = {}
        for runtime in ("deno", "node", "bun"):
            runtime_path = shutil.which(runtime)
            if runtime_path:
                js_runtimes[runtime] = {"path": runtime_path}
                break
        if js_runtimes:
            opts["js_runtimes"] = js_runtimes
            opts["remote_components"] = ["ejs:github"]

        return opts

    def fetch_video_metadata(self, url: str) -> VideoMetadata:
        """Fetch real video metadata and verified available formats from YouTube."""
        validated = require_valid_url(url, expected_kind="video")
        opts = self._base_ydl_options()
        opts["noplaylist"] = True

        try:
            with self._ydl_factory(opts) as ydl:
                info = ydl.extract_info(validated.normalized_url, download=False)
        except Exception as exc:
            raise map_exception(exc) from exc

        if not info or not isinstance(info, dict):
            raise map_exception(Exception("Unable to extract video metadata."))

        ffmpeg_available = self.get_ffmpeg_location() is not None
        formats, qualities, output_formats = _extract_formats_and_qualities(
            info.get("formats") or [],
            ffmpeg_available=ffmpeg_available,
        )

        duration_raw = info.get("duration")
        duration_int = int(duration_raw) if duration_raw is not None else None
        thumbnail = str(info.get("thumbnail") or "")
        if not thumbnail and isinstance(info.get("thumbnails"), list) and info["thumbnails"]:
            thumbnail = str(info["thumbnails"][-1].get("url") or "")

        return VideoMetadata(
            video_id=str(info.get("id") or validated.video_id or ""),
            title=str(info.get("title") or "Untitled Video"),
            url=validated.normalized_url,
            channel=str(info.get("uploader") or info.get("channel") or "Unknown Channel"),
            duration_seconds=duration_int,
            duration_text=format_duration(duration_int),
            thumbnail_url=thumbnail,
            view_count=int(info["view_count"]) if info.get("view_count") is not None else None,
            upload_date=info.get("upload_date"),
            is_live=bool(info.get("is_live")),
            formats=formats,
            available_qualities=qualities,
            available_output_formats=output_formats,
        )

    @staticmethod
    def build_video_format_selector(
        quality: str,
        output_format: str,
        ffmpeg_available: bool,
        metadata: Optional[VideoMetadata] = None,
    ) -> tuple[str, Optional[str]]:
        """Construct yt-dlp format selector string and optional merge container."""
        height = parse_quality_height(quality)

        if not ffmpeg_available:
            # Without FFmpeg, only progressive (video+audio in one stream) works reliably.
            if metadata is not None:
                has_any_progressive = any(f.has_video and f.has_audio for f in metadata.formats)
                if not has_any_progressive:
                    raise FFmpegNotFoundError(
                        "This video only provides separate video and audio streams, which require FFmpeg to merge. "
                        "Please install FFmpeg (see README) or set its path in Settings."
                    )
            if metadata is not None and height is not None:
                progressive_match = any(
                    f.has_video and f.has_audio and abs(f.height - height) <= 12
                    for f in metadata.formats
                )
                dash_match = any(
                    f.has_video and not f.has_audio and abs(f.height - height) <= 12
                    for f in metadata.formats
                )
                if not progressive_match:
                    if dash_match:
                        raise FFmpegNotFoundError(
                            f"Downloading {height}p requires FFmpeg to merge separate video and audio streams. "
                            "Install FFmpeg or choose a lower progressive quality."
                        )
                    raise YTDownloaderError(
                        f"Requested quality '{height}p' is not available for this video. "
                        f"Available options: {', '.join(metadata.available_qualities)}.",
                        error_code="UNAVAILABLE_QUALITY",
                    )
            selector = f"b[height<={height}]/b" if height else "b"
            return selector, None

        if metadata is not None and height is not None:
            requested_label = f"{height}p"
            if requested_label not in metadata.available_qualities:
                raise YTDownloaderError(
                    f"Requested quality '{requested_label}' is not available for this video. "
                    f"Available options: {', '.join(metadata.available_qualities)}.",
                    error_code="UNAVAILABLE_QUALITY",
                )

        fmt_ext = (output_format or "mp4").lower()
        if height:
            if fmt_ext == "mp4":
                selector = (
                    f"bv*[height<={height}][ext=mp4]+ba[ext=m4a]/"
                    f"bv*[height<={height}]+ba/b[height<={height}]"
                )
            else:
                selector = f"bv*[height<={height}]+ba/b[height<={height}]"
        else:
            if fmt_ext == "mp4":
                selector = "bv*[ext=mp4]+ba[ext=m4a]/bv*+ba/b"
            else:
                selector = "bv*+ba/b"

        return selector, fmt_ext

    def download_video(
        self,
        url: str,
        output_dir: Path,
        quality: str = "best",
        output_format: str = "mp4",
        filename_template: str = "%(title)s.%(ext)s",
        metadata: Optional[VideoMetadata] = None,
        progress_callback: Optional[ProgressCallback] = None,
        cancel_event: Optional[threading.Event] = None,
        pause_event: Optional[threading.Event] = None,
        resume_target_path: Optional[Path] = None,
        task_id: str = "video",
    ) -> DownloadResult:
        """Download a YouTube video with real progress reporting, pause/resume, and safety checks."""
        validated = require_valid_url(url, expected_kind="video")
        safe_template = validate_output_template(filename_template)
        target_dir = output_dir.expanduser().resolve()
        target_dir.mkdir(parents=True, exist_ok=True)
        check_disk_space(target_dir)

        reporter = ProgressReporter(
            task_id=task_id,
            callback=progress_callback,
            cancel_event=cancel_event,
            pause_event=pause_event,
        )
        reporter.check_interrupted()

        ffmpeg_loc = self.get_ffmpeg_location()
        ffmpeg_available = ffmpeg_loc is not None
        format_selector, merge_fmt = self.build_video_format_selector(
            quality=quality,
            output_format=output_format,
            ffmpeg_available=ffmpeg_available,
            metadata=metadata,
        )

        # Resolve pre-download info to handle duplicate filenames safely.
        probe_opts = self._base_ydl_options()
        probe_opts["noplaylist"] = True
        probe_opts["format"] = format_selector
        if merge_fmt:
            probe_opts["merge_output_format"] = merge_fmt

        try:
            reporter.emit(
                ProgressState(
                    task_id=task_id,
                    status="fetching",
                    percent=0.0,
                    message="Preparing download...",
                )
            )
            with self._ydl_factory(probe_opts) as ydl:
                info = ydl.extract_info(validated.normalized_url, download=False)
                if not info:
                    raise map_exception(Exception("Unable to extract video info."))
                reporter.check_cancelled()

                est_size = info.get("filesize") or info.get("filesize_approx")
                if est_size:
                    check_disk_space(target_dir, int(est_size))

                raw_title = str(info.get("title") or "video")
                safe_info = dict(info)
                safe_info["title"] = sanitize_filename(raw_title)

                # Build target template; reuse existing stem when resuming partial download
                expected_ext = merge_fmt or str(info.get("ext") or "mp4")
                if resume_target_path is not None:
                    safe_resume = ensure_safe_subpath(target_dir, resume_target_path.resolve())
                    safe_resume.parent.mkdir(parents=True, exist_ok=True)
                    outtmpl = str(safe_resume.with_suffix("")) + ".%(ext)s"
                    reporter.final_filepath = str(safe_resume)
                else:
                    rendered_rel = safe_template.replace("%(title)s", safe_info["title"]).replace(
                        "%(ext)s", expected_ext
                    )
                    if "%(" not in rendered_rel:
                        desired_path = ensure_safe_subpath(target_dir, target_dir / rendered_rel)
                        unique_path = resolve_unique_filepath(desired_path)
                        unique_path.parent.mkdir(parents=True, exist_ok=True)
                        outtmpl = str(unique_path.with_suffix("")) + ".%(ext)s"
                        reporter.final_filepath = str(unique_path)
                    else:
                        outtmpl = str(target_dir / safe_template)

            dl_opts = self._base_ydl_options()
            dl_opts.update(
                {
                    "noplaylist": True,
                    "format": format_selector,
                    "outtmpl": outtmpl,
                    "restrictfilenames": False,
                    "windowsfilenames": True,
                    "nopart": False,
                    "continuedl": True,
                    "overwrites": False,
                    "progress_hooks": [reporter.progress_hook],
                    "postprocessor_hooks": [reporter.postprocessor_hook],
                }
            )
            if merge_fmt:
                dl_opts["merge_output_format"] = merge_fmt

            with self._ydl_factory(dl_opts) as ydl:
                dl_info = ydl.extract_info(validated.normalized_url, download=True)

            final_path_str = reporter.final_filepath
            if not final_path_str and dl_info:
                requested_downloads = dl_info.get("requested_downloads") or []
                if requested_downloads and requested_downloads[0].get("filepath"):
                    final_path_str = str(requested_downloads[0]["filepath"])
                else:
                    with self._ydl_factory(dl_opts) as ydl:
                        final_path_str = ydl.prepare_filename(dl_info)

            final_path = Path(final_path_str) if final_path_str else target_dir / f"{sanitize_filename(raw_title)}.{expected_ext}"
            if merge_fmt and not final_path.exists():
                merged_candidate = final_path.with_suffix(f".{merge_fmt}")
                if merged_candidate.exists():
                    final_path = merged_candidate

            filesize_bytes = final_path.stat().st_size if final_path.exists() else 0
            reporter.emit(
                ProgressState(
                    task_id=task_id,
                    status="completed",
                    percent=100.0,
                    downloaded_bytes=filesize_bytes,
                    total_bytes=filesize_bytes or None,
                    filename=str(final_path),
                    message="Download completed",
                )
            )

            return DownloadResult(
                title=raw_title,
                url=validated.normalized_url,
                filepath=final_path,
                file_format=final_path.suffix.lstrip(".") or expected_ext,
                filesize_bytes=filesize_bytes,
                download_type="video",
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
