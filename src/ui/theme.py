"""Built-in 6-theme modern tech palette registry, QSS generator, and dynamic vector icons."""

from __future__ import annotations

from dataclasses import dataclass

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


@dataclass(frozen=True)
class ThemeSpec:
    id: str
    name: str
    is_light: bool
    bg: str
    sidebar_top: str
    sidebar_mid: str
    sidebar_bot: str
    pane_start: str
    pane_mid: str
    pane_end: str
    topbar_start: str
    topbar_end: str
    card_bg: str
    input_bg: str
    input_focus_bg: str
    table_bg: str
    table_alt_bg: str
    table_head_bg: str
    menu_bg: str
    log_bg: str
    log_fg: str
    text: str
    section_text: str
    muted: str
    disabled_text: str
    accent: str
    accent_mid: str
    accent2: str
    accent_hover_1: str
    accent_hover_2: str
    accent_hover_3: str
    accent_light_border: str
    border: str
    border_hover: str
    pill_bg: str
    pill_text: str
    nav_active_bg: str
    nav_active_text: str
    btn_bg: str
    btn_hover_bg: str
    btn_border: str
    switch_off_bg: str
    switch_off_border: str
    laser_bg: str
    laser_mid_rgba: tuple[int, int, int, int]
    selection_bg: str


