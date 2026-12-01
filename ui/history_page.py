"""Advanced Download Manager & Persistent SQLite Download History page."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.database import DatabaseManager
from app.manager import DownloadManager, DownloadTaskRecord
from app.progress import format_bytes
from ui.components.cards import DownloadTaskRow
from ui.components.layouts import FlowLayout
from ui.components.thumbnail_loader import ThumbnailLoader
from ui.theme import build_scrollable_page, load_svg_icon

DeleteChoice = Literal["cancel", "history_only", "delete_files"]


def prompt_delete_confirmation(
    parent: QWidget,
    item_count: int,
    has_active: bool = False,
) -> DeleteChoice:
    """Show explicit two-option deletion confirmation dialog."""
    box = QMessageBox(parent)
    box.setWindowTitle("Confirm Download Deletion")
    box.setIcon(QMessageBox.Icon.Warning)

    active_note = (
        "\n\nActive downloads in the selection will be safely stopped before removal."
        if has_active
        else ""
    )
    box.setText(
        f"You are about to delete {item_count} download item(s).\n"
        f"Choose whether to remove only the history record(s) or also delete downloaded files from disk."
        f"{active_note}"
    )

    history_btn = box.addButton("Remove from history only", QMessageBox.ButtonRole.AcceptRole)
    disk_btn = box.addButton("Delete downloaded files from disk", QMessageBox.ButtonRole.DestructiveRole)
    cancel_btn = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel_btn)

    box.exec()
    clicked = box.clickedButton()
    if clicked == history_btn:
        return "history_only"
    if clicked == disk_btn:
        return "delete_files"
    return "cancel"


class HistoryPage(QWidget):
    """Centralized Download Manager view with bulk selection, pause/resume, deletion, and history."""

    def __init__(
        self,
        db: DatabaseManager,
        manager: DownloadManager,
        thumb_loader: ThumbnailLoader | None = None,
    ) -> None:
        super().__init__()
        self.db = db
        self.manager = manager
        self.thumb_loader = thumb_loader
        self._task_rows: dict[str, DownloadTaskRow] = {}

        self._build_ui()
        self.manager.task_added.connect(self._on_task_added)
        self.manager.task_updated.connect(self._on_task_updated)
        self.manager.task_paused.connect(self._on_task_updated)
        self.manager.task_completed.connect(self._on_task_finished)
        self.manager.task_failed.connect(self._on_task_finished)
        self.manager.task_cancelled.connect(self._on_task_finished)
        self.manager.task_deleted.connect(self._on_task_deleted)
        self.manager.selection_changed.connect(self._on_selection_changed)

        self._load_existing_tasks()
        self.refresh_history()

    def _build_ui(self) -> None:
        layout = build_scrollable_page(self, margins=(28, 24, 28, 28), spacing=18)

        title = QLabel("Download Manager & History")
        title.setObjectName("PageTitle")
        title.setWordWrap(True)
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        subtitle = QLabel(
            "Select items to pause, resume, cancel, or delete. Monitor speed, ETA, and persistent history."
        )
        subtitle.setObjectName("PageSubtitle")
        subtitle.setWordWrap(True)
        subtitle.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # Selection Controls Header
        controls_card = QFrame()
        controls_card.setObjectName("Card")
        controls_col = QVBoxLayout(controls_card)
        controls_col.setContentsMargins(18, 16, 18, 16)
        controls_col.setSpacing(12)

        top_bar = FlowLayout(margin=0, h_spacing=10, v_spacing=8)
        self.select_all_cb = QCheckBox("Select All")
        self.select_all_cb.clicked.connect(self._on_select_all_clicked)

        self.deselect_all_btn = QPushButton("Deselect All")
        self.deselect_all_btn.clicked.connect(self.manager.deselect_all)

        self.selected_counter_lbl = QLabel("Selected: 0 of 0")
        self.selected_counter_lbl.setObjectName("Badge")

        self.clear_completed_btn = QPushButton("Clear Completed")
        self.clear_completed_btn.clicked.connect(self.manager.clear_completed)

        top_bar.addWidget(self.select_all_cb)
        top_bar.addWidget(self.deselect_all_btn)
        top_bar.addWidget(self.selected_counter_lbl)
        top_bar.addWidget(self.clear_completed_btn)
        controls_col.addLayout(top_bar)

        # Bulk Action Toolbar (shown when >= 1 item selected)
        self.bulk_bar = QFrame()
        self.bulk_bar.setStyleSheet(
            "background-color: rgba(99, 102, 241, 0.10); border: 1px solid rgba(99, 102, 241, 0.35); border-radius: 8px;"
        )
        bulk_row = FlowLayout(self.bulk_bar, margin=10, h_spacing=8, v_spacing=8)

        bulk_lbl = QLabel("Bulk Actions:")
        bulk_lbl.setStyleSheet("font-weight: 700; padding: 6px 4px;")

        self.bulk_pause_btn = QPushButton("Pause Selected")
        self.bulk_pause_btn.setIcon(load_svg_icon("pause", "#E2E8F0", 14))
        self.bulk_pause_btn.clicked.connect(self.manager.pause_selected)

        self.bulk_resume_btn = QPushButton("Resume Selected")
        self.bulk_resume_btn.setObjectName("SecondaryButton")
        self.bulk_resume_btn.setIcon(load_svg_icon("play", "#FFFFFF", 14))
        self.bulk_resume_btn.clicked.connect(self.manager.resume_selected)

        self.bulk_cancel_btn = QPushButton("Cancel Selected")
        self.bulk_cancel_btn.setObjectName("DangerButton")
        self.bulk_cancel_btn.setIcon(load_svg_icon("cancel", "#FDA4AF", 14))
        self.bulk_cancel_btn.clicked.connect(self.manager.cancel_selected)

        self.bulk_delete_btn = QPushButton("Delete Selected")
        self.bulk_delete_btn.setObjectName("DangerButton")
        self.bulk_delete_btn.setIcon(load_svg_icon("trash", "#FDA4AF", 14))
        self.bulk_delete_btn.clicked.connect(self._on_delete_selected_clicked)

        bulk_row.addWidget(bulk_lbl)
        bulk_row.addWidget(self.bulk_pause_btn)
        bulk_row.addWidget(self.bulk_resume_btn)
        bulk_row.addWidget(self.bulk_cancel_btn)
        bulk_row.addWidget(self.bulk_delete_btn)
        self.bulk_bar.hide()
        controls_col.addWidget(self.bulk_bar)

        layout.addWidget(controls_card)

        # Download List Container
        self.queue_empty_lbl = QLabel("No downloads in the manager queue yet.")
        self.queue_empty_lbl.setStyleSheet("color: #64748B; padding: 14px;")

        self.queue_card = QFrame()
        self.queue_card.setObjectName("Card")
        self.queue_layout = QVBoxLayout(self.queue_card)
        self.queue_layout.setContentsMargins(16, 16, 16, 16)
        self.queue_layout.setSpacing(12)
        self.queue_layout.addWidget(self.queue_empty_lbl)
        layout.addWidget(self.queue_card)

        # Persistent History Section
        hist_lbl = QLabel("Persistent Download History (SQLite)")
        hist_lbl.setObjectName("SectionTitle")
        hist_lbl.setWordWrap(True)
        hist_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(hist_lbl)

        hist_header = FlowLayout(margin=0, h_spacing=10, v_spacing=8)

        self.search_input = QLineEdit()
        self.search_input.setMinimumWidth(220)
        self.search_input.setPlaceholderText("Search by title, URL, or format...")
        self.search_input.textChanged.connect(self.refresh_history)

        self.status_filter = QComboBox()
        self.status_filter.addItems(["All", "Completed", "Failed", "Cancelled"])
        self.status_filter.currentTextChanged.connect(self.refresh_history)

        clear_hist_btn = QPushButton("Clear History")
        clear_hist_btn.setObjectName("DangerButton")
        clear_hist_btn.clicked.connect(self._on_clear_history)

        hist_header.addWidget(self.search_input)
        hist_header.addWidget(self.status_filter)
        hist_header.addWidget(clear_hist_btn)
        layout.addLayout(hist_header)

        self.history_table = QTableWidget(0, 7)
        self.history_table.setHorizontalHeaderLabels(
            ["Title", "Type", "Format", "Size", "Date (UTC)", "Status", "Details / Location"]
        )
        self.history_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.history_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.history_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.history_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.history_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.history_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.history_table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        self.history_table.verticalHeader().setVisible(False)
        self.history_table.verticalHeader().setDefaultSectionSize(38)
        self.history_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.history_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.history_table.setMinimumHeight(240)
        self.history_table.cellDoubleClicked.connect(self._on_row_double_clicked)
        layout.addWidget(self.history_table)

        footer_row = FlowLayout(margin=0, h_spacing=10, v_spacing=8)
        open_btn = QPushButton("Open Selected Folder")
        open_btn.setIcon(load_svg_icon("folder", "#E2E8F0", 15))
        open_btn.clicked.connect(self._on_open_selected_folder)

        del_btn = QPushButton("Delete Selected Row")
        del_btn.clicked.connect(self._on_delete_selected_row)

        footer_row.addWidget(open_btn)
        footer_row.addWidget(del_btn)
        layout.addLayout(footer_row)

        layout.addStretch()

    def _load_existing_tasks(self) -> None:
        tasks = self.manager.get_all_tasks()
        # get_all_tasks returns newest-first; insert in reverse so newest ends up at index 0
        for rec in reversed(tasks):
            self._insert_task_row(rec)
        selected_count = sum(1 for t in tasks if t.selected)
        self._on_selection_changed(selected_count, len(tasks))

    def _insert_task_row(self, record: DownloadTaskRecord) -> None:
        if record.task_id in self._task_rows:
            self._task_rows[record.task_id].update_state(record)
            return

        self.queue_empty_lbl.hide()
        row = DownloadTaskRow(record, thumb_loader=self.thumb_loader)
        row.selection_toggled.connect(self.manager.set_task_selected)
        row.pause_clicked.connect(self.manager.pause_task)
        row.resume_clicked.connect(self.manager.resume_task)
        row.cancel_clicked.connect(self.manager.cancel_task)
        row.retry_clicked.connect(self.manager.retry_task)
        row.delete_clicked.connect(self._on_single_delete_clicked)
        row.open_folder_clicked.connect(self._open_path_folder)
        self._task_rows[record.task_id] = row
        self.queue_layout.insertWidget(0, row)

    def _on_task_added(self, record: DownloadTaskRecord) -> None:
        self._insert_task_row(record)

    def _on_task_updated(self, record: DownloadTaskRecord) -> None:
        row = self._task_rows.get(record.task_id)
        if row:
            row.update_state(record)

    def _on_task_finished(self, record: DownloadTaskRecord) -> None:
        self._on_task_updated(record)
        self.refresh_history()

    def _on_task_deleted(self, task_id: str) -> None:
        widget = self._task_rows.pop(task_id, None)
        if widget is not None:
            self.queue_layout.removeWidget(widget)
            widget.deleteLater()
        if not self._task_rows:
            self.queue_empty_lbl.show()
        self.refresh_history()

    def _on_select_all_clicked(self, checked: bool) -> None:
        if checked:
            self.manager.select_all()
        else:
            self.manager.deselect_all()

    def _on_selection_changed(self, selected: int, total: int) -> None:
        self.selected_counter_lbl.setText(f"Selected: {selected} of {total}")
        self.bulk_bar.setVisible(selected > 0)

        self.select_all_cb.blockSignals(True)
        self.select_all_cb.setChecked(total > 0 and selected == total)
        self.select_all_cb.blockSignals(False)

    def _on_single_delete_clicked(self, task_id: str) -> None:
        rec = self.manager.get_task(task_id)
        if not rec:
            return
        has_active = rec.status in {"queued", "fetching", "downloading", "converting"}
        choice = prompt_delete_confirmation(self, item_count=1, has_active=has_active)
        if choice == "cancel":
            return
        self.manager.delete_task(task_id, delete_file=(choice == "delete_files"))

    def _on_delete_selected_clicked(self) -> None:
        selected = self.manager.get_selected_tasks()
        if not selected:
            return
        has_active = any(
            rec.status in {"queued", "fetching", "downloading", "converting"} for rec in selected
        )
        choice = prompt_delete_confirmation(self, item_count=len(selected), has_active=has_active)
        if choice == "cancel":
            return
        self.manager.delete_selected(delete_files=(choice == "delete_files"))

    def refresh_history(self) -> None:
        """Reload SQLite download history rows matching search & status filter."""
        records = self.db.get_history(
            limit=200,
            status_filter=self.status_filter.currentText(),
            search=self.search_input.text(),
        )
        self.history_table.setRowCount(len(records))
        for row_idx, rec in enumerate(records):
            title_item = QTableWidgetItem(rec.video_title)
            title_item.setData(Qt.ItemDataRole.UserRole, rec.id)
            title_item.setData(Qt.ItemDataRole.UserRole + 1, rec.file_location)

            self.history_table.setItem(row_idx, 0, title_item)
            self.history_table.setItem(
                row_idx, 1, QTableWidgetItem(rec.download_type.replace("_", " ").title())
            )
            self.history_table.setItem(row_idx, 2, QTableWidgetItem(rec.file_format.upper()))
            self.history_table.setItem(row_idx, 3, QTableWidgetItem(format_bytes(rec.filesize_bytes)))
            self.history_table.setItem(row_idx, 4, QTableWidgetItem(rec.download_date))

            status_item = QTableWidgetItem(rec.status.capitalize())
            if rec.status == "completed":
                status_item.setForeground(Qt.GlobalColor.green)
            elif rec.status in {"failed", "cancelled"}:
                status_item.setForeground(Qt.GlobalColor.red)
            self.history_table.setItem(row_idx, 5, status_item)

            detail = rec.error_details if rec.error_details else rec.file_location
            self.history_table.setItem(row_idx, 6, QTableWidgetItem(detail))

    def _on_row_double_clicked(self, row: int, _col: int) -> None:
        item = self.history_table.item(row, 0)
        if item:
            loc = str(item.data(Qt.ItemDataRole.UserRole + 1) or "")
            if loc:
                self._open_path_folder(loc)

    def _on_open_selected_folder(self) -> None:
        row = self.history_table.currentRow()
        if row < 0:
            return
        item = self.history_table.item(row, 0)
        if item:
            loc = str(item.data(Qt.ItemDataRole.UserRole + 1) or "")
            if loc:
                self._open_path_folder(loc)

    def _on_delete_selected_row(self) -> None:
        row = self.history_table.currentRow()
        if row < 0:
            return
        item = self.history_table.item(row, 0)
        if item:
            rec_id = int(item.data(Qt.ItemDataRole.UserRole))
            self.db.delete_history_record(rec_id)
            self.refresh_history()
            self.manager.stats_changed.emit()

    def _on_clear_history(self) -> None:
        reply = QMessageBox.question(
            self,
            "Clear Download History",
            "Are you sure you want to delete all download history records? Downloaded files on disk will not be removed.",
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.db.clear_history()
            self.refresh_history()
            self.manager.stats_changed.emit()

    @staticmethod
    def _open_path_folder(raw_path: str) -> None:
        path = Path(raw_path)
        folder = path.parent if path.is_file() or path.suffix else path
        if folder.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
