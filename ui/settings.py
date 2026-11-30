"""Provider, key, model, language, shortcut, and custom command settings."""
from __future__ import annotations

import keyring
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QMessageBox, QPushButton, QWidget)

from core.api import ChatCompletionsClient
from core.config import AppConfig
from core.key_store import ProviderKeyStore
from core.providers import PROVIDERS, default_endpoint, detect_provider
from core.translator import ConnectionWorker, ModelDiscoveryWorker
from ui.commands import CommandsDialog


# Keep workers alive if the settings dialog closes before a request completes.
_ACTIVE_MODEL_WORKERS: set[ModelDiscoveryWorker] = set()


class SettingsDialog(QDialog):
    def __init__(self, config: AppConfig, parent=None):
        super().__init__(parent)
        self.setWindowTitle("LingoScreen Settings")
        self.setMinimumWidth(560)
        self.config = config
        self._model_generation = 0
        self._keys: list[tuple[str, str]] = []
        self._worker = None
        form = QFormLayout(self)

        self.provider = QComboBox()
        self.provider.addItem("Auto-detect from URL", "auto")
        for provider_id, definition in PROVIDERS.items():
            self.provider.addItem(definition.label, provider_id)
        provider_index = self.provider.findData(config.provider)
        self.provider.setCurrentIndex(provider_index if provider_index >= 0 else self.provider.findData("auto"))
        self.url = QLineEdit(config.base_url)
        form.addRow("Provider", self.provider)
        form.addRow("API Base URL", self.url)
        self.provider_status = QLabel("")
        self.provider_status.setWordWrap(True)
        form.addRow("", self.provider_status)

        self.key_entry = QLineEdit()
        self.key_entry.setEchoMode(QLineEdit.Password)
        self.key_entry.setPlaceholderText("Paste an API key")
        self.add_key_button = QPushButton("Add Key")
        key_entry_row = QWidget()
        key_entry_layout = QHBoxLayout(key_entry_row)
        key_entry_layout.setContentsMargins(0, 0, 0, 0)
        key_entry_layout.addWidget(self.key_entry, 1)
        key_entry_layout.addWidget(self.add_key_button)
        form.addRow("API Keys", key_entry_row)
        self.key_list = QListWidget()
        self.key_list.setMaximumHeight(90)
        key_list_row = QWidget()
        key_list_layout = QHBoxLayout(key_list_row)
        key_list_layout.setContentsMargins(0, 0, 0, 0)
        key_list_layout.addWidget(self.key_list, 1)
        self.remove_key_button = QPushButton("Remove Selected")
        key_list_layout.addWidget(self.remove_key_button)
        form.addRow("Saved keys", key_list_row)

        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.NoInsert)
        self.model.setCurrentText(config.model)
        self.model.setToolTip("Choose a discovered model or type a model ID manually.")
        self.refresh_models_button = QPushButton("Refresh Models")
        model_controls = QWidget()
        model_layout = QHBoxLayout(model_controls)
        model_layout.setContentsMargins(0, 0, 0, 0)
        model_layout.addWidget(self.model, 1)
        model_layout.addWidget(self.refresh_models_button)
        form.addRow("Model", model_controls)
        self.model_status = QLabel("Choose a model or enter its ID manually.")
        self.model_status.setWordWrap(True)
        form.addRow("", self.model_status)

        self.language = QComboBox()
        self.language.setEditable(True)
        self.language.addItems(["English", "Spanish", "French", "German", "Italian", "Portuguese", "Chinese (Simplified)",
                                "Japanese", "Korean", "Arabic", "Hindi", "Urdu", "Russian", "Turkish", "Dutch", "Polish"])
        self.language.setCurrentText(config.language)
        self.hotkey = QLineEdit(config.hotkey)
        self.hotkey.setPlaceholderText("Example: Ctrl+T")
        form.addRow("Target Language", self.language)
        form.addRow("Global Shortcut", self.hotkey)

        self.commands_button = QPushButton("Manage Custom Commands…")
        self.commands_button.clicked.connect(self.manage_commands)
        form.addRow("Commands", self.commands_button)
        self.connection_status = QLabel("")
        self.connection_status.setWordWrap(True)
        self.test = QPushButton("Test Connection")
        self.test.clicked.connect(self.test_connection)
        form.addRow(self.test, self.connection_status)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

        self._model_timer = QTimer(self)
        self._model_timer.setSingleShot(True)
        self._model_timer.setInterval(650)
        self._model_timer.timeout.connect(self.refresh_models)
        self.url.textChanged.connect(self._schedule_model_discovery)
        self.provider.currentIndexChanged.connect(self._provider_changed)
        self.key_entry.returnPressed.connect(self.add_key)
        self.add_key_button.clicked.connect(self.add_key)
        self.remove_key_button.clicked.connect(self.remove_key)
        self.refresh_models_button.clicked.connect(self.refresh_models)
        self._load_provider_keys()
        self._update_provider_status()
        if self.url.text().strip() and self._keys:
            self._schedule_model_discovery()

    def _resolved_provider(self) -> str:
        chosen = self.provider.currentData()
        return detect_provider(self.url.text()) if chosen == "auto" else chosen

    def _update_provider_status(self):
        provider_id = self._resolved_provider()
        self.provider_status.setText(f"Using {PROVIDERS[provider_id].label} ({PROVIDERS[provider_id].transport}).")

    def _provider_changed(self, *_):
        provider_id = self.provider.currentData()
        if provider_id not in ("auto", "custom"):
            self.url.setText(default_endpoint(provider_id))
        self._load_provider_keys()
        self._update_provider_status()
        self._schedule_model_discovery()

    def _load_provider_keys(self):
        try:
            self._keys = ProviderKeyStore.entries(self.config, self._resolved_provider())
        except keyring.errors.KeyringError:
            self._keys = []
            self.model_status.setText("The system keyring is unavailable. Set up a keyring service to save API keys.")
        self.key_list.clear()
        for index, (key_id, secret) in enumerate(self._keys, start=1):
            suffix = secret[-4:] if len(secret) >= 4 else "••••"
            self.key_list.addItem(f"Key {index}: ••••{suffix}")
        self.remove_key_button.setEnabled(bool(self._keys))

    def add_key(self):
        try:
            provider = self._resolved_provider()
            ProviderKeyStore.add(self.config, provider, self.key_entry.text())
            self.key_entry.clear()
            self._load_provider_keys()
            self._schedule_model_discovery()
        except (ValueError, keyring.errors.KeyringError, OSError) as exc:
            QMessageBox.warning(self, "Could not save API key", str(exc))

    def remove_key(self):
        row = self.key_list.currentRow()
        if 0 <= row < len(self._keys):
            key_id = self._keys[row][0]
            try:
                ProviderKeyStore.remove(self.config, self._resolved_provider(), key_id)
                self._load_provider_keys()
                self._schedule_model_discovery()
            except (keyring.errors.KeyringError, OSError) as exc:
                QMessageBox.warning(self, "Could not remove API key", str(exc))

    def _client(self, include_model: bool = True) -> ChatCompletionsClient:
        keys = [secret for _, secret in self._keys]
        provider = self._resolved_provider()
        return ChatCompletionsClient(self.url.text(), keys[0] if keys else "",
                                     self.model.currentText() if include_model else "",
                                     provider=provider, api_keys=keys)

    def _schedule_model_discovery(self, *_):
        self._model_generation += 1
        self._model_timer.stop()
        self._update_provider_status()
        if not self.url.text().strip() or not self._keys:
            self.model_status.setText("Enter an API base URL and save an API key to discover models. You can also type a model ID manually.")
            return
        if not self.url.text().strip().startswith(("https://", "http://")):
            self.model_status.setText("Enter a URL starting with http:// or https:// to discover models.")
            return
        self.model_status.setText("Model discovery will start shortly…")
        self._model_timer.start()

    def refresh_models(self):
        self._model_timer.stop()
        self._model_generation += 1
        generation = self._model_generation
        if not self.url.text().strip().startswith(("https://", "http://")):
            self.model_status.setText("Enter a valid API base URL. You can type a model ID manually meanwhile.")
            return
        if not self._keys:
            self.model_status.setText("Save an API key to discover models. You can type a model ID manually meanwhile.")
            return
        self.model_status.setText("Fetching available models…")
        worker = ModelDiscoveryWorker(self._client(include_model=False))
        _ACTIVE_MODEL_WORKERS.add(worker)
        worker.succeeded.connect(lambda models, token=generation: self._models_loaded(token, models))
        worker.failed.connect(lambda message, token=generation: self._models_failed(token, message))
        worker.finished.connect(lambda worker=worker: _ACTIVE_MODEL_WORKERS.discard(worker))
        worker.start()

    def _models_loaded(self, generation: int, model_ids: list[str]):
        if generation != self._model_generation:
            return
        previous = self.model.currentText().strip() or self.config.model
        self.model.clear()
        self.model.addItems(model_ids)
        selected = previous if previous in model_ids else _preferred_model(model_ids)
        self.model.setCurrentText(selected)
        self.model_status.setText(f"Found {len(model_ids)} models. Selected {selected}.")

    def _models_failed(self, generation: int, message: str):
        if generation == self._model_generation:
            self.model_status.setText(message)

    def test_connection(self):
        try:
            self._validate(require_key=True, require_model=True)
        except ValueError as exc:
            self.connection_status.setText(str(exc))
            return
        self.test.setEnabled(False)
        self.connection_status.setText("Checking…")
        self._worker = ConnectionWorker(self._client())
        self._worker.succeeded.connect(self._test_ok)
        self._worker.failed.connect(self._test_failed)
        self._worker.start()

    def _test_ok(self):
        self.test.setEnabled(True)
        self.connection_status.setText("Connection successful.")

    def _test_failed(self, message):
        self.test.setEnabled(True)
        self.connection_status.setText(message)

    def manage_commands(self):
        CommandsDialog(self.config, self).exec()

    def _validate(self, require_key: bool = False, require_model: bool = False):
        if not self.url.text().strip().startswith(("https://", "http://")):
            raise ValueError("Enter a valid API URL starting with http:// or https://.")
        if require_key and not self._keys:
            raise ValueError("Save at least one API key in the keyring first.")
        if require_model and not self.model.currentText().strip():
            raise ValueError("Select or enter a model ID.")
        if not self.language.currentText().strip():
            raise ValueError("Enter a target language.")
        if not self.hotkey.text().strip():
            raise ValueError("Enter a global shortcut.")

    def accept(self):
        try:
            self._validate()
        except ValueError as exc:
            QMessageBox.warning(self, "Cannot save settings", str(exc))
            return
        self.config.provider = self.provider.currentData()
        self.config.base_url = self.url.text().strip().rstrip("/")
        self.config.model = self.model.currentText().strip()
        self.config.language = self.language.currentText().strip()
        self.config.hotkey = self.hotkey.text().strip()
        try:
            self.config.save()
        except OSError as exc:
            QMessageBox.warning(self, "Cannot save settings", f"Could not save preferences: {exc}")
            return
        super().accept()


def _preferred_model(model_ids: list[str]) -> str:
    """Prefer common chat models, then a likely text model, then provider order."""
    excluded = ("embedding", "rerank", "whisper", "moderation", "dall-e", "tts", "speech", "text-to-audio")
    candidates = [model_id for model_id in model_ids if not any(term in model_id.lower() for term in excluded)] or model_ids
    preferred_names = ("gpt-4o-mini", "gpt-4.1-mini", "gpt-4o", "gpt-4.1", "gpt-3.5-turbo")
    for name in preferred_names:
        for model_id in candidates:
            if model_id.lower() == name or model_id.lower().endswith("/" + name):
                return model_id
    for model_id in candidates:
        if "chat" in model_id.lower() or "instruct" in model_id.lower() or "mini" in model_id.lower():
            return model_id
    return candidates[0]
