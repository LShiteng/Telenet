"""Always-on-top draggable mini recording capsule with real-time VU meter & quick bookmark."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.ui.effects import LiveWaveBar, PulsingDot
from src.ui.theme import DEFAULT_THEME_ID, THEMES, ThemeSpec


class FloatingHudWidget(QWidget):
    """Sleek frameless floating recording capsule displayed during active recording."""

    bookmark_clicked = Signal()
    stop_clicked = Signal()
    restore_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedHeight(48)
        self.setMinimumWidth(330)
        self._drag_offset: QPoint | None = None
        self._positioned_once = False
        self._theme: ThemeSpec = THEMES[DEFAULT_THEME_ID]

        outer = QVBoxLayout(self)
        outer.setContentsMargins(2, 2, 2, 2)

        self.capsule = QFrame()
        layout = QHBoxLayout(self.capsule)
        layout.setContentsMargins(12, 6, 10, 6)
        layout.setSpacing(8)

        self.dot = PulsingDot("#fb7185")
        layout.addWidget(self.dot)

        self.timer_label = QLabel("REC 00:00:00")
        self.timer_label.setToolTip("双击悬浮胶囊返回主窗口，按住左键可拖动位置")
        layout.addWidget(self.timer_label)

        self.wave_bar = LiveWaveBar()
        self.wave_bar.set_active(False)
        layout.addWidget(self.wave_bar)

        self.bookmark_btn = QPushButton("🔖 重点")
        self.bookmark_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bookmark_btn.setToolTip("标记当前时间点为会议重点 (Ctrl+Alt+M)")
        self.bookmark_btn.clicked.connect(self.bookmark_clicked.emit)
        layout.addWidget(self.bookmark_btn)

        self.stop_btn = QPushButton("■ 停录")
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.setToolTip("停止当前录屏并无损保存 MP4 (Ctrl+Alt+R)")
        self.stop_btn.clicked.connect(self.stop_clicked.emit)
        layout.addWidget(self.stop_btn)

        outer.addWidget(self.capsule)
        self.set_theme(self._theme)

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        self.capsule.setStyleSheet(
            f"background-color: {theme.menu_bg}; "
            f"border: 1px solid {theme.border_hover}; "
            "border-radius: 21px;"
        )
        timer_fg = "#be123c" if theme.is_light else "#fecdd3"
        self.timer_label.setStyleSheet(
            f"color: {timer_fg}; font-family: Consolas, 'Cascadia Mono', monospace; "
            "font-size: 12px; font-weight: 800; border: none; background: transparent;"
        )
        self.bookmark_btn.setStyleSheet(
            f"background-color: {theme.pill_bg}; color: {theme.pill_text}; "
            f"border: 1px solid {theme.border_hover}; border-radius: 12px; "
            "padding: 4px 10px; font-size: 11px; font-weight: 700;"
        )
        stop_fg = "#ffffff" if theme.is_light else "#fecdd3"
        stop_bg = "#e11d48" if theme.is_light else "rgba(225, 29, 72, 0.25)"
        self.stop_btn.setStyleSheet(
            f"background-color: {stop_bg}; color: {stop_fg}; "
            "border: 1px solid rgba(251, 113, 133, 0.65); border-radius: 12px; "
            "padding: 4px 10px; font-size: 11px; font-weight: 700;"
        )

    def set_recording_active(self, active: bool) -> None:
        self.wave_bar.set_active(active)
        if active and not self._positioned_once:
            self._place_default_corner()
            self._positioned_once = True

    def update_tick(self, elapsed_sec: int, title: str = "") -> None:
        h, rem = divmod(max(0, elapsed_sec), 3600)
        m, s = divmod(rem, 60)
        self.timer_label.setText(f"REC {h:02d}:{m:02d}:{s:02d}")
        if title:
            self.setToolTip(f"正在录制：{title}\n双击打开主窗口 · 按住左键拖动")

    def set_audio_level(self, level: float) -> None:
        self.wave_bar.set_level(level)

    def _place_default_corner(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.adjustSize()
        x = max(geo.left() + 16, geo.right() - self.width() - 28)
        y = geo.top() + 22
        self.move(x, y)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.restore_clicked.emit()
            event.accept()
