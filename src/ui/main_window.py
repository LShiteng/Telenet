"""Main desktop window combining sidebar navigation, live status bar, and pages."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.core.bootstrap import inspect_bootstrap_status
from src.core.orchestrator import RecorderState, RecordingOrchestrator
from src.storage.database import Database
from src.ui.accounts_page import AccountsPage
from src.ui.preview_page import PreviewPage
from src.ui.qr_login_dialog import QRLoginDialog
from src.ui.recordings_page import RecordingsPage
from src.ui.settings_page import SettingsPage
from src.ui.tasks_page import TasksPage
from src.ui.theme import build_app_icon
from src.ui.tray import SystemTrayController
from src.wemeet.detector import WeMeetClientState, WeMeetSnapshot


class MainWindow(QMainWindow):
    def __init__(self, db: Database, orchestrator: RecordingOrchestrator) -> None:
        super().__init__()
        self.db = db
        self.orchestrator = orchestrator
        self._force_quit = False

        self.setWindowTitle("腾讯会议自动录屏助手 (WeMeetAutoRecorder)")
        self.setWindowIcon(build_app_icon(recording=False))
        self.resize(1160, 740)
        self.setMinimumSize(960, 620)

        self._build_ui()
        self._build_tray()
        self._connect_signals()
        self._qr_dialog: QRLoginDialog | None = None
        QTimer.singleShot(1200, self._check_initial_login)

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_h = QHBoxLayout(central)
        main_h.setContentsMargins(0, 0, 0, 0)
        main_h.setSpacing(0)

        # Sidebar
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(200)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(12, 18, 12, 14)
        sb_layout.setSpacing(6)

        brand = QLabel("WeMeet 录屏助手")
        brand.setStyleSheet("font-size: 16px; font-weight: 700; color: #f8fafc; padding: 6px;")
        sb_layout.addWidget(brand)

        sub = QLabel("OBS 硬编码 · 双模式自动录制")
        sub.setObjectName("MutedLabel")
        sub.setStyleSheet("padding: 0 6px 12px 6px; color: #94a3b8; font-size: 11px;")
        sb_layout.addWidget(sub)

        self.nav_buttons: list[QPushButton] = []
        nav_items = [
            ("📅  会议任务与入会", 0),
            ("📺  投屏画面预览", 1),
            ("👤  腾讯会议账号", 2),
            ("🎬  本地录屏库", 3),
            ("⚙️  设置与环境体检", 4),
        ]
        for label, idx in nav_items:
            btn = QPushButton(label)
            btn.setObjectName("NavButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=idx: self._switch_page(i))
            sb_layout.addWidget(btn)
            self.nav_buttons.append(btn)

        sb_layout.addStretch()

        self.log_toggle_btn = QPushButton("展开运行日志")
        self.log_toggle_btn.clicked.connect(self._toggle_logs)
        sb_layout.addWidget(self.log_toggle_btn)

        main_h.addWidget(sidebar)

        # Right pane: Top bar + Stacked pages + Collapsible log drawer
        right_pane = QWidget()
        right_v = QVBoxLayout(right_pane)
        right_v.setContentsMargins(0, 0, 0, 0)
        right_v.setSpacing(0)

        # Top Status Bar
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_bar.setFixedHeight(54)
        tb_layout = QHBoxLayout(top_bar)
        tb_layout.setContentsMargins(18, 8, 18, 8)
        tb_layout.setSpacing(12)

        self.state_badge = QLabel("空闲")
        self.state_badge.setObjectName("StatusBadge")
        tb_layout.addWidget(self.state_badge)

        self.wemeet_pill = QLabel("腾讯会议：检测中...")
        self.wemeet_pill.setObjectName("MutedLabel")
        tb_layout.addWidget(self.wemeet_pill)

        tb_layout.addStretch()

        self.watch_toggle = QCheckBox("手动入会自动录屏")
        self.watch_toggle.setChecked(self.orchestrator.settings.auto_watch_enabled)
        self.watch_toggle.toggled.connect(self._on_watch_toggled)
        tb_layout.addWidget(self.watch_toggle)

        self.timer_label = QLabel("")
        self.timer_label.setStyleSheet("color: #f87171; font-weight: 700; font-size: 14px;")
        tb_layout.addWidget(self.timer_label)

        self.qr_login_btn = QPushButton("📱 扫码登录")
        self.qr_login_btn.clicked.connect(lambda: self.show_qr_login_dialog())
        tb_layout.addWidget(self.qr_login_btn)

        self.manual_rec_btn = QPushButton("立即录屏当前会议")
        self.manual_rec_btn.setObjectName("PrimaryButton")
        self.manual_rec_btn.clicked.connect(self.orchestrator.start_manual_recording_now)
        tb_layout.addWidget(self.manual_rec_btn)

        self.stop_btn = QPushButton("停止录屏")
        self.stop_btn.setObjectName("DangerButton")
        self.stop_btn.setVisible(False)
        self.stop_btn.clicked.connect(
            lambda: self.orchestrator.stop_current_recording(leave_meeting=False)
        )
        tb_layout.addWidget(self.stop_btn)

        right_v.addWidget(top_bar)

        # Out-of-the-box missing runtime banner (auto-hidden when environment is ready)
        boot_status = inspect_bootstrap_status(self.orchestrator.settings)
        if not boot_status.all_ready:
            banner = QFrame()
            banner.setStyleSheet(
                "background-color: #451a03; border-bottom: 1px solid #d97706;"
            )
            b_layout = QHBoxLayout(banner)
            b_layout.setContentsMargins(16, 6, 16, 6)
            missing = []
            if not boot_status.obs_ready:
                missing.append("OBS Studio")
            if not boot_status.ffmpeg_ready:
                missing.append("FFmpeg")
            if not boot_status.wemeet_ready:
                missing.append("腾讯会议")
            msg = QLabel(
                f"⚠️ 开箱检测发现本机缺少：{'、'.join(missing)}。点击右侧按钮可一键自动部署绿色免安装运行环境。"
            )
            msg.setStyleSheet("color: #fde68a; background: transparent;")
            go_btn = QPushButton("前往一键开箱补齐")
            go_btn.setObjectName("PrimaryButton")
            go_btn.clicked.connect(lambda: self._switch_page(4))
            b_layout.addWidget(msg, 1)
            b_layout.addWidget(go_btn)
            right_v.addWidget(banner)

        # Pages
        self.stack = QStackedWidget()
        self.stack.setContentsMargins(18, 16, 18, 14)

        self.tasks_page = TasksPage(self.db, self.orchestrator)
        self.preview_page = PreviewPage(self.orchestrator)
        self.accounts_page = AccountsPage(self.db, self.orchestrator)
        self.recordings_page = RecordingsPage(self.db, self.orchestrator)
        self.settings_page = SettingsPage(self.orchestrator)

        self.stack.addWidget(self.tasks_page)
        self.stack.addWidget(self.preview_page)
        self.stack.addWidget(self.accounts_page)
        self.stack.addWidget(self.recordings_page)
        self.stack.addWidget(self.settings_page)
        right_v.addWidget(self.stack, 1)

        # Collapsible Live Log Drawer
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumBlockCount(400)
        self.log_box.setFixedHeight(140)
        self.log_box.setVisible(False)
        right_v.addWidget(self.log_box)

        main_h.addWidget(right_pane, 1)
        self._switch_page(0)

    def _build_tray(self) -> None:
        self.tray = SystemTrayController(
            self,
            on_show_window=self._show_from_tray,
            on_toggle_watch=self._on_watch_toggled,
            on_stop_recording=lambda: self.orchestrator.stop_current_recording(
                leave_meeting=False
            ),
            on_open_folder=self._open_output_dir,
            on_quit=self.quit_application,
            initial_watch_enabled=self.orchestrator.settings.auto_watch_enabled,
        )

    def _connect_signals(self) -> None:
        self.orchestrator.state_changed.connect(self._on_state_changed)
        self.orchestrator.wemeet_status_updated.connect(self._on_wemeet_status)
        self.orchestrator.recording_tick.connect(self._on_recording_tick)
        self.orchestrator.tasks_updated.connect(self.tasks_page.refresh)
        self.orchestrator.accounts_updated.connect(self._on_accounts_updated)
        self.orchestrator.account_verify_finished.connect(
            self.accounts_page.on_verify_finished
        )
        self.orchestrator.login_required.connect(self.show_qr_login_dialog)
        self.orchestrator.recordings_updated.connect(self.recordings_page.refresh)
        self.orchestrator.notification.connect(self.tray.notify)
        self.orchestrator.log_message.connect(self.log_box.appendPlainText)

    def _switch_page(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        for i, btn in enumerate(self.nav_buttons):
            btn.setProperty("active", "true" if i == idx else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.preview_page.set_page_active(idx == 1)
        if idx == 1:
            self.preview_page.refresh_window_list()
        elif idx == 3:
            self.recordings_page.refresh()
        elif idx == 4:
            self.settings_page.refresh_diagnostics()

    def _check_initial_login(self) -> None:
        """On startup, if Tencent Meeting is not running or logged out, directly pop up QR login."""
        try:
            snap = self.orchestrator.detector.inspect()
            if snap.state in (WeMeetClientState.NOT_RUNNING, WeMeetClientState.LOGGED_OUT):
                self.show_qr_login_dialog(
                    "检测到本机腾讯会议尚未登录，已为你自动拉起扫码登录页面，请扫码完成后即可使用自动录屏。"
                )
        except Exception:
            pass

    def show_qr_login_dialog(self, prompt_message: str = "") -> None:
        if self._qr_dialog is not None and self._qr_dialog.isVisible():
            self._qr_dialog.raise_()
            self._qr_dialog.activateWindow()
            return
        self._qr_dialog = QRLoginDialog(
            self.db,
            self.orchestrator,
            prompt_message=prompt_message,
            auto_launch_client=True,
            parent=self,
        )
        self._qr_dialog.show()
        self._qr_dialog.raise_()
        self._qr_dialog.activateWindow()

    def _toggle_logs(self) -> None:
        visible = not self.log_box.isVisible()
        self.log_box.setVisible(visible)
        self.log_toggle_btn.setText("收起运行日志" if visible else "展开运行日志")

    def _on_watch_toggled(self, enabled: bool) -> None:
        if self.watch_toggle.isChecked() != enabled:
            self.watch_toggle.blockSignals(True)
            self.watch_toggle.setChecked(enabled)
            self.watch_toggle.blockSignals(False)
        self.tray.set_watch_checked(enabled)
        self.orchestrator.set_auto_watch_enabled(enabled)
        self.settings_page.auto_watch_cb.setChecked(enabled)

    def _on_accounts_updated(self) -> None:
        self.accounts_page.refresh()
        self.tasks_page.refresh()

    def _on_state_changed(self, state_val: str, message: str) -> None:
        is_rec = state_val == RecorderState.RECORDING.value
        self.state_badge.setText(message)
        if is_rec:
            self.state_badge.setStyleSheet(
                "padding: 4px 10px; border-radius: 12px; font-weight: 700; "
                "background-color: #7f1d1d; color: #fecaca;"
            )
        else:
            self.state_badge.setStyleSheet(
                "padding: 4px 10px; border-radius: 12px; font-weight: 600; "
                "background-color: #1e3a5f; color: #93c5fd;"
            )
            self.timer_label.setText("")

        self.stop_btn.setVisible(is_rec)
        self.manual_rec_btn.setVisible(state_val == RecorderState.IDLE.value)
        self.setWindowIcon(build_app_icon(recording=is_rec))
        self.tray.set_recording_state(is_rec, message)

    def _on_wemeet_status(self, snap: WeMeetSnapshot) -> None:
        self.wemeet_pill.setText(f"腾讯会议：{snap.detail}")
        self.accounts_page.update_client_snapshot(snap)

    def _on_recording_tick(self, elapsed_sec: int, title: str, _source: str) -> None:
        h, rem = divmod(elapsed_sec, 3600)
        m, s = divmod(rem, 60)
        self.timer_label.setText(f"● REC {h:02d}:{m:02d}:{s:02d}")
        self.tray.set_recording_state(True, f"{title} ({h:02d}:{m:02d}:{s:02d})")

    def _show_from_tray(self) -> None:
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def _open_output_dir(self) -> None:
        out = self.orchestrator.settings.ensure_output_dir()
        os.startfile(str(out))  # type: ignore[attr-defined]

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if not self._force_quit and self.orchestrator.settings.minimize_to_tray_on_close:
            event.ignore()
            self.hide()
            self.tray.notify(
                "已最小化到系统托盘",
                "腾讯会议自动录屏助手仍在后台运行，双击托盘图标可重新打开。",
            )
            return
        self.tray.hide()
        self.orchestrator.shutdown()
        event.accept()

    def quit_application(self) -> None:
        self._force_quit = True
        self.close()
        QApplication.quit()
