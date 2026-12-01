"""Upgraded YouTube Playlist & Featured Playlist Browser with lazy loading and individual queuing."""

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

from app.error_handler import YTDownloaderError, map_exception
from app.manager import DownloadManager
from app.playlist import PlaylistMetadata, PlaylistService
from app.validators import validate_youtube_url
from ui.components.cards import PlaylistVideoRow
from ui.components.layouts import FlowLayout
from ui.components.thumbnail_loader import ThumbnailLoader
from ui.theme import build_scrollable_page, load_svg_icon

PLAYLIST_PAGE_BATCH_SIZE = 50


class _PlaylistSignals(QObject):
    success = Signal(object)  # PlaylistMetadata
    error = Signal(str)


class _FetchPlaylistRunnable(QRunnable):
    def __init__(self, service: PlaylistService, url: str) -> None:
        super().__init__()
        self.service = service
        self.url = url
        self.signals = _PlaylistSignals()

    def run(self) -> None:
        try:
            meta = self.service.fetch_playlist_metadata(self.url)
            self.signals.success.emit(meta)
        except YTDownloaderError as exc:
            self.signals.error.emit(exc.user_message)
        except Exception as exc:
            self.signals.error.emit(map_exception(exc).user_message)


class PlaylistPage(QWidget):
    """Playlist browser displaying all videos with thumbnails, lazy batching, and bulk queue actions."""

    navigate_history_requested = Signal()

    def __init__(self, manager: DownloadManager, thumb_loader: ThumbnailLoader) -> None:
        super().__init__()
        self.manager = manager
        self.thumb_loader = thumb_loader
        self._pool = QThreadPool(self)
        self._current_playlist: Optional[PlaylistMetadata] = None
        self._selected_indices: set[int] = set()
        self._rendered_count: int = 0
        self._row_widgets: dict[int, PlaylistVideoRow] = {}
        self._output_dir: Path = manager.settings.download_directory

        self._build_ui()
        self.thumb_loader.thumbnail_ready.connect(self._on_thumbnail_ready)

    def _build_ui(self) -> None:
        layout = build_scrollable_page(self, margins=(28, 24, 28, 28), spacing=18)
        self.main_scroll = self.findChild(QScrollArea)
        if self.main_scroll is not None:
            self.main_scroll.verticalScrollBar().valueChanged.connect(self._on_scroll_changed)

        title = QLabel("Playlist Downloader")
        title.setObjectName("PageTitle")
        subtitle = QLabel(
            "Browse all available playlist videos with thumbnails, select individually or all, and queue into Download Manager."
        )
        subtitle.setObjectName("PageSubtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # URL & Featured bar
        url_card = QFrame()
        url_card.setObjectName("Card")
        url_col = QVBoxLayout(url_card)
        url_col.setContentsMargins(18, 18, 18, 18)
        url_col.setSpacing(12)

        url_row = QHBoxLayout()
        url_row.setSpacing(10)
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("https://youtube.com/playlist?list=...")
        self.url_input.returnPressed.connect(self._on_fetch_clicked)

        paste_btn = QPushButton("Paste")
        paste_btn.clicked.connect(lambda: self.url_input.setText(QApplication.clipboard().text().strip()))

        self.fetch_btn = QPushButton("Load Playlist")
        self.fetch_btn.setObjectName("PrimaryButton")
        self.fetch_btn.setIcon(load_svg_icon("search", "#FFFFFF", 16))
        self.fetch_btn.clicked.connect(self._on_fetch_clicked)

        url_row.addWidget(self.url_input, stretch=1)
        url_row.addWidget(paste_btn)
        url_row.addWidget(self.fetch_btn)
        url_col.addLayout(url_row)

        # Featured quick buttons from config/database
        featured_row = FlowLayout(margin=0, h_spacing=8, v_spacing=8)
        featured_lbl = QLabel("Featured Playlists:")
        featured_lbl.setStyleSheet("color: #94A3B8; font-weight: 600; padding: 6px 0px;")
        featured_row.addWidget(featured_lbl)
        for pl in self.manager.playlist_service.get_featured_playlists():
            btn = QPushButton(pl.title)
            btn.setIcon(load_svg_icon("sparkles", "#FBBF24", 14))
            btn.clicked.connect(lambda _checked=False, u=pl.url: self.load_playlist_url(u))
            featured_row.addWidget(btn)
        url_col.addLayout(featured_row)

        self.error_banner = QFrame()
        self.error_banner.setObjectName("ErrorBanner")
        err_l = QHBoxLayout(self.error_banner)
        err_l.setContentsMargins(14, 10, 14, 10)
        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        err_l.addWidget(self.error_label)
        self.error_banner.hide()
        url_col.addWidget(self.error_banner)

        layout.addWidget(url_card)

        # Playlist summary card
        self.summary_card = QFrame()
        self.summary_card.setObjectName("Card")
        sum_row = QHBoxLayout(self.summary_card)
        sum_row.setContentsMargins(18, 18, 18, 18)
        sum_row.setSpacing(18)

        self.thumb_label = QLabel("No Thumbnail")
        self.thumb_label.setFixedSize(200, 112)
        self.thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_label.setStyleSheet(
            "background-color: #0E1420; border: 1px solid #26324A; border-radius: 8px; color: #64748B;"
        )

        sum_col = QVBoxLayout()
        sum_col.setSpacing(6)
        self.pl_title_lbl = QLabel("Playlist Title")
        self.pl_title_lbl.setWordWrap(True)
        self.pl_title_lbl.setStyleSheet("font-size: 16px; font-weight: 700;")
        self.pl_meta_lbl = QLabel("")
        self.pl_meta_lbl.setWordWrap(True)
        self.pl_meta_lbl.setStyleSheet("color: #94A3B8;")
        self.pl_counts_lbl = QLabel("Total videos: 0  •  Selected videos: 0")
        self.pl_counts_lbl.setWordWrap(True)
        self.pl_counts_lbl.setStyleSheet("color: #38BDF8; font-weight: 600;")
        self.pl_warning_lbl = QLabel("")
        self.pl_warning_lbl.setWordWrap(True)
        self.pl_warning_lbl.setStyleSheet("color: #FBBF24; font-weight: 600;")
        self.pl_warning_lbl.hide()

        sum_col.addWidget(self.pl_title_lbl)
        sum_col.addWidget(self.pl_meta_lbl)
        sum_col.addWidget(self.pl_counts_lbl)
        sum_col.addWidget(self.pl_warning_lbl)
        sum_col.addStretch()

        sum_row.addWidget(self.thumb_label)
        sum_row.addLayout(sum_col, stretch=1)
        self.summary_card.hide()
        layout.addWidget(self.summary_card)

        # Controls + Scrollable Video List
        self.content_card = QFrame()
        self.content_card.setObjectName("Card")
        content_col = QVBoxLayout(self.content_card)
        content_col.setContentsMargins(18, 18, 18, 18)
        content_col.setSpacing(14)

        toolbar = FlowLayout(margin=0, h_spacing=10, v_spacing=8)
        self.select_all_btn = QPushButton("Select All Videos")
        self.select_all_btn.clicked.connect(self.select_all_videos)
        self.deselect_all_btn = QPushButton("Deselect All Videos")
        self.deselect_all_btn.clicked.connect(self.deselect_all_videos)

        self.quality_combo = QComboBox()
        self.quality_combo.addItems(["Best available", "360p", "480p", "720p", "1080p", "1440p", "2160p"])
        self.format_combo = QComboBox()
        self.format_combo.addItems(["mp4", "mkv", "webm"])

        q_lbl = QLabel("Quality:")
        q_lbl.setStyleSheet("padding: 6px 2px;")
        f_lbl = QLabel("Format:")
        f_lbl.setStyleSheet("padding: 6px 2px;")

        toolbar.addWidget(self.select_all_btn)
        toolbar.addWidget(self.deselect_all_btn)
        toolbar.addWidget(q_lbl)
        toolbar.addWidget(self.quality_combo)
        toolbar.addWidget(f_lbl)
        toolbar.addWidget(self.format_combo)
        content_col.addLayout(toolbar)

        dir_row = QHBoxLayout()
        dir_row.setSpacing(10)
        self.dir_input = QLineEdit(str(self._output_dir))
        self.dir_input.setReadOnly(True)
        browse_btn = QPushButton("Browse Folder")
        browse_btn.setIcon(load_svg_icon("folder", "#E2E8F0", 15))
        browse_btn.clicked.connect(self._on_browse_dir)
        dir_row.addWidget(QLabel("Playlist Root Folder:"))
        dir_row.addWidget(self.dir_input, stretch=1)
        dir_row.addWidget(browse_btn)
        content_col.addLayout(dir_row)

        footer = FlowLayout(margin=0, h_spacing=10, v_spacing=8)
        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet("color: #94A3B8;")

        self.dl_selected_btn = QPushButton("Download Selected Videos (0)")
        self.dl_selected_btn.setObjectName("SecondaryButton")
        self.dl_selected_btn.clicked.connect(self._on_download_selected)

        self.dl_all_btn = QPushButton("Download Entire Playlist")
        self.dl_all_btn.setObjectName("PrimaryButton")
        self.dl_all_btn.setIcon(load_svg_icon("download", "#FFFFFF", 16))
        self.dl_all_btn.clicked.connect(self._on_download_complete)

        footer.addWidget(self.dl_selected_btn)
        footer.addWidget(self.dl_all_btn)
        content_col.addLayout(footer)
        content_col.addWidget(self.status_lbl)

        # Lazy-loaded video cards container
        self.items_layout = QVBoxLayout()
        self.items_layout.setSpacing(10)
        content_col.addLayout(self.items_layout)

        self.load_more_btn = QPushButton("Load More Videos")
        self.load_more_btn.clicked.connect(self._render_next_batch)
        self.load_more_btn.hide()
        content_col.addWidget(self.load_more_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        self.content_card.hide()
        layout.addWidget(self.content_card)
        layout.addStretch()

    def sync_defaults(self) -> None:
        self._output_dir = self.manager.settings.download_directory
        self.dir_input.setText(str(self._output_dir))

    def load_playlist_url(self, url: str) -> None:
        """Populate URL field and trigger metadata fetch."""
        self.url_input.setText(url)
        self._on_fetch_clicked()

    def _on_fetch_clicked(self) -> None:
        url = self.url_input.text().strip()
        validation = validate_youtube_url(url, expected_kind="playlist")
        if not validation.is_valid:
            self.error_label.setText(validation.error_message)
            self.error_banner.show()
            return

        self.error_banner.hide()
        self.fetch_btn.setEnabled(False)
        self.fetch_btn.setText("Loading...")
        self.status_lbl.setText("")

        worker = _FetchPlaylistRunnable(self.manager.playlist_service, url)
        worker.signals.success.connect(self._on_playlist_loaded)
        worker.signals.error.connect(self._on_playlist_error)
        self._pool.start(worker)

    def _on_playlist_error(self, message: str) -> None:
        self.fetch_btn.setEnabled(True)
        self.fetch_btn.setText("Load Playlist")
        self.error_label.setText(message)
        self.error_banner.show()

    def _clear_video_rows(self) -> None:
        while self.items_layout.count():
            item = self.items_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._row_widgets.clear()
        self._rendered_count = 0

    def _on_playlist_loaded(self, meta: PlaylistMetadata) -> None:
        self.fetch_btn.setEnabled(True)
        self.fetch_btn.setText("Load Playlist")
        self._current_playlist = meta
        self._selected_indices = {item.index for item in meta.items if item.is_available}

        self.pl_title_lbl.setText(f"Playlist: {meta.title}")
        self.pl_meta_lbl.setText(
            f"{meta.channel}  •  {meta.available_count} available of {meta.total_count} total video(s)"
        )
        if meta.unavailable_count > 0:
            self.pl_warning_lbl.setText(
                f"Notice: {meta.unavailable_count} video(s) are private, deleted, or restricted and cannot be downloaded."
            )
            self.pl_warning_lbl.show()
        else:
            self.pl_warning_lbl.hide()

        self.thumb_label.setText("Loading...")
        self.thumb_label.setPixmap(QPixmap())
        if meta.thumbnail_url:
            cached = self.thumb_loader.request(meta.thumbnail_url)
            if cached is not None:
                self._set_thumb(cached)

        self._clear_video_rows()
        self._render_next_batch()
        self._update_selected_count()

        self.summary_card.show()
        self.content_card.show()

    def _render_next_batch(self) -> None:
        if not self._current_playlist:
            return
        items = self._current_playlist.items
        end = min(len(items), self._rendered_count + PLAYLIST_PAGE_BATCH_SIZE)
        for idx in range(self._rendered_count, end):
            item = items[idx]
            row_widget = PlaylistVideoRow(
                item=item,
                selected=(item.index in self._selected_indices),
                thumb_loader=self.thumb_loader,
            )
            row_widget.toggled.connect(self._on_item_toggled)
            self.items_layout.addWidget(row_widget)
            self._row_widgets[item.index] = row_widget

        self._rendered_count = end
        remaining = len(items) - self._rendered_count
        if remaining > 0:
            next_chunk = min(PLAYLIST_PAGE_BATCH_SIZE, remaining)
            self.load_more_btn.setText(f"Load Next {next_chunk} Videos ({remaining} remaining)")
            self.load_more_btn.show()
        else:
            self.load_more_btn.hide()

    def _on_scroll_changed(self, value: int) -> None:
        bar = self.main_scroll.verticalScrollBar()
        if bar.maximum() > 0 and value >= bar.maximum() - 150:
            if self._current_playlist and self._rendered_count < len(self._current_playlist.items):
                self._render_next_batch()

    def _on_item_toggled(self, item_index: int, checked: bool) -> None:
        if checked:
            self._selected_indices.add(item_index)
        else:
            self._selected_indices.discard(item_index)
        self._update_selected_count()

    def select_all_videos(self) -> None:
        """Select all available videos across the entire playlist."""
        if not self._current_playlist:
            return
        self._selected_indices = {item.index for item in self._current_playlist.items if item.is_available}
        for idx, row_widget in self._row_widgets.items():
            row_widget.set_checked(idx in self._selected_indices)
        self._update_selected_count()

    def deselect_all_videos(self) -> None:
        """Deselect all videos across the entire playlist."""
        self._selected_indices.clear()
        for row_widget in self._row_widgets.values():
            row_widget.set_checked(False)
        self._update_selected_count()

    def _update_selected_count(self) -> None:
        total = self._current_playlist.total_count if self._current_playlist else 0
        avail = self._current_playlist.available_count if self._current_playlist else 0
        count = len(self._selected_indices)
        self.pl_counts_lbl.setText(
            f"Total videos: {total}  •  Available: {avail}  •  Selected videos: {count}"
        )
        self.dl_selected_btn.setText(f"Download Selected Videos ({count})")
        self.dl_selected_btn.setEnabled(count > 0)
        self.dl_all_btn.setEnabled(avail > 0)

    def _on_thumbnail_ready(self, url: str, pixmap: QPixmap) -> None:
        if self._current_playlist and self._current_playlist.thumbnail_url == url:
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
            "Select Playlist Root Folder",
            str(self._output_dir),
        )
        if chosen:
            self._output_dir = Path(chosen)
            self.dir_input.setText(str(self._output_dir))

    def _on_download_selected(self) -> None:
        if not self._current_playlist:
            return
        selected = [
            item
            for item in self._current_playlist.items
            if item.index in self._selected_indices and item.is_available
        ]
        if not selected:
            self.error_label.setText("Please select at least one available video to download.")
            self.error_banner.show()
            return
        self._enqueue(selected)

    def _on_download_complete(self) -> None:
        if not self._current_playlist:
            return
        available = [item for item in self._current_playlist.items if item.is_available]
        if not available:
            self.error_label.setText("No available videos in this playlist can be downloaded.")
            self.error_banner.show()
            return
        self._enqueue(available)

    def _enqueue(self, items: list) -> None:
        if not self._current_playlist:
            return
        self.error_banner.hide()
        summary = self.manager.enqueue_playlist(
            playlist=self._current_playlist,
            selected_items=items,
            output_dir=self._output_dir,
            quality=self.quality_combo.currentText(),
            output_format=self.format_combo.currentText(),
        )
        notes = [f"Queued {summary.queued_count} video(s) into Download Manager."]
        if summary.skipped_duplicates:
            notes.append(f"Skipped {len(summary.skipped_duplicates)} duplicate(s).")
        if summary.skipped_unavailable:
            notes.append(f"Skipped {len(summary.skipped_unavailable)} unavailable video(s).")
        self.status_lbl.setText(" ".join(notes))
        self.navigate_history_requested.emit()
