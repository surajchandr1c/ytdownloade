"""Asynchronous thumbnail loader with in-memory QPixmap caching."""

from __future__ import annotations

import logging
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtGui import QPixmap

logger = logging.getLogger(__name__)


class _ThumbSignals(QObject):
    loaded = Signal(str, bytes)


class _ThumbFetchRunnable(QRunnable):
    def __init__(self, url: str) -> None:
        super().__init__()
        self.url = url
        self.signals = _ThumbSignals()

    def run(self) -> None:
        parsed = urlparse(self.url)
        if parsed.scheme not in {"http", "https"}:
            return
        try:
            req = Request(self.url, headers={"User-Agent": "YT-Downloader-Pro/1.0"})
            with urlopen(req, timeout=8) as resp:
                data = resp.read(2 * 1024 * 1024)
            if data:
                self.signals.loaded.emit(self.url, data)
        except Exception:
            logger.debug("Thumbnail fetch failed for %s", self.url, exc_info=True)


class ThumbnailLoader(QObject):
    """Fetches remote YouTube thumbnails off the GUI thread and caches QPixmaps."""

    thumbnail_ready = Signal(str, QPixmap)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._cache: dict[str, QPixmap] = {}
        self._in_flight: set[str] = set()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(3)

    def request(self, url: str) -> QPixmap | None:
        """Return cached QPixmap immediately if available, else fetch asynchronously."""
        if not url:
            return None
        if url in self._cache:
            return self._cache[url]
        if url in self._in_flight:
            return None

        self._in_flight.add(url)
        worker = _ThumbFetchRunnable(url)
        worker.signals.loaded.connect(self._on_bytes_loaded)
        self._pool.start(worker)
        return None

    def _on_bytes_loaded(self, url: str, raw_bytes: bytes) -> None:
        self._in_flight.discard(url)
        pixmap = QPixmap()
        if pixmap.loadFromData(raw_bytes):
            if len(self._cache) > 100:
                self._cache.clear()
            self._cache[url] = pixmap
            self.thumbnail_ready.emit(url, pixmap)
