"""Modern QSS styling and vector app/tray icon helpers."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap


def build_app_icon(recording: bool = False) -> QIcon:
    """Draw a crisp 64x64 vector camera/recording icon without external assets."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    bg_color = QColor("#dc2626") if recording else QColor("#2563eb")
    painter.setBrush(bg_color)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(4, 4, 56, 56, 14, 14)

    # Inner lens / recording dot
    painter.setBrush(QColor("#ffffff"))
    if recording:
        painter.drawEllipse(20, 20, 24, 24)
    else:
        painter.drawRoundedRect(14, 21, 24, 22, 5, 5)
        painter.setPen(QPen(QColor("#ffffff"), 3))
        painter.drawPolygon(
            [
                pixmap.rect().topLeft() + _pt(40, 27),
                pixmap.rect().topLeft() + _pt(51, 21),
                pixmap.rect().topLeft() + _pt(51, 43),
                pixmap.rect().topLeft() + _pt(40, 37),
            ]
        )

    painter.end()
    return QIcon(pixmap)


def _pt(x: int, y: int):
    from PySide6.QtCore import QPoint

    return QPoint(x, y)


APP_QSS = """
QMainWindow, QWidget {
    background-color: #0f172a;
    color: #e2e8f0;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}

QFrame#Sidebar {
    background-color: #111c33;
    border-right: 1px solid #1e293b;
}

QFrame#TopBar {
    background-color: #111c33;
    border-bottom: 1px solid #1e293b;
}

QFrame#Card {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 10px;
}

QLabel#PageTitle {
    font-size: 18px;
    font-weight: 700;
    color: #f8fafc;
}

QLabel#SectionTitle {
    font-size: 14px;
    font-weight: 600;
    color: #f1f5f9;
}

QLabel#MutedLabel {
    color: #94a3b8;
    font-size: 12px;
}

QLabel#StatusBadge {
    padding: 4px 10px;
    border-radius: 12px;
    font-weight: 600;
    font-size: 12px;
    background-color: #1e3a5f;
    color: #93c5fd;
}

QPushButton {
    background-color: #334155;
    color: #f1f5f9;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #475569;
}

QPushButton:disabled {
    background-color: #1e293b;
    color: #64748b;
    border-color: #334155;
}

QPushButton#PrimaryButton {
    background-color: #2563eb;
    border-color: #3b82f6;
    color: #ffffff;
    font-weight: 600;
}

QPushButton#PrimaryButton:hover {
    background-color: #1d4ed8;
}

QPushButton#DangerButton {
    background-color: #dc2626;
    border-color: #ef4444;
    color: #ffffff;
    font-weight: 600;
}

QPushButton#DangerButton:hover {
    background-color: #b91c1c;
}

QPushButton#NavButton {
    background-color: transparent;
    border: none;
    border-radius: 8px;
    text-align: left;
    padding: 10px 14px;
    color: #cbd5e1;
    font-size: 14px;
}

QPushButton#NavButton:hover {
    background-color: #1e293b;
    color: #ffffff;
}

QPushButton#NavButton[active="true"] {
    background-color: #2563eb;
    color: #ffffff;
    font-weight: 600;
}

QLineEdit, QSpinBox, QComboBox, QDateTimeEdit, QPlainTextEdit {
    background-color: #0f172a;
    color: #f8fafc;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 6px 8px;
}

QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QDateTimeEdit:focus {
    border-color: #3b82f6;
}

QTableWidget {
    background-color: #0f172a;
    alternate-background-color: #162033;
    gridline-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 6px;
    selection-background-color: #1d4ed8;
}

QHeaderView::section {
    background-color: #1e293b;
    color: #cbd5e1;
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid #334155;
    font-weight: 600;
}

QCheckBox {
    spacing: 6px;
    color: #e2e8f0;
}
"""
