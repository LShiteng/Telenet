"""Nebula Violet (Linear-inspired modern cyber-tech) theme & glowing vector icon builder."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
)


def build_app_icon(recording: bool = False) -> QIcon:
    """Draw a crisp 64x64 glowing Nebula Violet app/tray icon."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    grad = QLinearGradient(4, 4, 60, 60)
    if recording:
        grad.setColorAt(0.0, QColor("#fb7185"))
        grad.setColorAt(1.0, QColor("#be123c"))
    else:
        grad.setColorAt(0.0, QColor("#8b5cf6"))
        grad.setColorAt(0.55, QColor("#a855f7"))
        grad.setColorAt(1.0, QColor("#ec4899"))

    painter.setBrush(QBrush(grad))
    painter.setPen(QPen(QColor(255, 255, 255, 48), 1.5))
    painter.drawRoundedRect(4, 4, 56, 56, 16, 16)

    painter.setBrush(QColor("#ffffff"))
    painter.setPen(Qt.PenStyle.NoPen)
    if recording:
        painter.drawEllipse(QPointF(32, 32), 11, 11)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 130), 2.5))
        painter.drawEllipse(QPointF(32, 32), 18, 18)
    else:
        painter.drawRoundedRect(14, 21, 24, 22, 6, 6)
        painter.drawPolygon(
            [
                QPoint(40, 27),
                QPoint(51, 20),
                QPoint(51, 44),
                QPoint(40, 37),
            ]
        )

    painter.end()
    return QIcon(pixmap)


