"""Build script to generate an ICO icon and package WeMeetAutoRecorder into a single EXE."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src.ui.theme import build_app_icon

PROJECT_ROOT = Path(__file__).resolve().parent


def generate_ico(ico_path: Path) -> None:
    ico_path.parent.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    icon = build_app_icon(recording=False)
    pixmap = icon.pixmap(64, 64)
    pixmap.save(str(ico_path), "ICO")
    app.processEvents()


def main() -> int:
    ico_path = PROJECT_ROOT / "assets" / "app.ico"
    generate_ico(ico_path)

    pyinstaller_exe = PROJECT_ROOT / ".venv" / "Scripts" / "pyinstaller.exe"
    if not pyinstaller_exe.is_file():
        print("PyInstaller not found in .venv, installing...")
        pip_exe = PROJECT_ROOT / ".venv" / "Scripts" / "pip.exe"
        subprocess.run([str(pip_exe), "install", "pyinstaller"], check=True)

    cmd = [
        str(pyinstaller_exe),
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "WeMeetAutoRecorder",
        "--icon",
        str(ico_path),
        "--exclude-module",
        "PySide6.QtWebEngineCore",
        "--exclude-module",
        "PySide6.QtWebEngineWidgets",
        "--exclude-module",
        "PySide6.QtWebEngineQuick",
        "--exclude-module",
        "PySide6.QtPdf",
        "--exclude-module",
        "PySide6.Qt3DCore",
        "--exclude-module",
        "PySide6.Qt3DRender",
        "--exclude-module",
        "PySide6.QtMultimedia",
        "--exclude-module",
        "PySide6.QtQuick",
        "--exclude-module",
        "PySide6.QtQml",
        "--hidden-import",
        "win32crypt",
        "--hidden-import",
        "win32event",
        "--hidden-import",
        "win32api",
        "--hidden-import",
        "win32gui",
        "--hidden-import",
        "win32con",
        "--hidden-import",
        "winerror",
        "--hidden-import",
        "uiautomation",
        "--hidden-import",
        "comtypes",
        "--hidden-import",
        "obsws_python",
        "--hidden-import",
        "apscheduler.triggers.date",
        "--hidden-import",
        "apscheduler.triggers.cron",
        "--hidden-import",
        "apscheduler.executors.pool",
        "--hidden-import",
        "apscheduler.jobstores.memory",
        str(PROJECT_ROOT / "src" / "app.py"),
    ]
    print("Running:", " ".join(cmd))
    res = subprocess.run(cmd, cwd=str(PROJECT_ROOT), check=False)
    if res.returncode == 0:
        out_exe = PROJECT_ROOT / "dist" / "WeMeetAutoRecorder.exe"
        if out_exe.is_file():
            size_mb = out_exe.stat().st_size / (1024 * 1024)
            print(f"\n[OK] Built standalone EXE: {out_exe} ({size_mb:.1f} MB)")
    return res.returncode


if __name__ == "__main__":
    raise SystemExit(main())
