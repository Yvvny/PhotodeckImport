from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys


@dataclass(frozen=True)
class PidResolutionResult:
    action: str  # cancel | move_only | use_folder
    folder_path: Path | None = None


@dataclass(frozen=True)
class OrderIdResolutionResult:
    action: str  # cancel | move_only


def _scan_root_level_folders(search_root: Path) -> list[Path]:
    if not search_root.exists():
        return []
    folders: list[Path] = []
    for path in search_root.iterdir():
        if path.is_dir():
            folders.append(path)
    folders.sort(key=lambda p: str(p).casefold())
    return folders


def resolve_pid_with_ui(
    *,
    pid: str,
    order_no: str,
    preview_pdf: Path | None,
    search_root: str,
) -> PidResolutionResult | None:
    try:
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import (
            QApplication,
            QDialog,
            QHBoxLayout,
            QLabel,
            QLineEdit,
            QListWidget,
            QListWidgetItem,
            QMessageBox,
            QPushButton,
            QSplitter,
            QVBoxLayout,
            QWidget,
        )
    except Exception:
        return None

    try:
        from PyQt6.QtPdf import QPdfDocument
        from PyQt6.QtPdfWidgets import QPdfView
        has_pdf_view = True
    except Exception:
        has_pdf_view = False

    class _PidDialog(QDialog):
        def __init__(self):
            super().__init__()
            self.setWindowTitle(f"PID Not Found - {pid} ({order_no})")
            self.resize(1500, 900)
            self.result_data = PidResolutionResult(action="cancel", folder_path=None)

            root_layout = QVBoxLayout(self)
            title = QLabel(f"ORDER: {order_no}   PID: {pid}")
            title.setStyleSheet("font-size: 16px; font-weight: 600;")
            root_layout.addWidget(title)

            splitter = QSplitter(Qt.Orientation.Horizontal)
            root_layout.addWidget(splitter, stretch=1)

            # Left: PDF preview
            left = QWidget()
            left_layout = QVBoxLayout(left)
            left_layout.addWidget(QLabel("Email PDF"))
            if has_pdf_view and preview_pdf and preview_pdf.exists():
                self._pdf_doc = QPdfDocument(self)
                self._pdf_doc.load(str(preview_pdf))
                self._pdf_view = QPdfView(self)
                self._pdf_view.setDocument(self._pdf_doc)
                self._pdf_view.setPageMode(QPdfView.PageMode.MultiPage)
                self._pdf_view.setZoomMode(QPdfView.ZoomMode.FitInView)
                left_layout.addWidget(self._pdf_view, stretch=1)
            else:
                fallback = QLabel("PDF preview unavailable.\n(Will still allow folder selection.)")
                fallback.setWordWrap(True)
                left_layout.addWidget(fallback, stretch=1)
            splitter.addWidget(left)

            # Right: folder search and selection
            right = QWidget()
            right_layout = QVBoxLayout(right)
            right_layout.addWidget(QLabel("DAMY root-level folders (search + select one)"))
            self.search_input = QLineEdit()
            self.search_input.setPlaceholderText("Search folder path...")
            right_layout.addWidget(self.search_input)

            self.list_widget = QListWidget()
            right_layout.addWidget(self.list_widget, stretch=1)
            splitter.addWidget(right)
            splitter.setSizes([900, 600])

            footer = QHBoxLayout()
            self.btn_cancel = QPushButton("Cancel")
            self.btn_move_only = QPushButton("No Parse, Move Only")
            self.btn_use_folder = QPushButton("Use Selected Folder As PID")
            footer.addWidget(self.btn_cancel)
            footer.addWidget(self.btn_move_only)
            footer.addWidget(self.btn_use_folder)
            root_layout.addLayout(footer)

            self._all_folders = _scan_root_level_folders(Path(search_root))
            self._apply_filter("")

            self.search_input.textChanged.connect(self._apply_filter)
            self.list_widget.itemDoubleClicked.connect(lambda _: self._use_selected_folder())
            self.btn_cancel.clicked.connect(self._cancel)
            self.btn_move_only.clicked.connect(self._move_only)
            self.btn_use_folder.clicked.connect(self._use_selected_folder)

        def _apply_filter(self, text: str) -> None:
            query = (text or "").strip().casefold()
            self.list_widget.clear()
            for path in self._all_folders:
                raw = str(path)
                if query and query not in raw.casefold():
                    continue
                item = QListWidgetItem(raw)
                item.setData(Qt.ItemDataRole.UserRole, raw)
                self.list_widget.addItem(item)

        def _cancel(self) -> None:
            self.result_data = PidResolutionResult(action="cancel", folder_path=None)
            self.reject()

        def _move_only(self) -> None:
            self.result_data = PidResolutionResult(action="move_only", folder_path=None)
            self.accept()

        def _use_selected_folder(self) -> None:
            item = self.list_widget.currentItem()
            if not item:
                QMessageBox.warning(self, "No Selection", "Please select a folder first.")
                return
            raw_path = item.data(Qt.ItemDataRole.UserRole)
            if not raw_path:
                QMessageBox.warning(self, "Invalid Selection", "Selected folder is invalid.")
                return
            folder = Path(str(raw_path))
            if not folder.exists() or not folder.is_dir():
                QMessageBox.warning(self, "Invalid Folder", f"Folder not found:\n{folder}")
                return
            self.result_data = PidResolutionResult(action="use_folder", folder_path=folder)
            self.accept()

    app = QApplication.instance()
    created_app = app is None
    if created_app:
        app = QApplication(sys.argv[:1])

    dlg = _PidDialog()
    dlg.exec()
    result = dlg.result_data

    if created_app and app is not None:
        app.quit()

    return result


