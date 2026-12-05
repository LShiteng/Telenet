"""Modern sci-fi / tech animated PySide6 widgets."""

from __future__ import annotations

import math

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
    Property,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QLinearGradient,
    QPainter,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QGraphicsOpacityEffect,
    QStackedWidget,
    QWidget,
)

from src.ui.theme import DEFAULT_THEME_ID, THEMES, ThemeSpec


class TechOrbWidget(QWidget):
    """Animated glowing cyber-radar ring in the sidebar header."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(44, 44)
        self._angle = 0.0
        self._pulse = 0.0
        self._recording = False
        self._theme: ThemeSpec = THEMES[DEFAULT_THEME_ID]
        self._timer = QTimer(self)
        self._timer.setInterval(33)  # ~30fps smooth & ultra-low CPU
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        self.update()

    def set_recording(self, recording: bool) -> None:
        self._recording = recording
        self.update()

    def _tick(self) -> None:
        self._angle = (self._angle + (4.5 if self._recording else 1.8)) % 360.0
        self._pulse = (self._pulse + 0.12) % (2.0 * math.pi)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        cx, cy = self.width() / 2.0, self.height() / 2.0
        primary = QColor("#fb7185") if self._recording else QColor(self._theme.accent)
        secondary = QColor("#e11d48") if self._recording else QColor(self._theme.accent2)

        # Outer breathing halo
        halo_alpha = int(45 + 35 * (0.5 + 0.5 * math.sin(self._pulse)))
        grad = QRadialGradient(QPointF(cx, cy), 21.0)
        c0 = QColor(primary)
        c0.setAlpha(halo_alpha)
        c1 = QColor(primary)
        c1.setAlpha(0)
        grad.setColorAt(0.0, c0)
        grad.setColorAt(1.0, c1)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawEllipse(QPointF(cx, cy), 21.0, 21.0)

        # Rotating sweep ring
        ring_rect = QRectF(cx - 16.0, cy - 16.0, 32.0, 32.0)
        conical = QConicalGradient(QPointF(cx, cy), -self._angle)
        conical.setColorAt(0.0, primary)
        conical.setColorAt(0.35, secondary)
        fade = QColor(secondary)
        fade.setAlpha(20)
        conical.setColorAt(0.75, fade)
        conical.setColorAt(1.0, primary)

        pen = QPen(QBrush(conical), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(ring_rect)

        # Inner core circle
        core_r = 7.5 + (1.5 if self._recording else 0.7) * math.sin(self._pulse)
        core_grad = QLinearGradient(cx - 8, cy - 8, cx + 8, cy + 8)
        core_grad.setColorAt(0.0, primary)
        core_grad.setColorAt(1.0, secondary)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(core_grad))
        painter.drawEllipse(QPointF(cx, cy), core_r, core_r)

        # Specular dot
        painter.setBrush(QColor(255, 255, 255, 180))
        painter.drawEllipse(QPointF(cx - 2.3, cy - 2.3), 2.0, 2.0)
        painter.end()


class PulsingDot(QWidget):
    """Breathing neon status LED dot."""

    def __init__(self, color: str = "#a78bfa", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(16, 16)
        self._color = QColor(color)
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_color(self, hex_color: str) -> None:
        self._color = QColor(hex_color)
        self.update()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.16) % (2.0 * math.pi)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        pulse = 0.5 + 0.5 * math.sin(self._phase)

        ring = QColor(self._color)
        ring.setAlpha(int(25 + 85 * pulse))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ring)
        painter.drawEllipse(QPointF(cx, cy), 4.5 + 2.8 * pulse, 4.5 + 2.8 * pulse)

        painter.setBrush(self._color)
        painter.drawEllipse(QPointF(cx, cy), 3.6, 3.6)
        painter.end()


class LiveWaveBar(QWidget):
    """Animated neon equalizer bars shown while recording is active."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(36, 20)
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._tick)

    def set_active(self, active: bool) -> None:
        self.setVisible(active)
        if active:
            self._timer.start()
        else:
            self._timer.stop()

    def _tick(self) -> None:
        self._phase += 0.35
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)

        bar_count = 5
        bar_w = 4.0
        gap = 3.0
        h = float(self.height())
        for i in range(bar_count):
            val = 0.3 + 0.7 * abs(math.sin(self._phase + i * 0.9))
            bh = max(4.0, h * val)
            x = 2.0 + i * (bar_w + gap)
            y = (h - bh) / 2.0
            grad = QLinearGradient(x, y, x, y + bh)
            grad.setColorAt(0.0, QColor("#fb7185"))
            grad.setColorAt(1.0, QColor("#f43f5e"))
            painter.setBrush(QBrush(grad))
            painter.drawRoundedRect(QRectF(x, y, bar_w, bh), 2.0, 2.0)
        painter.end()