THEMES: dict[str, ThemeSpec] = {
    "nebula_violet": ThemeSpec(
        id="nebula_violet",
        name="星云紫晶（Linear 现代风）",
        is_light=False,
        bg="#09090b",
        sidebar_top="#111118",
        sidebar_mid="#0d0d13",
        sidebar_bot="#09090b",
        pane_start="#0b0b10",
        pane_mid="#101018",
        pane_end="#09090b",
        topbar_start="#111118",
        topbar_end="#161422",
        card_bg="rgba(24, 24, 32, 0.90)",
        input_bg="rgba(10, 10, 15, 0.94)",
        input_focus_bg="#0e0d17",
        table_bg="rgba(10, 10, 15, 0.88)",
        table_alt_bg="rgba(24, 24, 34, 0.65)",
        table_head_bg="#181824",
        menu_bg="#14141e",
        log_bg="#07070b",
        log_fg="#c4b5fd",
        text="#fafafa",
        section_text="#ede9fe",
        muted="#a1a1aa",
        disabled_text="#52525b",
        accent="#8b5cf6",
        accent_mid="#a855f7",
        accent2="#ec4899",
        accent_hover_1="#9d74f8",
        accent_hover_2="#b975fa",
        accent_hover_3="#f472b6",
        accent_light_border="#e9d5ff",
        border="rgba(167, 139, 250, 0.18)",
        border_hover="rgba(167, 139, 250, 0.45)",
        pill_bg="rgba(139, 92, 246, 0.16)",
        pill_text="#ddd6fe",
        nav_active_bg="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(139, 92, 246, 0.28), stop:1 rgba(236, 72, 153, 0.12))",
        nav_active_text="#ffffff",
        btn_bg="rgba(39, 39, 50, 0.92)",
        btn_hover_bg="rgba(54, 54, 70, 0.96)",
        btn_border="rgba(161, 161, 170, 0.24)",
        switch_off_bg="#272732",
        switch_off_border="#3f3f4e",
        laser_bg="#0a0a10",
        laser_mid_rgba=(236, 72, 153, 230),
        selection_bg="#7c3aed",
    ),
    "obsidian_cyan": ThemeSpec(
        id="obsidian_cyan",
        name="极光青曜（霓虹青蓝）",
        is_light=False,
        bg="#060913",
        sidebar_top="#0b1124",
        sidebar_mid="#080d1c",
        sidebar_bot="#060913",
        pane_start="#060a16",
        pane_mid="#091022",
        pane_end="#060913",
        topbar_start="#0b1124",
        topbar_end="#0d152b",
        card_bg="rgba(15, 23, 42, 0.88)",
        input_bg="rgba(7, 13, 29, 0.92)",
        input_focus_bg="#091229",
        table_bg="rgba(7, 13, 29, 0.85)",
        table_alt_bg="rgba(15, 23, 42, 0.72)",
        table_head_bg="#0d1630",
        menu_bg="#0b1329",
        log_bg="#030712",
        log_fg="#7dd3fc",
        text="#f1f5f9",
        section_text="#e0f2fe",
        muted="#94a3b8",
        disabled_text="#475569",
        accent="#06b6d4",
        accent_mid="#2563eb",
        accent2="#4f46e5",
        accent_hover_1="#22d3ee",
        accent_hover_2="#3b82f6",
        accent_hover_3="#6366f1",
        accent_light_border="#67e8f9",
        border="rgba(56, 189, 248, 0.18)",
        border_hover="rgba(56, 189, 248, 0.45)",
        pill_bg="rgba(14, 165, 233, 0.15)",
        pill_text="#7dd3fc",
        nav_active_bg="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(6, 182, 212, 0.24), stop:1 rgba(59, 130, 246, 0.12))",
        nav_active_text="#ffffff",
        btn_bg="rgba(30, 41, 59, 0.90)",
        btn_hover_bg="rgba(51, 65, 85, 0.95)",
        btn_border="rgba(148, 163, 184, 0.24)",
        switch_off_bg="#1e293b",
        switch_off_border="#334155",
        laser_bg="#070d1d",
        laser_mid_rgba=(34, 211, 238, 225),
        selection_bg="#0284c7",
    ),
    "matrix_emerald": ThemeSpec(
        id="matrix_emerald",
        name="量子翡翠（极客终端）",
        is_light=False,
        bg="#040b09",
        sidebar_top="#071410",
        sidebar_mid="#050f0c",
        sidebar_bot="#040b09",
        pane_start="#050e0b",
        pane_mid="#081612",
        pane_end="#040b09",
        topbar_start="#071410",
        topbar_end="#0a1c16",
        card_bg="rgba(10, 28, 22, 0.88)",
        input_bg="rgba(4, 12, 9, 0.94)",
        input_focus_bg="#071913",
        table_bg="rgba(4, 12, 9, 0.88)",
        table_alt_bg="rgba(10, 28, 22, 0.65)",
        table_head_bg="#0c241c",
        menu_bg="#081a14",
        log_bg="#020806",
        log_fg="#6ee7b7",
        text="#ecfdf5",
        section_text="#d1fae5",
        muted="#86a89b",
        disabled_text="#3f5950",
        accent="#10b981",
        accent_mid="#0d9488",
        accent2="#06b6d4",
        accent_hover_1="#34d399",
        accent_hover_2="#14b8a6",
        accent_hover_3="#22d3ee",
        accent_light_border="#a7f3d0",
        border="rgba(52, 211, 153, 0.20)",
        border_hover="rgba(52, 211, 153, 0.48)",
        pill_bg="rgba(16, 185, 129, 0.16)",
        pill_text="#6ee7b7",
        nav_active_bg="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(16, 185, 129, 0.26), stop:1 rgba(6, 182, 212, 0.12))",
        nav_active_text="#ffffff",
        btn_bg="rgba(16, 40, 32, 0.92)",
        btn_hover_bg="rgba(22, 56, 44, 0.96)",
        btn_border="rgba(110, 231, 183, 0.22)",
        switch_off_bg="#102920",
        switch_off_border="#1f4638",
        laser_bg="#040d0a",
        laser_mid_rgba=(16, 185, 129, 230),
        selection_bg="#059669",
    ),
    "titanium_amber": ThemeSpec(
        id="titanium_amber",
        name="熔岩钛金（专业广电风）",
        is_light=False,
        bg="#0c0a09",
        sidebar_top="#151210",
        sidebar_mid="#100e0c",
        sidebar_bot="#0c0a09",
        pane_start="#0e0c0b",
        pane_mid="#14110f",
        pane_end="#0c0a09",
        topbar_start="#151210",
        topbar_end="#1c1714",
        card_bg="rgba(28, 25, 23, 0.92)",
        input_bg="rgba(12, 10, 9, 0.95)",
        input_focus_bg="#181411",
        table_bg="rgba(12, 10, 9, 0.88)",
        table_alt_bg="rgba(28, 25, 23, 0.65)",
        table_head_bg="#241e1a",
        menu_bg="#1a1613",
        log_bg="#080706",
        log_fg="#fde68a",
        text="#fafaf9",
        section_text="#fef3c7",
        muted="#a8a29e",
        disabled_text="#57534e",
        accent="#f59e0b",
        accent_mid="#f97316",
        accent2="#ea580c",
        accent_hover_1="#fbbf24",
        accent_hover_2="#fb923c",
        accent_hover_3="#f97316",
        accent_light_border="#fde68a",
        border="rgba(245, 158, 11, 0.22)",
        border_hover="rgba(245, 158, 11, 0.50)",
        pill_bg="rgba(245, 158, 11, 0.16)",
        pill_text="#fde68a",
        nav_active_bg="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(245, 158, 11, 0.26), stop:1 rgba(234, 88, 12, 0.12))",
        nav_active_text="#ffffff",
        btn_bg="rgba(41, 37, 36, 0.92)",
        btn_hover_bg="rgba(68, 64, 60, 0.96)",
        btn_border="rgba(168, 162, 158, 0.25)",
        switch_off_bg="#292524",
        switch_off_border="#44403c",
        laser_bg="#0e0c0a",
        laser_mid_rgba=(245, 158, 11, 230),
        selection_bg="#d97706",
    ),
    "frost_silver": ThemeSpec(
        id="frost_silver",
        name="冰川银白（未来浅色风）",
        is_light=True,
        bg="#eef3f9",
        sidebar_top="#ffffff",
        sidebar_mid="#f8fafc",
        sidebar_bot="#f1f5f9",
        pane_start="#eef3f9",
        pane_mid="#f4f7fc",
        pane_end="#eaf0f8",
        topbar_start="#ffffff",
        topbar_end="#f8fafc",
        card_bg="#ffffff",
        input_bg="#f8fafc",
        input_focus_bg="#ffffff",
        table_bg="#ffffff",
        table_alt_bg="#f8fafc",
        table_head_bg="#e8f0fe",
        menu_bg="#ffffff",
        log_bg="#0f172a",
        log_fg="#93c5fd",
        text="#0f172a",
        section_text="#0f172a",
        muted="#64748b",
        disabled_text="#94a3b8",
        accent="#0284c7",
        accent_mid="#2563eb",
        accent2="#4f46e5",
        accent_hover_1="#0ea5e9",
        accent_hover_2="#3b82f6",
        accent_hover_3="#6366f1",
        accent_light_border="#7dd3fc",
        border="rgba(37, 99, 235, 0.18)",
        border_hover="rgba(37, 99, 235, 0.45)",
        pill_bg="rgba(2, 132, 199, 0.10)",
        pill_text="#0369a1",
        nav_active_bg="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(2, 132, 199, 0.16), stop:1 rgba(37, 99, 235, 0.08))",
        nav_active_text="#0369a1",
        btn_bg="#f1f5f9",
        btn_hover_bg="#e2e8f0",
        btn_border="rgba(100, 116, 139, 0.28)",
        switch_off_bg="#cbd5e1",
        switch_off_border="#94a3b8",
        laser_bg="#0f172a",
        laser_mid_rgba=(14, 165, 233, 230),
        selection_bg="#2563eb",
    ),
    "deep_sapphire": ThemeSpec(
        id="deep_sapphire",
        name="深海蓝宝石（柔和护眼暗蓝）",
        is_light=False,
        bg="#071126",
        sidebar_top="#0b1833",
        sidebar_mid="#09142b",
        sidebar_bot="#071126",
        pane_start="#081329",
        pane_mid="#0c1b38",
        pane_end="#071126",
        topbar_start="#0b1833",
        topbar_end="#102247",
        card_bg="rgba(17, 33, 66, 0.88)",
        input_bg="rgba(7, 16, 36, 0.94)",
        input_focus_bg="#0a1836",
        table_bg="rgba(7, 16, 36, 0.86)",
        table_alt_bg="rgba(17, 33, 66, 0.65)",
        table_head_bg="#13274f",
        menu_bg="#0d1c3b",
        log_bg="#040b1a",
        log_fg="#bae6fd",
        text="#eff6ff",
        section_text="#dbeafe",
        muted="#93afd4",
        disabled_text="#4b648a",
        accent="#38bdf8",
        accent_mid="#3b82f6",
        accent2="#1d4ed8",
        accent_hover_1="#7dd3fc",
        accent_hover_2="#60a5fa",
        accent_hover_3="#2563eb",
        accent_light_border="#bae6fd",
        border="rgba(96, 165, 250, 0.22)",
        border_hover="rgba(96, 165, 250, 0.48)",
        pill_bg="rgba(56, 189, 248, 0.16)",
        pill_text="#bae6fd",
        nav_active_bg="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(56, 189, 248, 0.24), stop:1 rgba(37, 99, 235, 0.14))",
        nav_active_text="#ffffff",
        btn_bg="rgba(26, 46, 86, 0.92)",
        btn_hover_bg="rgba(37, 63, 114, 0.96)",
        btn_border="rgba(147, 175, 212, 0.25)",
        switch_off_bg="#1a2e56",
        switch_off_border="#2d487d",
        laser_bg="#071024",
        laser_mid_rgba=(56, 189, 248, 230),
        selection_bg="#2563eb",
    ),
}

