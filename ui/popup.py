"""Main LingoScreen window with dashboard and dedicated management pages."""
from __future__ import annotations

import json
from pathlib import Path

import keyring
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QMessageBox, QPushButton, QProgressBar, QStackedWidget,
    QTextEdit, QVBoxLayout, QWidget,
)

from core.api import ChatCompletionsClient, SYSTEM_PROMPT
from core.commands import (BUILTIN_COMMANDS, convert_swiftslate_commands,
                           merge_imported_commands, run_offline_replacement)
from core.config import AppConfig
from core.key_store import ProviderKeyStore
from core.providers import PROVIDERS, default_endpoint, detect_provider, detect_provider_from_api_key
from core.translator import ConnectionWorker, ModelDiscoveryWorker, TransformWorker
from ui.commands import CommandsDialog


class TranslatorWindow(QWidget):
    """Topmost desktop window with a dashboard and dedicated settings sections."""

    def __init__(self, config: AppConfig):
        super().__init__()
        self.config = config
        self.hotkey_reconfigure = None
        self._worker = None
        self._workers: set = set()
        self._api_keys: list[tuple[str, str]] = []
        self.setWindowTitle("LingoScreen")
        self.setWindowFlags(Qt.Window)
        self.resize(1040, 740)
        self.setMinimumSize(820, 600)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        rail = QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(200)
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(18, 24, 18, 18)
        rail_layout.setSpacing(10)
        brand = QLabel("LingoScreen")
        brand.setObjectName("brand")
        rail_layout.addWidget(brand)
        rail_layout.addSpacing(24)
        self.nav_buttons: list[QPushButton] = []
        for label, page_id in (("⌂   Dashboard", "dashboard"), ("▣   API Keys", "keys"),
                               ("☷   Commands", "commands"), ("⚙   Settings", "settings")):
            button = QPushButton(label)
            button.setObjectName("navButton")
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, selected=page_id: self.navigate(selected))
            rail_layout.addWidget(button)
            self.nav_buttons.append(button)
        rail_layout.addStretch()
        self.rail_status = QLabel("●  Ready")
        self.rail_status.setObjectName("railStatus")
        rail_layout.addWidget(self.rail_status)
        root.addWidget(rail)

        main = QVBoxLayout()
        main.setContentsMargins(30, 24, 30, 22)
        main.setSpacing(18)
        root.addLayout(main, 1)
        self.page_heading = QLabel("Dashboard")
        self.page_heading.setObjectName("pageHeading")
        main.addWidget(self.page_heading)
        self.pages = QStackedWidget()
        main.addWidget(self.pages, 1)
        self.status = QLabel("Ready")
        self.status.setObjectName("status")
        main.addWidget(self.status)

        self._build_dashboard()
        self._build_api_keys_page()
        self._build_commands_page()
        self._build_settings_page()
        self.navigate("dashboard")
        self.setStyleSheet(_DARK_STYLE)

        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.translate)
        QShortcut(QKeySequence("Ctrl+Shift+C"), self, activated=self.copy_translation)
        QShortcut(QKeySequence("Ctrl+Q"), self, activated=QApplication.quit)
        QShortcut(QKeySequence("Escape"), self, activated=self.hide)
        self._populate_commands()
        self._load_keys()
        self._sync_dashboard_status()

    def _card(self, layout: QVBoxLayout, title: str, description: str = "") -> QVBoxLayout:
        card = QFrame()
        card.setObjectName("card")
        box = QVBoxLayout(card)
        box.setContentsMargins(18, 16, 18, 16)
        box.setSpacing(10)
        if title:
            heading = QLabel(title)
            heading.setObjectName("cardHeading")
            box.addWidget(heading)
        if description:
            note = QLabel(description)
            note.setObjectName("muted")
            note.setWordWrap(True)
            box.addWidget(note)
        layout.addWidget(card)
        return box

    def _new_page(self) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(16)
        self.pages.addWidget(page)
        return page, page_layout

    def _build_dashboard(self):
        self.dashboard_page, layout = self._new_page()
        self.service_card = self._card(layout, "Service status")
        self.service_status = QLabel("●  Ready")
        self.service_status.setObjectName("activeStatus")
        self.service_card.addWidget(self.service_status)
        self.service_summary = QLabel("")
        self.service_summary.setObjectName("muted")
        self.service_card.addWidget(self.service_summary)

        how_to = self._card(layout, "How to use")
        how_to.addWidget(QLabel("1. Paste or type text below.\n2. Choose a command and target language.\n3. Select Run Command and copy the result."))

        translation = self._card(layout, "Text translator")
        command_row = QHBoxLayout()
        command_row.addWidget(QLabel("Command"))
        self.command = QComboBox()
        self.command.currentIndexChanged.connect(self._command_changed)
        command_row.addWidget(self.command, 1)
        command_row.addWidget(QLabel("Target language"))
        self.language = QComboBox()
        self.language.setEditable(True)
        self.language.addItems(["English", "Spanish", "French", "German", "Italian", "Portuguese",
                                "Chinese (Simplified)", "Japanese", "Korean", "Arabic", "Hindi", "Urdu",
                                "Russian", "Turkish", "Dutch", "Polish"])
        self.language.setCurrentText(self.config.language)
        command_row.addWidget(self.language, 1)
        translation.addLayout(command_row)
        self.input = QTextEdit()
        self.input.setPlaceholderText("Paste or type text here…")
        self.input.setMinimumHeight(90)
        translation.addWidget(self.input)
        actions = QHBoxLayout()
        self.translate_btn = QPushButton("Run Command")
        self.translate_btn.setObjectName("primary")
        self.translate_btn.clicked.connect(self.translate)
        actions.addWidget(self.translate_btn)
        actions.addStretch()
        translation.addLayout(actions)
        self.output = QTextEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("Your result will appear here…")
        self.output.setMinimumHeight(110)
        translation.addWidget(self.output)
        result_actions = QHBoxLayout()
        self.copy_btn = QPushButton("Copy Result")
        self.copy_btn.clicked.connect(self.copy_translation)
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(self.clear)
        result_actions.addWidget(self.copy_btn)
        result_actions.addWidget(self.clear_btn)
        result_actions.addStretch()
        translation.addLayout(result_actions)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        layout.addWidget(self.progress)
        layout.addStretch()

    def _build_api_keys_page(self):
        self.keys_page, layout = self._new_page()
        layout.addWidget(QLabel("Paste a provider API key. Recognized providers are detected automatically."), 0)
        card = self._card(layout, "Add an API key", "Keys are stored in your operating system keyring and never written to the preferences file.")
        key_row = QHBoxLayout()
        self.key_entry = QLineEdit()
        self.key_entry.setEchoMode(QLineEdit.Password)
        self.key_entry.setPlaceholderText("API key")
        self.key_entry.returnPressed.connect(self.add_api_key)
        key_row.addWidget(self.key_entry, 1)
        self.add_key_button = QPushButton("Detect Provider & Add Key")
        self.add_key_button.setObjectName("primary")
        self.add_key_button.clicked.connect(self.add_api_key)
        key_row.addWidget(self.add_key_button)
        card.addLayout(key_row)
        provider_row = QHBoxLayout()
        provider_row.addWidget(QLabel("If not detected"))
        self.key_provider_choice = QComboBox()
        self.key_provider_choice.addItem("Choose automatically from key", "auto")
        for provider_id, definition in PROVIDERS.items():
            self.key_provider_choice.addItem(definition.label, provider_id)
        provider_row.addWidget(self.key_provider_choice, 1)
        card.addLayout(provider_row)
        self.key_message = QLabel("")
        self.key_message.setWordWrap(True)
        self.key_message.setObjectName("muted")
        card.addWidget(self.key_message)
        self.key_detection_status = QLabel("Provider detection checks the key format locally; it does not send your key to candidate providers.")
        self.key_detection_status.setObjectName("muted")
        card.addWidget(self.key_detection_status)

        saved = self._card(layout, "Saved keys")
        saved_row = QHBoxLayout()
        self.key_list = QListWidget()
        self.key_list.setMaximumHeight(230)
        saved_row.addWidget(self.key_list, 1)
        self.remove_key_button = QPushButton("Remove selected")
        self.remove_key_button.clicked.connect(self.remove_api_key)
        saved_row.addWidget(self.remove_key_button, 0, Qt.AlignTop)
        saved.addLayout(saved_row)
        layout.addStretch()
        self.key_entry.textChanged.connect(self._preview_api_key_provider)

    def _build_commands_page(self):
        self.commands_page, layout = self._new_page()
        card = self._card(layout, "Built-in commands", "Run these from the Dashboard command selector.")
        for command in BUILTIN_COMMANDS:
            row = QHBoxLayout()
            name = QLabel(command.label)
            name.setObjectName("commandName")
            row.addWidget(name, 1)
            description = QLabel("Translation" if command.id == "translate" else command.instruction)
            description.setObjectName("muted")
            description.setWordWrap(True)
            row.addWidget(description, 3)
            card.addLayout(row)
        custom_card = self._card(layout, "Your commands", "AI commands use the selected provider. Offline replacements stay on this device.")
        self.custom_command_list = QListWidget()
        self.custom_command_list.setMaximumHeight(190)
        custom_card.addWidget(self.custom_command_list)
        manage = QPushButton("Manage Custom Commands…")
        manage.clicked.connect(self.manage_commands)
        custom_card.addWidget(manage, 0, Qt.AlignLeft)
        layout.addStretch()

    def _build_settings_page(self):
        self.settings_page, layout = self._new_page()
        self.provider_summary = QLabel("")
        self.provider_summary.setObjectName("muted")
        layout.addWidget(self.provider_summary)

        self.advanced_toggle = QPushButton("▸  Advanced provider and endpoint")
        self.advanced_toggle.setCheckable(True)
        layout.addWidget(self.advanced_toggle)
        self.advanced_panel = QWidget()
        advanced_layout = QVBoxLayout(self.advanced_panel)
        advanced_layout.setContentsMargins(0, 0, 0, 0)
        self.advanced_panel.setVisible(False)
        provider_card = self._card(advanced_layout, "Provider override", "Usually detected from the API key. Change these only for an unrecognized provider or a custom-compatible endpoint.")
        self.settings_provider = QComboBox()
        self.settings_provider.addItem("Auto-detect from URL", "auto")
        for provider_id, definition in PROVIDERS.items():
            self.settings_provider.addItem(definition.label, provider_id)
        index = self.settings_provider.findData(self.config.provider)
        self.settings_provider.setCurrentIndex(index if index >= 0 else self.settings_provider.findData("auto"))
        provider_card.addWidget(self.settings_provider)
        self.base_url = QLineEdit(self.config.base_url)
        self.base_url.setPlaceholderText("https://provider.example/v1")
        provider_card.addWidget(QLabel("API Base URL"))
        provider_card.addWidget(self.base_url)
        self.provider_info = QLabel("")
        self.provider_info.setObjectName("muted")
        provider_card.addWidget(self.provider_info)
        layout.addWidget(self.advanced_panel)
        self.advanced_toggle.toggled.connect(self._toggle_advanced_settings)

        model_card = self._card(layout, "Model", "Choose a discovered model or type a model ID manually.")
        model_row = QHBoxLayout()
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.NoInsert)
        self.model.setCurrentText(self.config.model)
        model_row.addWidget(self.model, 1)
        self.refresh_models_button = QPushButton("Refresh Models")
        self.refresh_models_button.clicked.connect(self.refresh_models)
        model_row.addWidget(self.refresh_models_button)
        model_card.addLayout(model_row)
        self.model_status = QLabel("Model discovery starts when an API key is available.")
        self.model_status.setObjectName("muted")
        self.model_status.setWordWrap(True)
        model_card.addWidget(self.model_status)

        preferences = self._card(layout, "Preferences")
        preference_row = QHBoxLayout()
        self.settings_language = QComboBox()
        self.settings_language.setEditable(True)
        self.settings_language.addItems(["English", "Spanish", "French", "German", "Italian", "Portuguese",
                                         "Chinese (Simplified)", "Japanese", "Korean", "Arabic", "Hindi", "Urdu",
                                         "Russian", "Turkish", "Dutch", "Polish"])
        self.settings_language.setCurrentText(self.config.language)
        self.hotkey = QLineEdit(self.config.hotkey)
        self.hotkey.setPlaceholderText("Ctrl+T")
        preference_row.addWidget(QLabel("Target language"))
        preference_row.addWidget(self.settings_language, 1)
        preference_row.addWidget(QLabel("Global shortcut"))
        preference_row.addWidget(self.hotkey, 1)
        preferences.addLayout(preference_row)
        setting_actions = QHBoxLayout()
        self.test_button = QPushButton("Test Connection")
        self.test_button.clicked.connect(self.test_connection)
        setting_actions.addWidget(self.test_button)
        setting_actions.addStretch()
        self.save_button = QPushButton("Save Settings")
        self.save_button.setObjectName("primary")
        self.save_button.clicked.connect(self.save_settings)
        setting_actions.addWidget(self.save_button)
        preferences.addLayout(setting_actions)
        self.connection_status = QLabel("")
        self.connection_status.setWordWrap(True)
        self.connection_status.setObjectName("muted")
        preferences.addWidget(self.connection_status)

        backup = self._card(layout, "Backup & restore", "Export or import your custom commands as a JSON file. API keys are never included.")
        backup_row = QHBoxLayout()
        export_button = QPushButton("Export Commands")
        export_button.clicked.connect(self.export_commands)
        import_button = QPushButton("Import Commands")
        import_button.clicked.connect(self.import_commands)
        backup_row.addWidget(export_button)
        backup_row.addWidget(import_button)
        backup.addLayout(backup_row)
        version = QLabel("LingoScreen · Desktop")
        version.setObjectName("muted")
        version.setAlignment(Qt.AlignCenter)
        layout.addWidget(version)
        layout.addStretch()

        self._model_timer = QTimer(self)
        self._model_timer.setSingleShot(True)
        self._model_timer.setInterval(600)
        self._model_timer.timeout.connect(self.refresh_models)
        self.base_url.textChanged.connect(self._schedule_model_discovery)
        self.settings_provider.currentIndexChanged.connect(self._settings_provider_changed)
        self._update_provider_info()

    def navigate(self, page_id: str):
        items = {"dashboard": (self.dashboard_page, "Dashboard"), "keys": (self.keys_page, "API Keys"),
                 "commands": (self.commands_page, "Commands"), "settings": (self.settings_page, "Settings")}
        page, title = items[page_id]
        self.pages.setCurrentWidget(page)
        self.page_heading.setText(title)
        for button in self.nav_buttons:
            button.setChecked(button.text().strip().endswith(title))
        if page_id == "keys":
            self._load_keys()
        elif page_id == "commands":
            self._refresh_custom_commands()
        elif page_id == "settings":
            self._schedule_model_discovery()

    def _configured_provider(self) -> str:
        return detect_provider(self.config.base_url) if self.config.provider == "auto" else self.config.provider

    def _settings_resolved_provider(self) -> str:
        selected = self.settings_provider.currentData()
        return detect_provider(self.base_url.text()) if selected == "auto" else selected

    def _update_provider_info(self):
        provider = self._settings_resolved_provider()
        definition = PROVIDERS[provider]
        self.provider_info.setText(f"Using {definition.label} · {definition.transport}")
        if hasattr(self, "provider_summary"):
            if provider == "custom":
                self.provider_summary.setText("Provider: Custom compatible API · advanced endpoint required")
            else:
                self.provider_summary.setText(f"Provider: {definition.label} · endpoint detected automatically")

    def _toggle_advanced_settings(self, expanded: bool):
        self.advanced_panel.setVisible(expanded)
        self.advanced_toggle.setText("▾  Advanced provider and endpoint" if expanded
                                     else "▸  Advanced provider and endpoint")

    def _settings_provider_changed(self, *_):
        provider = self.settings_provider.currentData()
        if provider not in ("auto", "custom"):
            self.base_url.setText(default_endpoint(provider))
        elif provider == "custom" and self.config.provider != "custom":
            self.base_url.clear()
        self._update_provider_info()
        self._schedule_model_discovery()

    def _load_keys(self, *_):
        provider = self._configured_provider()
        try:
            self._api_keys = ProviderKeyStore.entries(self.config, provider)
            self.key_message.setText("Keys are secured by your system keyring.")
        except keyring.errors.KeyringError:
            self._api_keys = []
            self.key_message.setText("No usable system keyring was found. Unlock your desktop keyring, then try again.")
        self.key_list.clear()
        for number, (_, secret) in enumerate(self._api_keys, 1):
            suffix = secret[-4:] if len(secret) >= 4 else "••••"
            self.key_list.addItem(f"API key {number}   ·••••{suffix}")
        self.remove_key_button.setEnabled(bool(self._api_keys))
        self._sync_dashboard_status()

    def add_api_key(self):
        secret = self.key_entry.text().strip()
        if not secret:
            self.key_message.setText("Paste an API key first.")
            return
        provider = detect_provider_from_api_key(secret)
        if provider is None:
            selected_provider = self.key_provider_choice.currentData()
            provider = selected_provider if selected_provider not in (None, "auto") else "custom"
        endpoint = default_endpoint(provider)
        try:
            ProviderKeyStore.add(self.config, provider, secret)
            self.config.provider = provider
            self.config.base_url = endpoint
            self.config.save()
            self.settings_provider.setCurrentIndex(self.settings_provider.findData(provider))
            self.base_url.setText(endpoint)
            self.key_entry.clear()
            self._load_keys()
            self._schedule_model_discovery()
            if provider == "custom":
                self.key_message.setText("Key saved. This key format does not identify its provider. Choose the provider above and add the key again, or set a custom API Base URL in Settings.")
                self.advanced_toggle.setChecked(True)
                self.navigate("settings")
            else:
                source = "Detected" if detect_provider_from_api_key(secret) else "Using selected provider"
                self.key_message.setText(f"{source}: {PROVIDERS[provider].label}. Discovering its available models…")
            self.status.setText(f"Key saved for {PROVIDERS[provider].label}.")
        except ValueError as exc:
            self.key_message.setText(str(exc))
        except keyring.errors.KeyringError:
            self.key_message.setText("Could not access the system keyring. Unlock or configure your desktop keyring.")
        except OSError:
            self.key_message.setText("Could not save the API key reference to application settings.")

    def remove_api_key(self):
        row = self.key_list.currentRow()
        if not 0 <= row < len(self._api_keys):
            return
        provider = self._configured_provider()
        try:
            ProviderKeyStore.remove(self.config, provider, self._api_keys[row][0])
            self._load_keys()
            self.status.setText("API key removed.")
        except keyring.errors.KeyringError:
            self.key_message.setText("Could not access the system keyring to remove that key.")
        except OSError:
            self.key_message.setText("Could not update application settings.")

    def _keys_for(self, provider: str) -> list[str]:
        return [secret for _, secret in ProviderKeyStore.entries(self.config, provider)]

    def _preview_api_key_provider(self, secret: str):
        provider = detect_provider_from_api_key(secret)
        if provider:
            self.key_detection_status.setText(f"Detected provider: {PROVIDERS[provider].label}")
        elif secret.strip():
            selected = self.key_provider_choice.currentData()
            if selected not in (None, "auto"):
                self.key_detection_status.setText(f"Key format is unrecognized. It will be sent only to the provider you selected: {PROVIDERS[selected].label}.")
            else:
                self.key_detection_status.setText("Provider cannot be identified from this key's text. Choose its provider above; its endpoint will be filled automatically.")
        else:
            self.key_detection_status.setText("Provider detection checks the key format locally; it does not send your key to candidate providers.")

    def _client(self, include_model: bool = True) -> ChatCompletionsClient:
        provider = self._settings_resolved_provider()
        keys = self._keys_for(provider)
        return ChatCompletionsClient(self.base_url.text(), keys[0] if keys else "",
                                     self.model.currentText() if include_model else "",
                                     provider=provider, api_keys=keys)

    def _schedule_model_discovery(self, *_):
        if not hasattr(self, "_model_timer"):
            return
        self._model_timer.stop()
        if not self.base_url.text().strip().startswith(("http://", "https://")):
            self.model_status.setText("Enter an API URL to discover models; manual model entry is still available.")
            return
        try:
            keys = self._keys_for(self._settings_resolved_provider())
        except keyring.errors.KeyringError:
            self.model_status.setText("Unlock or configure the system keyring to discover models.")
            return
        if not keys:
            self.model_status.setText("Add an API key on the API Keys page to discover models.")
            return
        self.model_status.setText("Model discovery will start shortly…")
        self._model_timer.start()

    def refresh_models(self):
        self._model_timer.stop()
        try:
            client = self._client(include_model=False)
        except keyring.errors.KeyringError:
            self.model_status.setText("Unlock or configure the system keyring to discover models.")
            return
        if not client.api_keys:
            self.model_status.setText("Add an API key on the API Keys page. You can still enter a model ID manually.")
            return
        self.model_status.setText("Fetching models…")
        worker = ModelDiscoveryWorker(client)
        self._workers.add(worker)
        worker.succeeded.connect(self._models_loaded)
        worker.failed.connect(lambda message: self.model_status.setText(message))
        worker.finished.connect(lambda worker=worker: self._workers.discard(worker))
        worker.start()

    def _models_loaded(self, model_ids: list[str]):
        previous = self.model.currentText().strip() or self.config.model
        self.model.clear()
        self.model.addItems(model_ids)
        selected = previous if previous in model_ids else _preferred_model(model_ids)
        if selected:
            self.model.setCurrentText(selected)
        self.model_status.setText(f"Found {len(model_ids)} models. Selected {selected or 'a model'}.")

    def test_connection(self):
        try:
            client = self._client()
        except keyring.errors.KeyringError:
            self.connection_status.setText("Unlock or configure the system keyring first.")
            return
        if not client.api_keys:
            self.connection_status.setText("Add an API key on the API Keys page first.")
            return
        if not client.model:
            self.connection_status.setText("Select or enter a model first.")
            return
        self.test_button.setEnabled(False)
        self.connection_status.setText("Checking connection…")
        worker = ConnectionWorker(client)
        self._workers.add(worker)
        worker.succeeded.connect(lambda: self._connection_done("Connection successful."))
        worker.failed.connect(lambda message: self._connection_done(message))
        worker.finished.connect(lambda worker=worker: self._workers.discard(worker))
        worker.start()

    def _connection_done(self, message: str):
        self.test_button.setEnabled(True)
        self.connection_status.setText(message)

    def save_settings(self):
        url = self.base_url.text().strip().rstrip("/")
        language = self.settings_language.currentText().strip()
        hotkey = self.hotkey.text().strip()
        if not url.startswith(("http://", "https://")):
            self.connection_status.setText("Enter a valid API Base URL starting with http:// or https://.")
            return
        if not language or not hotkey:
            self.connection_status.setText("Target language and global shortcut cannot be empty.")
            return
        self.config.provider = self.settings_provider.currentData()
        self.config.base_url = url
        self.config.model = self.model.currentText().strip()
        self.config.language = language
        self.config.hotkey = hotkey
        try:
            self.config.save()
        except OSError:
            self.connection_status.setText("Could not save preferences to the application settings file.")
            return
        self.language.setCurrentText(language)
        self._sync_dashboard_status()
        self.apply_hotkey_config()
        self.status.setText("Settings saved.")
        self.connection_status.setText("Settings saved.")

    def export_commands(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export Commands", "lingoscreen-commands.json", "JSON files (*.json)")
        if not path:
            return
        try:
            Path(path).write_text(json.dumps(self.config.custom_commands or [], indent=2), encoding="utf-8")
            self.status.setText("Commands exported.")
        except OSError as exc:
            QMessageBox.warning(self, "Export failed", f"Could not write the file: {exc}")

    def import_commands(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import Commands", "", "JSON files (*.json)")
        if not path:
            return
        try:
            commands = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(commands, list):
                raise ValueError
            if commands and all(isinstance(item, dict) and "trigger" in item and "prompt" in item
                               for item in commands):
                imported = convert_swiftslate_commands(commands)
                self.config.custom_commands = merge_imported_commands(self.config.custom_commands or [], imported)
                message = f"Imported {len(imported)} SwiftSlate commands. Existing commands were kept."
            elif all(_valid_command(item) for item in commands):
                self.config.custom_commands = commands
                message = f"Imported {len(commands)} LingoScreen commands."
            else:
                raise ValueError
            self.config.save()
            self._populate_commands()
            self._refresh_custom_commands()
            self.status.setText(message)
        except (OSError, ValueError, TypeError):
            QMessageBox.warning(self, "Import failed", "Choose a valid LingoScreen or SwiftSlate command JSON file.")

    def _populate_commands(self):
        current = self.command.currentData()
        self.command.clear()
        for item in BUILTIN_COMMANDS:
            self.command.addItem(item.label, item.id)
        for item in self.config.custom_commands or []:
            self.command.addItem(item.get("name", "Custom"), "custom:" + item.get("id", ""))
        index = self.command.findData(current)
        self.command.setCurrentIndex(index if index >= 0 else 0)
        self._command_changed()
        self._refresh_custom_commands()

    def _refresh_custom_commands(self):
        if not hasattr(self, "custom_command_list"):
            return
        self.custom_command_list.clear()
        for item in self.config.custom_commands or []:
            mode = "Offline replacement" if item.get("kind") == "replace" else "AI command"
            self.custom_command_list.addItem(f"{item.get('name', 'Custom')}   ·   {mode}")
        if not self.config.custom_commands:
            self.custom_command_list.addItem("No custom commands yet.")
    def _command_changed(self, *_):
        if not hasattr(self, "language"):
            return
        translating = self.command.currentData() == "translate"
        self.language.setEnabled(translating)
        self.translate_btn.setText("Translate" if translating else "Run Command")

    def translate(self):
        text = self.input.toPlainText()
        if not text.strip():
            self.status.setText("Enter text to transform.")
            return
        selected = self.command.currentData()
        custom = next((item for item in (self.config.custom_commands or [])
                       if selected == "custom:" + item.get("id", "")), None)
        builtin = next((item for item in BUILTIN_COMMANDS if item.id == selected), None)
        instruction = custom.get("instruction", "") if custom else (builtin.instruction if builtin else "")
        if custom and custom.get("kind") == "replace":
            self.output.setPlainText(run_offline_replacement(instruction, text))
            self._finish("Completed offline. Text was not sent to an API.")
            return
        if selected == "translate":
            self.config.language = self.language.currentText().strip() or "English"
            instruction = SYSTEM_PROMPT.format(language=self.config.language)
        try:
            client = self._client()
        except keyring.errors.KeyringError:
            self.status.setText("The system keyring is unavailable. Unlock or configure a keyring service.")
            return
        self.translate_btn.setEnabled(False)
        self.progress.show()
        self.status.setText("Working…")
        self._worker = TransformWorker(client, text, instruction)
        self._worker.succeeded.connect(self._translated)
        self._worker.failed.connect(self._failed)
        self._worker.start()

    def manage_commands(self):
        dialog = CommandsDialog(self.config, self)
        dialog.exec()
        self._populate_commands()

    def _sync_dashboard_status(self):
        try:
            keys = self._keys_for(self._configured_provider())
            key_count = len(keys)
            self.service_status.setText("●  Active" if key_count else "●  Setup needed")
            self.service_summary.setText(f"Provider: {PROVIDERS[self._configured_provider()].label}    ·    {key_count} API key(s) configured")
            self.rail_status.setText("●  Ready" if key_count else "●  Add an API key")
        except keyring.errors.KeyringError:
            self.service_status.setText("●  Keyring unavailable")
            self.service_summary.setText("Unlock or configure your desktop keyring to use AI commands.")
            self.rail_status.setText("●  Keyring unavailable")

    def _translated(self, text: str):
        self.output.setPlainText(text)
        self._finish("Command complete.")

    def _failed(self, message: str):
        self._finish(message)

    def _finish(self, message: str):
        self.progress.hide()
        self.translate_btn.setEnabled(True)
        self.status.setText(message)

    def copy_translation(self):
        text = self.output.toPlainText()
        if text:
            QApplication.clipboard().setText(text)
            self.status.setText("Result copied to clipboard.")

    def clear(self):
        self.input.clear()
        self.output.clear()
        self.status.setText("Ready")

    def show_and_raise(self):
        if not self.isVisible():
            screen = QApplication.primaryScreen()
            if screen:
                self.move(screen.availableGeometry().center() - self.rect().center())
        self.show()
        self.raise_()
        self.activateWindow()

    def open_settings(self):
        self.navigate("settings")
        self.show_and_raise()

    def apply_hotkey_config(self):
        if self.hotkey_reconfigure:
            self.hotkey_reconfigure(self.config.hotkey)

    def hotkey_changed(self, message: str):
        self.status.setText(message)

    def closeEvent(self, event):
        event.ignore()
        self.hide()


def _valid_command(item) -> bool:
    return (isinstance(item, dict) and isinstance(item.get("id"), str) and bool(item["id"])
            and isinstance(item.get("name"), str) and bool(item["name"].strip())
            and item.get("kind") in ("ai", "replace")
            and isinstance(item.get("instruction"), str) and bool(item["instruction"].strip()))


def _preferred_model(model_ids: list[str]) -> str:
    excluded = ("embedding", "rerank", "whisper", "moderation", "dall-e", "tts", "speech", "text-to-audio")
    candidates = [name for name in model_ids if not any(term in name.lower() for term in excluded)] or model_ids
    for preferred in ("gpt-4o-mini", "gpt-4.1-mini", "gemini-2.5-flash", "gpt-4o", "gpt-4.1"):
        for model_id in candidates:
            if model_id.lower() == preferred or model_id.lower().endswith("/" + preferred):
                return model_id
    return next((name for name in candidates if "chat" in name.lower() or "mini" in name.lower()),
                candidates[0] if candidates else "")


_DARK_STYLE = """
QWidget { background:#080809; color:#f3f3f4; font:10pt 'Inter','Segoe UI',sans-serif; }
QLabel { background:transparent; }
QFrame#rail { background:#0d0d0f; border-right:1px solid #202023; }
QLabel#brand { color:#ffffff; font-size:18pt; font-weight:700; }
QLabel#pageHeading { color:#ffffff; font-size:21pt; font-weight:700; }
QLabel#cardHeading { color:#f6f6f7; font-size:12pt; font-weight:650; }
QLabel#muted, QLabel#status { color:#929297; }
QLabel#activeStatus { color:#77d98a; font-weight:650; }
QLabel#commandName { color:#ededf0; font-weight:600; }
QLabel#railStatus { color:#c5a900; font-size:9pt; }
QFrame#card { background:#111113; border:1px solid #1f1f22; border-radius:12px; }
QPushButton { background:#1b1b1e; border:1px solid #29292d; border-radius:8px; padding:9px 13px; color:#eeeeef; }
QPushButton:hover { background:#26262a; }
QPushButton:checked { background:#252528; border:1px solid #3a3a3e; color:#ffffff; }
QPushButton#navButton { text-align:left; padding:11px 12px; border-color:transparent; background:transparent; }
QPushButton#navButton:checked { background:#1c1c1f; border-color:#2b2b2f; }
QPushButton#primary { background:#f1f1f1; color:#111111; font-weight:650; border:0; }
QPushButton#primary:hover { background:#d9d9db; }
QTextEdit, QLineEdit, QComboBox, QListWidget { background:#0b0b0d; border:1px solid #252529; border-radius:8px; padding:9px; selection-background-color:#6f5c00; }
QComboBox::drop-down { border:0; width:24px; }
QProgressBar { border:0; background:#222225; border-radius:3px; height:6px; text-align:center; }
QProgressBar::chunk { background:#e1c500; border-radius:3px; }
"""
