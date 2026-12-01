"""Centralized error hierarchy and exception-to-user-message mapping."""

from __future__ import annotations

import errno
import logging
import re

logger = logging.getLogger(__name__)


class YTDownloaderError(Exception):
    """Base application error carrying both user-friendly and technical messages."""

    def __init__(
        self,
        user_message: str,
        technical_detail: str = "",
        error_code: str = "APP_ERROR",
    ) -> None:
        super().__init__(user_message)
        self.user_message = user_message
        self.technical_detail = technical_detail or user_message
        self.error_code = error_code


class ValidationError(YTDownloaderError):
    """Raised when user input or URL validation fails."""

    def __init__(self, user_message: str, technical_detail: str = "") -> None:
        super().__init__(user_message, technical_detail, "VALIDATION_ERROR")


class PathSecurityError(YTDownloaderError):
    """Raised when a path or filename template violates safety boundaries."""

    def __init__(self, user_message: str, technical_detail: str = "") -> None:
        super().__init__(user_message, technical_detail, "PATH_SECURITY_ERROR")


class FFmpegNotFoundError(YTDownloaderError):
    """Raised when FFmpeg is required but cannot be located."""

    def __init__(
        self,
        user_message: str = (
            "FFmpeg is required for merging streams or converting audio, "
            "but it was not found on your system. Please install FFmpeg and "
            "ensure it is available on PATH or configured in Settings."
        ),
        technical_detail: str = "ffmpeg executable not found",
    ) -> None:
        super().__init__(user_message, technical_detail, "FFMPEG_MISSING")


class NetworkError(YTDownloaderError):
    """Raised on connectivity, DNS, or HTTP timeout failures."""

    def __init__(self, user_message: str, technical_detail: str = "") -> None:
        super().__init__(user_message, technical_detail, "NETWORK_ERROR")


class DownloadCancelledError(YTDownloaderError):
    """Raised when an active download is cancelled by the user."""

    def __init__(
        self,
        user_message: str = "Download was cancelled.",
        technical_detail: str = "User cancelled download",
    ) -> None:
        super().__init__(user_message, technical_detail, "CANCELLED")


class DownloadPausedError(YTDownloaderError):
    """Raised when an active download is paused by the user."""

    def __init__(
        self,
        user_message: str = "Download paused.",
        technical_detail: str = "User paused download",
    ) -> None:
        super().__init__(user_message, technical_detail, "PAUSED")


class InsufficientDiskSpaceError(YTDownloaderError):
    """Raised when available disk space is insufficient for the download."""

    def __init__(self, user_message: str, technical_detail: str = "") -> None:
        super().__init__(user_message, technical_detail, "DISK_FULL")


class FilePermissionError(YTDownloaderError):
    """Raised when writing to the target directory fails due to permissions."""

    def __init__(self, user_message: str, technical_detail: str = "") -> None:
        super().__init__(user_message, technical_detail, "PERMISSION_DENIED")


class VideoUnavailableError(YTDownloaderError):
    """Raised when a video is private, deleted, geo-restricted, or unavailable."""

    def __init__(self, user_message: str, technical_detail: str = "") -> None:
        super().__init__(user_message, technical_detail, "VIDEO_UNAVAILABLE")


class EmptyPlaylistError(YTDownloaderError):
    """Raised when a playlist has no downloadable items."""

    def __init__(self, user_message: str, technical_detail: str = "") -> None:
        super().__init__(user_message, technical_detail, "EMPTY_PLAYLIST")


class ExtractorError(YTDownloaderError):
    """Raised when yt-dlp cannot extract metadata (e.g. YouTube extraction changes)."""

    def __init__(self, user_message: str, technical_detail: str = "") -> None:
        super().__init__(user_message, technical_detail, "EXTRACTOR_ERROR")


_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*m")


def clean_error_text(raw: str) -> str:
    """Strip ANSI color codes and redundant ERROR prefixes from yt-dlp output."""
    cleaned = _ANSI_ESCAPE_RE.sub("", raw or "").strip()
    if cleaned.startswith("ERROR:"):
        cleaned = cleaned[len("ERROR:") :].strip()
    return cleaned


