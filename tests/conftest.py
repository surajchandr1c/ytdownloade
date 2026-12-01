"""Shared test fixtures and mock yt-dlp helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

import pytest


class FakeYoutubeDL:
    """Configurable mock replacement for yt_dlp.YoutubeDL."""

    def __init__(
        self,
        opts: dict[str, Any],
        info_map: dict[str, dict[str, Any]],
        create_file_on_download: bool = True,
        raise_on_extract: Optional[Exception] = None,
        simulate_chunks: int = 3,
        chunk_delay_sec: float = 0.0,
    ) -> None:
        self.opts = opts
        self.info_map = info_map
        self.create_file_on_download = create_file_on_download
        self.raise_on_extract = raise_on_extract
        self.simulate_chunks = simulate_chunks
        self.chunk_delay_sec = chunk_delay_sec

    def __enter__(self) -> "FakeYoutubeDL":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False

    def prepare_filename(self, info: dict[str, Any]) -> str:
        outtmpl = str(self.opts.get("outtmpl") or "%(title)s.%(ext)s")
        title = str(info.get("title") or "video")
        ext = str(info.get("ext") or "mp4")
        return outtmpl.replace("%(title)s", title).replace("%(ext)s", ext)

    def extract_info(self, url: str, download: bool = False) -> dict[str, Any]:
        if self.raise_on_extract is not None:
            raise self.raise_on_extract

        info = dict(self.info_map.get(url) or next(iter(self.info_map.values())))
        if not download:
            return info

        filepath = Path(self.prepare_filename(info))
        filepath.parent.mkdir(parents=True, exist_ok=True)
        part_path = Path(f"{filepath}.part")

        hooks: list[Callable[[dict[str, Any]], None]] = self.opts.get("progress_hooks") or []
        pp_hooks: list[Callable[[dict[str, Any]], None]] = self.opts.get("postprocessor_hooks") or []

        total = 1000
        existing_bytes = part_path.stat().st_size if (self.opts.get("continuedl") and part_path.exists()) else 0
        start_step = 1
        if existing_bytes > 0 and existing_bytes < total:
            start_step = max(1, int((existing_bytes / total) * self.simulate_chunks) + 1)

        for step in range(start_step, self.simulate_chunks + 1):
            if self.chunk_delay_sec > 0:
                import time

                time.sleep(self.chunk_delay_sec)
            downloaded = int(total * (step / self.simulate_chunks))
            if self.create_file_on_download:
                part_path.write_bytes(b"x" * downloaded)
            for hook in hooks:
                hook(
                    {
                        "status": "downloading",
                        "downloaded_bytes": downloaded,
                        "total_bytes": total,
                        "speed": 500_000.0,
                        "eta": max(0, self.simulate_chunks - step),
                        "filename": str(filepath),
                        "tmpfilename": str(part_path),
                    }
                )

        if self.create_file_on_download:
            postprocessors = self.opts.get("postprocessors") or []
            if postprocessors and postprocessors[0].get("key") == "FFmpegExtractAudio":
                codec = postprocessors[0].get("preferredcodec", "mp3")
                final_path = filepath.with_suffix(f".{codec}")
            elif self.opts.get("merge_output_format"):
                final_path = filepath.with_suffix(f".{self.opts['merge_output_format']}")
            else:
                final_path = filepath
            if part_path.exists():
                part_path.replace(final_path)
            else:
                final_path.write_bytes(b"fake-media-bytes")
            info["requested_downloads"] = [{"filepath": str(final_path)}]
        else:
            final_path = filepath

        for hook in hooks:
            hook(
                {
                    "status": "finished",
                    "downloaded_bytes": total,
                    "total_bytes": total,
                    "filename": str(final_path),
                }
            )

        for pp_hook in pp_hooks:
            pp_hook(
                {
                    "status": "started",
                    "postprocessor": "Merger",
                    "info_dict": {"filepath": str(final_path)},
                }
            )
            pp_hook(
                {
                    "status": "finished",
                    "postprocessor": "Merger",
                    "info_dict": {"filepath": str(final_path)},
                }
            )

        return info


@pytest.fixture
def sample_video_info() -> dict[str, Any]:
    return {
        "id": "dQw4w9WgXcQ",
        "title": "Sample Tech Lecture: Python Architecture",
        "uploader": "CS Channel",
        "duration": 185,
        "thumbnail": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
        "view_count": 12345,
        "ext": "mp4",
        "formats": [
            {
                "format_id": "18",
                "ext": "mp4",
                "height": 360,
                "width": 640,
                "fps": 30,
                "vcodec": "avc1",
                "acodec": "mp4a",
                "filesize": 15_000_000,
            },
            {
                "format_id": "136",
                "ext": "mp4",
                "height": 720,
                "width": 1280,
                "fps": 30,
                "vcodec": "avc1",
                "acodec": "none",
                "filesize": 40_000_000,
            },
            {
                "format_id": "140",
                "ext": "m4a",
                "height": 0,
                "width": 0,
                "vcodec": "none",
                "acodec": "mp4a",
                "filesize": 3_000_000,
            },
        ],
    }
