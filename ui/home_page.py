"""Home dashboard page with shortcuts, live stats, featured playlists, and recent history."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.config import resolve_ffmpeg_executable
from app.database import DatabaseManager
from app.manager import DownloadManager
from app.progress import format_bytes
from ui.components.cards import FeaturedPlaylistCard, ShortcutCard, StatCard
from ui.components.layouts import FlowLayout, ResponsiveCardGrid
from ui.theme import build_scrollable_page


class HomePage(QWidget):
    """Main dashboard page."""

    navigate_requested = Signal(str)
    open_featured_playlist_requested = Signal(str)

    def __init__(self, db: DatabaseManager, manager: DownloadManager) -> None:
        super().__init__()
        self.db = db
        self.manager = manager
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        layout = build_scrollable_page(self, margins=(28, 24, 28, 28), spacing=20)

        # Header
        header_row = FlowLayout(margin=0, h_spacing=14, v_spacing=8)
        title = QLabel("Welcome to YT Downloader Pro")
        title.setObjectName("PageTitle")
        title.setWordWrap(True)
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        subtitle = QLabel(
            "Download individual YouTube videos, curated playlists, and high-quality audio safely."
        )
        subtitle.setObjectName("PageSubtitle")
        subtitle.setWordWrap(True)
        subtitle.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        self.ffmpeg_badge = QLabel("Checking FFmpeg...")
        self.ffmpeg_badge.setObjectName("StatusWarning")
        self.ffmpeg_badge.setCursor(Qt.CursorShape.PointingHandCursor)

        header_row.addWidget(title)
        header_row.addWidget(self.ffmpeg_badge)
        layout.addLayout(header_row)
        layout.addWidget(subtitle)

        # Quick Shortcuts (Responsive Grid)
        shortcuts_title = QLabel("Quick Actions")
        shortcuts_title.setObjectName("SectionTitle")
        layout.addWidget(shortcuts_title)

        shortcuts_grid = ResponsiveCardGrid(min_card_width=220, spacing=14)

        video_card = ShortcutCard(
            "Video Downloader",
            "Fetch formats and download YouTube videos in 360p up to 4K when available.",
            "video",
            "#EF4444",
        )
        video_card.clicked.connect(lambda: self.navigate_requested.emit("video"))

        playlist_card = ShortcutCard(
            "Playlist Downloader",
            "Preview entire playlists, pick specific lectures, and keep folder order.",
            "playlist",
            "#6366F1",
        )
        playlist_card.clicked.connect(lambda: self.navigate_requested.emit("playlist"))

        audio_card = ShortcutCard(
            "Audio Downloader",
            "Extract audio tracks cleanly into MP3, M4A, or lossless WAV via FFmpeg.",
            "audio",
            "#10B981",
        )
        audio_card.clicked.connect(lambda: self.navigate_requested.emit("audio"))

        shortcuts_grid.add_card(video_card)
        shortcuts_grid.add_card(playlist_card)
        shortcuts_grid.add_card(audio_card)
        layout.addWidget(shortcuts_grid)

        # Live Stats (Responsive Grid)
        stats_title = QLabel("Overview")
        stats_title.setObjectName("SectionTitle")
        layout.addWidget(stats_title)

        stats_grid = ResponsiveCardGrid(min_card_width=180, spacing=14)
        self.active_stat = StatCard("Active Downloads", "0", "download", "#6366F1")
        self.completed_stat = StatCard("Completed Downloads", "0", "check", "#10B981")
        self.total_files_stat = StatCard("Total Downloaded Files", "0", "folder", "#38BDF8")
        self.failed_stat = StatCard("Failed Downloads", "0", "error", "#F43F5E")

        stats_grid.add_card(self.active_stat)
        stats_grid.add_card(self.completed_stat)
        stats_grid.add_card(self.total_files_stat)
        stats_grid.add_card(self.failed_stat)
        layout.addWidget(stats_grid)

        # Featured Playlists
        featured_title = QLabel("Featured Playlists")
        featured_title.setObjectName("SectionTitle")
        layout.addWidget(featured_title)

        self.featured_container = QVBoxLayout()
        self.featured_container.setSpacing(10)
        layout.addLayout(self.featured_container)
        self._populate_featured_playlists()

        # Recent Downloads
        recent_header = FlowLayout(margin=0, h_spacing=12, v_spacing=8)
        recent_title = QLabel("Recently Downloaded Files")
        recent_title.setObjectName("SectionTitle")
        recent_title.setWordWrap(True)
        recent_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        view_all_btn = QPushButton("View All History")
        view_all_btn.clicked.connect(lambda: self.navigate_requested.emit("history"))
        recent_header.addWidget(recent_title)
        recent_header.addWidget(view_all_btn)
        layout.addLayout(recent_header)

        self.recent_table = QTableWidget(0, 5)
        self.recent_table.setHorizontalHeaderLabels(["Title", "Type", "Format", "Size", "Status"])
        self.recent_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.recent_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.recent_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.recent_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.recent_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.recent_table.verticalHeader().setVisible(False)
        self.recent_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.recent_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.recent_table.setMinimumHeight(210)
        self.recent_table.verticalHeader().setDefaultSectionSize(38)
        self.recent_table.cellDoubleClicked.connect(self._on_recent_double_clicked)
        layout.addWidget(self.recent_table)

        layout.addStretch()

    def _populate_featured_playlists(self) -> None:
        while self.featured_container.count():
            item = self.featured_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for pl in self.db.get_featured_playlists():
            card = FeaturedPlaylistCard(pl)
            card.open_requested.connect(self.open_featured_playlist_requested.emit)
            self.featured_container.addWidget(card)

    def refresh(self) -> None:
        """Refresh live dashboard counters, FFmpeg badge, and recent files table."""
        ffmpeg_ok = resolve_ffmpeg_executable(self.manager.settings.ffmpeg_path) is not None
        if ffmpeg_ok:
            self.ffmpeg_badge.setText("FFmpeg Ready")
            self.ffmpeg_badge.setObjectName("StatusSuccess")
        else:
            self.ffmpeg_badge.setText("FFmpeg Missing (Limited HD/Audio)")
            self.ffmpeg_badge.setObjectName("StatusWarning")
        self.ffmpeg_badge.style().unpolish(self.ffmpeg_badge)
        self.ffmpeg_badge.style().polish(self.ffmpeg_badge)

        stats = self.db.get_stats()
        self.active_stat.set_value(self.manager.active_count())
        self.completed_stat.set_value(stats["completed"])
        self.total_files_stat.set_value(stats["total_files"])
        self.failed_stat.set_value(stats["failed"])

        recent = self.db.get_history(limit=6)
        self.recent_table.setRowCount(len(recent))
        for row_idx, rec in enumerate(recent):
            title_item = QTableWidgetItem(rec.video_title)
            title_item.setData(Qt.ItemDataRole.UserRole, rec.file_location)
            self.recent_table.setItem(row_idx, 0, title_item)
            self.recent_table.setItem(row_idx, 1, QTableWidgetItem(rec.download_type.replace("_", " ").title()))
            self.recent_table.setItem(row_idx, 2, QTableWidgetItem(rec.file_format.upper()))
            self.recent_table.setItem(row_idx, 3, QTableWidgetItem(format_bytes(rec.filesize_bytes)))
            self.recent_table.setItem(row_idx, 4, QTableWidgetItem(rec.status.capitalize()))

    def _on_recent_double_clicked(self, row: int, _col: int) -> None:
        item = self.recent_table.item(row, 0)
        if not item:
            return
        file_loc = item.data(Qt.ItemDataRole.UserRole)
        if file_loc:
            path = Path(str(file_loc))
            folder = path.parent if path.is_file() else path
            if folder.exists():
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