def map_exception(exc: BaseException) -> YTDownloaderError:
    """Translate raw yt-dlp, OS, or Python exceptions into structured app errors."""
    if isinstance(exc, YTDownloaderError):
        return exc

    if isinstance(exc, PermissionError):
        logger.error("File permission error: %s", exc, exc_info=True)
        return FilePermissionError(
            "Permission denied while writing to the download folder. "
            "Choose a writable folder in Settings.",
            str(exc),
        )

    if isinstance(exc, OSError):
        if exc.errno == errno.ENOSPC:
            logger.error("Insufficient disk space: %s", exc, exc_info=True)
            return InsufficientDiskSpaceError(
                "Not enough disk space available to complete this download.",
                str(exc),
            )
        if exc.errno in (errno.EACCES, errno.EPERM):
            logger.error("OS permission error: %s", exc, exc_info=True)
            return FilePermissionError(
                "Access denied when writing files to the selected directory.",
                str(exc),
            )

    raw_msg = clean_error_text(str(exc))
    lower = raw_msg.lower()

    if "cancelled" in lower and "download" in lower:
        return DownloadCancelledError(technical_detail=raw_msg)

    if "no space left" in lower or "not enough space" in lower or "disk full" in lower:
        logger.error("Disk space error: %s", raw_msg)
        return InsufficientDiskSpaceError(
            "Insufficient disk space to complete the download.",
            raw_msg,
        )

    if "permission denied" in lower or "winerror 5" in lower:
        logger.error("Permission error: %s", raw_msg)
        return FilePermissionError(
            "Permission denied when accessing the download directory.",
            raw_msg,
        )

    if "ffmpeg" in lower or "ffprobe" in lower:
        logger.error("FFmpeg error: %s", raw_msg)
        return FFmpegNotFoundError(technical_detail=raw_msg)

    if any(
        token in lower
        for token in (
            "private video",
            "sign in to confirm",
            "members-only",
            "join this channel",
        )
    ):
        logger.warning("Restricted/private video: %s", raw_msg)
        return VideoUnavailableError(
            "This video is private or requires authorized access and cannot be downloaded.",
            raw_msg,
        )

    if any(
        token in lower
        for token in (
            "video unavailable",
            "has been removed",
            "account associated with this video has been terminated",
            "not available in your country",
            "premieres in",
            "live event will begin",
            "copyright",
        )
    ):
        logger.warning("Video unavailable: %s", raw_msg)
        return VideoUnavailableError(
            "This video is unavailable, deleted, or restricted.",
            raw_msg,
        )

    if any(
        token in lower
        for token in (
            "playlist does not exist",
            "you don't have access",
            "playlist is empty",
            "no video formats found",
        )
    ):
        logger.warning("Playlist error: %s", raw_msg)
        return EmptyPlaylistError(
            "The playlist is empty, private, or does not exist.",
            raw_msg,
        )

    if any(
        token in lower
        for token in (
            "unable to download webpage",
            "getaddrinfo failed",
            "temporary failure in name resolution",
            "name or service not known",
            "connectionerror",
            "connection aborted",
            "connection reset",
            "remote end closed connection",
            "remotedisconnected",
            "incomplete read",
            "incompleteread",
            "eof occurred in violation of protocol",
            "giving up after",
            "timed out",
            "network is unreachable",
            "ssl",
            "http error 429",
            "too many requests",
        )
    ):
        logger.error("Network error: %s", raw_msg)
        return NetworkError(
            "Network error while connecting to YouTube. Check your internet connection and try again.",
            raw_msg,
        )

    if "unsupported url" in lower:
        logger.warning("Unsupported URL: %s", raw_msg)
        return ValidationError(
            "This URL is not supported. Please provide a valid YouTube video or playlist link.",
            raw_msg,
        )

    if any(
        token in lower
        for token in (
            "unable to extract",
            "requested format is not available",
            "signature extraction failed",
        )
    ):
        logger.error("Extractor error: %s", raw_msg)
        return ExtractorError(
            "Unable to extract video streams. YouTube may have updated its format or the requested quality is unavailable. Try updating yt-dlp or selecting 'Best available'.",
            raw_msg,
        )

    logger.error("Unhandled downloader error: %s", raw_msg, exc_info=True)
    return YTDownloaderError(
        f"Download failed: {raw_msg or 'An unexpected error occurred.'}",
        raw_msg,
    )
