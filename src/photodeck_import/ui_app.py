import logging
import re
import sys

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QTextCursor
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .config import ENABLE_MOVING, LOG_FILE
from .main import run_import
from .utils import get_logger, setup_logging

MAX_UI_LOG_LINES = 250


class LogEmitter(QObject):
    message = pyqtSignal(str)


class QtLogHandler(logging.Handler):
    def __init__(self, emitter: LogEmitter):
        super().__init__()
        self._emitter = emitter

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
        except Exception:
            msg = record.getMessage()
        self._emitter.message.emit(msg)


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Photodeck Import UI")
        self.setMinimumSize(780, 560)

        self._is_running = False
        self._qt_log_handler: QtLogHandler | None = None
        self._ui_log_lines: list[str] = []

        self.max_messages_input = QSpinBox()
        self.max_messages_input.setRange(0, 10000)
        self.max_messages_input.setValue(0)
        self.max_messages_input.setToolTip("0 means all messages")

        self.enable_moving_check = QCheckBox("Enable moving to destination label")
        self.enable_moving_check.setChecked(bool(ENABLE_MOVING))

        form = QFormLayout()
        form.addRow("Limit messages (0 = all)", self.max_messages_input)
        form.addRow("Moving", self.enable_moving_check)

        self.start_button = QPushButton("Start")
        self.start_button.clicked.connect(self._start)

        self.clear_log_button = QPushButton("Clear Log")
        self.clear_log_button.clicked.connect(self._clear_outputs)

        actions_row = QHBoxLayout()
        actions_row.addWidget(self.start_button)
        actions_row.addWidget(self.clear_log_button)

        self.status_label = QLabel("Idle")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignLeft)

        self.hint_label = QLabel("Other settings use .env / config defaults.")
        self.hint_label.setStyleSheet("color: #666;")

        self.summary_output = QTextEdit()
        self.summary_output.setReadOnly(True)
        self.summary_output.setFixedHeight(80)

        self.log_output = QTextEdit()
        self.log_output.setReadOnly(True)

        layout = QVBoxLayout()
        layout.addLayout(form)
        layout.addLayout(actions_row)
        layout.addWidget(self.hint_label)
        layout.addWidget(self.status_label)
        layout.addWidget(QLabel("Run Summary"))
        layout.addWidget(self.summary_output)
        layout.addWidget(QLabel("Live Log"))
        layout.addWidget(self.log_output, stretch=1)
        self.setLayout(layout)

        self._attach_log_handler()

    def _attach_log_handler(self) -> None:
        setup_logging(LOG_FILE)
        logger = get_logger()

        emitter = LogEmitter()
        emitter.message.connect(self._append_log)

        handler = QtLogHandler(emitter)
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s [%(levelname)s] %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
        logger.addHandler(handler)
        self._qt_log_handler = handler

    def _append_log(self, message: str) -> None:
        compact = self._compact_log_line(message)
        if not compact:
            return
        self._ui_log_lines.append(compact)
        if len(self._ui_log_lines) > MAX_UI_LOG_LINES:
            self._ui_log_lines = self._ui_log_lines[-MAX_UI_LOG_LINES:]
        self.log_output.setPlainText("\n".join(self._ui_log_lines))
        self.log_output.moveCursor(QTextCursor.MoveOperation.End)
        QApplication.processEvents()

    def _compact_log_line(self, message: str) -> str:
        raw = (message or "").strip()
        if not raw:
            return ""

        if raw.startswith("-----"):
            return ""
        lower = raw.casefold()
        if "looks like playwright was just installed or updated" in lower:
            return ""
        if "please run the following command to download new browsers" in lower:
            return ""
        if "playwright install" == lower:
            return ""
        if "<3 playwright team" in lower:
            return ""

        match = re.match(
            r"^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\s+\[(INFO|WARNING|ERROR)\]\s+(.*)$",
            raw,
        )
        level = ""
        body = raw
        if match:
            level = match.group(1)
            body = match.group(2).strip()

        body_lower = body.casefold()
        if level == "INFO":
            noisy_prefixes = (
                'source label:',
                'dest label',
                'query       :',
                'photo root  :',
                'pid search  :',
                'orders dir  :',
                'moving      :',
                'limit       :',
            )
            if body_lower.startswith(noisy_prefixes):
                return ""

        keep_markers = (
            "=== photodeck import ===",
            "found ",
            "message=",
            "order=",
            "pid=",
            "image missing",
            "moved ->",
            "move skipped",
            "done. processed=",
            "run failed",
            "excel write failed",
            "pdf write failed",
            "user chose",
            "user cancelled",
            "no root-level pid folder found",
            "multiple root-level pid folders",
            "[auth]",
        )
        should_keep = any(marker in body_lower for marker in keep_markers)
        if not should_keep and level not in ("WARNING", "ERROR"):
            return ""

        if level == "WARNING":
            return f"WARN: {body}"
        if level == "ERROR":
            return f"ERROR: {body}"
        return body

    def _clear_outputs(self) -> None:
        self.summary_output.clear()
        self._ui_log_lines.clear()
        self.log_output.clear()

    def _start(self) -> None:
        if self._is_running:
            return

        settings = {
            "enable_moving": bool(self.enable_moving_check.isChecked()),
            "max_messages": int(self.max_messages_input.value()),
        }

        self.summary_output.clear()
        self.status_label.setText("Running...")
        self.start_button.setEnabled(False)
        self._is_running = True
        QApplication.processEvents()
        try:
            report = run_import(**settings)
            self._on_done(report)
        except Exception as exc:
            self._on_failed(str(exc))
        finally:
            self._on_finished()

    def _on_failed(self, message: str) -> None:
        self._append_log(f"Run failed: {message}")

    def _on_done(self, report) -> None:
        failures = getattr(report, "failures", []) or []
        lines = [
            " | ".join(
                [
                    f'processed {getattr(report, "processed", 0)}',
                    f'moved {getattr(report, "moved", 0)}',
                    f'copied {getattr(report, "copied_images", 0)}',
                    f'pdf {getattr(report, "pdf_written", 0)}',
                    f"failures {len(failures)}",
                ]
            )
        ]
        if failures:
            lines.append("")
            for item in failures[:5]:
                lines.append(
                    f'{getattr(item, "stage", "")}: {getattr(item, "detail", "")}'
                )
            extra = len(failures) - 5
            if extra > 0:
                lines.append(f"... +{extra} more")
        self.summary_output.setPlainText("\n".join(lines))

    def _on_finished(self) -> None:
        self.status_label.setText("Idle")
        self.start_button.setEnabled(True)
        self._is_running = False


def main() -> None:
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
