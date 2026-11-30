"""Local offline checks for providers, commands, preferences, and clipboard behavior."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from core import api
from core.api import ChatCompletionsClient, SYSTEM_PROMPT, TranslationError
from core.commands import BUILTIN_COMMANDS, run_offline_replacement
from core.config import AppConfig
from core.hotkey import HotkeyManager, _parse_hotkey
from core.key_store import ProviderKeyStore
from core.providers import detect_provider_from_api_key
from ui.popup import TranslatorWindow
from ui.settings import SettingsDialog, _preferred_model
from ui.translator_popup import TranslatorPopup


class LingoScreenChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _response(self, payload, status=200, headers=None):
        response = MagicMock(ok=status < 400, status_code=status, headers=headers or {})
        response.json.return_value = payload
        return response

    def test_openai_compatible_request_and_response_format(self):
        response = self._response({"choices": [{"message": {"content": "Hola"}}]})
        with patch("core.api.requests.post", return_value=response) as post:
            client = ChatCompletionsClient("https://example.test/v1", "private-token", "model-x", provider="openai")
            self.assertEqual(client.translate("Hello", "Spanish"), "Hola")
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://example.test/v1/chat/completions")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer private-token")
        self.assertEqual(kwargs["json"]["model"], "model-x")
        self.assertIn(SYSTEM_PROMPT.format(language="Spanish"), kwargs["json"]["messages"][0]["content"])
        self.assertEqual(json.loads(kwargs["json"]["messages"][1]["content"])["source_text"], "Hello")

    def test_compact_translator_is_separate_and_loads_clipboard_text(self):
        window = TranslatorWindow(AppConfig())
        popup = TranslatorPopup(window)
        QApplication.clipboard().setText("selected clipboard text")
        popup.show_with_clipboard()
        self.assertEqual(popup.source.toPlainText(), "selected clipboard text")
        self.assertLessEqual(popup.width(), 420)
        self.assertLessEqual(popup.height(), 320)
        self.assertEqual(popup.translate_button.text(), "Translate")
        self.assertEqual(popup.copy_button.text(), "Copy")
        self.assertFalse(hasattr(popup, "settings_button"))
        popup.hide()
        popup.deleteLater()
        window.deleteLater()

    def test_groq_openrouter_and_custom_compatible_transport(self):
        response = self._response({"choices": [{"message": {"content": "done"}}]})
        for provider, base, extra_header in (
            ("groq", "https://api.groq.com/openai/v1", None),
            ("openrouter", "https://openrouter.ai/api/v1", "X-Title"),
            ("custom", "https://my-provider.test/v1", None),
        ):
            with self.subTest(provider=provider), patch("core.api.requests.post", return_value=response) as post:
                client = ChatCompletionsClient(base, "secret", "m", provider=provider)
                self.assertEqual(client.generate("improve it", "hello"), "done")
                self.assertEqual(post.call_args.args[0], base + "/chat/completions")
                if extra_header:
                    self.assertEqual(post.call_args.kwargs["headers"][extra_header], "LingoScreen")

    def test_model_discovery_request_ids_and_preferred_default(self):
        response = self._response({"data": [{"id": "model-z"}, {"id": "gpt-4o-mini"}, {"id": "model-z"}]})
        with patch("core.api.requests.get", return_value=response) as get:
            client = ChatCompletionsClient("https://provider.test/v1/", "hidden-key", "", provider="groq")
            self.assertEqual(client.list_models(), ["model-z", "gpt-4o-mini"])
        self.assertEqual(get.call_args.args[0], "https://provider.test/v1/models")
        self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Bearer hidden-key")
        self.assertEqual(_preferred_model(["text-embedding-3-small", "gpt-4o-mini"]), "gpt-4o-mini")

    def test_gemini_native_models_and_generate_content(self):
        models = self._response({"models": [{"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
                                            {"name": "models/embed-x", "supportedGenerationMethods": ["embedContent"]}]})
        generated = self._response({"candidates": [{"content": {"parts": [{"text": "Bonjour"}]}}]})
        with patch("core.api.requests.get", return_value=models) as get, patch("core.api.requests.post", return_value=generated) as post:
            client = ChatCompletionsClient("https://generativelanguage.googleapis.com/v1beta", "gem-secret", "gemini-2.5-flash", provider="gemini")
            self.assertEqual(client.list_models(), ["gemini-2.5-flash"])
            self.assertEqual(client.translate("Hello", "French"), "Bonjour")
        self.assertEqual(get.call_args.kwargs["headers"]["x-goog-api-key"], "gem-secret")
        self.assertTrue(post.call_args.args[0].endswith("/models/gemini-2.5-flash:generateContent"))
        self.assertEqual(post.call_args.kwargs["headers"]["x-goog-api-key"], "gem-secret")

    def test_rate_limit_fallback_and_safe_error(self):
        api._RATE_LIMITS.clear()
        api._ROTATION_INDEX.clear()
        limited = self._response({}, 429, {"Retry-After": "90"})
        success = self._response({"choices": [{"message": {"content": "ok"}}]})
        client = ChatCompletionsClient("https://rotate.test/v1", "first-private", "m", provider="custom",
                                       api_keys=["first-private", "second-private"])
        with patch("core.api.requests.post", side_effect=[limited, success]) as post:
            self.assertEqual(client.generate("fix", "bad"), "ok")
        self.assertEqual(post.call_count, 2)
        self.assertIn("first-private", post.call_args_list[0].kwargs["headers"]["Authorization"])
        self.assertIn("second-private", post.call_args_list[1].kwargs["headers"]["Authorization"])
        with patch("core.api.requests.post", return_value=limited):
            with self.assertRaises(TranslationError) as error:
                ChatCompletionsClient("https://no-fallback.test/v1", "only-secret", "m", provider="openai").generate("fix", "x")
        self.assertNotIn("only-secret", str(error.exception))

    def test_invalid_key_response_does_not_include_key_or_body(self):
        response = self._response({}, 401)
        response.text = "body contains top-secret-key"
        with patch("core.api.requests.post", return_value=response):
            with self.assertRaises(TranslationError) as error:
                ChatCompletionsClient("https://api.test/v1", "top-secret-key", "m").generate("fix", "x")
        self.assertNotIn("top-secret-key", str(error.exception))

    def test_model_discovery_failure_allows_manual_entry(self):
        response = self._response({}, 404)
        response.text = "response mentions hidden-key"
        with patch("core.api.requests.get", return_value=response):
            with self.assertRaises(TranslationError) as error:
                ChatCompletionsClient("https://provider.test/v1", "hidden-key", "", provider="custom").list_models()
        self.assertIn("manually", str(error.exception))
        self.assertNotIn("hidden-key", str(error.exception))

    def test_settings_auto_loads_models_after_url_and_key_available(self):
        response = self._response({"data": [{"id": "gpt-4o-mini"}, {"id": "custom-chat-model"}]})
        dialog = SettingsDialog(AppConfig(base_url="", model="saved-model"))
        dialog._keys = [("id", "private-entry-key")]
        with patch("core.api.requests.get", return_value=response) as get:
            dialog.url.setText("https://provider.test/v1")
            loop = QEventLoop()
            QTimer.singleShot(1800, loop.quit)
            loop.exec()
        self.assertEqual(get.call_count, 1)
        self.assertEqual(dialog.model.count(), 2)
        self.assertEqual(dialog.model.currentText(), "gpt-4o-mini")
        self.assertIn("Found 2 models", dialog.model_status.text())
        dialog.close()

    def test_keyring_storage_saves_only_opaque_id_to_preferences(self):
        config = AppConfig()
        with patch("core.key_store.keyring.set_password") as set_secret, \
             patch("core.key_store.keyring.get_password", return_value=None), \
             patch.object(config, "save"):
            key_id = ProviderKeyStore.add(config, "groq", "secret-value")
        set_secret.assert_called_once_with("LingoScreen", f"groq:{key_id}", "secret-value")
        self.assertEqual(config.key_ids["groq"], [key_id])
        self.assertNotIn("secret-value", json.dumps(config.key_ids))

    def test_offline_replacement_and_required_builtins(self):
        self.assertEqual(run_offline_replacement("Before: {text}!", "example"), "Before: example!")
        self.assertEqual(run_offline_replacement("Fixed response", "ignored"), "Fixed response")
        required = {"fix", "improve", "shorten", "expand", "formal", "casual", "reply", "translate"}
        self.assertTrue(required.issubset({command.id for command in BUILTIN_COMMANDS}))

    def test_popup_runs_custom_replacement_without_keyring_or_network(self):
        config = AppConfig(custom_commands=[{"id": "replace-1", "name": "Template", "kind": "replace",
                                            "instruction": "Hello, {text}!"}])
        window = TranslatorWindow(config)
        window.input.setPlainText("friend")
        window.command.setCurrentIndex(window.command.findData("custom:replace-1"))
        with patch("ui.popup.ProviderKeyStore.entries", side_effect=AssertionError("offline command touched keyring")), \
             patch("core.api.requests.post", side_effect=AssertionError("offline command touched network")):
            window.translate()
        self.assertEqual(window.output.toPlainText(), "Hello, friend!")
        self.assertIn("offline", window.status.text().lower())
        window.deleteLater()

    def test_desktop_navigation_contains_dashboard_keys_commands_and_settings(self):
        window = TranslatorWindow(AppConfig())
        for page_id, page, title in (
            ("dashboard", window.dashboard_page, "Dashboard"),
            ("keys", window.keys_page, "API Keys"),
            ("commands", window.commands_page, "Commands"),
            ("settings", window.settings_page, "Settings"),
        ):
            window.navigate(page_id)
            self.assertIs(window.pages.currentWidget(), page)
            self.assertEqual(window.page_heading.text(), title)
        self.assertFalse(hasattr(window, "key_provider"))
        self.assertEqual(window.add_key_button.text(), "Detect Provider & Add Key")
        self.assertTrue(window.advanced_panel.isHidden())
        self.assertFalse(window.model.isHidden())
        self.assertTrue(window.model.isEditable())
        window.deleteLater()

    def test_provider_is_detected_locally_from_recognized_key_prefixes(self):
        self.assertEqual(detect_provider_from_api_key("sk-or-v1-example"), "openrouter")
        self.assertEqual(detect_provider_from_api_key("gsk_example"), "groq")
        self.assertEqual(detect_provider_from_api_key("AIzaExample"), "gemini")
        self.assertEqual(detect_provider_from_api_key("sk-proj-example"), "openai")
        self.assertIsNone(detect_provider_from_api_key("provider-token"))

    def test_key_page_adds_recognized_key_and_sets_its_default_endpoint(self):
        config = AppConfig()
        window = TranslatorWindow(config)
        window.key_entry.setText("gsk_fake-test-key")
        with patch("ui.popup.ProviderKeyStore.add"), patch.object(config, "save"), \
             patch.object(window, "_load_keys"), patch.object(window, "_schedule_model_discovery"):
            window.add_api_key()
        self.assertEqual(config.provider, "groq")
        self.assertEqual(config.base_url, "https://api.groq.com/openai/v1")
        self.assertEqual(window.settings_provider.currentData(), "groq")
        window.deleteLater()

    def test_unknown_key_is_saved_as_custom_without_guessing_an_endpoint(self):
        config = AppConfig()
        window = TranslatorWindow(config)
        window.key_entry.setText("opaque-provider-token")
        with patch("ui.popup.ProviderKeyStore.add"), patch.object(config, "save"), \
             patch.object(window, "_load_keys"), patch.object(window, "_schedule_model_discovery"):
            window.add_api_key()
        self.assertEqual(config.provider, "custom")
        self.assertEqual(config.base_url, "")
        self.assertIn("API Base URL", window.key_message.text())
        window.deleteLater()

    def test_new_settings_page_saves_provider_model_language_and_hotkey(self):
        config = AppConfig()
        window = TranslatorWindow(config)
        window.settings_provider.setCurrentIndex(window.settings_provider.findData("groq"))
        window.model.setCurrentText("llama-3.3-70b-versatile")
        window.settings_language.setCurrentText("Urdu")
        window.hotkey.setText("Ctrl+Shift+L")
        with patch.object(config, "save"), patch.object(window, "apply_hotkey_config"):
            window.save_settings()
        self.assertEqual(config.provider, "groq")
        self.assertEqual(config.base_url, "https://api.groq.com/openai/v1")
        self.assertEqual(config.model, "llama-3.3-70b-versatile")
        self.assertEqual(config.language, "Urdu")
        self.assertEqual(config.hotkey, "Ctrl+Shift+L")
        self.assertEqual(window.connection_status.text(), "Settings saved.")
        window.deleteLater()

    def test_settings_persistence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            with patch.object(AppConfig, "config_path", return_value=path):
                config = AppConfig(base_url="https://provider.test/v1", model="demo", language="Klingon", hotkey="Ctrl+Shift+L")
                config.save()
                loaded = AppConfig.load()
            self.assertEqual(loaded, config)
            self.assertNotIn("api_key", json.loads(path.read_text(encoding="utf-8")))

    def test_clipboard_copy(self):
        window = TranslatorWindow(AppConfig())
        window.output.setPlainText("Copied text")
        window.copy_translation()
        self.assertEqual(QApplication.clipboard().text(), "Copied text")
        window.deleteLater()

    def test_hotkey_parser(self):
        self.assertIsNotNone(_parse_hotkey("Ctrl+T"))
        self.assertIsNone(_parse_hotkey("T"))

    def test_gnome_wayland_shortcut_uses_shell_keybinding(self):
        manager = HotkeyManager("Ctrl+T", lambda: None, lambda _: None)
        completed = MagicMock(stdout="@as []\n")
        with patch.dict("os.environ", {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus"}), \
             patch("core.hotkey.subprocess.run", return_value=completed) as run:
            self.assertTrue(manager._start_gnome_shortcut())
            self.assertIn("custom-keybinding", run.call_args_list[1].args[0][2])
            self.assertEqual(run.call_args_list[3].args[0][3], "binding")
            self.assertEqual(run.call_args_list[3].args[0][4], '"<Control>t"')
            manager.stop()


if __name__ == "__main__":
    unittest.main()
