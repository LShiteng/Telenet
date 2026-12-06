"""Next-gen cyber-tech MainWindow with animated radar orb, live wave bar, and fade transitions."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.core.bootstrap import inspect_bootstrap_status
from src.core.orchestrator import RecorderState, RecordingOrchestrator
from src.core.sys_integration import (
    HOTKEY_BOOKMARK,
    HOTKEY_TOGGLE_RECORD,
    HOTKEY_TOGGLE_WINDOW,
    GlobalHotkeyManager,
)
from src.storage.database import Database
from src.ui.accounts_page import AccountsPage
from src.ui.effects import (
    AnimatedStackedWidget,
    AnimatedSwitch,
    LiveWaveBar,
    PulsingDot,
    TechOrbWidget,
    ToastOverlay,
)
from src.ui.floating_hud import FloatingHudWidget
from src.ui.preview_page import PreviewPage
from src.ui.qr_login_dialog import QRLoginDialog
from src.ui.recordings_page import RecordingsPage
from src.ui.settings_page import SettingsPage
from src.ui.tasks_page import TasksPage
from src.ui.theme import THEMES, ThemeSpec, build_app_icon, build_qss, get_theme
from src.ui.tray import SystemTrayController
from src.wemeet.detector import WeMeetClientState, WeMeetSnapshot


class MainWindow(QMainWindow):
    def __init__(self, db: Database, orchestrator: RecordingOrchestrator) -> None:
        super().__init__()
        self.db = db
        self.orchestrator = orchestrator
        self._force_quit = False
        self._qr_dialog: QRLoginDialog | None = None
        self._theme: ThemeSpec = get_theme(self.orchestrator.settings.ui_theme)
        self._is_recording = False
        self.hotkey_manager = GlobalHotkeyManager()
        self.floating_hud = FloatingHudWidget()

        self.setWindowTitle("Telenet AutoRecorder v1.0 // 多平台智能会议自动录屏终端 (腾讯会议 · Zoom · Google Meet)")
        self.setWindowIcon(build_app_icon(recording=False, theme=self._theme))
        self.resize(1220, 770)
        self.setMinimumSize(980, 640)

        self._build_ui()
        self.toast = ToastOverlay(self)
        self._build_tray()
        self._connect_signals()
        self.apply_theme(self._theme.id, persist=False)
        self._refresh_session_badge()
        self._refresh_next_meeting()
        self._apply_hotkeys()
        self._next_timer = QTimer(self)
        self._next_timer.setInterval(30000)
        self._next_timer.timeout.connect(self._refresh_next_meeting)
        self._next_timer.start()
        QTimer.singleShot(1100, self._check_initial_login)

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("CentralCanvas")
        self.setCentralWidget(central)
        main_h = QHBoxLayout(central)
        main_h.setContentsMargins(0, 0, 0, 0)
        main_h.setSpacing(0)

        # ---------------- Sidebar ----------------
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(228)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(14, 18, 14, 14)
        sb_layout.setSpacing(8)

        # Animated Tech Brand Lockup
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        self.orb = TechOrbWidget()
        brand_row.addWidget(self.orb)

        brand_text_col = QVBoxLayout()
        brand_text_col.setSpacing(1)
        self.brand_label = QLabel("TELENET REC")
        self.brand_label.setStyleSheet(
            "font-size: 16px; font-weight: 800; letter-spacing: 1px;"
        )
        self.sub_label = QLabel("MULTI-PLATFORM · v1.0.0")
        self.sub_label.setStyleSheet(
            f"font-size: 10px; font-weight: 700; color: {self._theme.accent}; letter-spacing: 1.2px;"
        )
        brand_text_col.addWidget(self.brand_label)
        brand_text_col.addWidget(self.sub_label)
        brand_row.addLayout(brand_text_col, 1)
        sb_layout.addLayout(brand_row)

        self.sb_divider = QFrame()
        self.sb_divider.setFixedHeight(1)
        self.sb_divider.setStyleSheet(f"background-color: {self._theme.border}; margin: 6px 0;")
        sb_layout.addWidget(self.sb_divider)

        self.nav_buttons: list[QPushButton] = []
        nav_items = [
            ("◈   会议任务与入会", 0),
            ("◉   投屏画面实时预览", 1),
            ("◎   账号与持久化登录", 2),
            ("▤   本地录屏媒体库", 3),
            ("⚙   引擎设置与体检", 4),
        ]
        for label, idx in nav_items:
            btn = QPushButton(label)
            btn.setObjectName("NavButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=idx: self._switch_page(i))
            sb_layout.addWidget(btn)
            self.nav_buttons.append(btn)

        sb_layout.addStretch()

        # Sidebar Live Telemetry Card
        tele_card = QFrame()
        tele_card.setObjectName("TelemetryCard")
        t_layout = QVBoxLayout(tele_card)
        t_layout.setContentsMargins(12, 10, 12, 10)
        t_layout.setSpacing(6)

        self.tele_hdr = QLabel("SYSTEM TELEMETRY")
        self.tele_hdr.setStyleSheet(
            f"font-size: 10px; font-weight: 700; color: {self._theme.pill_text}; letter-spacing: 1.2px;"
        )
        t_layout.addWidget(self.tele_hdr)

        sess_row = QHBoxLayout()
        sess_row.setSpacing(6)
        self.session_dot = PulsingDot("#fbbf24")
        self.session_text = QLabel("登录态检测中...")
        self.session_text.setStyleSheet("font-size: 12px; font-weight: 600;")
        sess_row.addWidget(self.session_dot)
        sess_row.addWidget(self.session_text, 1)
        t_layout.addLayout(sess_row)

        boot_info = inspect_bootstrap_status(self.orchestrator.settings)
        gpu_lbl = QLabel(f"编码：{boot_info.gpu.label}")
        gpu_lbl.setObjectName("MutedLabel")
        gpu_lbl.setWordWrap(True)
        t_layout.addWidget(gpu_lbl)

        self.next_meeting_label = QLabel("暂无待执行定时会议")
        self.next_meeting_label.setObjectName("MutedLabel")
        self.next_meeting_label.setWordWrap(True)
        t_layout.addWidget(self.next_meeting_label)

        sb_layout.addWidget(tele_card)

        # Quick live theme switcher right in the sidebar
        self.theme_quick_combo = QComboBox()
        self.theme_quick_combo.setToolTip("实时切换 6 套内置科技配色（免重启）")
        for tid, spec in THEMES.items():
            short_name = spec.name.split("（")[0]
            self.theme_quick_combo.addItem(f"主题：{short_name}", tid)
        idx = self.theme_quick_combo.findData(self._theme.id)
        if idx >= 0:
            self.theme_quick_combo.setCurrentIndex(idx)
        self.theme_quick_combo.currentIndexChanged.connect(self._on_sidebar_theme_changed)
        sb_layout.addWidget(self.theme_quick_combo)

        self.log_toggle_btn = QPushButton("▸ 展开终端日志")
        self.log_toggle_btn.setObjectName("GhostButton")
        self.log_toggle_btn.clicked.connect(self._toggle_logs)
        sb_layout.addWidget(self.log_toggle_btn)

        main_h.addWidget(sidebar)

        # ---------------- Right Content Pane ----------------
        right_pane = QWidget()
        right_pane.setObjectName("RightPane")
        right_v = QVBoxLayout(right_pane)
        right_v.setContentsMargins(0, 0, 0, 0)
        right_v.setSpacing(0)

        # Top Status Bar
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_bar.setFixedHeight(60)
        tb_layout = QHBoxLayout(top_bar)
        tb_layout.setContentsMargins(20, 8, 20, 8)
        tb_layout.setSpacing(12)

        self.state_dot = PulsingDot("#a78bfa")
        tb_layout.addWidget(self.state_dot)

        self.state_badge = QLabel("待机就绪")
        self.state_badge.setObjectName("StatusBadge")
        tb_layout.addWidget(self.state_badge)

        self.wemeet_pill = QLabel("腾讯会议：探测中...")
        self.wemeet_pill.setObjectName("MutedLabel")
        tb_layout.addWidget(self.wemeet_pill)

        tb_layout.addStretch()

        self.watch_toggle = AnimatedSwitch(
            "自动监听入会", checked=self.orchestrator.settings.auto_watch_enabled
        )
        self.watch_toggle.toggled_changed.connect(self._on_watch_toggled)
        tb_layout.addWidget(self.watch_toggle)

        self.silent_toggle = AnimatedSwitch(
            "只录不放", checked=self.orchestrator.settings.silent_record_mode
        )
        self.silent_toggle.setToolTip(
            "静默录屏：通过虚拟/闲置音频设备正常录制会议声音，但耳机不播放声音"
        )
        self.silent_toggle.toggled_changed.connect(self._on_silent_toggled)
        tb_layout.addWidget(self.silent_toggle)

        self.wave_bar = LiveWaveBar()
        self.wave_bar.set_active(False)
        tb_layout.addWidget(self.wave_bar)

        self.timer_label = QLabel("")
        self.timer_label.setStyleSheet(
            "color: #fb7185; font-weight: 800; font-size: 14px; letter-spacing: 0.8px;"
        )
        tb_layout.addWidget(self.timer_label)

        self.qr_login_btn = QPushButton("扫码登录")
        self.qr_login_btn.setObjectName("GhostButton")
        self.qr_login_btn.clicked.connect(lambda: self.show_qr_login_dialog())
        tb_layout.addWidget(self.qr_login_btn)

        self.manual_rec_btn = QPushButton("● 立即录屏")
        self.manual_rec_btn.setObjectName("PrimaryButton")
        self.manual_rec_btn.setToolTip("立即开始录屏 (Ctrl+Alt+R)")
        self.manual_rec_btn.clicked.connect(self.orchestrator.start_manual_recording_now)
        tb_layout.addWidget(self.manual_rec_btn)

        self.bookmark_btn = QPushButton("🔖 标重点")
        self.bookmark_btn.setObjectName("GhostButton")
        self.bookmark_btn.setToolTip("标记当前时间戳重点备注 (Ctrl+Alt+M)")
        self.bookmark_btn.setVisible(False)
        self.bookmark_btn.clicked.connect(self._on_add_bookmark_prompt)
        tb_layout.addWidget(self.bookmark_btn)

        self.stop_btn = QPushButton("■ 停止录屏")
        self.stop_btn.setObjectName("DangerButton")
        self.stop_btn.setToolTip("停止录屏并无损转封装 MP4 (Ctrl+Alt+R)")
        self.stop_btn.setVisible(False)
        self.stop_btn.clicked.connect(
            lambda: self.orchestrator.stop_current_recording(leave_meeting=False)
        )
        tb_layout.addWidget(self.stop_btn)

        self.hud_btn = QPushButton("悬浮窗")
        self.hud_btn.setObjectName("GhostButton")
        self.hud_btn.setToolTip("显示/隐藏置顶迷你录制悬浮胶囊")
        self.hud_btn.clicked.connect(self._toggle_floating_hud)
        tb_layout.addWidget(self.hud_btn)

        right_v.addWidget(top_bar)

        # Out-of-the-box missing runtime banner (auto-hidden when environment is ready)
        if not boot_info.all_ready:
            banner = QFrame()
            banner.setStyleSheet(
                "background-color: rgba(120, 53, 15, 0.45); "
                "border-bottom: 1px solid rgba(251, 191, 36, 0.45);"
            )
            b_layout = QHBoxLayout(banner)
            b_layout.setContentsMargins(20, 7, 20, 7)
            missing = []
            if not boot_info.obs_ready:
                missing.append("OBS Studio")
            if not boot_info.ffmpeg_ready:
                missing.append("FFmpeg")
            if not boot_info.wemeet_ready:
                missing.append("腾讯会议")
            msg = QLabel(
                f"⚡ 开箱检测发现本机缺少：{'、'.join(missing)}。点击右侧按钮可一键自动部署绿色便携运行环境。"
            )
            msg.setStyleSheet("color: #fde68a;")
            go_btn = QPushButton("一键开箱补齐")
            go_btn.setObjectName("PrimaryButton")
            go_btn.clicked.connect(lambda: self._switch_page(4))
            b_layout.addWidget(msg, 1)
            b_layout.addWidget(go_btn)
            right_v.addWidget(banner)

        # Animated Page Stack
        self.stack = AnimatedStackedWidget()
        self.stack.setContentsMargins(20, 16, 20, 14)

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

        # Collapsible Live Terminal Log Drawer
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumBlockCount(400)
        self.log_box.setFixedHeight(140)
        self.log_box.setVisible(False)
        self.log_box.setStyleSheet(
            "background-color: #07070b; color: #c4b5fd; "
            "border-top: 1px solid rgba(167, 139, 250, 0.25); "
            "border-radius: 0px; font-family: Consolas, 'Cascadia Mono', monospace; font-size: 12px;"
        )
        right_v.addWidget(self.log_box)

        main_h.addWidget(right_pane, 1)
        self._switch_page(0, animated=False)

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
            on_start_recording=self.orchestrator.start_manual_recording_now,
            on_add_bookmark=self._on_quick_bookmark,
            on_toggle_hud=self._toggle_floating_hud,
            on_toggle_silent=self._on_silent_toggled,
            initial_watch_enabled=self.orchestrator.settings.auto_watch_enabled,
            initial_silent_enabled=self.orchestrator.settings.silent_record_mode,
            theme=self._theme,
        )

    def _connect_signals(self) -> None:
        self.settings_page.theme_changed.connect(self.apply_theme)
        self.settings_page.silent_mode_changed.connect(self._on_silent_toggled)
        self.settings_page.settings_saved.connect(self._on_settings_saved)
        self.tasks_page.toast_requested.connect(self.show_toast)
        self.recordings_page.toast_requested.connect(self.show_toast)
        self.floating_hud.bookmark_clicked.connect(self._on_quick_bookmark)
        self.floating_hud.stop_clicked.connect(
            lambda: self.orchestrator.stop_current_recording(leave_meeting=False)
        )
        self.floating_hud.restore_clicked.connect(self._show_from_tray)
        self.orchestrator.state_changed.connect(self._on_state_changed)
        self.orchestrator.wemeet_status_updated.connect(self._on_wemeet_status)
        self.orchestrator.recording_tick.connect(self._on_recording_tick)
        self.orchestrator.audio_level_updated.connect(self._on_audio_level)
        self.orchestrator.bookmark_added.connect(self._on_bookmark_added)
        self.orchestrator.tasks_updated.connect(self._on_tasks_updated)
        self.orchestrator.accounts_updated.connect(self._on_accounts_updated)
        self.orchestrator.account_verify_finished.connect(
            self.accounts_page.on_verify_finished
        )
        self.orchestrator.login_required.connect(self.show_qr_login_dialog)
        self.orchestrator.recordings_updated.connect(self.recordings_page.refresh)
        self.orchestrator.notification.connect(self.tray.notify)
        self.orchestrator.log_message.connect(self.log_box.appendPlainText)

    def _on_sidebar_theme_changed(self) -> None:
        tid = str(self.theme_quick_combo.currentData() or "")
        if tid:
            self.apply_theme(tid, persist=True)

    def apply_theme(self, theme_id: str, persist: bool = True) -> None:
        """Apply one of the 6 built-in themes live across the entire app without restarting."""
        t = get_theme(theme_id)
        self._theme = t
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_qss(t))

        self.orb.set_theme(t)
        self.watch_toggle.set_theme(t)
        self.silent_toggle.set_theme(t)
        self.tray.set_theme(t)
        self.floating_hud.set_theme(t)
        self.toast.set_theme(t)
        self.setWindowIcon(build_app_icon(recording=self._is_recording, theme=t))

        self.sub_label.setStyleSheet(
            f"font-size: 10px; font-weight: 700; color: {t.accent}; letter-spacing: 1.2px;"
        )
        self.sb_divider.setStyleSheet(f"background-color: {t.border}; margin: 6px 0;")
        self.tele_hdr.setStyleSheet(
            f"font-size: 10px; font-weight: 700; color: {t.pill_text}; letter-spacing: 1.2px;"
        )
        self.log_box.setStyleSheet(
            f"background-color: {t.log_bg}; color: {t.log_fg}; "
            f"border-top: 1px solid {t.border_hover}; "
            "border-radius: 0px; font-family: Consolas, 'Cascadia Mono', monospace; font-size: 12px;"
        )

        if not self._is_recording:
            self.state_dot.set_color(t.accent)
            self.state_badge.setStyleSheet(
                f"padding: 5px 12px; border-radius: 14px; font-weight: 600; "
                f"background-color: {t.pill_bg}; border: 1px solid {t.border_hover}; color: {t.pill_text};"
            )

        # Sync both sidebar combo and settings page combo
        sb_idx = self.theme_quick_combo.findData(t.id)
        if sb_idx >= 0 and sb_idx != self.theme_quick_combo.currentIndex():
            self.theme_quick_combo.blockSignals(True)
            self.theme_quick_combo.setCurrentIndex(sb_idx)
            self.theme_quick_combo.blockSignals(False)
        self.settings_page.set_theme_selection(t.id)

        if persist and self.orchestrator.settings.ui_theme != t.id:
            self.orchestrator.settings.ui_theme = t.id
            self.orchestrator.settings_manager.save(self.orchestrator.settings)

    def _refresh_session_badge(self) -> None:
        if self.orchestrator.settings.session_persisted:
            self.session_dot.set_color("#4ade80")
            self.session_text.setText("登录态已持久化 · 免扫码")
        else:
            self.session_dot.set_color("#fbbf24")
            self.session_text.setText("待扫码完成首次登录")

    def _switch_page(self, idx: int, animated: bool = True) -> None:
        if animated:
            self.stack.set_current_index_animated(idx)
        else:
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
        """Persist login once; only pop up QR login when not yet persisted or truly logged out."""
        try:
            snap = self.orchestrator.detector.inspect()
            if snap.state in (
                WeMeetClientState.LOGGED_IN_IDLE,
                WeMeetClientState.IN_MEETING,
                WeMeetClientState.WAITING_ROOM,
            ):
                if not self.orchestrator.settings.session_persisted:
                    self.orchestrator.mark_session_persisted()
                self._refresh_session_badge()
                return

            if snap.state == WeMeetClientState.LOGGED_OUT:
                self.orchestrator.clear_persisted_session()
                self._refresh_session_badge()
                self.show_qr_login_dialog(
                    "检测到腾讯会议尚未登录，已为你拉起扫码登录页面。扫码完成一次后将永久持久化会话，下次启动免扫码。"
                )
                return

            # NOT_RUNNING: if user already logged in before, silently warm up WeMeet to reuse its persisted token
            if self.orchestrator.settings.session_persisted:
                self.orchestrator.ensure_background_client_session_async()
            else:
                self.show_qr_login_dialog(
                    "首次使用请完成一次腾讯会议扫码登录，登录成功后将自动持久化保存，后续启动自动复用。"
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
        self._qr_dialog.finished.connect(lambda _code: self._refresh_session_badge())
        self._qr_dialog.show()
        self._qr_dialog.raise_()
        self._qr_dialog.activateWindow()

    def _toggle_logs(self) -> None:
        visible = not self.log_box.isVisible()
        self.log_box.setVisible(visible)
        self.log_toggle_btn.setText("▾ 收起终端日志" if visible else "▸ 展开终端日志")

    def _on_watch_toggled(self, enabled: bool) -> None:
        if self.watch_toggle.isChecked() != enabled:
            self.watch_toggle.blockSignals(True)
            self.watch_toggle.setChecked(enabled)
            self.watch_toggle.blockSignals(False)
        self.tray.set_watch_checked(enabled)
        self.orchestrator.set_auto_watch_enabled(enabled)
        self.settings_page.auto_watch_cb.setChecked(enabled)

    def _on_silent_toggled(self, enabled: bool) -> None:
        if enabled and not self.orchestrator.settings.silent_audio_device_id:
            self.silent_toggle.blockSignals(True)
            self.silent_toggle.setChecked(False)
            self.silent_toggle.blockSignals(False)
            self.settings_page.silent_record_cb.blockSignals(True)
            self.settings_page.silent_record_cb.setChecked(False)
            self.settings_page.silent_record_cb.blockSignals(False)
            QMessageBox.information(
                self,
                "请先选择静默音频输出设备",
                "要实现“耳机听不到声音但 MP4 正常录音”，请先在设置页：\n"
                "1. 点击“刷新音频设备”选择一个虚拟声卡（如 VB-Cable 的 CABLE Input）或未插线的闲置音频输出设备；\n"
                "2. 保存设置，并将系统/会议软件的输出切换到该设备后再开启「只录不放」。",
            )
            self._switch_page(4)
            return

        if self.silent_toggle.isChecked() != enabled:
            self.silent_toggle.blockSignals(True)
            self.silent_toggle.setChecked(enabled)
            self.silent_toggle.blockSignals(False)
        if self.settings_page.silent_record_cb.isChecked() != enabled:
            self.settings_page.silent_record_cb.blockSignals(True)
            self.settings_page.silent_record_cb.setChecked(enabled)
            self.settings_page.silent_record_cb.blockSignals(False)
        self.orchestrator.settings.silent_record_mode = enabled
        if enabled:
            self.orchestrator.settings.audio_capture_mode = "silent_device"
        elif self.orchestrator.settings.audio_capture_mode == "silent_device":
            self.orchestrator.settings.audio_capture_mode = "desktop_default"
        self.orchestrator.apply_settings(self.orchestrator.settings)
        self.settings_page.sync_audio_mode_ui()
        self.tray.set_silent_checked(enabled)
        self.show_toast(
            "已开启只录不放（静默录屏）" if enabled else "已切换为正常有声录屏",
            "info",
        )

    def show_toast(self, text: str, kind: str = "info") -> None:
        self.toast.show_message(text, kind=kind)

    def _on_settings_saved(self) -> None:
        self._apply_hotkeys()
        self.show_toast("设置已保存并实时生效", "success")

    def _on_tasks_updated(self) -> None:
        self.tasks_page.refresh()
        self._refresh_next_meeting()

    def _refresh_next_meeting(self) -> None:
        self.next_meeting_label.setText(self.orchestrator.get_next_scheduled_summary())

    def _apply_hotkeys(self) -> None:
        if not self.orchestrator.settings.enable_global_hotkeys:
            self.hotkey_manager.unregister_all()
            return
        self.hotkey_manager.register_all(
            {
                HOTKEY_TOGGLE_RECORD: self._hotkey_toggle_recording,
                HOTKEY_BOOKMARK: self._on_quick_bookmark,
                HOTKEY_TOGGLE_WINDOW: self._toggle_window_visibility,
            }
        )

    def _hotkey_toggle_recording(self) -> None:
        if self.orchestrator.state == RecorderState.RECORDING:
            self.orchestrator.stop_current_recording(leave_meeting=False)
        elif self.orchestrator.state == RecorderState.IDLE:
            self.orchestrator.start_manual_recording_now()

    def _toggle_window_visibility(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self._show_from_tray()

    def _on_quick_bookmark(self) -> None:
        entry = self.orchestrator.add_recording_bookmark()
        if entry is None:
            self.show_toast("当前未在录屏，无法添加重点书签", "warn")

    def _on_add_bookmark_prompt(self) -> None:
        note, ok = QInputDialog.getText(
            self, "添加会议重点书签", "输入重点备注（留空自动编号）："
        )
        if not ok:
            return
        self.orchestrator.add_recording_bookmark(note)

    def _on_bookmark_added(self, entry: dict) -> None:
        ts = str(entry.get("ts", ""))
        note = str(entry.get("note", ""))
        self.show_toast(f"🔖 已记重点 [{ts}] {note}", "success")

    def _toggle_floating_hud(self) -> None:
        if self.floating_hud.isVisible():
            self.floating_hud.hide()
        else:
            self.floating_hud.set_recording_active(self._is_recording)
            self.floating_hud.show()
            self.floating_hud.raise_()

    def _on_audio_level(self, level: float) -> None:
        self.wave_bar.set_level(level)
        self.floating_hud.set_audio_level(level)

    def _on_accounts_updated(self) -> None:
        self._refresh_session_badge()
        self.accounts_page.refresh()
        self.tasks_page.refresh()

    def _on_state_changed(self, state_val: str, message: str) -> None:
        is_rec = state_val == RecorderState.RECORDING.value
        self._is_recording = is_rec
        self.state_badge.setText(message)
        self.orb.set_recording(is_rec)
        self.wave_bar.set_active(is_rec)
        if is_rec:
            self.state_dot.set_color("#fb7185")
            self.state_badge.setStyleSheet(
                "padding: 5px 12px; border-radius: 14px; font-weight: 700; "
                "background-color: rgba(225, 29, 72, 0.22); "
                "border: 1px solid rgba(251, 113, 133, 0.55); color: #fecdd3;"
            )
        else:
            t = self._theme
            self.state_dot.set_color(t.accent)
            self.state_badge.setStyleSheet(
                f"padding: 5px 12px; border-radius: 14px; font-weight: 600; "
                f"background-color: {t.pill_bg}; "
                f"border: 1px solid {t.border_hover}; color: {t.pill_text};"
            )
            self.timer_label.setText("")

        self.stop_btn.setVisible(is_rec)
        self.bookmark_btn.setVisible(is_rec)
        self.manual_rec_btn.setVisible(state_val == RecorderState.IDLE.value)
        self.floating_hud.set_recording_active(is_rec)
        if is_rec and self.orchestrator.settings.show_floating_hud:
            self.floating_hud.show()
            self.floating_hud.raise_()
        elif not is_rec:
            self.floating_hud.hide()
        self.setWindowIcon(build_app_icon(recording=is_rec, theme=self._theme))
        self.tray.set_recording_state(is_rec, message)

    def _on_wemeet_status(self, snap: WeMeetSnapshot) -> None:
        self.wemeet_pill.setText(f"腾讯会议：{snap.detail}")
        self.accounts_page.update_client_snapshot(snap)
        if snap.state in (
            WeMeetClientState.LOGGED_IN_IDLE,
            WeMeetClientState.IN_MEETING,
            WeMeetClientState.WAITING_ROOM,
        ):
            if not self.orchestrator.settings.session_persisted:
                self.orchestrator.mark_session_persisted()
            self._refresh_session_badge()
        elif snap.state == WeMeetClientState.LOGGED_OUT:
            self.session_dot.set_color("#fbbf24")
            self.session_text.setText("客户端未登录 · 请扫码")

    def _on_recording_tick(self, elapsed_sec: int, title: str, _source: str) -> None:
        h, rem = divmod(elapsed_sec, 3600)
        m, s = divmod(rem, 60)
        self.timer_label.setText(f"REC {h:02d}:{m:02d}:{s:02d}")
        self.floating_hud.update_tick(elapsed_sec, title)
        self.tray.set_recording_state(True, f"{title} ({h:02d}:{m:02d}:{s:02d})")

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "toast"):
            self.toast.reposition()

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
        self.floating_hud.close()
        self.hotkey_manager.unregister_all()
        self.orchestrator.shutdown()
        event.accept()

    def quit_application(self) -> None:
        self._force_quit = True
        self.close()
        QApplication.quit()
