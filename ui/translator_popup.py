"""Compact clipboard translator opened by the desktop shortcut or tray."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QLabel, QPushButton,
                               QTextEdit, QVBoxLayout, QWidget)
from core.api import SYSTEM_PROMPT
from core.translator import TransformWorker


class TranslatorPopup(QWidget):
    """Small, independent translator window. On Wayland it uses copied text."""

    def __init__(self, app_window):
        super().__init__(None, Qt.Window | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.app_window = app_window
        self.config = app_window.config
        self.worker = None
        self.setWindowTitle("LingoScreen Translator")
        self.setFixedSize(390, 300)
        self.setStyleSheet("""
            QWidget { background:#111114; color:#f4f4f5; font:10pt 'Inter','Segoe UI',sans-serif; }
            QTextEdit, QComboBox { background:#1b1b20; border:1px solid #33333a; border-radius:7px; padding:7px; }
            QPushButton { background:#24242a; border:1px solid #38383f; border-radius:7px; padding:7px 11px; }
            QPushButton#primary { background:#6555e8; border-color:#6555e8; font-weight:600; }
            QLabel#status { color:#aaaab2; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(7)
        top = QHBoxLayout()
        title = QLabel("LingoScreen")
        title.setStyleSheet("font-size:13pt;font-weight:700")
        top.addWidget(title)
        top.addStretch()
        close = QPushButton("×")
        close.setFixedWidth(32)
        close.clicked.connect(self.hide)
        top.addWidget(close)
        layout.addLayout(top)
        self.source = QTextEdit()
        self.source.setReadOnly(True)
        self.source.setPlaceholderText("Copy text in another app, then open the translator.")
        self.source.setFixedHeight(70)
        layout.addWidget(self.source)
        row = QHBoxLayout()
        row.addWidget(QLabel("To"))
        self.language = QComboBox()
        self.language.setEditable(True)
        self.language.addItems(["English", "Spanish", "French", "German", "Italian", "Portuguese",
                                "Chinese (Simplified)", "Japanese", "Korean", "Arabic", "Hindi", "Urdu",
                                "Russian", "Turkish", "Dutch", "Polish"])
        self.language.setCurrentText(self.config.language or "English")
        row.addWidget(self.language, 1)
        self.translate_button = QPushButton("Translate")
        self.translate_button.setObjectName("primary")
        self.translate_button.clicked.connect(self.translate)
        row.addWidget(self.translate_button)
        layout.addLayout(row)
        self.result = QTextEdit()
        self.result.setReadOnly(True)
        self.result.setPlaceholderText("Translation")
        self.result.setFixedHeight(78)
        layout.addWidget(self.result)
        actions = QHBoxLayout()
        self.status = QLabel("Copy text first, then translate.")
        self.status.setObjectName("status")
        actions.addWidget(self.status, 1)
        self.copy_button = QPushButton("Copy")
        self.copy_button.clicked.connect(self.copy_result)
        actions.addWidget(self.copy_button)
        layout.addLayout(actions)

    def show_with_clipboard(self):
        self.show_with_text(QApplication.clipboard().text())

    def show_with_text(self, text):
        self.source.setPlainText(text)
        self.result.clear()
        self.status.setText("Ready" if self.source.toPlainText().strip() else "Copy text in another app first.")
        self._place_near_pointer()
        self.show()
        self.raise_()
        self.activateWindow()

    def _place_near_pointer(self):
        point = QCursor.pos()
        screen = QApplication.screenAt(point) or QApplication.primaryScreen()
        if screen:
            area = screen.availableGeometry()
            x = min(max(area.left(), point.x() + 12), area.right() - self.width())
            y = min(max(area.top(), point.y() + 12), area.bottom() - self.height())
            self.move(x, y)

    def translate(self):
        source = self.source.toPlainText()
        if not source.strip():
            self.status.setText("Copy text in another app first.")
            return
        try:
            client = self.app_window._client()
        except Exception:
            self.status.setText("Unlock the system keyring and check API settings.")
            return
        language = self.language.currentText().strip() or "English"
        self.config.language = language
        self.app_window.language.setCurrentText(language)
        try:
            self.config.save()
        except OSError:
            self.status.setText("Could not save target language; continuing translation.")
        self.translate_button.setEnabled(False)
        self.status.setText("Translating…")
        self.worker = TransformWorker(client, source, SYSTEM_PROMPT.format(language=language))
        self.worker.succeeded.connect(self._translated)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(lambda: setattr(self, "worker", None))
        self.worker.start()

    def _translated(self, text):
        self.result.setPlainText(text)
        self.status.setText("Translation ready")
        self.translate_button.setEnabled(True)

    def _failed(self, message):
        self.status.setText(message)
        self.translate_button.setEnabled(True)

    def copy_result(self):
        result = self.result.toPlainText()
        if result:
            QApplication.clipboard().setText(result)
            self.status.setText("Copied")

    def closeEvent(self, event):
        event.ignore()
        self.hide()
