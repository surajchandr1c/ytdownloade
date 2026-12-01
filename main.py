"""Entry point for YT Downloader Pro desktop application."""

from __future__ import annotations

import logging
import sys

from PySide6.QtWidgets import QApplication

from app import __app_name__, __version__
from app.config import load_settings, save_settings, setup_logging
from app.database import DatabaseManager
from app.downloader import DownloaderEngine
from app.manager import DownloadManager
from ui.main_window import MainWindow


def main() -> int:
    """Initialize logging, configuration, database, download manager, and GUI."""
    setup_logging()
    logger = logging.getLogger(__name__)
    logger.info("Starting %s v%s", __app_name__, __version__)

    db = DatabaseManager()
    settings = db.load_settings() or load_settings()
    settings.ensure_download_directory()
    save_settings(settings)
    db.save_settings(settings)

    app = QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    app.setApplicationVersion(__version__)

    engine = DownloaderEngine(ffmpeg_path=settings.ffmpeg_path)
    manager = DownloadManager(settings=settings, db=db, engine=engine)
    window = MainWindow(db=db, manager=manager)
    window.show()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
