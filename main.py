"""LingoScreen desktop translator entry point."""
from __future__ import annotations

import sys
import argparse
from PySide6.QtCore import QLockFile, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from core.config import AppConfig
from core.hotkey import HotkeyManager
from ui.popup import TranslatorWindow
from ui.tray import TrayController


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("LingoScreen")
    app.setOrganizationName("LingoScreen")
    app.setQuitOnLastWindowClosed(False)
    # A local server prevents two tray processes from running simultaneously.
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--background", action="store_true", help="Start hidden for desktop autostart")
    parser.add_argument("--quick", action="store_true", help="Open the compact translator with clipboard text")
    options, _ = parser.parse_known_args(sys.argv[1:])
    lock_path = AppConfig.config_path().parent / "instance.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    instance_lock = QLockFile(str(lock_path))
    if not instance_lock.tryLock(0):
        socket = QLocalSocket()
        for _ in range(10):
            socket.connectToServer("lingoscreen-single-instance")
            if socket.waitForConnected(200):
                break
            socket.abort()
        if socket.state() == QLocalSocket.ConnectedState:
            socket.write(b"quick\n" if options.quick else b"main\n")
            socket.flush()
            socket.waitForBytesWritten(1000)
            return 0
        if not instance_lock.removeStaleLockFile() or not instance_lock.tryLock(0):
            QMessageBox.critical(None, "LingoScreen", "The background instance is busy. Please try opening it again.")
            return 1
    QLocalServer.removeServer("lingoscreen-single-instance")
    server = QLocalServer()
    if not server.listen("lingoscreen-single-instance"):
        instance_lock.unlock()
        QMessageBox.critical(None, "LingoScreen", "Could not start the single-instance service.")
        return 1

    config = AppConfig.load()
    window = TranslatorWindow(config)
    tray = TrayController(window, config)
    hotkey = None
    def configure_hotkey(sequence=None):
        nonlocal hotkey
        if hotkey:
            hotkey.stop()
        hotkey = HotkeyManager(sequence or config.hotkey, tray.show_quick_translator, window.hotkey_changed)
        hotkey.start()
    window.hotkey_reconfigure = configure_hotkey
    def dispatch(connection):
        payload = bytes(connection.readAll()).decode("utf-8", "replace").strip()
        if payload == "quick":
            tray.show_quick_translator()
        elif payload == "main":
            window.show_and_raise()

    def handle_connections():
        while server.hasPendingConnections():
            connection = server.nextPendingConnection()
            connection.readyRead.connect(lambda connection=connection: dispatch(connection))
            connection.disconnected.connect(connection.deleteLater)
            # The client can send before Qt emits newConnection; drain buffered bytes too.
            QTimer.singleShot(0, lambda connection=connection: dispatch(connection))
    server.newConnection.connect(handle_connections)
    if not options.background and not options.quick:
        window.show_and_raise()
    tray.show()
    if options.quick:
        tray.show_quick_translator()
    configure_hotkey()
    app.aboutToQuit.connect(lambda: hotkey.stop() if hotkey else None)
    app.aboutToQuit.connect(instance_lock.unlock)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
