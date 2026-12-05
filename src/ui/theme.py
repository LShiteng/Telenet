"""Next-gen Obsidian + Electric Cyan tech theme & glowing vector icon builder."""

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
    """Draw a crisp 64x64 glowing cyber-lens app/tray icon."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    grad = QLinearGradient(4, 4, 60, 60)
    if recording:
        grad.setColorAt(0.0, QColor("#fb7185"))
        grad.setColorAt(1.0, QColor("#be123c"))
    else:
        grad.setColorAt(0.0, QColor("#06b6d4"))
        grad.setColorAt(0.55, QColor("#2563eb"))
        grad.setColorAt(1.0, QColor("#4f46e5"))

    painter.setBrush(QBrush(grad))
    painter.setPen(QPen(QColor(255, 255, 255, 45), 1.5))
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
    color: #e2e8f0;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}

QMainWindow, QDialog {
    background-color: #060913;
    color: #e2e8f0;
}

QWidget#CentralCanvas {
    background-color: #060913;
}

QWidget#RightPane {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #060a16, stop:0.55 #091022, stop:1 #060913);
}

QFrame#Sidebar {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #0b1124, stop:0.6 #080d1c, stop:1 #060913);
    border-right: 1px solid rgba(56, 189, 248, 0.14);
}

QFrame#TopBar {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #0b1124, stop:1 #0d152b);
    border-bottom: 1px solid rgba(56, 189, 248, 0.14);
}

QFrame#Card {
    background-color: rgba(15, 23, 42, 0.86);
    border: 1px solid rgba(56, 189, 248, 0.16);
    border-radius: 14px;
}

QFrame#Card:hover {
    border: 1px solid rgba(56, 189, 248, 0.34);
}

QFrame#TelemetryCard {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 rgba(14, 116, 144, 0.18), stop:1 rgba(30, 41, 59, 0.65));
    border: 1px solid rgba(34, 211, 238, 0.22);
    border-radius: 12px;
}

QLabel#PageTitle {
    font-size: 20px;
    font-weight: 700;
    color: #f8fafc;
    letter-spacing: 0.5px;
}

QLabel#SectionTitle {
    font-size: 14px;
    font-weight: 700;
    color: #e0f2fe;
}

QLabel#MutedLabel {
    color: #94a3b8;
    font-size: 12px;
}

QLabel#StatusBadge {
    padding: 5px 12px;
    border-radius: 14px;
    font-weight: 600;
    font-size: 12px;
    background-color: rgba(14, 165, 233, 0.14);
    border: 1px solid rgba(56, 189, 248, 0.35);
    color: #7dd3fc;
}

QLabel#SessionPill {
    padding: 4px 10px;
    border-radius: 10px;
    font-size: 11px;
    font-weight: 600;
    background-color: rgba(34, 197, 94, 0.14);
    border: 1px solid rgba(74, 222, 128, 0.35);
    color: #86efac;
}

QPushButton {
    background-color: rgba(30, 41, 59, 0.9);
    color: #e2e8f0;
    border: 1px solid rgba(148, 163, 184, 0.24);
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 500;
}

QPushButton:hover {
    background-color: rgba(51, 65, 85, 0.95);
    border: 1px solid rgba(56, 189, 248, 0.55);
    color: #ffffff;
}

QPushButton:pressed {
    background-color: rgba(30, 41, 59, 1.0);
}

QPushButton:disabled {
    background-color: rgba(15, 23, 42, 0.6);
    color: #475569;
    border: 1px solid rgba(51, 65, 85, 0.4);
}

QPushButton#PrimaryButton {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #06b6d4, stop:0.55 #2563eb, stop:1 #4f46e5);
    border: 1px solid rgba(103, 232, 249, 0.5);
    color: #ffffff;
    font-weight: 700;
}

QPushButton#PrimaryButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #22d3ee, stop:0.55 #3b82f6, stop:1 #6366f1);
    border: 1px solid #67e8f9;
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
    background-color: rgba(34, 211, 238, 0.08);
    border: 1px solid rgba(34, 211, 238, 0.32);
    color: #67e8f9;
    font-weight: 600;
}

QPushButton#GhostButton:hover {
    background-color: rgba(34, 211, 238, 0.18);
    border: 1px solid #22d3ee;
    color: #ffffff;
}

QPushButton#NavButton {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    text-align: left;
    padding: 11px 14px;
    color: #94a3b8;
    font-size: 13px;
    font-weight: 500;
}

QPushButton#NavButton:hover {
    background-color: rgba(30, 41, 59, 0.65);
    color: #f1f5f9;
    border: 1px solid rgba(56, 189, 248, 0.18);
}

QPushButton#NavButton[active="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 rgba(6, 182, 212, 0.24), stop:1 rgba(59, 130, 246, 0.12));
    border: 1px solid rgba(34, 211, 238, 0.45);
    border-left: 3px solid #22d3ee;
    color: #ffffff;
    font-weight: 700;
}

QLineEdit, QSpinBox, QComboBox, QDateTimeEdit, QPlainTextEdit {
    background-color: rgba(7, 13, 29, 0.92);
    color: #f8fafc;
    border: 1px solid rgba(71, 85, 105, 0.6);
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: #0284c7;
}

QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QDateTimeEdit:focus {
    border: 1px solid #22d3ee;
    background-color: #091229;
}

QComboBox::drop-down {
    border: none;
    width: 24px;
}

QComboBox QAbstractItemView {
    background-color: #0b1329;
    color: #f1f5f9;
    border: 1px solid rgba(34, 211, 238, 0.4);
    selection-background-color: rgba(6, 182, 212, 0.35);
    outline: none;
}

QTableWidget {
    background-color: rgba(7, 13, 29, 0.85);
    alternate-background-color: rgba(15, 23, 42, 0.72);
    gridline-color: rgba(51, 65, 85, 0.35);
    border: 1px solid rgba(56, 189, 248, 0.15);
    border-radius: 10px;
    selection-background-color: rgba(6, 182, 212, 0.25);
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
    background-color: #0d1630;
    color: #7dd3fc;
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid rgba(56, 189, 248, 0.25);
    font-weight: 700;
    font-size: 12px;
}

QProgressBar {
    background-color: #0b1329;
    border: 1px solid rgba(56, 189, 248, 0.25);
    border-radius: 6px;
    text-align: center;
    color: #e0f2fe;
    height: 16px;
}

QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #06b6d4, stop:1 #6366f1);
    border-radius: 5px;
}

QCheckBox {
    spacing: 8px;
    color: #cbd5e1;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid rgba(100, 116, 139, 0.8);
    background-color: #0b1329;
}

QCheckBox::indicator:checked {
    background-color: #06b6d4;
    border: 1px solid #67e8f9;
}

QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 2px;
}

QScrollBar::handle:vertical {
    background: rgba(100, 116, 139, 0.45);
    border-radius: 4px;
    min-height: 28px;
}

QScrollBar::handle:vertical:hover {
    background: rgba(34, 211, 238, 0.65);
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QMenu {
    background-color: #0b1329;
    border: 1px solid rgba(34, 211, 238, 0.35);
    border-radius: 8px;
    padding: 4px;
}

QMenu::item {
    padding: 6px 18px;
    border-radius: 5px;
}

QMenu::item:selected {
    background-color: rgba(6, 182, 212, 0.28);
    color: #ffffff;
}
"""
