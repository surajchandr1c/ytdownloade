"""Reusable modern card widgets for dashboard, featured playlists, playlist items, and download tasks."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QMouseEvent, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.config import FeaturedPlaylistConfig
from app.manager import DownloadTaskRecord
from app.playlist import PlaylistVideoItem
from ui.components.layouts import FlowLayout
from ui.components.thumbnail_loader import ThumbnailLoader
from ui.theme import load_svg_icon


class StatCard(QFrame):
    """Dashboard metric card showing icon, value, and descriptive label."""

    def __init__(self, title: str, value: str = "0", icon_name: str = "download", accent: str = "#94A3B8") -> None:
        super().__init__()
        self.setObjectName("StatCard")
        self.setMinimumHeight(96)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(8)

        top = QHBoxLayout()
        title_lbl = QLabel(title)
        title_lbl.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600;")
        icon_lbl = QLabel()
        icon_lbl.setPixmap(load_svg_icon(icon_name, color=accent, size=18).pixmap(18, 18))
        top.addWidget(title_lbl)
        top.addStretch()
        top.addWidget(icon_lbl)

        self.value_label = QLabel(value)
        self.value_label.setStyleSheet("font-size: 26px; font-weight: 700;")

        layout.addLayout(top)
        layout.addWidget(self.value_label)

    def set_value(self, value: str | int) -> None:
        self.value_label.setText(str(value))


class ShortcutCard(QFrame):
    """Clickable shortcut card navigating directly to a downloader workflow."""

    clicked = Signal()

    def __init__(self, title: str, description: str, icon_name: str, accent: str) -> None:
        super().__init__()
        self.setObjectName("ShortcutCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(112)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        header = QHBoxLayout()
        icon_lbl = QLabel()
        icon_lbl.setPixmap(load_svg_icon(icon_name, color=accent, size=24).pixmap(24, 24))
        title_lbl = QLabel(title)
        title_lbl.setStyleSheet("font-size: 15px; font-weight: 700;")
        header.addWidget(icon_lbl)
        header.addWidget(title_lbl)
        header.addStretch()

        desc_lbl = QLabel(description)
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet("color: #94A3B8; font-size: 12px;")

        layout.addLayout(header)
        layout.addWidget(desc_lbl)
        layout.addStretch()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class FeaturedPlaylistCard(QFrame):
    """Displays a preloaded featured playlist with one-click Open Playlist action."""

    open_requested = Signal(str)

    def __init__(self, playlist: FeaturedPlaylistConfig) -> None:
        super().__init__()
        self.playlist = playlist
        self.setObjectName("FeaturedCard")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(16)

        icon_box = QLabel()
        icon_box.setFixedSize(48, 48)
        icon_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_box.setStyleSheet(
            "background-color: rgba(99, 102, 241, 0.16); border-radius: 12px;"
        )
        icon_box.setPixmap(load_svg_icon("playlist", color="#818CF8", size=24).pixmap(24, 24))

        info_col = QVBoxLayout()
        info_col.setSpacing(6)

        title_row = FlowLayout(margin=0, h_spacing=8, v_spacing=4)
        title_lbl = QLabel(playlist.title)
        title_lbl.setWordWrap(True)
        title_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        title_lbl.setStyleSheet("font-size: 15px; font-weight: 700;")
        cat_badge = QLabel(playlist.category)
        cat_badge.setObjectName("Badge")
        title_row.addWidget(title_lbl)
        title_row.addWidget(cat_badge)

        desc_lbl = QLabel(playlist.description or playlist.url)
        desc_lbl.setWordWrap(True)
        desc_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        desc_lbl.setStyleSheet("color: #94A3B8; font-size: 12px;")

        url_lbl = QLabel(playlist.url)
        url_lbl.setWordWrap(True)
        url_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        url_lbl.setStyleSheet("color: #64748B; font-size: 11px;")

        info_col.addLayout(title_row)
        info_col.addWidget(desc_lbl)
        info_col.addWidget(url_lbl)

        open_btn = QPushButton("Open Playlist")
        open_btn.setObjectName("PrimaryButton")
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.clicked.connect(lambda: self.open_requested.emit(self.playlist.url))

        layout.addWidget(icon_box)
        layout.addLayout(info_col, stretch=1)
        layout.addWidget(open_btn, alignment=Qt.AlignmentFlag.AlignVCenter)


class DownloadTaskRow(QFrame):
    """Rich download task card with selection checkbox, thumbnail, progress, and Pause/Resume/Cancel/Delete."""

    selection_toggled = Signal(str, bool)
    pause_clicked = Signal(str)
    resume_clicked = Signal(str)
    cancel_clicked = Signal(str)
    retry_clicked = Signal(str)
    delete_clicked = Signal(str)
    open_folder_clicked = Signal(str)

    def __init__(
        self,
        record: DownloadTaskRecord,
        thumb_loader: ThumbnailLoader | None = None,
    ) -> None:
        super().__init__()
        self.task_id = record.task_id
        self._thumb_url = record.thumbnail_url
        self._filepath = record.filepath or str(record.output_dir)
        self.thumb_loader = thumb_loader
        self.setObjectName("TaskRow")

        root = QHBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(14)

        # Left: Selection checkbox
        self.checkbox = QCheckBox()
        self.checkbox.setChecked(record.selected)
        self.checkbox.toggled.connect(lambda checked: self.selection_toggled.emit(self.task_id, checked))
        root.addWidget(self.checkbox, alignment=Qt.AlignmentFlag.AlignVCenter)

        # Thumbnail
        self.thumb_label = QLabel()
        self.thumb_label.setFixedSize(112, 64)
        self.thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_label.setStyleSheet(
            "background-color: #0E1420; border: 1px solid #26324A; border-radius: 6px; color: #64748B; font-size: 10px;"
        )
        self.thumb_label.setText(record.download_type.upper()[:5])
        root.addWidget(self.thumb_label, alignment=Qt.AlignmentFlag.AlignVCenter)

        if self.thumb_loader and self._thumb_url:
            self.thumb_loader.thumbnail_ready.connect(self._on_thumbnail_ready)
            cached = self.thumb_loader.request(self._thumb_url)
            if cached is not None:
                self._set_thumb_pixmap(cached)

        # Center: Info + Progress
        center_col = QVBoxLayout()
        center_col.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self.title_label = QLabel(record.title)
        self.title_label.setStyleSheet("font-weight: 700; font-size: 13px;")
        self.title_label.setWordWrap(True)
        self.title_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        self.status_label = QLabel(record.status.capitalize())
        self.status_label.setObjectName("Badge")

        top_row.addWidget(self.title_label, stretch=1)
        top_row.addWidget(self.status_label, alignment=Qt.AlignmentFlag.AlignTop)

        badges_row = FlowLayout(margin=0, h_spacing=6, v_spacing=6)
        self.duration_badge = QLabel(record.duration_text or "--:--")
        self.duration_badge.setObjectName("Badge")

        self.format_badge = QLabel(record.output_format.upper())
        self.format_badge.setObjectName("Badge")

        self.quality_badge = QLabel(record.quality)
        self.quality_badge.setObjectName("Badge")

        badges_row.addWidget(self.duration_badge)
        badges_row.addWidget(self.format_badge)
        badges_row.addWidget(self.quality_badge)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(int(round(record.percent)))

        self.meta_label = QLabel()
        self.meta_label.setStyleSheet("color: #94A3B8; font-size: 12px;")
        self.meta_label.setWordWrap(True)
        self.meta_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        center_col.addLayout(top_row)
        center_col.addLayout(badges_row)
        center_col.addWidget(self.progress_bar)
        center_col.addWidget(self.meta_label)
        root.addLayout(center_col, stretch=1)

        # Right: Action buttons (responsive wrap)
        actions_wrap = QWidget()
        actions_wrap.setMaximumWidth(230)
        actions_col = FlowLayout(actions_wrap, margin=0, h_spacing=6, v_spacing=6)

        self.pause_btn = QPushButton("Pause")
        self.pause_btn.setToolTip("Pause download")
        self.pause_btn.setIcon(load_svg_icon("pause", "#E2E8F0", 14))
        self.pause_btn.clicked.connect(lambda: self.pause_clicked.emit(self.task_id))

        self.resume_btn = QPushButton("Resume")
        self.resume_btn.setObjectName("SecondaryButton")
        self.resume_btn.setToolTip("Resume paused download")
        self.resume_btn.setIcon(load_svg_icon("play", "#FFFFFF", 14))
        self.resume_btn.clicked.connect(lambda: self.resume_clicked.emit(self.task_id))

        self.retry_btn = QPushButton("Retry")
        self.retry_btn.setIcon(load_svg_icon("retry", "#E2E8F0", 14))
        self.retry_btn.clicked.connect(lambda: self.retry_clicked.emit(self.task_id))

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setObjectName("DangerButton")
        self.cancel_btn.setIcon(load_svg_icon("cancel", "#FDA4AF", 14))
        self.cancel_btn.clicked.connect(lambda: self.cancel_clicked.emit(self.task_id))

        self.folder_btn = QPushButton("Folder")
        self.folder_btn.setToolTip("Open download folder")
        self.folder_btn.setIcon(load_svg_icon("folder", "#E2E8F0", 14))
        self.folder_btn.clicked.connect(lambda: self.open_folder_clicked.emit(self._filepath))

        self.delete_btn = QPushButton("Delete")
        self.delete_btn.setObjectName("DangerButton")
        self.delete_btn.setToolTip("Delete task or file")
        self.delete_btn.setIcon(load_svg_icon("trash", "#FDA4AF", 14))
        self.delete_btn.clicked.connect(lambda: self.delete_clicked.emit(self.task_id))

        actions_col.addWidget(self.pause_btn)
        actions_col.addWidget(self.resume_btn)
        actions_col.addWidget(self.retry_btn)
        actions_col.addWidget(self.cancel_btn)
        actions_col.addWidget(self.folder_btn)
        actions_col.addWidget(self.delete_btn)
        root.addWidget(actions_wrap, alignment=Qt.AlignmentFlag.AlignVCenter)

        self.update_state(record)

    def _on_thumbnail_ready(self, url: str, pixmap: QPixmap) -> None:
        if url == self._thumb_url:
            self._set_thumb_pixmap(pixmap)

    def _set_thumb_pixmap(self, pixmap: QPixmap) -> None:
        scaled = pixmap.scaled(
            self.thumb_label.size(),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.thumb_label.setPixmap(scaled)

    def update_state(self, record: DownloadTaskRecord) -> None:
        self._filepath = record.filepath or str(record.output_dir)
        self.title_label.setText(record.title)
        self.duration_badge.setText(record.duration_text or "--:--")
        self.format_badge.setText(record.output_format.upper())
        self.quality_badge.setText(record.quality)
        self.progress_bar.setValue(int(round(record.percent)))

        if self.checkbox.isChecked() != record.selected:
            self.checkbox.blockSignals(True)
            self.checkbox.setChecked(record.selected)
            self.checkbox.blockSignals(False)

        if record.thumbnail_url and record.thumbnail_url != self._thumb_url:
            self._thumb_url = record.thumbnail_url
            if self.thumb_loader:
                cached = self.thumb_loader.request(self._thumb_url)
                if cached is not None:
                    self._set_thumb_pixmap(cached)

        status_text = record.status.capitalize()
        self.status_label.setText(status_text)

        if record.status == "completed":
            self.status_label.setStyleSheet(
                "background-color: rgba(16,185,129,0.16); color: #34D399; border-radius: 6px; padding: 3px 8px; font-weight: 700;"
            )
        elif record.status == "paused":
            self.status_label.setStyleSheet(
                "background-color: rgba(245,158,11,0.18); color: #FBBF24; border-radius: 6px; padding: 3px 8px; font-weight: 700;"
            )
        elif record.status in {"failed", "cancelled"}:
            self.status_label.setStyleSheet(
                "background-color: rgba(244,63,94,0.16); color: #FDA4AF; border-radius: 6px; padding: 3px 8px; font-weight: 700;"
            )
        else:
            self.status_label.setStyleSheet(
                "background-color: rgba(99,102,241,0.16); color: #A5B4FC; border-radius: 6px; padding: 3px 8px; font-weight: 700;"
            )

        if record.status in {"downloading", "converting", "fetching"}:
            self.meta_label.setText(
                f"{record.percent:.1f}%  •  Speed: {record.speed_text}  •  "
                f"ETA: {record.eta_text}  •  Size: {record.size_text}  •  {record.message}"
            )
        elif record.status == "paused":
            self.meta_label.setText(
                f"{record.percent:.1f}%  •  Size: {record.size_text}  •  {record.message}"
            )
        elif record.status == "failed":
            self.meta_label.setText(record.error_message or record.message)
        else:
            self.meta_label.setText(record.message)

        can_pause = record.status in {"queued", "fetching", "downloading"}
        is_paused = record.status == "paused"
        can_resume = is_paused and record.can_resume
        can_cancel = record.status in {"queued", "fetching", "downloading", "paused", "converting"}
        can_retry = record.status in {"failed", "cancelled"} or (is_paused and not record.can_resume)
        is_done = record.status == "completed"

        self.pause_btn.setVisible(can_pause)
        self.resume_btn.setVisible(can_resume)
        self.cancel_btn.setVisible(can_cancel)
        self.retry_btn.setVisible(can_retry)
        self.folder_btn.setVisible(is_done)
        self.delete_btn.setVisible(True)


class PlaylistVideoRow(QFrame):
    """Rich playlist item card displaying checkbox, index, thumbnail, title, duration, and availability."""

    toggled = Signal(int, bool)  # item.index, checked

    def __init__(
        self,
        item: PlaylistVideoItem,
        selected: bool,
        thumb_loader: ThumbnailLoader | None = None,
    ) -> None:
        super().__init__()
        self.item = item
        self.setObjectName("TaskRow")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(14)

        self.checkbox = QCheckBox()
        self.checkbox.setEnabled(item.is_available)
        self.checkbox.setChecked(selected and item.is_available)
        if not item.is_available:
            self.checkbox.setToolTip(
                f"Cannot download: {item.unavailable_reason or 'Video is unavailable'}"
            )
        self.checkbox.toggled.connect(lambda checked: self.toggled.emit(self.item.index, checked))
        layout.addWidget(self.checkbox)

        idx_lbl = QLabel(f"#{item.index:02d}")
        idx_lbl.setFixedWidth(38)
        idx_lbl.setStyleSheet("color: #94A3B8; font-weight: 700;")
        layout.addWidget(idx_lbl)

        self.thumb_label = QLabel("No Img")
        self.thumb_label.setFixedSize(96, 54)
        self.thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_label.setStyleSheet(
            "background-color: #0E1420; border: 1px solid #26324A; border-radius: 6px; color: #64748B; font-size: 10px;"
        )
        layout.addWidget(self.thumb_label)

        if thumb_loader and item.thumbnail_url and item.is_available:
            thumb_loader.thumbnail_ready.connect(self._on_thumb_ready)
            cached = thumb_loader.request(item.thumbnail_url)
            if cached is not None:
                self._set_pixmap(cached)

        info_col = QVBoxLayout()
        info_col.setSpacing(3)
        title_lbl = QLabel(item.title)
        title_lbl.setWordWrap(True)
        title_lbl.setStyleSheet("font-weight: 600; font-size: 13px;")
        sub_text = f"Duration: {item.duration_text}"
        if item.channel:
            sub_text = f"{item.channel}  •  {sub_text}"
        sub_lbl = QLabel(sub_text)
        sub_lbl.setStyleSheet("color: #94A3B8; font-size: 12px;")
        info_col.addWidget(title_lbl)
        info_col.addWidget(sub_lbl)
        layout.addLayout(info_col, stretch=1)

        if item.is_available:
            avail_lbl = QLabel("Available")
            avail_lbl.setObjectName("StatusSuccess")
        else:
            reason = item.unavailable_reason or "Unavailable"
            avail_lbl = QLabel(reason)
            avail_lbl.setObjectName("StatusWarning")
            avail_lbl.setToolTip(f"Cannot be downloaded: {reason}")
        layout.addWidget(avail_lbl)

    def set_checked(self, checked: bool) -> None:
        if not self.item.is_available:
            return
        self.checkbox.blockSignals(True)
        self.checkbox.setChecked(checked)
        self.checkbox.blockSignals(False)

    def _on_thumb_ready(self, url: str, pixmap: QPixmap) -> None:
        if url == self.item.thumbnail_url:
            self._set_pixmap(pixmap)

    def _set_pixmap(self, pixmap: QPixmap) -> None:
        scaled = pixmap.scaled(
            self.thumb_label.size(),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.thumb_label.setPixmap(scaled)
