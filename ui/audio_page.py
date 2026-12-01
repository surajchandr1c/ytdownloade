"""Audio extraction and conversion page (MP3, M4A, WAV)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QThreadPool, Signal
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

from app.downloader import VideoMetadata
from app.manager import DownloadManager, DownloadTaskRecord
from app.validators import validate_youtube_url
from ui.components.layouts import FlowLayout
from ui.components.thumbnail_loader import ThumbnailLoader
from ui.download_page import _FetchVideoRunnable
from ui.theme import build_scrollable_page, load_svg_icon


class AudioDownloadPage(QWidget):
    """Dedicated YouTube audio extraction and conversion interface."""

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
        self.refresh_ffmpeg_banner()
        self.thumb_loader.thumbnail_ready.connect(self._on_thumbnail_ready)
        self.manager.task_updated.connect(self._on_task_update)
        self.manager.task_completed.connect(self._on_task_update)
        self.manager.task_failed.connect(self._on_task_update)

    def _build_ui(self) -> None:
        layout = build_scrollable_page(self, margins=(28, 24, 28, 28), spacing=18)

        title = QLabel("Audio Downloader")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Extract YouTube audio into MP3, M4A, or lossless WAV using FFmpeg.")
        subtitle.setObjectName("PageSubtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # FFmpeg Alert Banner
        self.ffmpeg_banner = QFrame()
        self.ffmpeg_banner.setObjectName("AlertBanner")
        ff_l = QHBoxLayout(self.ffmpeg_banner)
        ff_l.setContentsMargins(14, 10, 14, 10)
        self.ffmpeg_msg = QLabel(
            "FFmpeg was not detected on your system. Audio conversion to MP3/M4A/WAV requires FFmpeg. "
            "Install FFmpeg (see README) or set its path in Settings."
        )
        self.ffmpeg_msg.setWordWrap(True)
        ff_l.addWidget(self.ffmpeg_msg)
        self.ffmpeg_banner.hide()
        layout.addWidget(self.ffmpeg_banner)

        # URL card
        url_card = QFrame()
        url_card.setObjectName("Card")
        url_col = QVBoxLayout(url_card)
        url_col.setContentsMargins(16, 16, 16, 16)
        url_col.setSpacing(10)

        url_row = QHBoxLayout()
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("https://www.youtube.com/watch?v=...")
        self.url_input.returnPressed.connect(self._on_fetch_clicked)

        paste_btn = QPushButton("Paste")
        paste_btn.clicked.connect(lambda: self.url_input.setText(QApplication.clipboard().text().strip()))

        self.fetch_btn = QPushButton("Preview Audio")
        self.fetch_btn.setObjectName("SecondaryButton")
        self.fetch_btn.setIcon(load_svg_icon("search", "#FFFFFF", 16))
        self.fetch_btn.clicked.connect(self._on_fetch_clicked)

        url_row.addWidget(self.url_input, stretch=1)
        url_row.addWidget(paste_btn)
        url_row.addWidget(self.fetch_btn)
        url_col.addLayout(url_row)

        self.error_banner = QFrame()
        self.error_banner.setObjectName("ErrorBanner")
        err_l = QHBoxLayout(self.error_banner)
        err_l.setContentsMargins(12, 8, 12, 8)
        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        err_l.addWidget(self.error_label)
        self.error_banner.hide()
        url_col.addWidget(self.error_banner)

        layout.addWidget(url_card)

        # Preview Card
        self.preview_card = QFrame()
        self.preview_card.setObjectName("Card")
        prev_row = QHBoxLayout(self.preview_card)
        prev_row.setContentsMargins(16, 16, 16, 16)
        prev_row.setSpacing(16)

        self.thumb_label = QLabel("Preview")
        self.thumb_label.setFixedSize(200, 112)
        self.thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_label.setStyleSheet(
            "background-color: #0E1420; border: 1px solid #26324A; border-radius: 8px; color: #64748B;"
        )

        prev_col = QVBoxLayout()
        self.track_title_lbl = QLabel("")
        self.track_title_lbl.setWordWrap(True)
        self.track_title_lbl.setStyleSheet("font-size: 16px; font-weight: 700;")
        self.track_meta_lbl = QLabel("")
        self.track_meta_lbl.setStyleSheet("color: #94A3B8;")
        prev_col.addWidget(self.track_title_lbl)
        prev_col.addWidget(self.track_meta_lbl)
        prev_col.addStretch()

        prev_row.addWidget(self.thumb_label)
        prev_row.addLayout(prev_col, stretch=1)
        self.preview_card.hide()
        layout.addWidget(self.preview_card)

        # Audio Conversion Options Card
        opt_card = QFrame()
        opt_card.setObjectName("Card")
        opt_col = QVBoxLayout(opt_card)
        opt_col.setContentsMargins(18, 18, 18, 18)
        opt_col.setSpacing(14)

        row = QHBoxLayout()
        row.setSpacing(14)

        fmt_col = QVBoxLayout()
        fmt_col.addWidget(QLabel("Audio Output Format"))
        self.format_combo = QComboBox()
        self.format_combo.addItems(["mp3", "m4a", "wav"])
        self.format_combo.setCurrentText(self.manager.settings.default_audio_format)
        self.format_combo.currentTextChanged.connect(self._on_format_changed)
        fmt_col.addWidget(self.format_combo)

        qual_col = QVBoxLayout()
        qual_col.addWidget(QLabel("Audio Quality / Bitrate"))
        self.quality_combo = QComboBox()
        self.quality_combo.addItems(["best", "320", "192", "128"])
        self.quality_combo.setCurrentText(self.manager.settings.default_audio_quality)
        qual_col.addWidget(self.quality_combo)

        row.addLayout(fmt_col, stretch=1)
        row.addLayout(qual_col, stretch=1)
        opt_col.addLayout(row)

        dir_col = QVBoxLayout()
        dir_col.setSpacing(6)
        dir_col.addWidget(QLabel("Save Into (creates /Audio subfolder):"))
        dir_row = QHBoxLayout()
        dir_row.setSpacing(10)
        self.dir_input = QLineEdit(str(self._output_dir))
        self.dir_input.setReadOnly(True)
        browse_btn = QPushButton("Browse Folder")
        browse_btn.setIcon(load_svg_icon("folder", "#E2E8F0", 15))
        browse_btn.clicked.connect(self._on_browse_dir)
        dir_row.addWidget(self.dir_input, stretch=1)
        dir_row.addWidget(browse_btn)
        dir_col.addLayout(dir_row)
        opt_col.addLayout(dir_col)

        action_row = FlowLayout(margin=0, h_spacing=10, v_spacing=8)
        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet("color: #94A3B8;")
        self.download_btn = QPushButton("Extract & Download Audio")
        self.download_btn.setObjectName("PrimaryButton")
        self.download_btn.setIcon(load_svg_icon("audio", "#FFFFFF", 16))
        self.download_btn.clicked.connect(self._on_download_clicked)

        queue_btn = QPushButton("Open Download Queue")
        queue_btn.clicked.connect(self.navigate_history_requested.emit)

        action_row.addWidget(self.download_btn)
        action_row.addWidget(queue_btn)
        opt_col.addLayout(action_row)
        opt_col.addWidget(self.status_lbl)

        layout.addWidget(opt_card)
        layout.addStretch()

    def sync_defaults(self) -> None:
        self._output_dir = self.manager.settings.download_directory
        self.dir_input.setText(str(self._output_dir))
        self.format_combo.setCurrentText(self.manager.settings.default_audio_format)
        self.quality_combo.setCurrentText(self.manager.settings.default_audio_quality)
        self.refresh_ffmpeg_banner()

    def refresh_ffmpeg_banner(self) -> None:
        ffmpeg_ok = self.manager.audio_downloader.is_ffmpeg_ready()
        self.ffmpeg_banner.setVisible(not ffmpeg_ok)

    def _on_format_changed(self, fmt: str) -> None:
        is_wav = fmt.lower() == "wav"
        self.quality_combo.setEnabled(not is_wav)

    def _on_fetch_clicked(self) -> None:
        url = self.url_input.text().strip()
        validation = validate_youtube_url(url, expected_kind="video")
        if not validation.is_valid:
            self.error_label.setText(validation.error_message)
            self.error_banner.show()
            return

        self.error_banner.hide()
        self.fetch_btn.setEnabled(False)
        self.fetch_btn.setText("Fetching...")

        worker = _FetchVideoRunnable(self.manager.engine, url)
        worker.signals.success.connect(self._on_meta_loaded)
        worker.signals.error.connect(self._on_meta_error)
        self._pool.start(worker)

    def _on_meta_loaded(self, meta: VideoMetadata) -> None:
        self.fetch_btn.setEnabled(True)
        self.fetch_btn.setText("Preview Audio")
        self._current_meta = meta
        self.track_title_lbl.setText(meta.title)
        self.track_meta_lbl.setText(f"{meta.channel}  •  Duration: {meta.duration_text}")

        self.thumb_label.setPixmap(QPixmap())
        if meta.thumbnail_url:
            cached = self.thumb_loader.request(meta.thumbnail_url)
            if cached is not None:
                self._set_thumb(cached)
        self.preview_card.show()

    def _on_meta_error(self, msg: str) -> None:
        self.fetch_btn.setEnabled(True)
        self.fetch_btn.setText("Preview Audio")
        self.error_label.setText(msg)
        self.error_banner.show()

    def _on_thumbnail_ready(self, url: str, pixmap: QPixmap) -> None:
        if self._current_meta and self._current_meta.thumbnail_url == url:
            self._set_thumb(pixmap)

    def _set_thumb(self, pixmap: QPixmap) -> None:
        scaled = pixmap.scaled(
            self.thumb_label.size(),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.thumb_label.setPixmap(scaled)

    def _on_browse_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Select Audio Output Folder",
            str(self._output_dir),
        )
        if chosen:
            self._output_dir = Path(chosen)
            self.dir_input.setText(str(self._output_dir))

    def _on_download_clicked(self) -> None:
        url = self.url_input.text().strip()
        validation = validate_youtube_url(url, expected_kind="video")
        if not validation.is_valid:
            self.error_label.setText(validation.error_message)
            self.error_banner.show()
            return

        if not self.manager.audio_downloader.is_ffmpeg_ready():
            self.error_label.setText(
                "FFmpeg is required for audio conversion. Install FFmpeg or configure its path in Settings."
            )
            self.error_banner.show()
            return

        self.error_banner.hide()
        title = self._current_meta.title if self._current_meta else validation.normalized_url
        self._active_task_id = self.manager.enqueue_audio(
            url=validation.normalized_url,
            title=title,
            output_dir=self._output_dir,
            audio_format=self.format_combo.currentText(),
            audio_quality=self.quality_combo.currentText(),
            duration_text=self._current_meta.duration_text if self._current_meta else "--:--",
            thumbnail_url=self._current_meta.thumbnail_url if self._current_meta else "",
            video_id=self._current_meta.video_id if self._current_meta else (validation.video_id or ""),
        )
        self.status_lbl.setText("Audio extraction queued...")

    def _on_task_update(self, record: DownloadTaskRecord) -> None:
        if record.task_id != self._active_task_id:
            return
        self.status_lbl.setText(f"{record.status.capitalize()}: {record.message}")
