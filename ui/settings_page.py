"""Application Settings page with Pydantic validation and live persistence."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)
from pydantic import ValidationError as PydanticValidationError

from app.config import AppSettings, resolve_ffmpeg_executable, save_settings
from app.database import DatabaseManager
from app.error_handler import PathSecurityError
from app.manager import DownloadManager
from ui.theme import build_scrollable_page, load_svg_icon


class SettingsPage(QWidget):
    """Settings form validating inputs via Pydantic before saving to config & SQLite."""

    settings_saved = Signal(object)  # AppSettings

    def __init__(self, db: DatabaseManager, manager: DownloadManager) -> None:
        super().__init__()
        self.db = db
        self.manager = manager
        self._build_ui()
        self.load_from_settings(manager.settings)

    def _build_ui(self) -> None:
        layout = build_scrollable_page(self, margins=(28, 24, 28, 28), spacing=18)

        title = QLabel("Settings")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Configure default download paths, quality presets, concurrency, and theme.")
        subtitle.setObjectName("PageSubtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        card = QFrame()
        card.setObjectName("Card")
        form_wrap = QVBoxLayout(card)
        form_wrap.setContentsMargins(22, 22, 22, 22)
        form_wrap.setSpacing(16)

        form = QFormLayout()
        form.setSpacing(14)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        # Download directory
        dir_row = QHBoxLayout()
        self.dir_input = QLineEdit()
        dir_browse = QPushButton("Browse")
        dir_browse.setIcon(load_svg_icon("folder", "#E2E8F0", 14))
        dir_browse.clicked.connect(self._browse_download_dir)
        dir_row.addWidget(self.dir_input, stretch=1)
        dir_row.addWidget(dir_browse)
        form.addRow("Default Download Directory:", dir_row)

        # Default video quality
        self.video_quality_combo = QComboBox()
        self.video_quality_combo.addItems(["best", "360p", "480p", "720p", "1080p", "1440p", "2160p"])
        form.addRow("Default Video Quality:", self.video_quality_combo)

        # Default video format
        self.video_format_combo = QComboBox()
        self.video_format_combo.addItems(["mp4", "mkv", "webm"])
        form.addRow("Default Video Container:", self.video_format_combo)

        # Default audio format
        self.audio_format_combo = QComboBox()
        self.audio_format_combo.addItems(["mp3", "m4a", "wav"])
        form.addRow("Default Audio Format:", self.audio_format_combo)

        # Default audio quality
        self.audio_quality_combo = QComboBox()
        self.audio_quality_combo.addItems(["best", "320", "192", "128"])
        form.addRow("Default Audio Bitrate:", self.audio_quality_combo)

        # Max concurrent downloads
        self.concurrency_spin = QSpinBox()
        self.concurrency_spin.setRange(1, 5)
        form.addRow("Max Concurrent Downloads:", self.concurrency_spin)

        # Theme
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["dark", "midnight"])
        form.addRow("Theme Preference:", self.theme_combo)

        # Filename template
        self.template_input = QLineEdit()
        self.template_input.setPlaceholderText("%(title)s.%(ext)s")
        form.addRow("Download Filename Format:", self.template_input)

        # Custom FFmpeg path
        ff_row = QHBoxLayout()
        self.ffmpeg_input = QLineEdit()
        self.ffmpeg_input.setPlaceholderText("Auto-detect from PATH (optional custom path)")
        ff_browse = QPushButton("Browse")
        ff_browse.clicked.connect(self._browse_ffmpeg)
        ff_test = QPushButton("Test FFmpeg")
        ff_test.clicked.connect(self._test_ffmpeg)
        ff_row.addWidget(self.ffmpeg_input, stretch=1)
        ff_row.addWidget(ff_browse)
        ff_row.addWidget(ff_test)
        form.addRow("FFmpeg Executable:", ff_row)

        # Notifications
        self.notifications_check = QCheckBox("Show desktop completion & error notifications")
        form.addRow("Notifications:", self.notifications_check)

        form_wrap.addLayout(form)

        # Feedback banner
        self.feedback_banner = QFrame()
        self.feedback_banner.setObjectName("SuccessBanner")
        fb_l = QHBoxLayout(self.feedback_banner)
        fb_l.setContentsMargins(12, 8, 12, 8)
        self.feedback_label = QLabel()
        self.feedback_label.setWordWrap(True)
        fb_l.addWidget(self.feedback_label)
        self.feedback_banner.hide()
        form_wrap.addWidget(self.feedback_banner)

        btn_row = QHBoxLayout()
        reset_btn = QPushButton("Reset to Defaults")
        reset_btn.clicked.connect(self._reset_defaults)
        save_btn = QPushButton("Save Settings")
        save_btn.setObjectName("PrimaryButton")
        save_btn.setIcon(load_svg_icon("check", "#FFFFFF", 15))
        save_btn.clicked.connect(self._on_save)
        btn_row.addStretch()
        btn_row.addWidget(reset_btn)
        btn_row.addWidget(save_btn)
        form_wrap.addLayout(btn_row)

        layout.addWidget(card)
        layout.addStretch()

    def load_from_settings(self, settings: AppSettings) -> None:
        self.dir_input.setText(str(settings.download_directory))
        self.video_quality_combo.setCurrentText(settings.default_video_quality)
        self.video_format_combo.setCurrentText(settings.default_video_format)
        self.audio_format_combo.setCurrentText(settings.default_audio_format)
        self.audio_quality_combo.setCurrentText(settings.default_audio_quality)
        self.concurrency_spin.setValue(settings.max_concurrent_downloads)
        self.theme_combo.setCurrentText(settings.theme)
        self.template_input.setText(settings.filename_template)
        self.ffmpeg_input.setText(settings.ffmpeg_path or "")
        self.notifications_check.setChecked(settings.notifications_enabled)

    def _browse_download_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Select Default Download Directory",
            self.dir_input.text().strip(),
        )
        if chosen:
            self.dir_input.setText(chosen)

    def _browse_ffmpeg(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(self, "Select FFmpeg Executable")
        if chosen:
            self.ffmpeg_input.setText(chosen)

    def _test_ffmpeg(self) -> None:
        custom = self.ffmpeg_input.text().strip() or None
        found = resolve_ffmpeg_executable(custom)
        if found:
            self._show_feedback(f"FFmpeg detected at: {found}", is_error=False)
        else:
            self._show_feedback(
                "FFmpeg was not found. Install FFmpeg and add it to PATH, or browse to ffmpeg.exe.",
                is_error=True,
            )

    def _reset_defaults(self) -> None:
        self.load_from_settings(AppSettings())
        self._show_feedback("Loaded default settings. Click Save Settings to apply.", is_error=False)

    def _on_save(self) -> None:
        try:
            validated = AppSettings(
                download_directory=self.dir_input.text().strip(),
                default_video_quality=self.video_quality_combo.currentText(),
                default_video_format=self.video_format_combo.currentText(),
                default_audio_format=self.audio_format_combo.currentText(),
                default_audio_quality=self.audio_quality_combo.currentText(),
                max_concurrent_downloads=self.concurrency_spin.value(),
                theme=self.theme_combo.currentText(),
                filename_template=self.template_input.text().strip(),
                ffmpeg_path=self.ffmpeg_input.text().strip() or None,
                notifications_enabled=self.notifications_check.isChecked(),
            )
            save_settings(validated)
            self.db.save_settings(validated)
            self.manager.apply_settings(validated)
            self.settings_saved.emit(validated)
            self._show_feedback("Settings validated and saved successfully.", is_error=False)
        except (PydanticValidationError, PathSecurityError, ValueError, OSError) as exc:
            self._show_feedback(f"Invalid settings: {exc}", is_error=True)

    def _show_feedback(self, message: str, is_error: bool) -> None:
        self.feedback_banner.setObjectName("ErrorBanner" if is_error else "SuccessBanner")
        self.feedback_banner.style().unpolish(self.feedback_banner)
        self.feedback_banner.style().polish(self.feedback_banner)
        self.feedback_label.setText(message)
        self.feedback_banner.show()
