"""Windows system tray icon, menu, and desktop notifications."""

from __future__ import annotations

import os
from collections.abc import Callable

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QSystemTrayIcon, QWidget

from src.ui.theme import ThemeSpec, build_app_icon


class SystemTrayController:
    def __init__(
        self,
        parent: QWidget,
        *,
        on_show_window: Callable[[], None],
        on_toggle_watch: Callable[[bool], None],
        on_stop_recording: Callable[[], None],
        on_open_folder: Callable[[], None],
        on_quit: Callable[[], None],
        initial_watch_enabled: bool = True,
        theme: ThemeSpec | None = None,
    ) -> None:
        self._is_recording = False
        self.icon_idle = build_app_icon(recording=False, theme=theme)
        self.icon_recording = build_app_icon(recording=True, theme=theme)

        self.tray = QSystemTrayIcon(self.icon_idle, parent)
        self.tray.setToolTip("腾讯会议自动录屏助手 - 空闲")

        menu = QMenu(parent)

        self.show_action = QAction("显示主窗口", parent)
        self.show_action.triggered.connect(on_show_window)
        menu.addAction(self.show_action)

        self.watch_action = QAction("后台自动监听手动入会", parent)
        self.watch_action.setCheckable(True)
        self.watch_action.setChecked(initial_watch_enabled)
        self.watch_action.triggered.connect(on_toggle_watch)
        menu.addAction(self.watch_action)

        self.stop_action = QAction("立即停止当前录屏", parent)
        self.stop_action.setEnabled(False)
        self.stop_action.triggered.connect(on_stop_recording)
        menu.addAction(self.stop_action)

        menu.addSeparator()

        open_action = QAction("打开本地录屏目录", parent)
        open_action.triggered.connect(on_open_folder)
        menu.addAction(open_action)

        quit_action = QAction("退出程序", parent)
        quit_action.triggered.connect(on_quit)
        menu.addAction(quit_action)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: on_show_window()
            if reason == QSystemTrayIcon.ActivationReason.DoubleClick
            else None
        )
        self.tray.show()

    def set_theme(self, theme: ThemeSpec) -> None:
        self.icon_idle = build_app_icon(recording=False, theme=theme)
        self.icon_recording = build_app_icon(recording=True, theme=theme)
        self.tray.setIcon(self.icon_recording if self._is_recording else self.icon_idle)

    def set_recording_state(self, is_recording: bool, detail: str = "") -> None:
        self._is_recording = is_recording
        self.tray.setIcon(self.icon_recording if is_recording else self.icon_idle)
        self.stop_action.setEnabled(is_recording)
        self.tray.setToolTip(
            f"腾讯会议自动录屏助手 - {'正在录屏' if is_recording else '空闲'}"
            + (f"\n{detail}" if detail else "")
        )

    def set_watch_checked(self, enabled: bool) -> None:
        self.watch_action.setChecked(enabled)

    def notify(self, title: str, message: str) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.showMessage(
                title,
                message,
                self.icon_idle,
                5000,
            )

    def hide(self) -> None:
        self.tray.hide()