class AnimatedSwitch(QAbstractButton):
    """Smooth animated modern toggle switch with cyan glow."""

    toggled_changed = Signal(bool)

    def __init__(self, text: str = "", checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setText(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._theme: ThemeSpec = THEMES[DEFAULT_THEME_ID]
        self._offset = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"knobOffset", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._on_toggled)
        self.setMinimumHeight(26)
        self.setMinimumWidth(46 + (len(text) * 14 if text else 0))

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        self.update()

    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, val: float) -> None:
        self._offset = val
        self.update()

    knobOffset = Property(float, _get_offset, _set_offset)  # noqa: N815

    def _on_toggled(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()
        self.toggled_changed.emit(checked)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        track_w, track_h = 42.0, 22.0
        y0 = (self.height() - track_h) / 2.0
        track_rect = QRectF(1.0, y0, track_w, track_h)

        if self._offset > 0.05:
            grad = QLinearGradient(0, y0, track_w, y0)
            grad.setColorAt(0.0, QColor(self._theme.accent))
            grad.setColorAt(1.0, QColor(self._theme.accent2))
            painter.setBrush(QBrush(grad))
            painter.setPen(QPen(QColor(self._theme.accent_light_border), 1.0))
        else:
            painter.setBrush(QColor(self._theme.switch_off_bg))
            painter.setPen(QPen(QColor(self._theme.switch_off_border), 1.0))
        painter.drawRoundedRect(track_rect, track_h / 2.0, track_h / 2.0)

        knob_d = 16.0
        knob_x = 4.0 + self._offset * (track_w - knob_d - 6.0)
        knob_y = y0 + (track_h - knob_d) / 2.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(QRectF(knob_x, knob_y, knob_d, knob_d))

        if self.text():
            painter.setPen(QColor(self._theme.text))
            painter.drawText(
                QRectF(track_w + 10.0, 0, self.width() - track_w - 10.0, self.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self.text(),
            )
        painter.end()


class ScanLaserWidget(QWidget):
    """Animated cyber QR scanning laser bar for the QR Login Dialog."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(76)
        self._pos = 0.0
        self._dir = 1.0
        self._done = False
        self._theme: ThemeSpec = THEMES[DEFAULT_THEME_ID]
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        self.update()

    def set_done(self, done: bool) -> None:
        self._done = done
        self.update()

    def _tick(self) -> None:
        if not self._done:
            self._pos += 0.032 * self._dir
            if self._pos >= 1.0:
                self._pos = 1.0
                self._dir = -1.0
            elif self._pos <= 0.0:
                self._pos = 0.0
                self._dir = 1.0
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())

        # Dark glass frame
        painter.setBrush(QColor(self._theme.laser_bg))
        accent = QColor("#34d399") if self._done else QColor(self._theme.accent)
        border_c = QColor(accent)
        border_c.setAlpha(130 if self._done else 75)
        painter.setPen(QPen(border_c, 1.0))
        painter.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 10, 10)

        # Cyber corner brackets
        painter.setPen(QPen(accent, 2.5))
        c = 14.0
        m = 10.0
        # Top-left
        painter.drawLine(QPointF(m, m), QPointF(m + c, m))
        painter.drawLine(QPointF(m, m), QPointF(m, m + c))
        # Top-right
        painter.drawLine(QPointF(w - m, m), QPointF(w - m - c, m))
        painter.drawLine(QPointF(w - m, m), QPointF(w - m, m + c))
        # Bottom-left
        painter.drawLine(QPointF(m, h - m), QPointF(m + c, h - m))
        painter.drawLine(QPointF(m, h - m), QPointF(m, h - m - c))
        # Bottom-right
        painter.drawLine(QPointF(w - m, h - m), QPointF(w - m - c, h - m))
        painter.drawLine(QPointF(w - m, h - m), QPointF(w - m, h - m - c))

        if not self._done:
            y = 14.0 + self._pos * (h - 28.0)
            r, g, b, a = self._theme.laser_mid_rgba
            grad = QLinearGradient(20, y, w - 20, y)
            grad.setColorAt(0.0, QColor(r, g, b, 0))
            grad.setColorAt(0.5, QColor(r, g, b, a))
            grad.setColorAt(1.0, QColor(r, g, b, 0))
            painter.setPen(QPen(QBrush(grad), 2.5))
            painter.drawLine(QPointF(20, y), QPointF(w - 20, y))
        else:
            painter.setPen(QColor("#34d399"))
            painter.drawText(
                QRectF(0, 0, w, h),
                Qt.AlignmentFlag.AlignCenter,
                "SESSION VERIFIED  ·  持久化登录态已锁定",
            )
        painter.end()


class AnimatedStackedWidget(QStackedWidget):
    """QStackedWidget with smooth opacity fade-in page transitions."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._anim: QPropertyAnimation | None = None

    def set_current_index_animated(self, index: int) -> None:
        if index == self.currentIndex() or index < 0 or index >= self.count():
            self.setCurrentIndex(index)
            return
        self.setCurrentIndex(index)
        widget = self.currentWidget()
        if widget is None:
            return
        effect = widget.graphicsEffect()
        if not isinstance(effect, QGraphicsOpacityEffect):
            effect = QGraphicsOpacityEffect(widget)
            widget.setGraphicsEffect(effect)
        effect.setOpacity(0.15)
        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(220)
        anim.setStartValue(0.15)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.finished.connect(lambda: widget.setGraphicsEffect(None))
        self._anim = anim
        anim.start()