APP_QSS = """
QWidget {
    background-color: transparent;
    color: #fafafa;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}

QMainWindow, QDialog {
    background-color: #09090b;
    color: #fafafa;
}

QWidget#CentralCanvas {
    background-color: #09090b;
}

QWidget#RightPane {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #0b0b10, stop:0.55 #101018, stop:1 #09090b);
}

QFrame#Sidebar {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #111118, stop:0.65 #0d0d13, stop:1 #09090b);
    border-right: 1px solid rgba(167, 139, 250, 0.16);
}

QFrame#TopBar {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #111118, stop:1 #161422);
    border-bottom: 1px solid rgba(167, 139, 250, 0.16);
}

QFrame#Card {
    background-color: rgba(24, 24, 32, 0.90);
    border: 1px solid rgba(167, 139, 250, 0.18);
    border-radius: 14px;
}

QFrame#Card:hover {
    border: 1px solid rgba(167, 139, 250, 0.38);
}

QFrame#TelemetryCard {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 rgba(139, 92, 246, 0.18), stop:1 rgba(24, 24, 32, 0.85));
    border: 1px solid rgba(167, 139, 250, 0.28);
    border-radius: 12px;
}

QLabel#PageTitle {
    font-size: 20px;
    font-weight: 700;
    color: #fafafa;
    letter-spacing: 0.5px;
}

QLabel#SectionTitle {
    font-size: 14px;
    font-weight: 700;
    color: #ede9fe;
}

QLabel#MutedLabel {
    color: #a1a1aa;
    font-size: 12px;
}

QLabel#StatusBadge {
    padding: 5px 12px;
    border-radius: 14px;
    font-weight: 600;
    font-size: 12px;
    background-color: rgba(139, 92, 246, 0.16);
    border: 1px solid rgba(167, 139, 250, 0.38);
    color: #ddd6fe;
}

QLabel#SessionPill {
    padding: 4px 10px;
    border-radius: 10px;
    font-size: 11px;
    font-weight: 600;
    background-color: rgba(52, 211, 153, 0.14);
    border: 1px solid rgba(52, 211, 153, 0.36);
    color: #6ee7b7;
}

QPushButton {
    background-color: rgba(39, 39, 50, 0.92);
    color: #f4f4f5;
    border: 1px solid rgba(161, 161, 170, 0.24);
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 500;
}

QPushButton:hover {
    background-color: rgba(54, 54, 70, 0.96);
    border: 1px solid rgba(167, 139, 250, 0.6);
    color: #ffffff;
}

QPushButton:pressed {
    background-color: rgba(32, 32, 42, 1.0);
}

QPushButton:disabled {
    background-color: rgba(24, 24, 30, 0.65);
    color: #52525b;
    border: 1px solid rgba(63, 63, 70, 0.4);
}

QPushButton#PrimaryButton {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #8b5cf6, stop:0.55 #a855f7, stop:1 #ec4899);
    border: 1px solid rgba(216, 180, 254, 0.52);
    color: #ffffff;
    font-weight: 700;
}

QPushButton#PrimaryButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #9d74f8, stop:0.55 #b975fa, stop:1 #f472b6);
    border: 1px solid #e9d5ff;
}

QPushButton#DangerButton {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #f43f5e, stop:1 #be123c);
    border: 1px solid rgba(251, 113, 133, 0.6);
    color: #ffffff;
    font-weight: 700;
}

QPushButton#DangerButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #fb7185, stop:1 #e11d48);
}

QPushButton#GhostButton {
    background-color: rgba(139, 92, 246, 0.12);
    border: 1px solid rgba(167, 139, 250, 0.36);
    color: #ddd6fe;
    font-weight: 600;
}

QPushButton#GhostButton:hover {
    background-color: rgba(139, 92, 246, 0.24);
    border: 1px solid #c4b5fd;
    color: #ffffff;
}

QPushButton#NavButton {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    text-align: left;
    padding: 11px 14px;
    color: #a1a1aa;
    font-size: 13px;
    font-weight: 500;
}

QPushButton#NavButton:hover {
    background-color: rgba(39, 39, 52, 0.65);
    color: #fafafa;
    border: 1px solid rgba(167, 139, 250, 0.22);
}

QPushButton#NavButton[active="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 rgba(139, 92, 246, 0.28), stop:1 rgba(236, 72, 153, 0.12));
    border: 1px solid rgba(167, 139, 250, 0.48);
    border-left: 3px solid #a78bfa;
    color: #ffffff;
    font-weight: 700;
}

QLineEdit, QSpinBox, QComboBox, QDateTimeEdit, QPlainTextEdit {
    background-color: rgba(10, 10, 15, 0.94);
    color: #fafafa;
    border: 1px solid rgba(82, 82, 98, 0.65);
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: #7c3aed;
}

QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QDateTimeEdit:focus {
    border: 1px solid #a78bfa;
    background-color: #0e0d17;
}

QComboBox::drop-down {
    border: none;
    width: 24px;
}

QComboBox QAbstractItemView {
    background-color: #13131c;
    color: #fafafa;
    border: 1px solid rgba(167, 139, 250, 0.42);
    selection-background-color: rgba(139, 92, 246, 0.35);
    outline: none;
}

QTableWidget {
    background-color: rgba(10, 10, 15, 0.88);
    alternate-background-color: rgba(24, 24, 34, 0.65);
    gridline-color: rgba(63, 63, 78, 0.35);
    border: 1px solid rgba(167, 139, 250, 0.18);
    border-radius: 10px;
    selection-background-color: rgba(139, 92, 246, 0.28);
    outline: none;
}

QTableWidget::item {
    padding: 6px 8px;
}

QTableWidget QPushButton {
    padding: 4px 10px;
    font-size: 12px;
    border-radius: 6px;
}

QHeaderView::section {
    background-color: #181824;
    color: #ddd6fe;
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid rgba(167, 139, 250, 0.25);
    font-weight: 700;
    font-size: 12px;
}

QProgressBar {
    background-color: #12121b;
    border: 1px solid rgba(167, 139, 250, 0.28);
    border-radius: 6px;
    text-align: center;
    color: #ede9fe;
    height: 16px;
}

QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #8b5cf6, stop:1 #ec4899);
    border-radius: 5px;
}

QCheckBox {
    spacing: 8px;
    color: #e4e4e7;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid rgba(113, 113, 122, 0.85);
    background-color: #12121b;
}

QCheckBox::indicator:checked {
    background-color: #8b5cf6;
    border: 1px solid #d8b4fe;
}

QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 2px;
}

QScrollBar::handle:vertical {
    background: rgba(113, 113, 122, 0.45);
    border-radius: 4px;
    min-height: 28px;
}

QScrollBar::handle:vertical:hover {
    background: rgba(167, 139, 250, 0.7);
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QMenu {
    background-color: #14141e;
    border: 1px solid rgba(167, 139, 250, 0.36);
    border-radius: 8px;
    padding: 4px;
}

QMenu::item {
    padding: 6px 18px;
    border-radius: 5px;
}

QMenu::item:selected {
    background-color: rgba(139, 92, 246, 0.30);
    color: #ffffff;
}
"""
