"""Playlist metadata extraction, featured playlists, and selective downloading."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from app.config import FeaturedPlaylistConfig, load_featured_playlists
from app.downloader import DownloadResult, DownloaderEngine
from app.error_handler import (
    DownloadCancelledError,
    EmptyPlaylistError,
    VideoUnavailableError,
    YTDownloaderError,
    map_exception,
)
from app.progress import ProgressCallback, ProgressState, format_duration
from app.validators import ensure_safe_subpath, require_valid_url, sanitize_filename

logger = logging.getLogger(__name__)

_UNAVAILABLE_TITLES = {
    "[private video]",
    "[deleted video]",
    "[unavailable video]",
    "private video",
    "deleted video",
}


@dataclass
class PlaylistVideoItem:
    """Represents a single video entry inside a YouTube playlist."""

    index: int
    video_id: str
    title: str
    url: str
    duration_seconds: Optional[int]
    duration_text: str
    thumbnail_url: str = ""
    channel: str = ""
    is_available: bool = True
    unavailable_reason: str = ""


@dataclass
class PlaylistMetadata:
    """Normalized metadata for a YouTube playlist."""

    playlist_id: str
    title: str
    url: str
    channel: str
    thumbnail_url: str
    items: list[PlaylistVideoItem] = field(default_factory=list)

    @property
    def total_count(self) -> int:
        return len(self.items)

    @property
    def available_count(self) -> int:
        return sum(1 for item in self.items if item.is_available)

    @property
    def unavailable_count(self) -> int:
        return sum(1 for item in self.items if not item.is_available)


@dataclass
class PlaylistDownloadReport:
    """Summary of a completed or partial playlist download batch."""

    playlist_title: str
    playlist_dir: Path
    completed: list[DownloadResult] = field(default_factory=list)
    failed: list[tuple[PlaylistVideoItem, str]] = field(default_factory=list)
    skipped_unavailable: list[PlaylistVideoItem] = field(default_factory=list)
    cancelled: bool = False


def _detect_unavailable_reason(entry: dict[str, Any]) -> str:
    """Determine if a flat playlist entry is private, deleted, or restricted."""
    title = str(entry.get("title") or "").strip()
    title_lower = title.lower()
    availability = str(entry.get("availability") or "").lower()

    if title_lower in _UNAVAILABLE_TITLES:
        return title.strip("[]") or "Unavailable video"
    if availability in {"private", "needs_auth", "subscriber_only", "premium_only", "unavailable"}:
        return f"Restricted ({availability.replace('_', ' ')})"
    if not entry.get("id") and not entry.get("url"):
        return "Missing video ID"
    return ""


class PlaylistService:
    """Handles playlist metadata extraction and selective batch downloads."""

    def __init__(self, engine: Optional[DownloaderEngine] = None) -> None:
        self.engine = engine or DownloaderEngine()

    @staticmethod
    def get_featured_playlists() -> list[FeaturedPlaylistConfig]:
        """Return preloaded featured playlists from configuration."""
        return load_featured_playlists()

    def fetch_playlist_metadata(self, url: str) -> PlaylistMetadata:
        """Fetch playlist info and video list efficiently using flat extraction."""
        validated = require_valid_url(url, expected_kind="playlist")
        opts = self.engine._base_ydl_options()
        opts["extract_flat"] = "in_playlist"
        opts["ignoreerrors"] = True

        try:
            with self.engine._ydl_factory(opts) as ydl:
                info = ydl.extract_info(validated.normalized_url, download=False)
        except Exception as exc:
            raise map_exception(exc) from exc

        if not info or not isinstance(info, dict):
            raise EmptyPlaylistError(
                "Could not load playlist information. The playlist may be private or deleted."
            )

        raw_entries = info.get("entries")
        if raw_entries is None:
            raise EmptyPlaylistError("This playlist contains no videos or is inaccessible.")

        entries_list = list(raw_entries)
        if not entries_list:
            raise EmptyPlaylistError("This playlist is empty.")

        items: list[PlaylistVideoItem] = []
        fallback_thumb = ""

        for idx, entry in enumerate(entries_list, start=1):
            if entry is None:
                items.append(
                    PlaylistVideoItem(
                        index=idx,
                        video_id="",
                        title=f"Unavailable Video #{idx}",
                        url="",
                        duration_seconds=None,
                        duration_text="--:--",
                        is_available=False,
                        unavailable_reason="Video removed or unavailable",
                    )
                )
                continue

            reason = _detect_unavailable_reason(entry)
            video_id = str(entry.get("id") or "")
            raw_item_url = str(entry.get("url") or "")
            if video_id and not raw_item_url.startswith("http"):
                item_url = f"https://www.youtube.com/watch?v={video_id}"
            elif raw_item_url.startswith("http"):
                item_url = raw_item_url
            else:
                item_url = f"https://www.youtube.com/watch?v={video_id}" if video_id else ""

            duration_raw = entry.get("duration")
            duration_int = int(duration_raw) if duration_raw is not None else None
            thumbs = entry.get("thumbnails") or []
            thumb_url = str(entry.get("thumbnail") or (thumbs[-1].get("url") if thumbs else "") or "")
            if not thumb_url and video_id and not reason:
                thumb_url = f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
            if not fallback_thumb and thumb_url:
                fallback_thumb = thumb_url

            items.append(
                PlaylistVideoItem(
                    index=idx,
                    video_id=video_id,
                    title=str(entry.get("title") or f"Video {idx}"),
                    url=item_url,
                    duration_seconds=duration_int,
                    duration_text=format_duration(duration_int),
                    thumbnail_url=thumb_url,
                    channel=str(entry.get("uploader") or entry.get("channel") or ""),
                    is_available=not bool(reason),
                    unavailable_reason=reason,
                )
            )

        pl_thumbs = info.get("thumbnails") or []
        pl_thumb = str(
            info.get("thumbnail") or (pl_thumbs[-1].get("url") if pl_thumbs else "") or fallback_thumb
        )

        return PlaylistMetadata(
            playlist_id=str(info.get("id") or validated.playlist_id or ""),
            title=str(info.get("title") or "YouTube Playlist"),
            url=validated.normalized_url,
            channel=str(info.get("uploader") or info.get("channel") or "YouTube"),
            thumbnail_url=pl_thumb,
            items=items,
        )

    def download_playlist_items(
        self,
        playlist: PlaylistMetadata,
        selected_items: list[PlaylistVideoItem],
        output_dir: Path,
        quality: str = "best",
        output_format: str = "mp4",
        progress_callback: Optional[ProgressCallback] = None,
        item_result_callback: Optional[Callable[[PlaylistVideoItem, Optional[DownloadResult], Optional[str]], None]] = None,
        cancel_event: Optional[threading.Event] = None,
        task_id: str = "playlist",
    ) -> PlaylistDownloadReport:
        """Download selected items from a playlist into a safe playlist subfolder."""
        if not selected_items:
            raise EmptyPlaylistError("No videos selected for download.")

        base_dir = output_dir.expanduser().resolve()
        safe_pl_folder = sanitize_filename(playlist.title)
        playlist_dir = ensure_safe_subpath(base_dir, base_dir / safe_pl_folder)
        playlist_dir.mkdir(parents=True, exist_ok=True)

        report = PlaylistDownloadReport(
            playlist_title=playlist.title,
            playlist_dir=playlist_dir,
        )
        cancel_flag = cancel_event or threading.Event()
        total = len(selected_items)

        for pos, item in enumerate(selected_items, start=1):
            if cancel_flag.is_set():
                report.cancelled = True
                break

            if not item.is_available or not item.url:
                reason = item.unavailable_reason or "Video unavailable"
                report.skipped_unavailable.append(item)
                report.failed.append((item, reason))
                logger.warning("Skipping unavailable playlist item #%s (%s): %s", item.index, item.title, reason)
                if item_result_callback:
                    item_result_callback(item, None, reason)
                continue

            safe_title = sanitize_filename(item.title)
            # Matches %(playlist_title)s/%(playlist_index)s - %(title)s.%(ext)s safely
            item_template = f"{item.index:03d} - {safe_title}.%(ext)s"

            def _wrapped_progress(state: ProgressState, idx_pos: int = pos, title: str = item.title) -> None:
                if progress_callback is None:
                    return
                overall_pct = ((idx_pos - 1) + (state.percent / 100.0)) / total * 100.0
                progress_callback(
                    ProgressState(
                        task_id=task_id,
                        status=state.status,
                        percent=min(100.0, max(0.0, overall_pct)),
                        speed_bytes_per_sec=state.speed_bytes_per_sec,
                        eta_seconds=state.eta_seconds,
                        downloaded_bytes=state.downloaded_bytes,
                        total_bytes=state.total_bytes,
                        filename=state.filename,
                        message=f"[{idx_pos}/{total}] {title} — {state.message}",
                    )
                )

            try:
                result = self.engine.download_video(
                    url=item.url,
                    output_dir=playlist_dir,
                    quality=quality,
                    output_format=output_format,
                    filename_template=item_template,
                    progress_callback=_wrapped_progress,
                    cancel_event=cancel_flag,
                    task_id=f"{task_id}:{item.index}",
                )
                report.completed.append(result)
                if item_result_callback:
                    item_result_callback(item, result, None)
            except DownloadCancelledError:
                report.cancelled = True
                break
            except (VideoUnavailableError, YTDownloaderError) as exc:
                logger.error("Playlist item #%s failed: %s", item.index, exc.technical_detail)
                report.failed.append((item, exc.user_message))
                if item_result_callback:
                    item_result_callback(item, None, exc.user_message)
            except Exception as exc:
                mapped = map_exception(exc)
                logger.error("Unexpected playlist item #%s failure: %s", item.index, mapped.technical_detail)
                report.failed.append((item, mapped.user_message))
                if item_result_callback:
                    item_result_callback(item, None, mapped.user_message)

        return report
