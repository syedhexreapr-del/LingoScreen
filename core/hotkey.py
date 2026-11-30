"""Platform global shortcut support (Win32 RegisterHotKey, X11 grabs, Wayland portal)."""
from __future__ import annotations

import os
import ast
import json
import subprocess
import sys
import threading
import uuid
from pathlib import Path
from PySide6.QtCore import QObject, QAbstractNativeEventFilter, Signal


class _WindowsFilter(QAbstractNativeEventFilter):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, event_type, message):
        import ctypes
        class MSG(ctypes.Structure):
            _fields_ = [("hwnd", ctypes.c_void_p), ("message", ctypes.c_uint), ("wParam", ctypes.c_size_t),
                        ("lParam", ctypes.c_ssize_t), ("time", ctypes.c_uint), ("pt", ctypes.c_long * 2)]
        if ctypes.cast(int(message), ctypes.POINTER(MSG)).contents.message == 0x0312:
            self.callback()
            return True, 0
        return False, 0


class HotkeyManager(QObject):
    activated = Signal()
    status_changed = Signal(str)

    def __init__(self, sequence: str, callback, status_callback):
        super().__init__()
        self.sequence, self.callback, self.status_callback = sequence, callback, status_callback
        self.activated.connect(callback)
        self.status_changed.connect(status_callback)
        self._filter = None
        self._stop = threading.Event()
        self._thread = None
        self._portal_bus = None
        self._portal_task_loop = None
        self._gnome_shortcut_active = False

    def _report(self, message: str):
        self.status_changed.emit(message)

    def start(self):
        self._stop.clear()
        if sys.platform == "win32":
            self._start_windows()
        elif sys.platform.startswith("linux"):
            session = os.environ.get("XDG_SESSION_TYPE", "").lower()
            if os.environ.get("WAYLAND_DISPLAY") or session == "wayland":
                if not self._start_gnome_shortcut():
                    self._start_wayland()
            elif os.environ.get("DISPLAY"):
                self._start_x11()
            else:
                self._report("Global shortcut unavailable; use the tray menu.")
        else:
            self._report("Global shortcuts are unsupported here; use the tray menu.")

    def _start_windows(self):
        import ctypes
        from PySide6.QtWidgets import QApplication
        parsed = _parse_hotkey(self.sequence)
        if not parsed:
            self._report("Shortcut format is unsupported. Use Ctrl+T or set another shortcut.")
            return
        modifiers, vk = parsed
        if not ctypes.windll.user32.RegisterHotKey(None, 0x4C53, modifiers, vk):
            self._report("Could not register the global shortcut. It may already be in use.")
            return
        self._filter = _WindowsFilter(self.callback)
        QApplication.instance().installNativeEventFilter(self._filter)
        self._report(f"Global shortcut active: {self.sequence}")
        self._windows_id = 0x4C53

    def _start_x11(self):
        self._thread = threading.Thread(target=self._x11_loop, daemon=True)
        self._thread.start()

    def _x11_loop(self):
        try:
            import select
            from Xlib import X, XK, display
            d = display.Display()
            parsed = _parse_hotkey(self.sequence)
            if not parsed:
                raise RuntimeError("Shortcut format is unsupported.")
            mods, vk = parsed
            keysym = XK.string_to_keysym(chr(vk).lower())
            keycode = d.keysym_to_keycode(keysym)
            if not keycode:
                raise RuntimeError("Could not map that key on this keyboard.")
            root = d.screen().root
            for extra in (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask):
                root.grab_key(keycode, mods | extra, True, X.GrabModeAsync, X.GrabModeAsync)
            d.sync()
            self._x_display, self._x_root, self._x_keycode, self._x_modifiers = d, root, keycode, mods
            self._report(f"Global shortcut active: {self.sequence}")
            while not self._stop.is_set():
                if select.select([d], [], [], .2)[0]:
                    while d.pending_events():
                        event = d.next_event()
                        if event.type == X.KeyPress and event.detail == keycode and event.state & mods == mods:
                            self.activated.emit()
            root.ungrab_key(keycode, X.AnyModifier)
            d.close()
        except Exception as exc:
            self._report(f"Global shortcut unavailable ({exc}). Use the tray menu.")

    def _start_wayland(self):
        self._thread = threading.Thread(target=self._wayland_loop, daemon=True)
        self._thread.start()

    def _start_gnome_shortcut(self) -> bool:
        """Register a GNOME-owned accelerator as a no-key-capture Wayland fallback.

        This lets GNOME invoke LingoScreen directly when a portal registration is
        rejected. The shortcut intentionally uses a dedicated custom-keybinding
        path and preserves the user's other GNOME shortcuts.
        """
        if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
            return False
        path = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/lingoscreen/"
        collection = "org.gnome.settings-daemon.plugins.media-keys"
        binding_schema = collection + ".custom-keybinding:" + path
        try:
            result = subprocess.run(["gsettings", "get", collection, "custom-keybindings"],
                                    capture_output=True, text=True, check=True, timeout=3)
            raw = result.stdout.strip()
            if raw.startswith("@as "):
                raw = raw[4:].strip()
            entries = ast.literal_eval(raw)
            if not isinstance(entries, list):
                return False
            if path not in entries:
                entries.append(path)
            launcher = Path(__file__).resolve().parent.parent / "run.sh"
            values = (
                ("name", "LingoScreen Translator"),
                ("command", f"{launcher} --quick"),
                ("binding", _portal_trigger(self.sequence)),
            )
            for key, value in values:
                subprocess.run(["gsettings", "set", binding_schema, key, json.dumps(value)],
                               capture_output=True, text=True, check=True, timeout=3)
            subprocess.run(["gsettings", "set", collection, "custom-keybindings", json.dumps(entries)],
                           capture_output=True, text=True, check=True, timeout=3)
            self._gnome_shortcut_active = True
            self._report(f"Global shortcut active through GNOME: {self.sequence}")
            return True
        except (OSError, subprocess.SubprocessError, ValueError, SyntaxError):
            return False

    def _remove_gnome_shortcut(self):
        if not self._gnome_shortcut_active:
            return
        path = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/lingoscreen/"
        collection = "org.gnome.settings-daemon.plugins.media-keys"
        try:
            result = subprocess.run(["gsettings", "get", collection, "custom-keybindings"],
                                    capture_output=True, text=True, check=True, timeout=3)
            raw = result.stdout.strip()
            if raw.startswith("@as "):
                raw = raw[4:].strip()
            entries = ast.literal_eval(raw)
            if isinstance(entries, list) and path in entries:
                entries.remove(path)
                subprocess.run(["gsettings", "set", collection, "custom-keybindings", json.dumps(entries)],
                               capture_output=True, text=True, check=True, timeout=3)
        except (OSError, subprocess.SubprocessError, ValueError, SyntaxError):
            pass
        self._gnome_shortcut_active = False

    def _wayland_loop(self):
        try:
            import asyncio
            from dbus_next.aio import MessageBus
            from dbus_next import BusType, Message, MessageType, Variant
            async def run():
                bus = await MessageBus(bus_type=BusType.SESSION).connect()
                destination = "org.freedesktop.portal.Desktop"
                portal_path = "/org/freedesktop/portal/desktop"
                pending_responses = {}
                response_futures = {}
                def response_handler(message):
                    if (message.message_type == MessageType.SIGNAL and message.interface == "org.freedesktop.portal.Request"
                            and message.member == "Response"):
                        future = response_futures.get(message.path)
                        if future and not future.done():
                            future.set_result(message.body)
                        else:
                            pending_responses[message.path] = message.body
                        return True
                    return False
                await bus.call(Message(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                                       interface="org.freedesktop.DBus", member="AddMatch", signature="s",
                                       body=["type='signal',sender='org.freedesktop.portal.Desktop',interface='org.freedesktop.portal.Request',member='Response'"]))
                bus.add_message_handler(response_handler)
                async def request(member, signature, body):
                    reply = await bus.call(Message(destination=destination, path=portal_path,
                                                   interface="org.freedesktop.portal.GlobalShortcuts",
                                                   member=member, signature=signature, body=body))
                    if reply.message_type == MessageType.ERROR:
                        raise RuntimeError("The desktop shortcut service rejected the request.")
                    path = reply.body[0]
                    future = asyncio.get_running_loop().create_future()
                    response_futures[path] = future
                    if path in pending_responses:
                        future.set_result(pending_responses.pop(path))
                    try:
                        result = await asyncio.wait_for(future, 30)
                    finally:
                        response_futures.pop(path, None)
                    if result[0] != 0:
                        raise RuntimeError("The desktop declined or cancelled shortcut registration.")
                    return result[1]
                session_reply = await request("CreateSession", "a{sv}", [{
                    "session_handle_token": Variant("s", "lingo_" + uuid.uuid4().hex[:12]),
                    "handle_token": Variant("s", "lingo_" + uuid.uuid4().hex[:12]),
                }])
                session_value = session_reply.get("session_handle") if isinstance(session_reply, dict) else None
                session = session_value.value if isinstance(session_value, Variant) else session_value
                if not session:
                    raise RuntimeError("Desktop portal did not create a shortcut session.")
                shortcuts = [["toggle", {
                    "description": Variant("s", "Show LingoScreen translator"),
                    "preferred_trigger": Variant("s", _portal_trigger(self.sequence)),
                }]]
                await request("BindShortcuts", "oa(sa{sv})sa{sv}", [session, shortcuts, "", {
                    "handle_token": Variant("s", "lingo_" + uuid.uuid4().hex[:12]),
                }])
                bus.remove_message_handler(response_handler)
                self._portal_bus = bus
                self._report("Desktop shortcut registered. You may need to approve it in the desktop prompt.")
                await bus.call(Message(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                                       interface="org.freedesktop.DBus", member="AddMatch", signature="s",
                                       body=["type='signal',sender='org.freedesktop.portal.Desktop',interface='org.freedesktop.portal.GlobalShortcuts',member='Activated'"]))
                def handler(message):
                    if (message.message_type == MessageType.SIGNAL and message.interface == "org.freedesktop.portal.GlobalShortcuts"
                            and message.member == "Activated" and len(message.body) >= 2
                            and message.body[0] == session and message.body[1] == "toggle"):
                        self.activated.emit()
                    return False
                bus.add_message_handler(handler)
                while not self._stop.is_set():
                    await asyncio.sleep(.25)
                await bus.disconnect()
            asyncio.run(run())
        except Exception as exc:
            self._report(f"Desktop global shortcut unavailable ({exc}). Use the tray menu.")

    def stop(self):
        self._stop.set()
        self._remove_gnome_shortcut()
        if sys.platform == "win32":
            try:
                import ctypes
                from PySide6.QtWidgets import QApplication
                if self._filter:
                    QApplication.instance().removeNativeEventFilter(self._filter)
                ctypes.windll.user32.UnregisterHotKey(None, 0x4C53)
            except Exception:
                pass
        if self._portal_bus:
            try:
                self._portal_bus.disconnect()
            except Exception:
                pass


