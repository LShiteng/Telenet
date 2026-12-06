"""Desktop application entry point with single-instance wakeup, --minimized & rotating logs."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler

import win32api
import win32event
import winerror
from PySide6.QtWidgets import QApplication, QMessageBox

from src.core.orchestrator import RecordingOrchestrator
from src.core.sys_integration import SingleInstanceServer, signal_existing_instance
from src.storage.config import LOGS_DIR, SettingsManager
from src.storage.database import Database
from src.ui.main_window import MainWindow
from src.ui.theme import build_qss, get_theme

MUTEX_NAME = "Local\\WeMeetAutoRecorder_SingleInstance_v1"


def setup_logging() -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOGS_DIR / "app.log"
    handlers: list[logging.Handler] = [
        RotatingFileHandler(
            log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
        ),
    ]
    if sys.stdout is not None:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )


def main() -> int:
    setup_logging()
    start_minimized = "--minimized" in sys.argv

    mutex = win32event.CreateMutex(None, False, MUTEX_NAME)
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        app = QApplication(sys.argv)
        if signal_existing_instance():
            return 0
        QMessageBox.information(
            None,
            "程序已在运行",
            "多平台会议自动录屏助手已在后台运行，请检查右下角系统托盘图标。",
        )
        return 0

    app = QApplication(sys.argv)
    app.setApplicationName("WeMeetAutoRecorder")
    app.setQuitOnLastWindowClosed(False)

    settings_manager = SettingsManager()
    initial_settings = settings_manager.load()
    app.setStyleSheet(build_qss(get_theme(initial_settings.ui_theme)))
    db = Database()
    orchestrator = RecordingOrchestrator(
        settings_manager=settings_manager,
        db=db,
    )
    window = MainWindow(db, orchestrator)

    ipc_server = SingleInstanceServer()
    ipc_server.wake_requested.connect(window._show_from_tray)
    ipc_server.start()

    if not start_minimized:
        window.show()
    orchestrator.start()

    try:
        return app.exec()
    finally:
        ipc_server.stop()
        orchestrator.shutdown()
        win32api.CloseHandle(mutex)


if __name__ == "__main__":
    raise SystemExit(main())
