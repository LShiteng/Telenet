"""Offscreen PySide6 smoke test ensuring MainWindow and all 4 pages instantiate cleanly."""

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src.core.orchestrator import RecordingOrchestrator
from src.storage.config import AppSettings, SettingsManager
from src.storage.database import Database
from src.ui.main_window import MainWindow
from src.ui.qr_login_dialog import QRLoginDialog


def test_main_window_offscreen_smoke(tmp_path: Path):
    app = QApplication.instance() or QApplication([])
    sm = SettingsManager(tmp_path / "settings.json")
    sm.save(AppSettings(output_dir=str(tmp_path / "recs")))
    db = Database(tmp_path / "ui.db")
    orch = RecordingOrchestrator(settings_manager=sm, db=db)

    win = MainWindow(db, orch)
    for idx in range(5):
        win._switch_page(idx)
    assert win.stack.count() == 5

    qr_dlg = QRLoginDialog(db, orch, auto_launch_client=False, parent=win)
    qr_dlg.close()

    win.tray.hide()
    win.close()
    app.processEvents()
