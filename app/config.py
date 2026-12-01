"""Application configuration, Pydantic settings validation, and logging setup."""

from __future__ import annotations

import json
import logging
import shutil
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.validators import validate_output_template


def get_app_root() -> Path:
    """Return the root directory for application resources and writable data."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_resource_root() -> Path:
    """Return the directory containing bundled static assets."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS")).resolve()
    return Path(__file__).resolve().parent.parent


APP_ROOT = get_app_root()
RESOURCE_ROOT = get_resource_root()
DEFAULT_DOWNLOADS_DIR = APP_ROOT / "downloads"
DEFAULT_DB_PATH = APP_ROOT / "yt_downloader.db"
DEFAULT_CONFIG_PATH = APP_ROOT / "config.json"
DEFAULT_LOG_DIR = APP_ROOT / "logs"

PLAYLIST_OUTPUT_TEMPLATE = "%(playlist_title)s/%(playlist_index)s - %(title)s.%(ext)s"


class FeaturedPlaylistConfig(BaseModel):
    """Configuration schema for a preloaded featured playlist."""

    title: str
    url: str
    description: str = ""
    category: str = "Featured"


DEFAULT_FEATURED_PLAYLISTS: list[FeaturedPlaylistConfig] = [
    FeaturedPlaylistConfig(
        title="DSA Learning Playlist",
        url="https://youtube.com/playlist?list=PLDzeHZWIZsTryvtXdMr6rPh4IDexB5NIA",
        description="Structured Data Structures & Algorithms learning series. Preview videos and choose individual lectures or the complete playlist.",
        category="Computer Science",
    )
]


class AppSettings(BaseModel):
    """Validated user settings for YT Downloader Pro."""

    download_directory: Path = Field(default_factory=lambda: DEFAULT_DOWNLOADS_DIR)
    default_video_quality: Literal["best", "360p", "480p", "720p", "1080p", "1440p", "2160p"] = "best"
    default_video_format: Literal["mp4", "mkv", "webm"] = "mp4"
    default_audio_format: Literal["mp3", "m4a", "wav"] = "mp3"
    default_audio_quality: Literal["best", "320", "192", "128"] = "192"
    max_concurrent_downloads: int = Field(default=2, ge=1, le=5)
    theme: Literal["dark", "midnight"] = "dark"
    filename_template: str = "%(title)s.%(ext)s"
    notifications_enabled: bool = True
    ffmpeg_path: Optional[str] = None

    @field_validator("download_directory", mode="before")
    @classmethod
    def _validate_download_dir(cls, value: str | Path) -> Path:
        if value is None or str(value).strip() == "":
            raise ValueError("Download directory cannot be empty.")
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = (APP_ROOT / path).resolve()
        return path

    @field_validator("filename_template")
    @classmethod
    def _validate_filename_template(cls, value: str) -> str:
        return validate_output_template(value)

    @field_validator("ffmpeg_path")
    @classmethod
    def _validate_ffmpeg_path(cls, value: Optional[str]) -> Optional[str]:
        if value is None or not value.strip():
            return None
        candidate = Path(value.strip()).expanduser()
        if not candidate.exists():
            raise ValueError(f"Configured FFmpeg path does not exist: {candidate}")
        return str(candidate)

    def ensure_download_directory(self) -> Path:
        """Create the configured download directory if it does not yet exist."""
        self.download_directory.mkdir(parents=True, exist_ok=True)
        return self.download_directory


def resolve_ffmpeg_executable(configured_path: Optional[str] = None) -> Optional[str]:
    """Locate a usable ffmpeg executable from config, PATH, or local bin folders."""
    if configured_path:
        path = Path(configured_path)
        if path.is_file():
            return str(path)
        if path.is_dir():
            exe = path / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
            if exe.is_file():
                return str(exe)

    which_ffmpeg = shutil.which("ffmpeg")
    if which_ffmpeg:
        return which_ffmpeg

    local_candidates = [
        APP_ROOT / "bin" / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"),
        APP_ROOT / "ffmpeg.exe",
        APP_ROOT / "ffmpeg",
    ]
    for candidate in local_candidates:
        if candidate.is_file():
            return str(candidate)

    return None


def load_settings(config_path: Path = DEFAULT_CONFIG_PATH) -> AppSettings:
    """Load validated settings from JSON config if present, else defaults."""
    if not config_path.exists():
        settings = AppSettings()
        settings.ensure_download_directory()
        return settings

    data = json.loads(config_path.read_text(encoding="utf-8"))
    settings = AppSettings.model_validate(data)
    settings.ensure_download_directory()
    return settings


def save_settings(settings: AppSettings, config_path: Path = DEFAULT_CONFIG_PATH) -> Path:
    """Persist validated settings to JSON config."""
    settings.ensure_download_directory()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    payload = settings.model_dump(mode="json")
    config_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return config_path


def load_featured_playlists(config_path: Path = DEFAULT_CONFIG_PATH) -> list[FeaturedPlaylistConfig]:
    """Load featured playlists from config file or return built-in defaults."""
    if config_path.exists():
        try:
            raw = json.loads(config_path.read_text(encoding="utf-8"))
            items = raw.get("featured_playlists")
            if isinstance(items, list) and items:
                return [FeaturedPlaylistConfig.model_validate(item) for item in items]
        except Exception:
            logging.getLogger(__name__).warning(
                "Failed to parse featured_playlists from %s; using defaults.",
                config_path,
                exc_info=True,
            )
    return list(DEFAULT_FEATURED_PLAYLISTS)


def setup_logging(log_dir: Path = DEFAULT_LOG_DIR, level: int = logging.INFO) -> Path:
    """Configure application-wide rotating file and console logging."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "yt_downloader.log"

    root_logger = logging.getLogger()
    if root_logger.handlers:
        return log_file

    root_logger.setLevel(level)
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(level)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    console_handler.setLevel(logging.WARNING)

    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)
    return log_file
