"""Main application window with sidebar navigation and stacked dashboard pages."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app import __app_name__, __version__
from app.config import AppSettings
from app.database import DatabaseManager
from app.manager import DownloadManager, DownloadTaskRecord
from ui.about_page import AboutPage
from ui.audio_page import AudioDownloadPage
from ui.components.thumbnail_loader import ThumbnailLoader
from ui.download_page import VideoDownloadPage
from ui.history_page import HistoryPage
from ui.home_page import HomePage
from ui.playlist_page import PlaylistPage
from ui.settings_page import SettingsPage
from ui.theme import (
    get_stylesheet,
    install_button_pointer_cursor,
    load_logo_pixmap,
    load_svg_icon,
)


class MainWindow(QMainWindow):
    """Primary desktop window hosting sidebar navigation and all feature pages."""

    def __init__(self, db: DatabaseManager, manager: DownloadManager) -> None:
        super().__init__()
        self.db = db
        self.manager = manager
        self.thumb_loader = ThumbnailLoader(self)

        self.setWindowTitle(f"{__app_name__} v{__version__}")
        self.setWindowIcon(QIcon(load_logo_pixmap(48)))
        self.resize(1240, 800)
        self.setMinimumSize(780, 560)

        self._nav_buttons: dict[str, QPushButton] = {}
        self._pages: dict[str, QWidget] = {}

        self._build_ui()
        self._connect_signals()
        self.apply_theme(manager.settings.theme)
        self.navigate_to("home")

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("CentralRoot")
        self.setCentralWidget(root)

        main_layout = QHBoxLayout(root)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Sidebar
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(226)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(16, 22, 16, 18)
        sb_layout.setSpacing(8)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        logo_lbl = QLabel()
        logo_lbl.setPixmap(load_logo_pixmap(34))
        brand_col = QVBoxLayout()
        brand_col.setSpacing(1)
        app_lbl = QLabel("YT Downloader Pro")
        app_lbl.setObjectName("AppTitle")
        ver_lbl = QLabel(f"v{__version__} • Desktop")
        ver_lbl.setObjectName("AppSubtitle")
        brand_col.addWidget(app_lbl)
        brand_col.addWidget(ver_lbl)
        brand_row.addWidget(logo_lbl)
        brand_row.addLayout(brand_col, stretch=1)
        sb_layout.addLayout(brand_row)
        sb_layout.addSpacing(18)

        nav_items = [
            ("home", "Home", "home"),
            ("video", "Video Downloader", "video"),
            ("playlist", "Playlist Downloader", "playlist"),
            ("audio", "Audio Downloader", "audio"),
            ("history", "Download History", "history"),
            ("settings", "Settings", "settings"),
            ("about", "About", "about"),
        ]

        for key, label, icon_name in nav_items:
            btn = QPushButton(f"  {label}")
            btn.setObjectName("NavButton")
            btn.setIcon(load_svg_icon(icon_name, "#94A3B8", 18))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, k=key: self.navigate_to(k))
            self._nav_buttons[key] = btn
            sb_layout.addWidget(btn)
            if key == "history":
                sb_layout.addSpacing(12)

        sb_layout.addStretch()

        self.sidebar_status = QLabel("Ready")
        self.sidebar_status.setObjectName("Badge")
        self.sidebar_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sb_layout.addWidget(self.sidebar_status)

        # Stacked content pages
        self.stack = QStackedWidget()
        self.home_page = HomePage(self.db, self.manager)
        self.video_page = VideoDownloadPage(self.manager, self.thumb_loader)
        self.playlist_page = PlaylistPage(self.manager, self.thumb_loader)
        self.audio_page = AudioDownloadPage(self.manager, self.thumb_loader)
        self.history_page = HistoryPage(self.db, self.manager, self.thumb_loader)
        self.settings_page = SettingsPage(self.db, self.manager)
        self.about_page = AboutPage(self.manager)

        self._pages = {
            "home": self.home_page,
            "video": self.video_page,
            "playlist": self.playlist_page,
            "audio": self.audio_page,
            "history": self.history_page,
            "settings": self.settings_page,
            "about": self.about_page,
        }
        for page in self._pages.values():
            self.stack.addWidget(page)

        main_layout.addWidget(sidebar)
        main_layout.addWidget(self.stack, stretch=1)

    def _connect_signals(self) -> None:
        self.home_page.navigate_requested.connect(self.navigate_to)
        self.home_page.open_featured_playlist_requested.connect(self._open_featured_playlist)

        self.video_page.navigate_history_requested.connect(lambda: self.navigate_to("history"))
        self.playlist_page.navigate_history_requested.connect(lambda: self.navigate_to("history"))
        self.audio_page.navigate_history_requested.connect(lambda: self.navigate_to("history"))

        self.settings_page.settings_saved.connect(self._on_settings_saved)

        self.manager.stats_changed.connect(self._update_live_indicators)
        self.manager.task_completed.connect(self._on_task_completed_notify)
        self.manager.task_failed.connect(self._on_task_failed_notify)

    def navigate_to(self, page_key: str) -> None:
        """Switch stacked view and update active sidebar styling."""
        page = self._pages.get(page_key)
        if not page:
            return
        self.stack.setCurrentWidget(page)

        for key, btn in self._nav_buttons.items():
            is_active = key == page_key
            btn.setProperty("active", "true" if is_active else "false")
            icon_color = "#FFFFFF" if is_active else "#94A3B8"
            btn.setIcon(load_svg_icon(key if key != "video" else "video", icon_color, 18))
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        if page_key == "home":
            self.home_page.refresh()
        elif page_key == "history":
            self.history_page.refresh_history()
        elif page_key == "audio":
            self.audio_page.refresh_ffmpeg_banner()
        elif page_key == "about":
            self.about_page.refresh()

    def _open_featured_playlist(self, url: str) -> None:
        self.navigate_to("playlist")
        self.playlist_page.load_playlist_url(url)

    def _on_settings_saved(self, settings: AppSettings) -> None:
        self.apply_theme(settings.theme)
        self.video_page.sync_defaults()
        self.playlist_page.sync_defaults()
        self.audio_page.sync_defaults()
        self.home_page.refresh()
        self.about_page.refresh()

    def apply_theme(self, theme_name: str) -> None:
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(get_stylesheet(theme_name))
            install_button_pointer_cursor(app)

    def _update_live_indicators(self) -> None:
        active = self.manager.active_count()
        hist_btn = self._nav_buttons["history"]
        if active > 0:
            hist_btn.setText(f"  Download History ({active})")
            self.sidebar_status.setText(f"{active} Active Download(s)")
        else:
            hist_btn.setText("  Download History")
            self.sidebar_status.setText("Ready")
        self.home_page.refresh()

    def _on_task_completed_notify(self, record: DownloadTaskRecord) -> None:
        if self.manager.settings.notifications_enabled:
            self.statusBar().showMessage(f"Completed: {record.title}", 6000)

    def _on_task_failed_notify(self, record: DownloadTaskRecord) -> None:
        if self.manager.settings.notifications_enabled:
            self.statusBar().showMessage(f"Failed: {record.title} — {record.error_message}", 8000)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.manager.active_count() > 0:
            reply = QMessageBox.question(
                self,
                "Active Downloads Running",
                "Downloads are currently in progress. Pause active downloads and exit?",
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.manager.shutdown()
        event.accept()
