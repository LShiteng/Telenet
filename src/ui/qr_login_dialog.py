"""Animated cyber-tech QR-code login dialog with persistent session lock-in."""

from __future__ import annotations

import threading
import webbrowser

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.core.orchestrator import RecordingOrchestrator
from src.storage.database import Database
from src.ui.effects import PulsingDot, ScanLaserWidget
from src.ui.theme import get_theme
from src.wemeet.detector import WeMeetClientState

TENCENT_MEETING_WEB_LOGIN_URL = "https://meeting.tencent.com/user-center/login"


class QRLoginDialog(QDialog):
    """Pops up Tencent Meeting client QR login screen and locks in persistent session once scanned."""

    def __init__(
        self,
        db: Database,
        orchestrator: RecordingOrchestrator,
        *,
        prompt_message: str = "",
        auto_launch_client: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.orchestrator = orchestrator
        self._saw_logged_out = False
        self._completed = False

        self.setWindowTitle("腾讯会议扫码登录 · 一次登录持久化")
        self.setMinimumWidth(500)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        self._build_ui(prompt_message)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(1500)
        self._poll_timer.timeout.connect(self._poll_status)
        self._poll_timer.start()

        if auto_launch_client:
            self._raise_client_qr_async()

    def _build_ui(self, prompt_message: str) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(22, 20, 22, 20)

        hdr = QHBoxLayout()
        title = QLabel("扫码登录腾讯会议")
        title.setObjectName("PageTitle")
        badge = QLabel("PERSISTENT AUTH")
        badge.setObjectName("SessionPill")
        hdr.addWidget(title)
        hdr.addStretch()
        hdr.addWidget(badge)
        layout.addLayout(hdr)

        desc = QLabel(
            prompt_message
            or "正在拉起腾讯会议客户端登录窗。请用微信或腾讯会议 App 扫描弹出窗口中的二维码；"
            "登录成功后会自动写入持久化标记，后续重启静默复用本机登录态，无需重复扫码。"
        )
        desc.setWordWrap(True)
        desc.setObjectName("MutedLabel")
        layout.addWidget(desc)

        self.scanner = ScanLaserWidget()
        active_theme = get_theme(self.orchestrator.settings.ui_theme)
        self.scanner.set_theme(active_theme)
        layout.addWidget(self.scanner)

        card = QFrame()
        card.setObjectName("Card")
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(16, 14, 16, 14)
        c_layout.setSpacing(6)

        st_row = QHBoxLayout()
        self.dot = PulsingDot(active_theme.accent)
        self.status_title = QLabel("正在唤起腾讯会议扫码登录窗口...")
        self.status_title.setStyleSheet(
            f"font-size: 14px; font-weight: 700; color: {active_theme.pill_text};"
        )
        st_row.addWidget(self.dot)
        st_row.addWidget(self.status_title, 1)
        c_layout.addLayout(st_row)

        self.status_detail = QLabel("实时探测本机客户端状态...")
        self.status_detail.setWordWrap(True)
        self.status_detail.setObjectName("MutedLabel")
        c_layout.addWidget(self.status_detail)
        layout.addWidget(card)

        tip = QLabel(
            "切换账号提示：若客户端已登录旧账号，请在弹出的腾讯会议右上角头像退出登录，本弹窗会自动识别并持久化新扫码账号。"
        )
        tip.setWordWrap(True)
        tip.setObjectName("MutedLabel")
        layout.addWidget(tip)

        btn_row = QHBoxLayout()
        raise_btn = QPushButton("置顶腾讯会议扫码窗")
        raise_btn.setObjectName("PrimaryButton")
        raise_btn.clicked.connect(self._raise_client_qr_async)

        web_btn = QPushButton("浏览器打开网页登录")
        web_btn.setObjectName("GhostButton")
        web_btn.clicked.connect(lambda: webbrowser.open(TENCENT_MEETING_WEB_LOGIN_URL))

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)

        btn_row.addWidget(raise_btn)
        btn_row.addWidget(web_btn)
        btn_row.addStretch()
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def _raise_client_qr_async(self) -> None:
        self.status_title.setText("正在拉起并置顶腾讯会议扫码登录窗...")

        def _worker() -> None:
            try:
                self.orchestrator.wemeet.open_qr_login_page()
            except Exception:
                pass

        threading.Thread(target=_worker, name="OpenQRLoginWorker", daemon=True).start()

    def _poll_status(self) -> None:
        snap = self.orchestrator.detector.inspect()
        self.status_detail.setText(f"客户端探测：{snap.detail}")

        if snap.state == WeMeetClientState.LOGGED_OUT:
            self._saw_logged_out = True
            self.dot.set_color("#fbbf24")
            self.scanner.set_done(False)
            self.status_title.setText("请在弹出的腾讯会议窗口中完成扫码登录")
            self.status_title.setStyleSheet("font-size: 14px; font-weight: 700; color: #fbbf24;")
        elif snap.state == WeMeetClientState.NOT_RUNNING:
            self._saw_logged_out = True
            self.dot.set_color("#a78bfa")
            self.scanner.set_done(False)
            self.status_title.setText("正在启动腾讯会议客户端...")
            self.status_title.setStyleSheet("font-size: 14px; font-weight: 700; color: #ddd6fe;")
        elif snap.state in (
            WeMeetClientState.LOGGED_IN_IDLE,
            WeMeetClientState.IN_MEETING,
            WeMeetClientState.WAITING_ROOM,
        ):
            self.dot.set_color("#4ade80")
            self.scanner.set_done(True)
            self.status_title.setText("登录成功 · 会话已持久化保存（后续启动免扫码）")
            self.status_title.setStyleSheet("font-size: 14px; font-weight: 700; color: #4ade80;")
            if not self._completed:
                self._completed = True
                self.orchestrator.mark_session_persisted()
                if self._saw_logged_out:
                    QTimer.singleShot(1400, self.accept)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._poll_timer.stop()
        super().closeEvent(event)

    def accept(self) -> None:
        self._poll_timer.stop()
        super().accept()

    def reject(self) -> None:
        self._poll_timer.stop()
        super().reject()
