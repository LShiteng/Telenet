"""Live screen / screen-share preview page powered by OBS GetSourceScreenshot."""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.core.orchestrator import RecordingOrchestrator
from src.platforms import PLATFORM_LABELS
from src.wemeet.detector import WindowInfo


class _PreviewBridge(QObject):
    frame_ready = Signal(bytes, str)
    frame_error = Signal(str)


def _is_frame_all_black(image: QImage) -> bool:
    """Fast 9-point sample check to warn the user if capture appears all-black."""
    if image.isNull() or image.width() < 10 or image.height() < 10:
        return False
    w, h = image.width(), image.height()
    xs = (w // 4, w // 2, (w * 3) // 4)
    ys = (h // 4, h // 2, (h * 3) // 4)
    for x in xs:
        for y in ys:
            c = image.pixelColor(x, y)
            if c.red() > 8 or c.green() > 8 or c.blue() > 8:
                return False
    return True


class PreviewPage(QWidget):
    """Real-time preview of Tencent Meeting / screen-share feed captured by OBS."""

    def __init__(
        self, orchestrator: RecordingOrchestrator, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.orchestrator = orchestrator
        self._bridge = _PreviewBridge()
        self._bridge.frame_ready.connect(self._on_frame_ready)
        self._bridge.frame_error.connect(self._on_frame_error)

        self._live_enabled = False
        self._fetching = False
        self._last_png: bytes = b""
        self._last_pixmap: QPixmap | None = None
        self._windows_cache: list[WindowInfo] = []

        self._timer = QTimer(self)
        self._timer.setInterval(900)
        self._timer.timeout.connect(self._request_single_frame)

        self._build_ui()
        self.refresh_window_list()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)

        top_row = QHBoxLayout()
        title = QLabel("投屏与会议画面实时预览")
        title.setObjectName("PageTitle")
        top_row.addWidget(title)
        top_row.addStretch()

        self.meta_label = QLabel("预览未开启（点击「开始实时预览」查看 OBS 实际录屏画面）")
        self.meta_label.setObjectName("MutedLabel")
        top_row.addWidget(self.meta_label)
        root.addLayout(top_row)

        # Control Bar Card
        ctrl_card = QFrame()
        ctrl_card.setObjectName("Card")
        c_layout = QHBoxLayout(ctrl_card)
        c_layout.setContentsMargins(14, 10, 14, 10)
        c_layout.setSpacing(10)

        c_layout.addWidget(QLabel("捕获源："))
        self.source_combo = QComboBox()
        self.source_combo.setMinimumWidth(290)
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        c_layout.addWidget(self.source_combo, 1)

        refresh_win_btn = QPushButton("刷新窗口")
        refresh_win_btn.clicked.connect(self.refresh_window_list)
        c_layout.addWidget(refresh_win_btn)

        self.live_btn = QPushButton("开始实时预览")
        self.live_btn.setObjectName("PrimaryButton")
        self.live_btn.clicked.connect(self._toggle_live)
        c_layout.addWidget(self.live_btn)

        snap_btn = QPushButton("刷新单帧")
        snap_btn.clicked.connect(self._request_single_frame)
        c_layout.addWidget(snap_btn)

        save_btn = QPushButton("保存截图")
        save_btn.clicked.connect(self._save_snapshot)
        c_layout.addWidget(save_btn)

        root.addWidget(ctrl_card)

        # Warning Banner (hidden unless black screen detected)
        self.warn_banner = QLabel(
            "⚠️ 检测到当前预览画面全黑：可能是腾讯会议硬件加速或窗口最小化导致。"
            "建议在上方切换为「显示器整屏捕获」，或在腾讯会议设置中关闭硬件加速。"
        )
        self.warn_banner.setWordWrap(True)
        self.warn_banner.setVisible(False)
        self.warn_banner.setStyleSheet(
            "background-color: #451a03; color: #fde68a; border: 1px solid #d97706; "
            "border-radius: 8px; padding: 8px 12px;"
        )
        root.addWidget(self.warn_banner)

        # Large Live Canvas Card
        canvas_card = QFrame()
        canvas_card.setObjectName("Card")
        cv_layout = QVBoxLayout(canvas_card)
        cv_layout.setContentsMargins(12, 12, 12, 12)

        self.canvas = QLabel("点击上方「开始实时预览」或「刷新单帧」查看投屏 / 会议室实时画面")
        self.canvas.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.canvas.setMinimumHeight(410)
        self.canvas.setStyleSheet(
            "background-color: #020617; border: 1px dashed #334155; border-radius: 8px; color: #94a3b8;"
        )
        cv_layout.addWidget(self.canvas, 1)

        tip = QLabel(
            "提示：预览画面即为 OBS 实际录屏写入 MP4 的画面。若会议中开启了独立投屏/共享屏幕窗口，"
            "点击「刷新窗口」即可在下拉框中直接选中该投屏窗口进行锁定预览与录制。"
        )
        tip.setWordWrap(True)
        tip.setObjectName("MutedLabel")
        cv_layout.addWidget(tip)

        root.addWidget(canvas_card, 1)

    def refresh_window_list(self) -> None:
        prev_data = self.source_combo.currentData()
        all_items = self.orchestrator.list_all_meeting_windows()
        self._windows_cache = [w for _plat, w in all_items]

        self.source_combo.blockSignals(True)
        self.source_combo.clear()
        self.source_combo.addItem("自动锁定当前会议窗口（腾讯会议 / Zoom / Google Meet）", ("auto", None))
        self.source_combo.addItem("显示器整屏捕获（全屏投屏 / 防黑屏兜底）", ("monitor", None))
        for plat, w in all_items:
            p_tag = PLATFORM_LABELS.get(plat, plat)
            label = f"[{p_tag}] {w.title or w.class_name} ({w.width}x{w.height})"
            if w.is_minimized:
                label += " [已最小化]"
            self.source_combo.addItem(label, ("window", w.hwnd))

        if prev_data is not None:
            idx = self.source_combo.findData(prev_data)
            if idx >= 0:
                self.source_combo.setCurrentIndex(idx)
        self.source_combo.blockSignals(False)

    def set_page_active(self, active: bool) -> None:
        """Pause background polling when user switches away to save CPU/GPU."""
        if not active:
            self._timer.stop()
        elif self._live_enabled:
            self._timer.start()
            self._request_single_frame()

    def _toggle_live(self) -> None:
        self._live_enabled = not self._live_enabled
        if self._live_enabled:
            self.live_btn.setText("暂停实时预览")
            self.live_btn.setObjectName("DangerButton")
            self.live_btn.style().unpolish(self.live_btn)
            self.live_btn.style().polish(self.live_btn)
            self.meta_label.setText("正在连接 OBS 并拉取实时投屏画面...")
            self._timer.start()
            self._request_single_frame()
        else:
            self._timer.stop()
            self.live_btn.setText("开始实时预览")
            self.live_btn.setObjectName("PrimaryButton")
            self.live_btn.style().unpolish(self.live_btn)
            self.live_btn.style().polish(self.live_btn)
            self.meta_label.setText("实时预览已暂停")

    def _on_source_changed(self) -> None:
        if self._live_enabled:
            self._request_single_frame()

    def _selected_target(self) -> tuple[str, WindowInfo | None]:
        data = self.source_combo.currentData()
        if not data:
            return "auto", None
        mode, hwnd = data
        if mode == "window" and hwnd is not None:
            for w in self._windows_cache:
                if w.hwnd == hwnd:
                    return "window", w
        return str(mode), None

    def _request_single_frame(self) -> None:
        if self._fetching:
            return
        self._fetching = True
        mode, win = self._selected_target()

        def _worker() -> None:
            try:
                png, desc = self.orchestrator.capture_live_preview_frame(
                    target_mode=mode,
                    selected_window=win,
                    width=1280,
                    height=720,
                )
                self._bridge.frame_ready.emit(png, desc)
            except Exception as exc:
                self._bridge.frame_error.emit(str(exc))

        threading.Thread(target=_worker, name="PreviewFrameWorker", daemon=True).start()

    def _on_frame_ready(self, png_bytes: bytes, desc: str) -> None:
        self._fetching = False
        self._last_png = png_bytes
        img = QImage()
        if img.loadFromData(png_bytes):
            self.warn_banner.setVisible(_is_frame_all_black(img))
            pix = QPixmap.fromImage(img)
            self._last_pixmap = pix
            self._render_pixmap()
            ts = datetime.now().strftime("%H:%M:%S")
            self.meta_label.setText(f"● 实时画面 | {desc} | 更新于 {ts}")

    def _on_frame_error(self, err: str) -> None:
        self._fetching = False
        self.meta_label.setText(f"⚠️ 预览获取失败：{err}")

    def _render_pixmap(self) -> None:
        if self._last_pixmap is None or self._last_pixmap.isNull():
            return
        scaled = self._last_pixmap.scaled(
            self.canvas.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.canvas.setPixmap(scaled)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._render_pixmap()

    def _save_snapshot(self) -> None:
        if not self._last_png:
            QMessageBox.information(self, "暂无画面", "请先点击「刷新单帧」或「开始实时预览」。")
            return
        default_name = f"wemeet_preview_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        default_path = str(self.orchestrator.settings.ensure_output_dir() / default_name)
        chosen, _ = QFileDialog.getSaveFileName(
            self, "保存当前预览截图", default_path, "PNG 图片 (*.png)"
        )
        if chosen:
            Path(chosen).write_bytes(self._last_png)
            QMessageBox.information(self, "已保存", f"截图已保存至：\n{chosen}")
