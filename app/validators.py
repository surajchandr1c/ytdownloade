"""URL validation, filename sanitization, and path safety utilities."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, urlparse

from app.error_handler import PathSecurityError, ValidationError

ALLOWED_SCHEMES = {"http", "https"}
ALLOWED_YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
}

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_PLAYLIST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,128}$")
_ILLEGAL_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WHITESPACE_RE = re.compile(r"\s+")
_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


@dataclass(frozen=True)
class URLValidationResult:
    """Structured outcome from validating a YouTube URL."""

    is_valid: bool
    kind: Literal["video", "playlist", "invalid"]
    normalized_url: str = ""
    video_id: str | None = None
    playlist_id: str | None = None
    error_message: str = ""


def validate_youtube_url(
    raw_url: str,
    expected_kind: Literal["any", "video", "playlist"] = "any",
) -> URLValidationResult:
    """Validate and normalize a YouTube video or playlist URL.

    Rejects non-HTTP(S) schemes, non-YouTube domains, shell metacharacters,
    and malformed IDs without performing any network requests.
    """
    if not isinstance(raw_url, str):
        return URLValidationResult(
            is_valid=False,
            kind="invalid",
            error_message="URL must be a text string.",
        )

    cleaned = raw_url.strip()
    if not cleaned:
        return URLValidationResult(
            is_valid=False,
            kind="invalid",
            error_message="Please enter a YouTube URL.",
        )

    if any(ch in cleaned for ch in ("\n", "\r", "\t", " ")):
        return URLValidationResult(
            is_valid=False,
            kind="invalid",
            error_message="URL cannot contain spaces or line breaks.",
        )

    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        return URLValidationResult(
            is_valid=False,
            kind="invalid",
            error_message="URL must start with http:// or https://.",
        )

    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_YOUTUBE_HOSTS:
        return URLValidationResult(
            is_valid=False,
            kind="invalid",
            error_message=(
                "Unsupported URL. Only official YouTube links "
                "(youtube.com or youtu.be) are supported."
            ),
        )

    query = parse_qs(parsed.query)
    path_parts = [part for part in parsed.path.split("/") if part]

    video_id: str | None = None
    playlist_id: str | None = None

    if "list" in query and query["list"]:
        candidate_pl = query["list"][0].strip()
        if _PLAYLIST_ID_RE.match(candidate_pl):
            playlist_id = candidate_pl

    if host in {"youtu.be", "www.youtu.be"}:
        if path_parts and _VIDEO_ID_RE.match(path_parts[0]):
            video_id = path_parts[0]
    else:
        if path_parts == ["watch"] and "v" in query and query["v"]:
            candidate_v = query["v"][0].strip()
            if _VIDEO_ID_RE.match(candidate_v):
                video_id = candidate_v
        elif len(path_parts) >= 2 and path_parts[0] in {"shorts", "live", "embed", "v"}:
            if _VIDEO_ID_RE.match(path_parts[1]):
                video_id = path_parts[1]
        elif path_parts == ["playlist"] and playlist_id is None:
            return URLValidationResult(
                is_valid=False,
                kind="invalid",
                error_message="The playlist URL is missing a valid playlist ID.",
            )

    if expected_kind == "playlist":
        if playlist_id:
            return URLValidationResult(
                is_valid=True,
                kind="playlist",
                normalized_url=f"https://www.youtube.com/playlist?list={playlist_id}",
                video_id=video_id,
                playlist_id=playlist_id,
            )
        return URLValidationResult(
            is_valid=False,
            kind="invalid",
            error_message="Please enter a valid YouTube playlist URL containing a 'list=' parameter.",
        )

    if expected_kind == "video":
        if video_id:
            return URLValidationResult(
                is_valid=True,
                kind="video",
                normalized_url=f"https://www.youtube.com/watch?v={video_id}",
                video_id=video_id,
                playlist_id=playlist_id,
            )
        return URLValidationResult(
            is_valid=False,
            kind="invalid",
            error_message="Please enter a valid YouTube video URL (not just a playlist or channel page).",
        )

    # expected_kind == "any"
    if path_parts == ["playlist"] and playlist_id:
        return URLValidationResult(
            is_valid=True,
            kind="playlist",
            normalized_url=f"https://www.youtube.com/playlist?list={playlist_id}",
            playlist_id=playlist_id,
        )

    if video_id:
        return URLValidationResult(
            is_valid=True,
            kind="video",
            normalized_url=f"https://www.youtube.com/watch?v={video_id}",
            video_id=video_id,
            playlist_id=playlist_id,
        )

    if playlist_id:
        return URLValidationResult(
            is_valid=True,
            kind="playlist",
            normalized_url=f"https://www.youtube.com/playlist?list={playlist_id}",
            playlist_id=playlist_id,
        )

    return URLValidationResult(
        is_valid=False,
        kind="invalid",
        error_message="Could not find a valid YouTube video or playlist ID in the URL.",
    )


def require_valid_url(
    raw_url: str,
    expected_kind: Literal["any", "video", "playlist"] = "any",
) -> URLValidationResult:
    """Validate a YouTube URL and raise ValidationError on failure."""
    result = validate_youtube_url(raw_url, expected_kind=expected_kind)
    if not result.is_valid:
        raise ValidationError(result.error_message, f"Invalid URL: {raw_url!r}")
    return result


def sanitize_filename(name: str, max_length: int = 180) -> str:
    """Convert an arbitrary title into a safe cross-platform filename stem."""
    cleaned = _ILLEGAL_FILENAME_CHARS_RE.sub("_", (name or "").strip())
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip(" .")
    if not cleaned:
        cleaned = "download"
    if cleaned.upper() in _WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rstrip(" .")
    return cleaned or "download"


def validate_output_template(template: str) -> str:
    """Validate that a yt-dlp output template cannot escape its download root."""
    if not isinstance(template, str) or not template.strip():
        raise PathSecurityError("Filename template cannot be empty.")

    cleaned = template.strip()
    if "\x00" in cleaned or "\\" in cleaned:
        raise PathSecurityError(
            "Filename template contains invalid characters or backslashes. Use '/' for subfolders."
        )

    if cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
        raise PathSecurityError("Filename template must be relative, not an absolute path.")

    segments = [seg for seg in cleaned.split("/") if seg]
    if any(seg in {".", ".."} for seg in segments):
        raise PathSecurityError("Filename template cannot contain '.' or '..' path segments.")

    if "%(ext)s" not in cleaned:
        raise PathSecurityError("Filename template must include '%(ext)s'.")

    return cleaned


def ensure_safe_subpath(base_dir: Path, target_path: Path) -> Path:
    """Ensure target_path resolves strictly inside base_dir."""
    resolved_base = base_dir.resolve()
    resolved_target = target_path.resolve()
    if not resolved_target.is_relative_to(resolved_base):
        raise PathSecurityError(
            "Target file path escapes the configured download directory.",
            f"base={resolved_base}, target={resolved_target}",
        )
    return resolved_target
