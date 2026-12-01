"""Unit tests for exception mapping and user-friendly error handling."""

import errno

from app.error_handler import (
    DownloadCancelledError,
    EmptyPlaylistError,
    ExtractorError,
    FFmpegNotFoundError,
    FilePermissionError,
    InsufficientDiskSpaceError,
    NetworkError,
    ValidationError,
    VideoUnavailableError,
    map_exception,
)


def test_map_private_video() -> None:
    err = map_exception(Exception("ERROR: [youtube] abc: Private video. Sign in if you've been granted access"))
    assert isinstance(err, VideoUnavailableError)
    assert "private" in err.user_message.lower()


def test_map_deleted_unavailable_video() -> None:
    err = map_exception(Exception("ERROR: Video unavailable. This video has been removed by the uploader"))
    assert isinstance(err, VideoUnavailableError)


def test_map_network_error() -> None:
    err = map_exception(Exception("ERROR: Unable to download webpage: <urlopen error [Errno 11001] getaddrinfo failed>"))
    assert isinstance(err, NetworkError)
    assert "internet connection" in err.user_message.lower()


def test_map_ffmpeg_error() -> None:
    err = map_exception(Exception("ERROR: Postprocessing: ffprobe and ffmpeg not found"))
    assert isinstance(err, FFmpegNotFoundError)


def test_map_disk_space_error() -> None:
    os_err = OSError(errno.ENOSPC, "No space left on device")
    err = map_exception(os_err)
    assert isinstance(err, InsufficientDiskSpaceError)


def test_map_permission_error() -> None:
    err = map_exception(PermissionError(errno.EACCES, "Permission denied"))
    assert isinstance(err, FilePermissionError)


def test_map_empty_playlist() -> None:
    err = map_exception(Exception("ERROR: YouTube said: The playlist does not exist."))
    assert isinstance(err, EmptyPlaylistError)


def test_map_extractor_error() -> None:
    err = map_exception(Exception("ERROR: Unable to extract uploader id"))
    assert isinstance(err, ExtractorError)


def test_map_unsupported_url() -> None:
    err = map_exception(Exception("ERROR: Unsupported URL: https://example.com"))
    assert isinstance(err, ValidationError)


def test_map_cancelled_passthrough() -> None:
    original = DownloadCancelledError()
    assert map_exception(original) is original


def test_map_remote_disconnected_network_error() -> None:
    err = map_exception(
        Exception(
            "ERROR: [download] Got error: Remote end closed connection without response. Giving up after 3 retries"
        )
    )
    assert isinstance(err, NetworkError)
    assert "network error" in err.user_message.lower()
