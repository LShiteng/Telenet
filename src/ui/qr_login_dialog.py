"""Guided QR-code login dialog that pops up Tencent Meeting login and tracks completion."""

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
from src.wemeet.detector import WeMeetClientState

TENCENT_MEETING_WEB_LOGIN_URL = "https://meeting.tencent.com/user-center/login"


class QRLoginDialog(QDialog):
    """Pops up Tencent Meeting client QR login screen and monitors login completion."""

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

        self.setWindowTitle("腾讯会议扫码登录")
        self.setMinimumWidth(470)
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
        layout.setSpacing(12)
        layout.setContentsMargins(18, 16, 18, 16)

        title = QLabel("📱 腾讯会议扫码登录")
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        desc = QLabel(
            prompt_message
            or "正在为你拉起腾讯会议客户端登录窗口。请使用微信或腾讯会议 App 扫描弹出窗口中的二维码完成登录，"
            "登录一次后将自动持久化会话，后续定时/自动录屏无需重复扫码。"
        )
        desc.setWordWrap(True)
        desc.setObjectName("MutedLabel")
        layout.addWidget(desc)

        card = QFrame()
        card.setObjectName("Card")
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(14, 12, 14, 12)
        c_layout.setSpacing(6)

        self.status_title = QLabel("⏳ 正在唤起腾讯会议扫码登录窗口...")
        self.status_title.setStyleSheet("font-size: 14px; font-weight: 600; color: #93c5fd;")
        self.status_detail = QLabel("等待客户端响应...")
        self.status_detail.setWordWrap(True)
        self.status_detail.setObjectName("MutedLabel")
        c_layout.addWidget(self.status_title)
        c_layout.addWidget(self.status_detail)
        layout.addWidget(card)

        tip = QLabel(
            "提示：如果本机客户端已经登录过其他账号、需要切换扫码登录，请在弹出的腾讯会议窗口右上角头像处点击「退出登录」，"
            "本窗口会自动监测到新账号扫码登录成功。"
        )
        tip.setWordWrap(True)
        tip.setObjectName("MutedLabel")
        layout.addWidget(tip)

        btn_row = QHBoxLayout()
        raise_btn = QPushButton("置顶腾讯会议扫码窗")
        raise_btn.setObjectName("PrimaryButton")
        raise_btn.clicked.connect(self._raise_client_qr_async)

        web_btn = QPushButton("打开网页版扫码登录")
        web_btn.clicked.connect(lambda: webbrowser.open(TENCENT_MEETING_WEB_LOGIN_URL))

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)

        btn_row.addWidget(raise_btn)
        btn_row.addWidget(web_btn)
        btn_row.addStretch()
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def _raise_client_qr_async(self) -> None:
        self.status_title.setText("⏳ 正在拉起并置顶腾讯会议扫码登录窗...")

        def _worker() -> None:
            try:
                self.orchestrator.wemeet.open_qr_login_page()
            except Exception:
                pass

        threading.Thread(target=_worker, name="OpenQRLoginWorker", daemon=True).start()

    def _poll_status(self) -> None:
        snap = self.orchestrator.detector.inspect()
        self.status_detail.setText(f"当前状态：{snap.detail}")

        if snap.state == WeMeetClientState.LOGGED_OUT:
            self._saw_logged_out = True
            self.status_title.setText("📱 请在弹出的腾讯会议窗口中扫码登录")
            self.status_title.setStyleSheet("font-size: 14px; font-weight: 600; color: #fbbf24;")
        elif snap.state == WeMeetClientState.NOT_RUNNING:
            self._saw_logged_out = True
            self.status_title.setText("⏳ 正在启动腾讯会议客户端...")
            self.status_title.setStyleSheet("font-size: 14px; font-weight: 600; color: #93c5fd;")
        elif snap.state in (
            WeMeetClientState.LOGGED_IN_IDLE,
            WeMeetClientState.IN_MEETING,
            WeMeetClientState.WAITING_ROOM,
        ):
            self.status_title.setText("✅ 已检测到腾讯会议账号登录成功！")
            self.status_title.setStyleSheet("font-size: 14px; font-weight: 700; color: #4ade80;")
            if not self._completed:
                self._completed = True
                default_acc = self.db.get_default_account()
                if default_acc and default_acc.id is not None:
                    self.db.mark_account_verified(default_acc.id)
                    self.orchestrator.accounts_updated.emit()
                if self._saw_logged_out:
                    # Auto-close cleanly after user finishes scanning QR code
                    QTimer.singleShot(1500, self.accept)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._poll_timer.stop()
        super().closeEvent(event)

    def accept(self) -> None:
        self._poll_timer.stop()
        super().accept()

    def reject(self) -> None:
        self._poll_timer.stop()
        super().reject()
