"""Modern dark theme palettes, QSS stylesheets, and tinted SVG icon helpers."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QObject, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QAbstractButton, QApplication, QFrame, QScrollArea, QVBoxLayout, QWidget

from app.config import RESOURCE_ROOT

THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "bg_app": "#0B0F17",
        "bg_sidebar": "#111726",
        "bg_card": "#151D2E",
        "bg_card_alt": "#1A2438",
        "bg_input": "#0E1420",
        "border": "#26324A",
        "border_focus": "#EF4444",
        "text_primary": "#F1F5F9",
        "text_secondary": "#94A3B8",
        "text_muted": "#64748B",
        "accent": "#EF4444",
        "accent_hover": "#DC2626",
        "accent_soft": "rgba(239, 68, 68, 0.14)",
        "secondary_accent": "#6366F1",
        "success": "#10B981",
        "warning": "#F59E0B",
        "danger": "#F43F5E",
    },
    "midnight": {
        "bg_app": "#070B14",
        "bg_sidebar": "#0C1222",
        "bg_card": "#111A2E",
        "bg_card_alt": "#16223B",
        "bg_input": "#090E1A",
        "border": "#1F2E4D",
        "border_focus": "#38BDF8",
        "text_primary": "#F8FAFC",
        "text_secondary": "#94A3B8",
        "text_muted": "#64748B",
        "accent": "#38BDF8",
        "accent_hover": "#0EA5E9",
        "accent_soft": "rgba(56, 189, 248, 0.14)",
        "secondary_accent": "#818CF8",
        "success": "#34D399",
        "warning": "#FBBF24",
        "danger": "#FB7185",
    },
}


def _icons_dir() -> Path:
    return RESOURCE_ROOT / "assets" / "icons"


def _images_dir() -> Path:
    return RESOURCE_ROOT / "assets" / "images"


@lru_cache(maxsize=64)
def load_svg_icon(name: str, color: str = "#E2E8F0", size: int = 20) -> QIcon:
    """Render an SVG icon from assets/icons tinted to the requested color."""
    svg_path = _icons_dir() / f"{name}.svg"
    if not svg_path.exists():
        return QIcon()

    svg_text = svg_path.read_text(encoding="utf-8").replace("currentColor", color)
    renderer = QSvgRenderer(QByteArray(svg_text.encode("utf-8")))
    pixmap = QPixmap(QSize(size, size))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return QIcon(pixmap)


@lru_cache(maxsize=8)
def load_logo_pixmap(size: int = 36) -> QPixmap:
    """Load the application SVG logo as a crisp QPixmap."""
    logo_path = _images_dir() / "logo.svg"
    if not logo_path.exists():
        return QPixmap()

    renderer = QSvgRenderer(str(logo_path))
    pixmap = QPixmap(QSize(size, size))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return pixmap


def get_palette(theme_name: str = "dark") -> dict[str, str]:
    """Return color tokens for the requested theme name."""
    return THEMES.get(theme_name, THEMES["dark"])


class ButtonCursorEventFilter(QObject):
    """Automatically sets a pointing-hand cursor on all enabled buttons."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if isinstance(watched, QAbstractButton):
            if event.type() in (
                QEvent.Type.Polish,
                QEvent.Type.Show,
                QEvent.Type.Enter,
                QEvent.Type.EnabledChange,
            ):
                if watched.isEnabled():
                    watched.setCursor(Qt.CursorShape.PointingHandCursor)
                else:
                    watched.unsetCursor()
        return False


def install_button_pointer_cursor(app: QApplication) -> None:
    """Install the button pointer-cursor filter once on QApplication and existing widgets."""
    if not app.property("_button_cursor_filter_installed"):
        filt = ButtonCursorEventFilter(app)
        app.installEventFilter(filt)
        app.setProperty("_button_cursor_filter_installed", True)
        app.setProperty("_button_cursor_filter_ref", filt)

    for widget in app.allWidgets():
        if isinstance(widget, QAbstractButton):
            if widget.isEnabled():
                widget.setCursor(Qt.CursorShape.PointingHandCursor)
            else:
                widget.unsetCursor()


