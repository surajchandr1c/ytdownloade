"""About page showing app details, engine diagnostics, and Terms of Service notice."""

from __future__ import annotations

import sys

import yt_dlp
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app import __app_name__, __version__
from app.config import DEFAULT_LOG_DIR, resolve_ffmpeg_executable
from app.manager import DownloadManager
from ui.theme import build_scrollable_page, load_logo_pixmap


class AboutPage(QWidget):
    """Displays version info, runtime diagnostics, and legal compliance guidance."""

    def __init__(self, manager: DownloadManager) -> None:
        super().__init__()
        self.manager = manager
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        layout = build_scrollable_page(self, margins=(28, 24, 28, 28), spacing=18)

        header = QHBoxLayout()
        header.setSpacing(14)
        logo = QLabel()
        logo.setPixmap(load_logo_pixmap(52))
        title_col = QVBoxLayout()
        title = QLabel(f"{__app_name__} v{__version__}")
        title.setObjectName("PageTitle")
        title.setWordWrap(True)
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        subtitle = QLabel("Modular desktop YouTube video, playlist, and audio downloader built with PySide6 & yt-dlp.")
        subtitle.setObjectName("PageSubtitle")
        subtitle.setWordWrap(True)
        subtitle.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        header.addWidget(logo)
        header.addLayout(title_col, stretch=1)
        layout.addLayout(header)

        # Environment card
        diag_card = QFrame()
        diag_card.setObjectName("Card")
        diag_layout = QVBoxLayout(diag_card)
        diag_layout.setContentsMargins(18, 18, 18, 18)
        diag_layout.setSpacing(8)
        diag_title = QLabel("Runtime Diagnostics")
        diag_title.setObjectName("SectionTitle")
        diag_layout.addWidget(diag_title)

        self.python_lbl = QLabel()
        self.ytdlp_lbl = QLabel()
        self.ffmpeg_lbl = QLabel()
        self.log_lbl = QLabel()
        for lbl in (self.python_lbl, self.ytdlp_lbl, self.ffmpeg_lbl, self.log_lbl):
            lbl.setStyleSheet("color: #94A3B8;")
            lbl.setWordWrap(True)
            diag_layout.addWidget(lbl)

        open_logs_btn = QPushButton("Open Logs Folder")
        open_logs_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(DEFAULT_LOG_DIR)))
        )
        diag_layout.addWidget(open_logs_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(diag_card)

        # Compliance Notice
        legal_card = QFrame()
        legal_card.setObjectName("Card")
        legal_layout = QVBoxLayout(legal_card)
        legal_layout.setContentsMargins(18, 18, 18, 18)
        legal_layout.setSpacing(8)
        legal_title = QLabel("Terms of Service & Responsible Use")
        legal_title.setObjectName("SectionTitle")
        legal_body = QLabel(
            "YT Downloader Pro is intended strictly for downloading content that you own, "
            "have explicit permission to download, or that is licensed for offline use. "
            "Always respect YouTube's Terms of Service, creator rights, and applicable copyright laws. "
            "This application does not circumvent DRM or access controls."
        )
        legal_body.setWordWrap(True)
        legal_body.setStyleSheet("color: #94A3B8; line-height: 1.4;")
        legal_layout.addWidget(legal_title)
        legal_layout.addWidget(legal_body)
        layout.addWidget(legal_card)
        layout.addStretch()

    def refresh(self) -> None:
        self.python_lbl.setText(f"Python Runtime: {sys.version.split()[0]} ({sys.platform})")
        self.ytdlp_lbl.setText(f"yt-dlp Engine Version: {yt_dlp.version.__version__}")
        ff = resolve_ffmpeg_executable(self.manager.settings.ffmpeg_path)
        self.ffmpeg_lbl.setText(f"FFmpeg Status: {ff if ff else 'Not detected on PATH'}")
        self.log_lbl.setText(f"Log Directory: {DEFAULT_LOG_DIR}")
