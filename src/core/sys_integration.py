"""Windows OS integration: autostart registry, instant single-instance wakeup, and global hotkeys."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import logging
import os
import sys
import winreg
from collections.abc import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

logger = logging.getLogger(__name__)

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "WeMeetAutoRecorder"
IPC_SERVER_NAME = "WeMeetAutoRecorder_IPC_v1"

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312

HOTKEY_TOGGLE_RECORD = 9101  # Ctrl+Alt+R
HOTKEY_BOOKMARK = 9102       # Ctrl+Alt+M
HOTKEY_TOGGLE_WINDOW = 9103  # Ctrl+Alt+H


def get_autostart_command(minimized: bool = True) -> str:
    flag = " --minimized" if minimized else ""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"{flag}'
    return f'"{sys.executable}" -m src.app{flag}'


def is_autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, RUN_VALUE_NAME)
            return bool(str(val).strip())
    except OSError:
        return False


def set_autostart_enabled(enabled: bool, minimized: bool = True) -> None:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                winreg.SetValueEx(
                    key, RUN_VALUE_NAME, 0, winreg.REG_SZ, get_autostart_command(minimized)
                )
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE_NAME)
                except FileNotFoundError:
                    pass
    except OSError as exc:
        logger.warning("Failed updating autostart registry: %s", exc)
        raise


def signal_existing_instance(timeout_ms: int = 800) -> bool:
    """Wake up the already-running instance via QLocalSocket."""
    sock = QLocalSocket()
    sock.connectToServer(IPC_SERVER_NAME)
    if not sock.waitForConnected(timeout_ms):
        return False
    try:
        sock.write(b"WAKE\n")
        sock.flush()
        sock.waitForBytesWritten(300)
        sock.disconnectFromServer()
        return True
    except Exception:
        return False


class SingleInstanceServer(QObject):
    """Listens on QLocalServer so re-launching the EXE wakes the existing window."""

    wake_requested = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._server = QLocalServer(self)
        self._server.newConnection.connect(self._on_new_connection)

    def start(self) -> bool:
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return False
        QLocalServer.removeServer(IPC_SERVER_NAME)
        ok = self._server.listen(IPC_SERVER_NAME)
        if not ok:
            logger.debug("SingleInstanceServer listen failed: %s", self._server.errorString())
        return ok

    def stop(self) -> None:
        try:
            self._server.close()
        except Exception:
            pass

    def _on_new_connection(self) -> None:
        while self._server.hasPendingConnections():
            conn = self._server.nextPendingConnection()
            if conn is not None:
                conn.readyRead.connect(conn.readAll)
                conn.waitForReadyRead(100)
                conn.close()
                conn.deleteLater()
        self.wake_requested.emit()


class GlobalHotkeyManager(QAbstractNativeEventFilter):
    """Registers system-wide Win32 hotkeys (Ctrl+Alt+R / M / H)."""

    HOTKEY_SPECS: dict[int, tuple[int, int, str]] = {
        HOTKEY_TOGGLE_RECORD: (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("R"), "Ctrl+Alt+R"),
        HOTKEY_BOOKMARK: (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("M"), "Ctrl+Alt+M"),
        HOTKEY_TOGGLE_WINDOW: (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("H"), "Ctrl+Alt+H"),
    }

    def __init__(self) -> None:
        super().__init__()
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._registered_ids: list[int] = []
        self._installed = False

    def register_all(self, callbacks: dict[int, Callable[[], None]]) -> dict[int, bool]:
        self.unregister_all()
        results: dict[int, bool] = {}
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return {k: False for k in callbacks}

        self._callbacks = dict(callbacks)
        user32 = ctypes.windll.user32
        app = QApplication.instance()
        if app is not None and not self._installed:
            app.installNativeEventFilter(self)
            self._installed = True

        for hk_id, _cb in callbacks.items():
            spec = self.HOTKEY_SPECS.get(hk_id)
            if spec is None:
                results[hk_id] = False
                continue
            mods, vk, label = spec
            try:
                ok = bool(user32.RegisterHotKey(None, hk_id, mods, vk))
                results[hk_id] = ok
                if ok:
                    self._registered_ids.append(hk_id)
                else:
                    logger.debug("RegisterHotKey %s (%s) declined by OS", hk_id, label)
            except Exception as exc:
                logger.debug("RegisterHotKey %s failed: %s", hk_id, exc)
                results[hk_id] = False
        return results

    def unregister_all(self) -> None:
        user32 = ctypes.windll.user32
        for hk_id in list(self._registered_ids):
            try:
                user32.UnregisterHotKey(None, hk_id)
            except Exception:
                pass
        self._registered_ids.clear()
        app = QApplication.instance()
        if app is not None and self._installed:
            try:
                app.removeNativeEventFilter(self)
            except Exception:
                pass
            self._installed = False

    def nativeEventFilter(self, eventType, message):  # noqa: N802, N803
        if eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    hk_id = int(msg.wParam)
                    cb = self._callbacks.get(hk_id)
                    if cb is not None:
                        QTimer.singleShot(0, cb)
                        return True, 0
            except Exception:
                pass
        return False, 0
