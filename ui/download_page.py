"""Individual YouTube Video Downloader page."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.downloader import DownloaderEngine, VideoMetadata
from app.error_handler import YTDownloaderError, map_exception
from app.manager import DownloadManager, DownloadTaskRecord
from app.validators import validate_youtube_url
from ui.components.layouts import FlowLayout
from ui.components.thumbnail_loader import ThumbnailLoader
from ui.theme import build_scrollable_page, load_svg_icon


class _MetadataSignals(QObject):
    success = Signal(object)  # VideoMetadata
    error = Signal(str)


class _FetchVideoRunnable(QRunnable):
    def __init__(self, engine: DownloaderEngine, url: str) -> None:
        super().__init__()
        self.engine = engine
        self.url = url
        self.signals = _MetadataSignals()

    def run(self) -> None:
        try:
            meta = self.engine.fetch_video_metadata(self.url)
            self.signals.success.emit(meta)
        except YTDownloaderError as exc:
            self.signals.error.emit(exc.user_message)
        except Exception as exc:
            self.signals.error.emit(map_exception(exc).user_message)


class VideoDownloadPage(QWidget):
    """Dedicated single-video metadata inspection and download page."""

    navigate_history_requested = Signal()

    def __init__(self, manager: DownloadManager, thumb_loader: ThumbnailLoader) -> None:
        super().__init__()
        self.manager = manager
        self.thumb_loader = thumb_loader
        self._pool = QThreadPool(self)
        self._current_meta: Optional[VideoMetadata] = None
        self._active_task_id: Optional[str] = None
        self._output_dir: Path = manager.settings.download_directory

        self._build_ui()
        self.thumb_loader.thumbnail_ready.connect(self._on_thumbnail_ready)
        self.manager.task_updated.connect(self._on_task_update)
        self.manager.task_completed.connect(self._on_task_update)
        self.manager.task_failed.connect(self._on_task_update)
        self.manager.task_cancelled.connect(self._on_task_update)

    def _build_ui(self) -> None:
        layout = build_scrollable_page(self, margins=(28, 24, 28, 28), spacing=18)

        title = QLabel("Video Downloader")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Paste a YouTube video link to inspect verified qualities and download.")
        subtitle.setObjectName("PageSubtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # URL input card
        url_card = QFrame()
        url_card.setObjectName("Card")
        url_layout = QVBoxLayout(url_card)
        url_layout.setContentsMargins(16, 16, 16, 16)
        url_layout.setSpacing(10)

        url_row = QHBoxLayout()
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("https://www.youtube.com/watch?v=... or https://youtu.be/...")
        self.url_input.returnPressed.connect(self._on_fetch_clicked)

        paste_btn = QPushButton("Paste")
        paste_btn.clicked.connect(self._on_paste_clicked)

        self.fetch_btn = QPushButton("Fetch Info")
        self.fetch_btn.setObjectName("PrimaryButton")
        self.fetch_btn.setIcon(load_svg_icon("search", "#FFFFFF", 16))
        self.fetch_btn.clicked.connect(self._on_fetch_clicked)

        url_row.addWidget(self.url_input, stretch=1)
        url_row.addWidget(paste_btn)
        url_row.addWidget(self.fetch_btn)
        url_layout.addLayout(url_row)

        self.error_banner = QFrame()
        self.error_banner.setObjectName("ErrorBanner")
        err_layout = QHBoxLayout(self.error_banner)
        err_layout.setContentsMargins(12, 8, 12, 8)
        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        err_layout.addWidget(self.error_label)
        self.error_banner.hide()
        url_layout.addWidget(self.error_banner)

        layout.addWidget(url_card)

        # Video Metadata Card
        self.meta_card = QFrame()
        self.meta_card.setObjectName("Card")
        meta_layout = QHBoxLayout(self.meta_card)
        meta_layout.setContentsMargins(18, 18, 18, 18)
        meta_layout.setSpacing(18)

        self.thumb_label = QLabel("No Preview")
        self.thumb_label.setFixedSize(260, 146)
        self.thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_label.setStyleSheet(
            "background-color: #0E1420; border: 1px solid #26324A; border-radius: 8px; color: #64748B;"
        )

        details_col = QVBoxLayout()
        details_col.setSpacing(8)
        self.video_title_lbl = QLabel("Video Title")
        self.video_title_lbl.setWordWrap(True)
        self.video_title_lbl.setStyleSheet("font-size: 16px; font-weight: 700;")

        self.video_meta_lbl = QLabel("")
        self.video_meta_lbl.setStyleSheet("color: #94A3B8; font-size: 13px;")

        self.formats_summary_lbl = QLabel("")
        self.formats_summary_lbl.setWordWrap(True)
        self.formats_summary_lbl.setStyleSheet("color: #38BDF8; font-size: 12px;")

        details_col.addWidget(self.video_title_lbl)
        details_col.addWidget(self.video_meta_lbl)
        details_col.addWidget(self.formats_summary_lbl)
        details_col.addStretch()

        meta_layout.addWidget(self.thumb_label)
        meta_layout.addLayout(details_col, stretch=1)
        self.meta_card.hide()
        layout.addWidget(self.meta_card)

        # Options Card
        self.options_card = QFrame()
        self.options_card.setObjectName("Card")
        opt_layout = QVBoxLayout(self.options_card)
        opt_layout.setContentsMargins(18, 18, 18, 18)
        opt_layout.setSpacing(14)

        selectors_row = QHBoxLayout()
        selectors_row.setSpacing(14)

        q_col = QVBoxLayout()
        q_col.addWidget(QLabel("Video Quality (Verified Available)"))
        self.quality_combo = QComboBox()
        q_col.addWidget(self.quality_combo)

        f_col = QVBoxLayout()
        f_col.addWidget(QLabel("Output Format"))
        self.format_combo = QComboBox()
        f_col.addWidget(self.format_combo)

        selectors_row.addLayout(q_col, stretch=1)
        selectors_row.addLayout(f_col, stretch=1)
        opt_layout.addLayout(selectors_row)

        dir_row = QHBoxLayout()
        self.dir_input = QLineEdit(str(self._output_dir))
        self.dir_input.setReadOnly(True)
        browse_btn = QPushButton("Browse Folder")
        browse_btn.setIcon(load_svg_icon("folder", "#E2E8F0", 15))
        browse_btn.clicked.connect(self._on_browse_dir)
        dir_row.addWidget(QLabel("Save To:"))
        dir_row.addWidget(self.dir_input, stretch=1)
        dir_row.addWidget(browse_btn)
        opt_layout.addLayout(dir_row)

        action_row = FlowLayout(margin=0, h_spacing=10, v_spacing=8)
        self.download_status_lbl = QLabel("")
        self.download_status_lbl.setWordWrap(True)
        self.download_status_lbl.setStyleSheet("color: #94A3B8;")
        self.download_btn = QPushButton("Start Download")
        self.download_btn.setObjectName("PrimaryButton")
        self.download_btn.setIcon(load_svg_icon("download", "#FFFFFF", 16))
        self.download_btn.clicked.connect(self._on_start_download)

        view_queue_btn = QPushButton("Open Download Queue")
        view_queue_btn.clicked.connect(self.navigate_history_requested.emit)

        action_row.addWidget(self.download_btn)
        action_row.addWidget(view_queue_btn)
        opt_layout.addLayout(action_row)
        opt_layout.addWidget(self.download_status_lbl)

        self.options_card.hide()
        layout.addWidget(self.options_card)
        layout.addStretch()

    def sync_defaults(self) -> None:
        self._output_dir = self.manager.settings.download_directory
        self.dir_input.setText(str(self._output_dir))

    def _show_error(self, msg: str) -> None:
        self.error_label.setText(msg)
        self.error_banner.show()

    def _clear_error(self) -> None:
        self.error_banner.hide()
        self.error_label.clear()

    def _on_paste_clicked(self) -> None:
        text = QApplication.clipboard().text().strip()
        if text:
            self.url_input.setText(text)

    def _on_fetch_clicked(self) -> None:
        url = self.url_input.text().strip()
        validation = validate_youtube_url(url, expected_kind="video")
        if not validation.is_valid:
            self._show_error(validation.error_message)
            return

        self._clear_error()
        self.fetch_btn.setEnabled(False)
        self.fetch_btn.setText("Fetching...")
        self.download_status_lbl.setText("")

        worker = _FetchVideoRunnable(self.manager.engine, url)
        worker.signals.success.connect(self._on_metadata_loaded)
        worker.signals.error.connect(self._on_metadata_error)
        self._pool.start(worker)

    def _on_metadata_loaded(self, meta: VideoMetadata) -> None:
        self.fetch_btn.setEnabled(True)
        self.fetch_btn.setText("Fetch Info")
        self._current_meta = meta

        self.video_title_lbl.setText(meta.title)
        views = f"  •  {meta.view_count:,} views" if meta.view_count else ""
        self.video_meta_lbl.setText(f"{meta.channel}  •  Duration: {meta.duration_text}{views}")
        self.formats_summary_lbl.setText(
            "Available qualities: " + ", ".join(meta.available_qualities)
        )

        self.quality_combo.clear()
        self.quality_combo.addItems(meta.available_qualities)
        default_q = self.manager.settings.default_video_quality
        if default_q != "best" and default_q in meta.available_qualities:
            self.quality_combo.setCurrentText(default_q)

        self.format_combo.clear()
        self.format_combo.addItems(meta.available_output_formats)
        if self.manager.settings.default_video_format in meta.available_output_formats:
            self.format_combo.setCurrentText(self.manager.settings.default_video_format)

        self.thumb_label.setText("Loading thumbnail...")
        self.thumb_label.setPixmap(QPixmap())
        if meta.thumbnail_url:
            cached = self.thumb_loader.request(meta.thumbnail_url)
            if cached is not None:
                self._set_thumbnail_pixmap(cached)

        self.meta_card.show()
        self.options_card.show()

    def _on_metadata_error(self, message: str) -> None:
        self.fetch_btn.setEnabled(True)
        self.fetch_btn.setText("Fetch Info")
        self._show_error(message)

    def _on_thumbnail_ready(self, url: str, pixmap: QPixmap) -> None:
        if self._current_meta and self._current_meta.thumbnail_url == url:
            self._set_thumbnail_pixmap(pixmap)

    def _set_thumbnail_pixmap(self, pixmap: QPixmap) -> None:
        scaled = pixmap.scaled(
            self.thumb_label.size(),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.thumb_label.setPixmap(scaled)

    def _on_browse_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Select Download Directory",
            str(self._output_dir),
        )
        if chosen:
            self._output_dir = Path(chosen)
            self.dir_input.setText(str(self._output_dir))

    def _on_start_download(self) -> None:
        if not self._current_meta:
            self._show_error("Please fetch video info before starting a download.")
            return

        quality = self.quality_combo.currentText()
        out_fmt = self.format_combo.currentText()
        self._active_task_id = self.manager.enqueue_video(
            url=self._current_meta.url,
            title=self._current_meta.title,
            output_dir=self._output_dir,
            quality=quality,
            output_format=out_fmt,
            metadata=self._current_meta,
            duration_text=self._current_meta.duration_text,
            thumbnail_url=self._current_meta.thumbnail_url,
            video_id=self._current_meta.video_id,
        )
        self.download_status_lbl.setText("Queued for download...")

    def _on_task_update(self, record: DownloadTaskRecord) -> None:
        if record.task_id != self._active_task_id:
            return
        if record.status in {"downloading", "converting", "fetching"}:
            self.download_status_lbl.setText(
                f"{record.percent:.1f}% • {record.speed_text} • ETA {record.eta_text}"
            )
        elif record.status == "paused":
            self.download_status_lbl.setText(f"Paused at {record.percent:.1f}%")
        elif record.status == "completed":
            self.download_status_lbl.setText(f"Completed: {record.filepath}")
        elif record.status in {"failed", "cancelled"}:
            self.download_status_lbl.setText(record.error_message or record.message)