def _parse_hotkey(sequence: str):
    """Parse simple Ctrl/Alt/Shift/Win plus one alphanumeric key."""
    names = {"ctrl": 0x0002 if sys.platform == "win32" else 4, "alt": 0x0001 if sys.platform == "win32" else 8,
             "shift": 0x0004 if sys.platform == "win32" else 1, "meta": 0x0008 if sys.platform == "win32" else 64,
             "win": 0x0008 if sys.platform == "win32" else 64}
    parts = [p.strip().lower() for p in sequence.split("+")]
    if len(parts) < 2 or len(parts[-1]) != 1 or parts[-1] not in "abcdefghijklmnopqrstuvwxyz0123456789" or any(p not in names for p in parts[:-1]):
        return None
    modifiers = 0
    for part in parts[:-1]:
        modifiers |= names[part]
    key = parts[-1].upper()
    return modifiers, (ord(key) if sys.platform == "win32" else ord(key.lower()))


def _portal_trigger(sequence: str) -> str:
    """Convert the supported Qt-like sequence to the portal accelerator form."""
    parts = [part.strip() for part in sequence.split("+")]
    modifier_names = {"ctrl": "Control", "alt": "Alt", "shift": "Shift", "meta": "Super", "win": "Super"}
    modifiers = [modifier_names.get(part.lower()) for part in parts[:-1]]
    if not parts or not parts[-1] or any(modifier is None for modifier in modifiers):
        return "<Control>t"
    return "".join(f"<{modifier}>" for modifier in modifiers) + parts[-1].lower()
