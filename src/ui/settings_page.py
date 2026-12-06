"""Settings, OBS isolated provisioning, environment diagnostics, and 5s test recording page."""

from __future__ import annotations

import threading
import webbrowser
from dataclasses import replace

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.core.bootstrap import (
    WEMEET_DOWNLOAD_URL,
    inspect_bootstrap_status,
    install_portable_ffmpeg,
    install_portable_obs,
)
from src.core.orchestrator import RecordingOrchestrator
from src.core.sys_integration import is_autostart_enabled, set_autostart_enabled
from src.recorder.obs_provisioner import OBSProvisioner
from src.ui.theme import THEMES


class _TestRecordBridge(QObject):
    finished = Signal(bytes, str)
    failed = Signal(str)


class _BootstrapBridge(QObject):
    progress = Signal(str, int)
    finished = Signal(str)
    failed = Signal(str)


class _AudioProbeBridge(QObject):
    loaded = Signal(list)


class SettingsPage(QWidget):
    theme_changed = Signal(str)
    silent_mode_changed = Signal(bool)
    settings_saved = Signal()

    def __init__(
        self, orchestrator: RecordingOrchestrator, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.orchestrator = orchestrator
        self._test_bridge = _TestRecordBridge()
        self._test_bridge.finished.connect(self._on_test_finished)
        self._test_bridge.failed.connect(self._on_test_failed)
        self._boot_bridge = _BootstrapBridge()
        self._boot_bridge.progress.connect(self._on_bootstrap_progress)
        self._boot_bridge.finished.connect(self._on_bootstrap_finished)
        self._boot_bridge.failed.connect(self._on_bootstrap_failed)
        self._audio_bridge = _AudioProbeBridge()
        self._audio_bridge.loaded.connect(self._on_audio_devices_loaded)
        self._build_ui()
        self.load_from_settings()
        self.refresh_diagnostics()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setSpacing(12)

        title = QLabel("设置、OBS 初始化与环境体检")
        title.setObjectName("PageTitle")
        outer.addWidget(title)

        columns = QHBoxLayout()
        columns.setSpacing(14)

        # Left column: Settings form inside scroll area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        left_card = QFrame()
        left_card.setObjectName("Card")
        form_wrap = QVBoxLayout(left_card)
        form_wrap.setContentsMargins(16, 14, 16, 14)

        sec1 = QLabel("录屏与自动化参数")
        sec1.setObjectName("SectionTitle")
        form_wrap.addWidget(sec1)

        form = QFormLayout()
        form.setSpacing(10)

        self.theme_combo = QComboBox()
        for tid, spec in THEMES.items():
            self.theme_combo.addItem(spec.name, tid)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_combo_changed)
        form.addRow("界面配色主题：", self.theme_combo)

        out_row = QHBoxLayout()
        self.output_dir_edit = QLineEdit()
        browse_out = QPushButton("选择目录")
        browse_out.clicked.connect(self._browse_output_dir)
        out_row.addWidget(self.output_dir_edit, 1)
        out_row.addWidget(browse_out)
        form.addRow("本地录屏保存目录：", out_row)

        self.auto_watch_cb = QCheckBox("开启手动入会后台自动监听录屏")
        form.addRow("后台监听总开关：", self.auto_watch_cb)

        watch_plat_row = QHBoxLayout()
        self.watch_wemeet_cb = QCheckBox("腾讯会议")
        self.watch_zoom_cb = QCheckBox("Zoom")
        self.watch_gmeet_cb = QCheckBox("Google Meet 独立窗")
        watch_plat_row.addWidget(self.watch_wemeet_cb)
        watch_plat_row.addWidget(self.watch_zoom_cb)
        watch_plat_row.addWidget(self.watch_gmeet_cb)
        watch_plat_row.addStretch()
        form.addRow("监听平台：", watch_plat_row)

        self.capture_combo = QComboBox()
        self.capture_combo.addItem("WGC 窗口捕获（推荐：仅录腾讯会议，允许遮挡）", "wgc")
        self.capture_combo.addItem("BitBlt 窗口捕获（兼容旧版，不可遮挡）", "bitblt")
        self.capture_combo.addItem("显示器捕获（防黑屏回退方案）", "monitor")
        form.addRow("画面捕获模式：", self.capture_combo)

        self.audio_mode_combo = QComboBox()
        self.audio_mode_combo.addItem(
            "系统默认桌面音频（100% 稳妥有声，支持全平台，推荐）", "desktop_default"
        )
        self.audio_mode_combo.addItem(
            "进程音频隔离（仅录会议软件，防其他软件串音）", "app_isolated"
        )
        self.audio_mode_combo.addItem(
            "只录不放（通过下方选定的虚拟/闲置设备录音）", "silent_device"
        )
        self.audio_mode_combo.currentIndexChanged.connect(self._on_audio_mode_combo_changed)
        form.addRow("声音捕获模式：", self.audio_mode_combo)

        self.mic_cb = QCheckBox("同时录制本机默认麦克风声音")
        form.addRow("麦克风采集：", self.mic_cb)

        self.silent_record_cb = QCheckBox(
            "只录不放（静默录屏：耳机不播放会议声，通过虚拟/闲置音频设备正常录进 MP4）"
        )
        self.silent_record_cb.toggled.connect(
            lambda checked: self.silent_mode_changed.emit(checked)
        )
        form.addRow("静默模式：", self.silent_record_cb)

        silent_dev_row = QHBoxLayout()
        self.silent_device_combo = QComboBox()
        self.silent_device_combo.setMinimumWidth(220)
        self.refresh_audio_btn = QPushButton("刷新音频设备")
        self.refresh_audio_btn.clicked.connect(self._refresh_audio_devices)
        vb_cable_btn = QPushButton("下载免费 VB-Cable")
        vb_cable_btn.clicked.connect(
            lambda: webbrowser.open("https://vb-audio.com/Cable/")
        )
        silent_dev_row.addWidget(self.silent_device_combo, 1)
        silent_dev_row.addWidget(self.refresh_audio_btn)
        silent_dev_row.addWidget(vb_cable_btn)
        form.addRow("静默输出设备：", silent_dev_row)

        self.encoder_combo = QComboBox()
        self.encoder_combo.addItem("自动探测显卡最优编码（推荐：NVENC/QSV/AMF/x264）", "auto")
        self.encoder_combo.addItem("NVIDIA NVENC 硬件编码", "jim_nvenc")
        self.encoder_combo.addItem("Intel QuickSync (QSV) 硬件编码", "obs_qsv11")
        self.encoder_combo.addItem("AMD AMF 硬件编码", "h264_texture_amf")
        self.encoder_combo.addItem("CPU x264 软件编码（通用兼容）", "obs_x264")
        form.addRow("视频编码器：", self.encoder_combo)

        self.non_intrusive_combo = QComboBox()
        self.non_intrusive_combo.addItem("入会后自动置底并还回原工作焦点（推荐，不打扰办公）", "send_to_back")
        self.non_intrusive_combo.addItem("自动移至扩展副屏 / 虚拟副屏录屏（无副屏自动置底）", "secondary_monitor")
        self.non_intrusive_combo.addItem("不调整腾讯会议窗口位置", "none")
        form.addRow("无感防打扰：", self.non_intrusive_combo)

        self.cqp_spin = QSpinBox()
        self.cqp_spin.setRange(16, 30)
        self.cqp_spin.setToolTip("数值越小画质越高体积越大，会议推荐 22-24")
        form.addRow("画质 CQP（推荐 23）：", self.cqp_spin)

        self.pre_join_spin = QSpinBox()
        self.pre_join_spin.setRange(0, 600)
        self.pre_join_spin.setSuffix(" 秒")
        form.addRow("定时任务提前入会：", self.pre_join_spin)

        self.grace_spin = QSpinBox()
        self.grace_spin.setRange(2, 60)
        self.grace_spin.setSuffix(" 秒")
        form.addRow("散会判定缓冲：", self.grace_spin)

        self.keep_mkv_cb = QCheckBox("转封装 MP4 后保留原始 MKV 备份")
        form.addRow("原文件策略：", self.keep_mkv_cb)

        self.prevent_sleep_cb = QCheckBox("录屏期间自动阻止 Windows 息屏与休眠")
        form.addRow("电源保护：", self.prevent_sleep_cb)

        self.dismiss_popup_cb = QCheckBox("自动点击关闭腾讯会议官方“正在录制”提示框（防止遮挡）")
        form.addRow("防弹框遮挡：", self.dismiss_popup_cb)

        self.tray_close_cb = QCheckBox("点击窗口关闭按钮时最小化到系统托盘后台运行")
        form.addRow("托盘行为：", self.tray_close_cb)

        self.autostart_cb = QCheckBox("开机自动启动并静默最小化到系统托盘")
        form.addRow("开机自启：", self.autostart_cb)

        self.hud_cb = QCheckBox("录屏时自动显示置顶迷你悬浮胶囊（实时音频电平 + 一键标重点）")
        form.addRow("桌面悬浮窗：", self.hud_cb)

        self.hotkey_cb = QCheckBox(
            "启用全局快捷键（Ctrl+Alt+R 录/停 · Ctrl+Alt+M 标重点 · Ctrl+Alt+H 显隐窗口）"
        )
        form.addRow("全局热键：", self.hotkey_cb)

        self.wemeet_exe_edit = QLineEdit()
        form.addRow("腾讯会议路径：", self.wemeet_exe_edit)

        self.zoom_exe_edit = QLineEdit()
        self.zoom_exe_edit.setPlaceholderText("可选：未安装 Zoom 可留空")
        form.addRow("Zoom 客户端路径：", self.zoom_exe_edit)

        self.meet_mode_combo = QComboBox()
        self.meet_mode_combo.addItem(
            "复用本机 Chrome/Edge 已登录谷歌账号（默认，零二次登录）", "system_browser"
        )
        self.meet_mode_combo.addItem(
            "独立隔离浏览器目录（需登一次 Google，0 串音 + CDP 自动点加入）", "isolated_browser"
        )
        form.addRow("Google Meet 模式：", self.meet_mode_combo)

        self.meet_browser_edit = QLineEdit()
        self.meet_browser_edit.setPlaceholderText("默认使用本机 Chrome（复用已有谷歌登录态）")
        form.addRow("Google Meet 浏览器：", self.meet_browser_edit)

        self.obs_exe_edit = QLineEdit()
        form.addRow("OBS Studio 路径：", self.obs_exe_edit)

        self.obs_port_spin = QSpinBox()
        self.obs_port_spin.setRange(1024, 65535)
        form.addRow("OBS 独立控制端口：", self.obs_port_spin)

        self.ffmpeg_exe_edit = QLineEdit()
        form.addRow("FFmpeg 路径：", self.ffmpeg_exe_edit)

        form_wrap.addLayout(form)

        save_btn = QPushButton("保存设置")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self._on_save)
        form_wrap.addWidget(save_btn, alignment=Qt.AlignmentFlag.AlignRight)

        scroll.setWidget(left_card)
        columns.addWidget(scroll, 3)

        # Right column: Diagnostics, OBS provisioning & 5s test recording
        right_card = QFrame()
        right_card.setObjectName("Card")
        r_layout = QVBoxLayout(right_card)
        r_layout.setContentsMargins(16, 14, 16, 14)
        r_layout.setSpacing(10)

        sec2 = QLabel("OBS 隔离初始化与环境体检")
        sec2.setObjectName("SectionTitle")
        r_layout.addWidget(sec2)

        self.diag_label = QLabel("正在检测环境...")
        self.diag_label.setWordWrap(True)
        self.diag_label.setObjectName("Card")
        self.diag_label.setStyleSheet("padding: 10px;")
        r_layout.addWidget(self.diag_label)

        btn_row = QHBoxLayout()
        self.bootstrap_btn = QPushButton("一键开箱补齐环境 (便携 OBS/FFmpeg)")
        self.bootstrap_btn.setObjectName("PrimaryButton")
        self.bootstrap_btn.clicked.connect(self._on_auto_bootstrap)

        self.provision_btn = QPushButton("初始化 OBS 隔离配置")
        self.provision_btn.clicked.connect(self._on_provision_obs)

        refresh_diag_btn = QPushButton("刷新体检")
        refresh_diag_btn.clicked.connect(self.refresh_diagnostics)

        btn_row.addWidget(self.bootstrap_btn)
        btn_row.addWidget(self.provision_btn)
        btn_row.addWidget(refresh_diag_btn)
        r_layout.addLayout(btn_row)

        self.boot_progress = QProgressBar()
        self.boot_progress.setRange(0, 100)
        self.boot_progress.setVisible(False)
        r_layout.addWidget(self.boot_progress)

        self.boot_status_label = QLabel("")
        self.boot_status_label.setObjectName("MutedLabel")
        self.boot_status_label.setWordWrap(True)
        self.boot_status_label.setVisible(False)
        r_layout.addWidget(self.boot_status_label)

        self.test_btn = QPushButton("执行 5 秒测试录屏与画面预览")
        self.test_btn.clicked.connect(self._on_test_record)
        r_layout.addWidget(self.test_btn)

        self.test_status_label = QLabel("点击上方按钮可验证非黑屏与 MP4 输出。")
        self.test_status_label.setObjectName("MutedLabel")
        self.test_status_label.setWordWrap(True)
        r_layout.addWidget(self.test_status_label)

        self.preview_label = QLabel("测试录屏快照将显示在此处")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumHeight(210)
        self.preview_label.setStyleSheet(
            "background-color: #020617; border: 1px dashed #334155; border-radius: 8px; color: #64748b;"
        )
        r_layout.addWidget(self.preview_label, 1)

        columns.addWidget(right_card, 2)
        outer.addLayout(columns, 1)

    def load_from_settings(self) -> None:
        s = self.orchestrator.settings
        self.set_theme_selection(s.ui_theme)
        self.output_dir_edit.setText(s.output_dir)
        self.auto_watch_cb.setChecked(s.auto_watch_enabled)
        self.watch_wemeet_cb.setChecked(s.watch_wemeet)
        self.watch_zoom_cb.setChecked(s.watch_zoom)
        self.watch_gmeet_cb.setChecked(s.watch_google_meet)
        idx = self.capture_combo.findData(s.capture_mode)
        if idx >= 0:
            self.capture_combo.setCurrentIndex(idx)
        self.mic_cb.setChecked(s.record_microphone)
        self.sync_audio_mode_ui()
        self.silent_device_combo.clear()
        if s.silent_audio_device_id:
            self.silent_device_combo.addItem(
                s.silent_audio_device_name or s.silent_audio_device_id,
                s.silent_audio_device_id,
            )
        else:
            self.silent_device_combo.addItem(
                "未选择（点右侧“刷新音频设备”选择虚拟/闲置设备）", ""
            )
        enc_idx = self.encoder_combo.findData(s.obs_encoder)
        if enc_idx >= 0:
            self.encoder_combo.setCurrentIndex(enc_idx)
        ni_idx = self.non_intrusive_combo.findData(s.non_intrusive_mode)
        if ni_idx >= 0:
            self.non_intrusive_combo.setCurrentIndex(ni_idx)
        self.cqp_spin.setValue(s.video_cqp)
        self.pre_join_spin.setValue(s.pre_join_seconds)
        self.grace_spin.setValue(s.end_grace_seconds)
        self.keep_mkv_cb.setChecked(s.keep_raw_mkv)
        self.prevent_sleep_cb.setChecked(s.prevent_sleep_while_recording)
        self.dismiss_popup_cb.setChecked(s.auto_dismiss_recording_popup)
        self.tray_close_cb.setChecked(s.minimize_to_tray_on_close)
        self.autostart_cb.setChecked(is_autostart_enabled() or s.autostart_enabled)
        self.hud_cb.setChecked(s.show_floating_hud)
        self.hotkey_cb.setChecked(s.enable_global_hotkeys)
        self.wemeet_exe_edit.setText(s.wemeet_exe)
        self.zoom_exe_edit.setText(s.zoom_exe)
        gm_idx = self.meet_mode_combo.findData(s.meet_browser_mode)
        if gm_idx >= 0:
            self.meet_mode_combo.setCurrentIndex(gm_idx)
        self.meet_browser_edit.setText(s.meet_browser_exe)
        self.obs_exe_edit.setText(s.obs_exe)
        self.obs_port_spin.setValue(s.obs_ws_port)
        self.ffmpeg_exe_edit.setText(s.ffmpeg_exe)

    def set_theme_selection(self, theme_id: str) -> None:
        idx = self.theme_combo.findData(theme_id)
        if idx >= 0 and idx != self.theme_combo.currentIndex():
            self.theme_combo.blockSignals(True)
            self.theme_combo.setCurrentIndex(idx)
            self.theme_combo.blockSignals(False)

    def _on_theme_combo_changed(self) -> None:
        tid = str(self.theme_combo.currentData() or "")
        if tid:
            self.theme_changed.emit(tid)

    def sync_audio_mode_ui(self) -> None:
        s = self.orchestrator.settings
        mode = (
            "silent_device"
            if (s.silent_record_mode and s.silent_audio_device_id)
            else s.audio_capture_mode
        )
        self.audio_mode_combo.blockSignals(True)
        idx = self.audio_mode_combo.findData(mode)
        if idx >= 0:
            self.audio_mode_combo.setCurrentIndex(idx)
        self.audio_mode_combo.blockSignals(False)

        self.silent_record_cb.blockSignals(True)
        self.silent_record_cb.setChecked(bool(s.silent_record_mode))
        self.silent_record_cb.blockSignals(False)

    def _on_audio_mode_combo_changed(self) -> None:
        mode = str(self.audio_mode_combo.currentData() or "desktop_default")
        self.silent_record_cb.blockSignals(True)
        self.silent_record_cb.setChecked(mode == "silent_device")
        self.silent_record_cb.blockSignals(False)

    def _browse_output_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, "选择本地录屏保存目录", self.output_dir_edit.text()
        )
        if chosen:
            self.output_dir_edit.setText(chosen)

    def _on_save(self) -> None:
        chosen_audio_mode = str(self.audio_mode_combo.currentData() or "desktop_default")
        chosen_silent_dev = str(self.silent_device_combo.currentData() or "")
        silent_enabled = self.silent_record_cb.isChecked() or chosen_audio_mode == "silent_device"
        if silent_enabled and not chosen_silent_dev:
            QMessageBox.warning(
                self,
                "未选择静默音频设备",
                "“只录不放”模式需要先在“静默输出设备”中选择虚拟声卡（如 VB-Cable）或闲置设备。\n"
                "已自动切换为“系统默认桌面音频”以确保录屏有声音。",
            )
            silent_enabled = False
            chosen_audio_mode = "desktop_default"
        elif silent_enabled:
            chosen_audio_mode = "silent_device"

        updated = replace(
            self.orchestrator.settings,
            output_dir=self.output_dir_edit.text().strip() or r"D:\WeMeetRecordings",
            ui_theme=str(self.theme_combo.currentData() or "nebula_violet"),
            auto_watch_enabled=self.auto_watch_cb.isChecked(),
            watch_wemeet=self.watch_wemeet_cb.isChecked(),
            watch_zoom=self.watch_zoom_cb.isChecked(),
            watch_google_meet=self.watch_gmeet_cb.isChecked(),
            capture_mode=str(self.capture_combo.currentData()),
            audio_capture_mode=chosen_audio_mode,
            record_microphone=self.mic_cb.isChecked(),
            silent_record_mode=silent_enabled,
            silent_audio_device_id=chosen_silent_dev,
            silent_audio_device_name=self.silent_device_combo.currentText()
            if chosen_silent_dev
            else "",
            obs_encoder=str(self.encoder_combo.currentData()),
            prefer_nvenc=str(self.encoder_combo.currentData()) in ("auto", "jim_nvenc"),
            non_intrusive_mode=str(self.non_intrusive_combo.currentData()),
            video_cqp=self.cqp_spin.value(),
            pre_join_seconds=self.pre_join_spin.value(),
            end_grace_seconds=self.grace_spin.value(),
            keep_raw_mkv=self.keep_mkv_cb.isChecked(),
            prevent_sleep_while_recording=self.prevent_sleep_cb.isChecked(),
            auto_dismiss_recording_popup=self.dismiss_popup_cb.isChecked(),
            minimize_to_tray_on_close=self.tray_close_cb.isChecked(),
            autostart_enabled=self.autostart_cb.isChecked(),
            show_floating_hud=self.hud_cb.isChecked(),
            enable_global_hotkeys=self.hotkey_cb.isChecked(),
            wemeet_exe=self.wemeet_exe_edit.text().strip(),
            zoom_exe=self.zoom_exe_edit.text().strip(),
            meet_browser_mode=str(self.meet_mode_combo.currentData()),
            meet_browser_exe=self.meet_browser_edit.text().strip(),
            obs_exe=self.obs_exe_edit.text().strip(),
            obs_ws_port=self.obs_port_spin.value(),
            ffmpeg_exe=self.ffmpeg_exe_edit.text().strip(),
        )
        try:
            set_autostart_enabled(self.autostart_cb.isChecked(), minimized=True)
        except Exception:
            pass
        self.orchestrator.apply_settings(updated)
        self.sync_audio_mode_ui()
        self.refresh_diagnostics()
        self.settings_saved.emit()

    def _refresh_audio_devices(self) -> None:
        self.refresh_audio_btn.setEnabled(False)
        self.refresh_audio_btn.setText("扫描中...")

        def _worker() -> None:
            devices = self.orchestrator.obs.list_audio_output_devices()
            self._audio_bridge.loaded.emit(devices)

        threading.Thread(target=_worker, name="AudioProbeWorker", daemon=True).start()

    def _on_audio_devices_loaded(self, devices: list) -> None:
        self.refresh_audio_btn.setEnabled(True)
        self.refresh_audio_btn.setText("刷新音频设备")
        prev_id = str(
            self.silent_device_combo.currentData()
            or self.orchestrator.settings.silent_audio_device_id
            or ""
        )
        self.silent_device_combo.clear()
        if not devices:
            self.silent_device_combo.addItem(
                "未获取到设备（请先初始化 OBS 环境后再试）", ""
            )
            return
        for name, dev_id in devices:
            self.silent_device_combo.addItem(name, dev_id)
        if prev_id:
            idx = self.silent_device_combo.findData(prev_id)
            if idx >= 0:
                self.silent_device_combo.setCurrentIndex(idx)

    def _on_provision_obs(self) -> None:
        try:
            res = OBSProvisioner(obs_exe=self.orchestrator.settings.obs_exe).provision(
                self.orchestrator.settings
            )
            self.refresh_diagnostics()
            QMessageBox.information(
                self,
                "OBS 隔离环境初始化成功",
                "\n".join(f"• {note}" for note in res.notes),
            )
        except Exception as exc:
            QMessageBox.critical(self, "初始化失败", str(exc))

    def _on_auto_bootstrap(self) -> None:
        self.bootstrap_btn.setEnabled(False)
        self.boot_progress.setVisible(True)
        self.boot_progress.setValue(0)
        self.boot_status_label.setVisible(True)
        self.boot_status_label.setText("正在执行开箱环境检测...")

        def _worker() -> None:
            try:
                cur = self.orchestrator.settings
                status = inspect_bootstrap_status(cur)
                notes: list[str] = [f"显卡编码自适应：{status.gpu.label}"]
                new_obs = cur.obs_exe
                new_ff = cur.ffmpeg_exe
                new_fp = cur.ffprobe_exe

                if not status.ffmpeg_ready:
                    new_ff, new_fp = install_portable_ffmpeg(
                        on_progress=lambda msg, pct: self._boot_bridge.progress.emit(msg, pct)
                    )
                    notes.append(f"已自动部署绿色便携 FFmpeg：{new_ff}")
                else:
                    new_ff = status.ffmpeg_path
                    notes.append(f"FFmpeg 已就绪：{new_ff}")

                if not status.obs_ready:
                    new_obs = install_portable_obs(
                        on_progress=lambda msg, pct: self._boot_bridge.progress.emit(msg, pct)
                    )
                    notes.append(f"已自动部署绿色便携 OBS Studio：{new_obs}")
                else:
                    new_obs = status.obs_path
                    mode_tag = "便携绿色版" if status.obs_is_portable else "本机安装版"
                    notes.append(f"OBS Studio（{mode_tag}）已就绪：{new_obs}")

                updated = replace(
                    cur,
                    obs_exe=new_obs,
                    ffmpeg_exe=new_ff,
                    ffprobe_exe=new_fp or cur.ffprobe_exe,
                )
                self.orchestrator.apply_settings(updated)
                OBSProvisioner(obs_exe=new_obs).provision(updated)
                notes.append("已完成独立 OBS 隔离配置与 WebSocket 自动初始化。")

                if not status.wemeet_ready:
                    notes.append("⚠️ 本机尚未安装腾讯会议客户端，点击确定后将为你打开官方下载页。")

                self._boot_bridge.finished.emit("\n".join(notes))
            except Exception as exc:
                self._boot_bridge.failed.emit(str(exc))

        threading.Thread(target=_worker, name="BootstrapWorker", daemon=True).start()

    def _on_bootstrap_progress(self, msg: str, pct: int) -> None:
        self.boot_status_label.setText(msg)
        if pct < 0:
            self.boot_progress.setRange(0, 0)
        else:
            self.boot_progress.setRange(0, 100)
            self.boot_progress.setValue(min(100, pct))

    def _on_bootstrap_finished(self, summary: str) -> None:
        self.bootstrap_btn.setEnabled(True)
        self.boot_progress.setRange(0, 100)
        self.boot_progress.setValue(100)
        self.boot_status_label.setText("✅ 开箱环境初始化完成！")
        self.load_from_settings()
        self.refresh_diagnostics()
        QMessageBox.information(self, "开箱环境准备就绪", summary)
        if not inspect_bootstrap_status(self.orchestrator.settings).wemeet_ready:
            webbrowser.open(WEMEET_DOWNLOAD_URL)

    def _on_bootstrap_failed(self, err: str) -> None:
        self.bootstrap_btn.setEnabled(True)
        self.boot_progress.setVisible(False)
        self.boot_status_label.setText(f"❌ 自动补齐环境失败：{err}")
        QMessageBox.warning(self, "自动补齐失败", err)

    def refresh_diagnostics(self) -> None:
        diag = self.orchestrator.obs.run_diagnostics()
        boot = inspect_bootstrap_status(self.orchestrator.settings)
        lines = [f"🖥️ <b>自动识别显卡编码</b>：{boot.gpu.label} ({boot.gpu.recommended_obs_encoder})"]
        for name, (ok, detail) in diag.items():
            icon = "✅" if ok else "⚠️"
            lines.append(f"{icon} <b>{name}</b>：{detail}")
        self.diag_label.setText("<br>".join(lines))

    def _on_test_record(self) -> None:
        self.test_btn.setEnabled(False)
        self.test_status_label.setText("正在启动 OBS、采集 5 秒测试视频并无损转封装 MP4...")

        def _worker() -> None:
            try:
                png_bytes, mp4_path = self.orchestrator.run_test_recording(5)
                self._test_bridge.finished.emit(png_bytes, str(mp4_path))
            except Exception as exc:
                self._test_bridge.failed.emit(str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_test_finished(self, png_bytes: bytes, mp4_path: str) -> None:
        self.test_btn.setEnabled(True)
        self.test_status_label.setText(f"✅ 测试录屏成功！已保存至：{mp4_path}")
        pix = QPixmap()
        if pix.loadFromData(png_bytes):
            scaled = pix.scaled(
                self.preview_label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.preview_label.setPixmap(scaled)
        self.refresh_diagnostics()

    def _on_test_failed(self, err: str) -> None:
        self.test_btn.setEnabled(True)
        self.test_status_label.setText(f"❌ 测试录屏失败：{err}")
        QMessageBox.warning(self, "测试录屏失败", err)