DEFAULT_THEME_ID = "nebula_violet"


def get_theme(theme_id: str | None) -> ThemeSpec:
    return THEMES.get(theme_id or DEFAULT_THEME_ID, THEMES[DEFAULT_THEME_ID])


def build_app_icon(
    recording: bool = False, theme: ThemeSpec | None = None
) -> QIcon:
    """Draw a crisp 64x64 glowing app/tray icon matching the active theme."""
    t = theme or THEMES[DEFAULT_THEME_ID]
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    grad = QLinearGradient(4, 4, 60, 60)
    if recording:
        grad.setColorAt(0.0, QColor("#fb7185"))
        grad.setColorAt(1.0, QColor("#be123c"))
    else:
        grad.setColorAt(0.0, QColor(t.accent))
        grad.setColorAt(0.55, QColor(t.accent_mid))
        grad.setColorAt(1.0, QColor(t.accent2))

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


def build_qss(theme: ThemeSpec) -> str:
    """Generate full Qt Style Sheet for the given ThemeSpec."""
    t = theme
    nav_hover_bg = "rgba(15, 23, 42, 0.06)" if t.is_light else "rgba(255, 255, 255, 0.06)"
    session_bg = "rgba(22, 163, 74, 0.12)" if t.is_light else "rgba(52, 211, 153, 0.14)"
    session_fg = "#15803d" if t.is_light else "#6ee7b7"
    session_bd = "rgba(22, 163, 74, 0.35)" if t.is_light else "rgba(52, 211, 153, 0.36)"
    ghost_hover_fg = t.accent2 if t.is_light else "#ffffff"
    btn_hover_fg = t.text if t.is_light else "#ffffff"
    grid_color = "rgba(15, 23, 42, 0.08)" if t.is_light else "rgba(148, 163, 184, 0.16)"

    return f"""
QWidget {{
    background-color: transparent;
    color: {t.text};
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}}

QMainWindow, QDialog {{
    background-color: {t.bg};
    color: {t.text};
}}

QWidget#CentralCanvas {{
    background-color: {t.bg};
}}

QWidget#RightPane {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 {t.pane_start}, stop:0.55 {t.pane_mid}, stop:1 {t.pane_end});
}}

QFrame#Sidebar {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {t.sidebar_top}, stop:0.65 {t.sidebar_mid}, stop:1 {t.sidebar_bot});
    border-right: 1px solid {t.border};
}}

QFrame#TopBar {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {t.topbar_start}, stop:1 {t.topbar_end});
    border-bottom: 1px solid {t.border};
}}

QFrame#Card {{
    background-color: {t.card_bg};
    border: 1px solid {t.border};
    border-radius: 14px;
}}

QFrame#Card:hover {{
    border: 1px solid {t.border_hover};
}}

QFrame#TelemetryCard {{
    background-color: {t.pill_bg};
    border: 1px solid {t.border_hover};
    border-radius: 12px;
}}

QLabel#PageTitle {{
    font-size: 20px;
    font-weight: 700;
    color: {t.text};
    letter-spacing: 0.5px;
}}

QLabel#SectionTitle {{
    font-size: 14px;
    font-weight: 700;
    color: {t.section_text};
}}

QLabel#MutedLabel {{
    color: {t.muted};
    font-size: 12px;
}}

QLabel#StatusBadge {{
    padding: 5px 12px;
    border-radius: 14px;
    font-weight: 600;
    font-size: 12px;
    background-color: {t.pill_bg};
    border: 1px solid {t.border_hover};
    color: {t.pill_text};
}}

QLabel#SessionPill {{
    padding: 4px 10px;
    border-radius: 10px;
    font-size: 11px;
    font-weight: 600;
    background-color: {session_bg};
    border: 1px solid {session_bd};
    color: {session_fg};
}}

QPushButton {{
    background-color: {t.btn_bg};
    color: {t.text};
    border: 1px solid {t.btn_border};
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: {t.btn_hover_bg};
    border: 1px solid {t.accent};
    color: {btn_hover_fg};
}}

QPushButton:pressed {{
    background-color: {t.btn_bg};
}}

QPushButton:disabled {{
    background-color: {t.input_bg};
    color: {t.disabled_text};
    border: 1px solid {t.border};
}}

QPushButton#PrimaryButton {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {t.accent}, stop:0.55 {t.accent_mid}, stop:1 {t.accent2});
    border: 1px solid {t.accent_light_border};
    color: #ffffff;
    font-weight: 700;
}}

QPushButton#PrimaryButton:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {t.accent_hover_1}, stop:0.55 {t.accent_hover_2}, stop:1 {t.accent_hover_3});
    border: 1px solid #ffffff;
}}

QPushButton#DangerButton {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #f43f5e, stop:1 #be123c);
    border: 1px solid rgba(251, 113, 133, 0.6);
    color: #ffffff;
    font-weight: 700;
}}

QPushButton#DangerButton:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #fb7185, stop:1 #e11d48);
}}

QPushButton#GhostButton {{
    background-color: {t.pill_bg};
    border: 1px solid {t.border_hover};
    color: {t.pill_text};
    font-weight: 600;
}}

QPushButton#GhostButton:hover {{
    background-color: {t.btn_hover_bg};
    border: 1px solid {t.accent};
    color: {ghost_hover_fg};
}}

QPushButton#NavButton {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    text-align: left;
    padding: 11px 14px;
    color: {t.muted};
    font-size: 13px;
    font-weight: 500;
}}

QPushButton#NavButton:hover {{
    background-color: {nav_hover_bg};
    color: {t.text};
    border: 1px solid {t.border};
}}

QPushButton#NavButton[active="true"] {{
    background: {t.nav_active_bg};
    border: 1px solid {t.border_hover};
    border-left: 3px solid {t.accent};
    color: {t.nav_active_text};
    font-weight: 700;
}}

QLineEdit, QSpinBox, QComboBox, QDateTimeEdit, QPlainTextEdit {{
    background-color: {t.input_bg};
    color: {t.text};
    border: 1px solid {t.btn_border};
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: {t.selection_bg};
    selection-color: #ffffff;
}}

QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QDateTimeEdit:focus {{
    border: 1px solid {t.accent};
    background-color: {t.input_focus_bg};
}}

QComboBox::drop-down {{
    border: none;
    width: 24px;
}}

QComboBox QAbstractItemView {{
    background-color: {t.menu_bg};
    color: {t.text};
    border: 1px solid {t.border_hover};
    selection-background-color: {t.pill_bg};
    selection-color: {t.text};
    outline: none;
}}

QTableWidget {{
    background-color: {t.table_bg};
    alternate-background-color: {t.table_alt_bg};
    gridline-color: {grid_color};
    border: 1px solid {t.border};
    border-radius: 10px;
    selection-background-color: {t.pill_bg};
    selection-color: {t.text};
    outline: none;
}}

QTableWidget::item {{
    padding: 6px 8px;
}}

QTableWidget QPushButton {{
    padding: 4px 10px;
    font-size: 12px;
    border-radius: 6px;
}}

QHeaderView::section {{
    background-color: {t.table_head_bg};
    color: {t.pill_text};
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid {t.border_hover};
    font-weight: 700;
    font-size: 12px;
}}

QProgressBar {{
    background-color: {t.input_bg};
    border: 1px solid {t.border_hover};
    border-radius: 6px;
    text-align: center;
    color: {t.text};
    height: 16px;
}}

QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {t.accent}, stop:1 {t.accent2});
    border-radius: 5px;
}}

QCheckBox {{
    spacing: 8px;
    color: {t.text};
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {t.btn_border};
    background-color: {t.input_bg};
}}

QCheckBox::indicator:checked {{
    background-color: {t.accent};
    border: 1px solid {t.accent_light_border};
}}

QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background: rgba(113, 113, 122, 0.45);
    border-radius: 4px;
    min-height: 28px;
}}

QScrollBar::handle:vertical:hover {{
    background: {t.accent};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QMenu {{
    background-color: {t.menu_bg};
    color: {t.text};
    border: 1px solid {t.border_hover};
    border-radius: 8px;
    padding: 4px;
}}

QMenu::item {{
    padding: 6px 18px;
    border-radius: 5px;
}}

QMenu::item:selected {{
    background-color: {t.pill_bg};
    color: {t.text};
}}
"""


APP_QSS = build_qss(THEMES[DEFAULT_THEME_ID])
