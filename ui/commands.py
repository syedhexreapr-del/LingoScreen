"""Dialog for managing custom AI and offline replacement commands."""
from __future__ import annotations

import uuid
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QListWidget, QLineEdit, QComboBox,
                               QPlainTextEdit, QLabel, QPushButton, QMessageBox, QFormLayout)
from core.config import AppConfig


class CommandsDialog(QDialog):
    def __init__(self, config: AppConfig, parent=None):
        super().__init__(parent)
        self.config = config
        self.commands = [dict(command) for command in (config.custom_commands or [])]
        self.setWindowTitle("Custom Commands")
        self.resize(640, 400)
        root = QHBoxLayout(self)
        self.list = QListWidget()
        root.addWidget(self.list, 1)
        right = QVBoxLayout()
        root.addLayout(right, 2)
        form = QFormLayout()
        right.addLayout(form)
        self.name = QLineEdit()
        self.kind = QComboBox()
        self.kind.addItem("AI transformation", "ai")
        self.kind.addItem("Offline text replacement", "replace")
        self.instruction = QPlainTextEdit()
        self.instruction.setMinimumHeight(140)
        form.addRow("Command name", self.name)
        form.addRow("Command type", self.kind)
        form.addRow("Prompt / replacement", self.instruction)
        self.hint = QLabel("AI commands use the configured provider. Offline replacements can use {text} to include the input.")
        self.hint.setWordWrap(True)
        right.addWidget(self.hint)
        controls = QHBoxLayout()
        self.new_button = QPushButton("New")
        self.delete_button = QPushButton("Delete")
        self.save_button = QPushButton("Save Command")
        controls.addWidget(self.new_button)
        controls.addWidget(self.delete_button)
        controls.addStretch()
        controls.addWidget(self.save_button)
        right.addLayout(controls)
        self.list.currentRowChanged.connect(self._select)
        self.new_button.clicked.connect(self._new)
        self.delete_button.clicked.connect(self._delete)
        self.save_button.clicked.connect(self._save_command)
        self.kind.currentIndexChanged.connect(self._update_hint)
        self._reload_list()

    def _reload_list(self, select: int = -1):
        self.list.clear()
        for command in self.commands:
            self.list.addItem(f"{command['name']} · {'Offline' if command['kind'] == 'replace' else 'AI'}")
        if select >= 0:
            self.list.setCurrentRow(select)
        elif self.commands:
            self.list.setCurrentRow(0)
        else:
            self._clear_form()

    def _clear_form(self):
        self.name.clear()
        self.kind.setCurrentIndex(0)
        self.instruction.clear()
        self.list.clearSelection()

    def _select(self, row: int):
        if not 0 <= row < len(self.commands):
            return
        command = self.commands[row]
        self.name.setText(command["name"])
        self.kind.setCurrentIndex(self.kind.findData(command["kind"]))
        self.instruction.setPlainText(command["instruction"])

    def _new(self):
        self.list.clearSelection()
        self._clear_form()
        self.name.setFocus()

    def _delete(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.commands):
            del self.commands[row]
            self._reload_list(min(row, len(self.commands) - 1))

    def _save_command(self):
        name = self.name.text().strip()
        instruction = self.instruction.toPlainText().strip()
        kind = self.kind.currentData()
        if not name or len(name) > 60:
            QMessageBox.warning(self, "Invalid command", "Enter a command name (up to 60 characters).")
            return
        if not instruction or len(instruction) > 5000:
            QMessageBox.warning(self, "Invalid command", "Enter a prompt or replacement (up to 5000 characters).")
            return
        current = self.list.currentRow()
        if any(i != current and item["name"].casefold() == name.casefold() for i, item in enumerate(self.commands)):
            QMessageBox.warning(self, "Invalid command", "Command names must be unique.")
            return
        command = {"id": self.commands[current]["id"] if 0 <= current < len(self.commands) else uuid.uuid4().hex,
                   "name": name, "kind": kind, "instruction": instruction}
        if 0 <= current < len(self.commands):
            self.commands[current] = command
        else:
            self.commands.append(command)
        self.config.custom_commands = [dict(item) for item in self.commands]
        try:
            self.config.save()
        except OSError as exc:
            QMessageBox.warning(self, "Could not save command", f"Preferences could not be saved: {exc}")
            return
        self._reload_list(self.commands.index(command))

    def _update_hint(self):
        if self.kind.currentData() == "replace":
            self.hint.setText("Runs locally without an API key. Use {text} to insert the input, or enter a fixed replacement.")
        else:
            self.hint.setText("The instruction is sent to your selected AI provider. Return only the transformed text.")

    def accept(self):
        self.config.custom_commands = [dict(item) for item in self.commands]
        try:
            self.config.save()
        except OSError as exc:
            QMessageBox.warning(self, "Could not save commands", f"Preferences could not be saved: {exc}")
            return
        super().accept()