def resolve_order_id_missing_with_ui(
    *,
    preview_pdf: Path | None,
    subject: str,
) -> OrderIdResolutionResult | None:
    try:
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import (
            QApplication,
            QDialog,
            QHBoxLayout,
            QLabel,
            QPushButton,
            QSplitter,
            QVBoxLayout,
            QWidget,
        )
    except Exception:
        return None

    try:
        from PyQt6.QtPdf import QPdfDocument
        from PyQt6.QtPdfWidgets import QPdfView
        has_pdf_view = True
    except Exception:
        has_pdf_view = False

    class _OrderDialog(QDialog):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("Order ID Not Found")
            self.resize(1300, 850)
            self.result_data = OrderIdResolutionResult(action="cancel")

            root_layout = QVBoxLayout(self)
            title = QLabel("ORDER ID not found in email subject.")
            title.setStyleSheet("font-size: 16px; font-weight: 600;")
            root_layout.addWidget(title)

            splitter = QSplitter(Qt.Orientation.Horizontal)
            root_layout.addWidget(splitter, stretch=1)

            left = QWidget()
            left_layout = QVBoxLayout(left)
            left_layout.addWidget(QLabel("Email PDF"))
            if has_pdf_view and preview_pdf and preview_pdf.exists():
                self._pdf_doc = QPdfDocument(self)
                self._pdf_doc.load(str(preview_pdf))
                self._pdf_view = QPdfView(self)
                self._pdf_view.setDocument(self._pdf_doc)
                self._pdf_view.setPageMode(QPdfView.PageMode.MultiPage)
                self._pdf_view.setZoomMode(QPdfView.ZoomMode.FitInView)
                left_layout.addWidget(self._pdf_view, stretch=1)
            else:
                fallback = QLabel("PDF preview unavailable.")
                fallback.setWordWrap(True)
                left_layout.addWidget(fallback, stretch=1)
            splitter.addWidget(left)

            right = QWidget()
            right_layout = QVBoxLayout(right)
            right_layout.addWidget(QLabel("Subject"))
            subject_label = QLabel(subject or "(No Subject)")
            subject_label.setWordWrap(True)
            right_layout.addWidget(subject_label)
            right_layout.addWidget(QLabel("Choose action:"))
            right_layout.addStretch(1)
            splitter.addWidget(right)
            splitter.setSizes([900, 400])

            footer = QHBoxLayout()
            self.btn_cancel = QPushButton("Cancel")
            self.btn_move_only = QPushButton("No Parse, Move Only")
            footer.addWidget(self.btn_cancel)
            footer.addWidget(self.btn_move_only)
            root_layout.addLayout(footer)

            self.btn_cancel.clicked.connect(self._cancel)
            self.btn_move_only.clicked.connect(self._move_only)

        def _cancel(self) -> None:
            self.result_data = OrderIdResolutionResult(action="cancel")
            self.reject()

        def _move_only(self) -> None:
            self.result_data = OrderIdResolutionResult(action="move_only")
            self.accept()

    app = QApplication.instance()
    created_app = app is None
    if created_app:
        app = QApplication(sys.argv[:1])

    dlg = _OrderDialog()
    dlg.exec()
    result = dlg.result_data

    if created_app and app is not None:
        app.quit()

    return result
