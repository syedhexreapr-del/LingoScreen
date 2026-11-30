# LingoScreen

LingoScreen is a dark themed PySide6 desktop app for translating and transforming text. It keeps its floating window, tray operation, global shortcut, background workers, and OS keyring storage.

The full desktop window uses a navigation rail with Dashboard, API Keys, Commands, and Settings pages. A separate compact translator is opened by the global shortcut and the tray's **Translate Clipboard…** action; it only shows copied source text, target language, translation, Copy, and Close.

## Providers and endpoints

- **Google Gemini** uses Google's native `models` and `generateContent` REST endpoints with the API key sent in the `x-goog-api-key` header.
- **OpenAI, Groq, and OpenRouter** use their OpenAI-compatible `/models` and `/chat/completions` endpoints with Bearer authentication.
- **Custom** supports endpoints that implement the same OpenAI-compatible request and response format. Set the API Base URL to the API root (usually ending in `/v1`).
- **Auto-detect** recognizes the known provider from the URL host. Unknown hosts use the custom OpenAI-compatible adapter. It does not guess arbitrary provider-specific protocols; Anthropic-native and other non-compatible APIs are outside the current support boundary.

Automatic model discovery runs after a URL and saved key are available, and **Refresh Models** fetches the latest IDs. If the provider does not expose a compatible model-list endpoint, LingoScreen explains that and leaves the model field editable for manual entry. The model selection is saved in preferences.

API keys are stored in the operating system keyring. Multiple keys may be added per provider. When a request receives HTTP 429, LingoScreen temporarily cools down that key and retries with another saved key. Other failures are reported without including credentials or provider response bodies. Translation and model discovery run in worker threads.

## Commands

The popup includes built-in AI commands: **Fix, Improve, Shorten, Expand, Formal, Casual, Reply, and Translate**. The target-language field is enabled for Translate. Settings → **Manage Custom Commands** lets you add AI prompts and offline text replacements. Offline replacements use `{text}` as a placeholder for the entered text, or can return a fixed replacement. Offline commands do not access the keyring or send text to a provider.

SwiftSlate command exports can be imported from Settings → **Import Commands**. The importer converts trigger/prompt/type entries into LingoScreen commands and keeps existing custom commands. You can also import from a terminal with `./.venv/bin/python scripts/import_swiftslate_commands.py "/path/to/swiftslate-commands.json"`.

## Install and run

### Linux

```sh
./scripts/install_linux.sh
./run.sh
```

The installer creates `.venv`, installs the Python dependencies, refreshes the desktop launcher under `~/.local/share/applications`, and enables background startup by creating `~/.config/autostart/lingoscreen.desktop`. The app menu opens the full application. The login entry starts hidden with `--background`. You can also run `./run.sh --background` from a terminal or start it without a terminal using `nohup ./run.sh --background >/dev/null 2>&1 &`.

### Windows

Run `scripts\install_windows.bat`, then `run.bat`. To start without a terminal window, create a shortcut to `.venv\Scripts\pythonw.exe` with the absolute path to `main.py` as its argument and set “Start in” to this project folder. `run.bat` keeps a console visible for startup diagnostics.

### Manual virtual environment

Linux/macOS: `python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt`.

Windows: `py -3.11 -m venv .venv && .venv\Scripts\python.exe -m pip install -r requirements.txt`.

## Configure

Open **API Keys** and paste a key. LingoScreen detects the provider locally from recognized key formats and fills in its standard endpoint, then discovers available models. Open **Settings** to pick the discovered model, target language, or global shortcut. **Test Connection** verifies the selected model and credentials.

Recognized keys can be detected by prefix for Gemini, Groq, OpenRouter, and OpenAI. Keys with an unknown format are stored under Custom and open the advanced endpoint setting. There is no safe general way to infer an arbitrary provider URL from an opaque API key, so LingoScreen does not send unknown keys to multiple providers to guess.

The preferences file contains provider, URL, model, language, shortcut, custom commands, and opaque keyring IDs, never the API key itself. No credentials are required to save settings or use offline replacement commands.

## Desktop behavior and shortcuts

- Default global shortcut: **Ctrl+T**. Change it in Settings if another app uses it.
- **Ctrl+Enter** runs the selected command, **Ctrl+Shift+C** copies output, and **Escape** hides the popup.
- The tray menu has **Open Translator**, **Translate Clipboard…**, built-in/custom **Transform Clipboard** commands, **Settings**, and **Exit**. Transform commands read only the clipboard after the user selects an action; successful results replace the clipboard so the user can paste them. Failed requests leave the clipboard unchanged.
- Closing either window hides it; it does not stop background operation. **Exit** ends the application. The Linux installer enables startup at login; remove `~/.config/autostart/lingoscreen.desktop` or disable LingoScreen in Startup Applications to turn that off.
- Windows uses native `RegisterHotKey`; Linux X11 uses passive X server grabs. On GNOME Wayland, LingoScreen registers its shortcut as a GNOME custom keyboard shortcut (GNOME invokes `run.sh --quick`); it falls back to the XDG Desktop Portal GlobalShortcuts interface if GNOME settings are unavailable. Ctrl+T opens the compact translator and reads the clipboard. Ctrl+T is global and can take over the browser's new-tab shortcut; change it in LingoScreen Settings if you prefer another key.
- **GNOME Wayland limitation:** desktop apps cannot monitor arbitrary keystrokes in other apps, detect every text selection, or insert generated text into another app's focused field. LingoScreen therefore does not implement automatic `?fix` triggers or automatic replacement. Use copy → Ctrl+T → Translate → Copy → paste, or choose a clipboard command from the tray. The popup is positioned near the pointer when GNOME exposes that position; it cannot reliably anchor to the selected text. The full app remains available from the app menu/tray. On X11, LingoScreen can watch the primary selection and open the compact translator when a selection changes, but text insertion still requires paste.
- `QSystemTrayIcon` visibility depends on a GNOME Shell StatusNotifier/AppIndicator extension. Debian's `gnome-shell-extension-appindicator` package is installed on the inspected machine, but GNOME Shell must reload the session before it can expose its watcher; log out and back in once. If the tray icon still does not appear, use the existing application menu launcher. The app does not install shell extensions automatically.

The app works with typed and pasted text. It does not capture the screen or perform OCR.