def build_scrollable_page(
    page: QWidget,
    margins: tuple[int, int, int, int] = (28, 24, 28, 28),
    spacing: int = 20,
) -> QVBoxLayout:
    """Create a consistent borderless QScrollArea wrapper and return its inner content layout."""
    outer = QVBoxLayout(page)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)

    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)

    container = QWidget()
    container.setObjectName("ScrollContent")
    layout = QVBoxLayout(container)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)

    scroll.setWidget(container)
    outer.addWidget(scroll)
    return layout


def get_stylesheet(theme_name: str = "dark") -> str:
    """Generate the full PySide6 QSS stylesheet for the chosen theme."""
    c = get_palette(theme_name)
    return f"""
    QMainWindow, QWidget#CentralRoot, QWidget#ScrollContent {{
        background-color: {c['bg_app']};
        color: {c['text_primary']};
        font-family: "Segoe UI", "Inter", system-ui, sans-serif;
        font-size: 13px;
    }}

    QWidget {{
        color: {c['text_primary']};
        font-family: "Segoe UI", "Inter", system-ui, sans-serif;
    }}

    QFrame#Sidebar {{
        background-color: {c['bg_sidebar']};
        border-right: 1px solid {c['border']};
    }}

    QLabel#AppTitle {{
        font-size: 15px;
        font-weight: 700;
        color: {c['text_primary']};
    }}

    QLabel#AppSubtitle {{
        font-size: 11px;
        color: {c['text_muted']};
    }}

    QPushButton#NavButton {{
        background-color: transparent;
        color: {c['text_secondary']};
        border: none;
        border-radius: 10px;
        padding: 10px 14px;
        text-align: left;
        font-size: 13px;
        font-weight: 600;
    }}

    QPushButton#NavButton:hover {{
        background-color: {c['bg_card_alt']};
        color: {c['text_primary']};
    }}

    QPushButton#NavButton[active="true"] {{
        background-color: {c['accent_soft']};
        color: {c['text_primary']};
        border-left: 3px solid {c['accent']};
    }}

    QLabel#PageTitle {{
        font-size: 24px;
        font-weight: 700;
        color: {c['text_primary']};
        margin-bottom: 2px;
    }}

    QLabel#PageSubtitle {{
        font-size: 13px;
        color: {c['text_secondary']};
        margin-bottom: 4px;
    }}

    QLabel#SectionTitle {{
        font-size: 16px;
        font-weight: 700;
        color: {c['text_primary']};
        margin-top: 4px;
    }}

    QFrame#Card, QFrame#StatCard, QFrame#ShortcutCard, QFrame#FeaturedCard, QFrame#TaskRow {{
        background-color: {c['bg_card']};
        border: 1px solid {c['border']};
        border-radius: 12px;
    }}

    QFrame#ShortcutCard:hover, QFrame#FeaturedCard:hover {{
        border: 1px solid {c['accent']};
        background-color: {c['bg_card_alt']};
    }}

    QFrame#AlertBanner {{
        background-color: rgba(245, 158, 11, 0.12);
        border: 1px solid rgba(245, 158, 11, 0.45);
        border-radius: 10px;
    }}

    QFrame#ErrorBanner {{
        background-color: rgba(244, 63, 94, 0.12);
        border: 1px solid rgba(244, 63, 94, 0.45);
        border-radius: 10px;
    }}

    QFrame#SuccessBanner {{
        background-color: rgba(16, 185, 129, 0.12);
        border: 1px solid rgba(16, 185, 129, 0.45);
        border-radius: 10px;
    }}

    QLineEdit, QComboBox, QSpinBox {{
        background-color: {c['bg_input']};
        color: {c['text_primary']};
        border: 1px solid {c['border']};
        border-radius: 8px;
        padding: 9px 12px;
        min-height: 20px;
        selection-background-color: {c['accent']};
    }}

    QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{
        border: 1px solid {c['border_focus']};
    }}

    QComboBox::drop-down {{
        border: none;
        width: 24px;
    }}

    QComboBox QAbstractItemView {{
        background-color: {c['bg_card']};
        color: {c['text_primary']};
        border: 1px solid {c['border']};
        selection-background-color: {c['accent']};
    }}

    QPushButton {{
        background-color: {c['bg_card_alt']};
        color: {c['text_primary']};
        border: 1px solid {c['border']};
        border-radius: 8px;
        padding: 8px 16px;
        font-weight: 600;
    }}

    QPushButton:hover {{
        background-color: {c['border']};
    }}

    QPushButton:disabled {{
        opacity: 0.5;
        color: {c['text_muted']};
    }}

    QPushButton#PrimaryButton {{
        background-color: {c['accent']};
        color: #FFFFFF;
        border: none;
        border-radius: 8px;
        padding: 9px 18px;
        font-weight: 700;
    }}

    QPushButton#PrimaryButton:hover {{
        background-color: {c['accent_hover']};
    }}

    QPushButton#PrimaryButton:disabled {{
        background-color: {c['border']};
        color: {c['text_muted']};
    }}

    QPushButton#SecondaryButton {{
        background-color: {c['secondary_accent']};
        color: #FFFFFF;
        border: none;
        border-radius: 8px;
        padding: 9px 16px;
        font-weight: 600;
    }}

    QPushButton#DangerButton {{
        background-color: rgba(244, 63, 94, 0.16);
        color: #FDA4AF;
        border: 1px solid rgba(244, 63, 94, 0.45);
        border-radius: 8px;
        padding: 6px 12px;
    }}

    QPushButton#DangerButton:hover {{
        background-color: rgba(244, 63, 94, 0.28);
    }}

    QProgressBar {{
        background-color: {c['bg_input']};
        border: 1px solid {c['border']};
        border-radius: 6px;
        text-align: center;
        height: 12px;
        color: {c['text_primary']};
        font-size: 10px;
    }}

    QProgressBar::chunk {{
        background-color: {c['accent']};
        border-radius: 5px;
    }}

    QTableWidget, QListWidget {{
        background-color: {c['bg_card']};
        border: 1px solid {c['border']};
        border-radius: 10px;
        gridline-color: {c['border']};
        outline: none;
    }}

    QHeaderView::section {{
        background-color: {c['bg_card_alt']};
        color: {c['text_secondary']};
        border: none;
        border-bottom: 1px solid {c['border']};
        padding: 10px 12px;
        font-weight: 600;
        font-size: 12px;
    }}

    QTableWidget::item {{
        padding: 8px 12px;
        border-bottom: 1px solid rgba(38, 50, 74, 0.45);
    }}

    QTableWidget::item:selected {{
        background-color: {c['accent_soft']};
        color: {c['text_primary']};
    }}

    QScrollArea {{
        border: none;
        background-color: transparent;
    }}

    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 2px;
    }}

    QScrollBar::handle:vertical {{
        background: {c['border']};
        border-radius: 4px;
        min-height: 24px;
    }}

    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}

    QCheckBox {{
        spacing: 8px;
        color: {c['text_primary']};
    }}

    QLabel#Badge {{
        background-color: {c['bg_card_alt']};
        border: 1px solid {c['border']};
        border-radius: 6px;
        padding: 3px 8px;
        font-size: 11px;
        font-weight: 600;
        color: {c['text_secondary']};
    }}

    QLabel#StatusSuccess {{
        background-color: rgba(16, 185, 129, 0.15);
        color: #34D399;
        border: 1px solid rgba(16, 185, 129, 0.35);
        border-radius: 6px;
        padding: 3px 8px;
        font-size: 11px;
        font-weight: 700;
    }}

    QLabel#StatusWarning {{
        background-color: rgba(245, 158, 11, 0.15);
        color: #FBBF24;
        border: 1px solid rgba(245, 158, 11, 0.35);
        border-radius: 6px;
        padding: 3px 8px;
        font-size: 11px;
        font-weight: 700;
    }}
    """
