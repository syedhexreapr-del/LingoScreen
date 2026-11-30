"""System tray controls."""
from pathlib import Path
from PySide6.QtWidgets import QSystemTrayIcon, QMenu, QApplication, QStyle
from PySide6.QtGui import QIcon, QClipboard
from PySide6.QtCore import QObject
from core.api import SYSTEM_PROMPT
from core.commands import BUILTIN_COMMANDS, run_offline_replacement
from core.translator import TransformWorker
from ui.translator_popup import TranslatorPopup


class TrayController:
    def __init__(self, window, config):
        self.window, self.config = window, config
        self.quick_popup = TranslatorPopup(window)
        self._workers = set()
        self.clipboard = QApplication.clipboard()
        # X11 exposes the primary selection. Wayland intentionally does not expose
        # a desktop-wide selection observer, so the user can use Ctrl+C + Ctrl+T there.
        if self.clipboard.supportsSelection():
            self.clipboard.selectionChanged.connect(self._selection_changed)
        icon_path = Path(__file__).resolve().parent.parent / "assets" / "icon.svg"
        icon = QIcon(str(icon_path)) if icon_path.exists() else QApplication.style().standardIcon(QStyle.SP_ComputerIcon)
        self.tray = QSystemTrayIcon(icon, window)
        self.tray.setToolTip("LingoScreen translator")
        menu = QMenu()
        menu.addAction("Open Translator", window.show_and_raise)
        menu.addAction("Translate Clipboard…", self.show_quick_translator)
        commands = menu.addMenu("Transform Clipboard")
        for command in BUILTIN_COMMANDS:
            action = commands.addAction(command.label)
            action.triggered.connect(lambda checked=False, item=command: self.run_clipboard_command(item.id, item.instruction))
        for command in (config.custom_commands or []):
            action = commands.addAction(command.get("name", "Custom"))
            action.triggered.connect(lambda checked=False, item=command: self.run_clipboard_command(
                "custom:" + item.get("id", ""), item.get("instruction", ""), item.get("kind") == "replace"))
        menu.addAction("Settings", self.open_settings)
        menu.addSeparator()
        menu.addAction("Exit", QApplication.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self.show_quick_translator() if reason == QSystemTrayIcon.Trigger else None)

    def show(self):
        self.tray.show()

    def open_settings(self):
        self.window.open_settings()

    def show_quick_translator(self):
        self.quick_popup.show_with_clipboard()

    def _selection_changed(self):
        if self.clipboard.supportsSelection():
            selected = self.clipboard.text(QClipboard.Mode.Selection)
            if selected.strip():
                self.quick_popup.show_with_text(selected)

    def run_clipboard_command(self, command_id, instruction, offline=False):
        from PySide6.QtWidgets import QApplication
        source = QApplication.clipboard().text()
        if not source.strip():
            self.tray.showMessage("LingoScreen", "Copy text first, then choose a command.")
            return
        if command_id == "translate":
            instruction = SYSTEM_PROMPT.format(language=self.config.language or "English")
        if offline:
            QApplication.clipboard().setText(run_offline_replacement(instruction, source))
            self.tray.showMessage("LingoScreen", "Command result copied. Paste it into your app.")
            return
        try:
            client = self.window._client()
        except Exception:
            self.tray.showMessage("LingoScreen", "Check API settings and unlock the system keyring.")
            return
        worker = TransformWorker(client, source, instruction)
        self._workers.add(worker)
        worker.succeeded.connect(lambda result: self._copy_command_result(worker, result))
        worker.failed.connect(lambda message: self.tray.showMessage("LingoScreen", message))
        worker.finished.connect(lambda worker=worker: self._workers.discard(worker))
        worker.start()

    def _copy_command_result(self, worker, result):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(result)
        self.tray.showMessage("LingoScreen", "Command result copied. Paste it into your app.")
