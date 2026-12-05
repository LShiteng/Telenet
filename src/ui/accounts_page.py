"""Tencent Meeting account configuration and login-session verification page."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.core.orchestrator import RecordingOrchestrator
from src.storage.database import Account, Database
from src.wemeet.detector import WeMeetSnapshot

LOGIN_MODE_LABELS = {
    "client_session": "客户端持久化登录（推荐：扫码/短信一次登录长期复用）",
    "password_assist": "密码自动填入辅助（DPAPI 加密保存，遇验证码提醒人工处理）",
    "qr_assist": "扫码登录提醒模式",
}


class AccountDialog(QDialog):
    def __init__(
        self, account: Account | None = None, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.account = account
        self.setWindowTitle("编辑腾讯会议账号" if account else "添加腾讯会议账号")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.alias_edit = QLineEdit(account.alias if account else "")
        self.alias_edit.setPlaceholderText("例如：我的个人账号 / 公司企业号")
        form.addRow("账号备注名 *：", self.alias_edit)

        self.id_edit = QLineEdit(account.identifier if account else "")
        self.id_edit.setPlaceholderText("手机号 / 邮箱 / 账号名")
        form.addRow("腾讯会议账号 *：", self.id_edit)

        self.mode_combo = QComboBox()
        for key, label in LOGIN_MODE_LABELS.items():
            self.mode_combo.addItem(label, key)
        if account:
            idx = self.mode_combo.findData(account.login_mode)
            if idx >= 0:
                self.mode_combo.setCurrentIndex(idx)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        form.addRow("登录方式：", self.mode_combo)

        self.pwd_edit = QLineEdit()
        self.pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.pwd_edit.setPlaceholderText(
            "留空保持原密码不变" if account else "仅在“密码自动填入辅助”模式需要，Windows DPAPI 加密"
        )
        form.addRow("登录密码（可选）：", self.pwd_edit)

        self.display_edit = QLineEdit(account.display_name if account else "")
        self.display_edit.setPlaceholderText("入会显示昵称（留空使用客户端默认）")
        form.addRow("默认入会昵称：", self.display_edit)

        self.default_cb = QCheckBox("设为默认账号")
        self.default_cb.setChecked(account.is_default if account else True)
        form.addRow("", self.default_cb)

        layout.addLayout(form)

        tip = QLabel(
            "安全说明：密码仅通过当前 Windows 用户的 DPAPI 加密存储于本机，不上传任何服务器。"
            "首次登录完成后，腾讯会议客户端会持久化会话，后续定时任务自动复用该账号。"
        )
        tip.setWordWrap(True)
        tip.setObjectName("MutedLabel")
        layout.addWidget(tip)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._on_mode_changed()

    def _on_mode_changed(self) -> None:
        is_pwd = self.mode_combo.currentData() == "password_assist"
        self.pwd_edit.setEnabled(is_pwd)

    def _validate(self) -> None:
        if not self.alias_edit.text().strip() or not self.id_edit.text().strip():
            QMessageBox.warning(self, "请填写完整", "账号备注名和腾讯会议账号不能为空。")
            return
        self.accept()

    def get_values(self) -> dict[str, object]:
        pwd_text = self.pwd_edit.text()
        return {
            "account_id": self.account.id if self.account else None,
            "alias": self.alias_edit.text().strip(),
            "identifier": self.id_edit.text().strip(),
            "login_mode": str(self.mode_combo.currentData()),
            "password_plain": pwd_text if pwd_text != "" else (None if self.account else ""),
            "display_name": self.display_edit.text().strip(),
            "is_default": self.default_cb.isChecked(),
        }


class AccountsPage(QWidget):
    def __init__(
        self, db: Database, orchestrator: RecordingOrchestrator, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.orchestrator = orchestrator
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(14)

        title = QLabel("腾讯会议账号管理与登录态检测")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        # Live Client Status Card
        status_card = QFrame()
        status_card.setObjectName("Card")
        s_layout = QHBoxLayout(status_card)
        s_layout.setContentsMargins(16, 14, 16, 14)

        left = QVBoxLayout()
        hdr_row = QHBoxLayout()
        lbl = QLabel("本机腾讯会议客户端实时登录状态")
        lbl.setObjectName("SectionTitle")
        self.persist_pill = QLabel()
        self.persist_pill.setObjectName("SessionPill")
        hdr_row.addWidget(lbl)
        hdr_row.addWidget(self.persist_pill)
        hdr_row.addStretch()

        self.client_status_label = QLabel("正在检测...")
        self.client_status_label.setObjectName("MutedLabel")
        left.addLayout(hdr_row)
        left.addWidget(self.client_status_label)
        s_layout.addLayout(left, 1)

        self.qr_btn = QPushButton("弹出扫码登录页面")
        self.qr_btn.setObjectName("PrimaryButton")
        self.qr_btn.clicked.connect(self._open_qr_dialog)
        s_layout.addWidget(self.qr_btn)

        self.verify_btn = QPushButton("刷新登录态")
        self.verify_btn.setObjectName("GhostButton")
        self.verify_btn.clicked.connect(lambda: self._trigger_verify(None))
        s_layout.addWidget(self.verify_btn)
        root.addWidget(status_card)

        # Multi-Platform Persistent Login Card (Google Meet & Zoom)
        multi_card = QFrame()
        multi_card.setObjectName("Card")
        m_layout = QHBoxLayout(multi_card)
        m_layout.setContentsMargins(16, 12, 16, 12)

        m_left = QVBoxLayout()
        m_title = QLabel("Google Meet（直接复用本机浏览器谷歌账号） & Zoom 桌面端")
        m_title.setObjectName("SectionTitle")
        m_desc = QLabel(
            "Google Meet 默认直接调用你本机 Chrome/Edge 已登录的谷歌账号并以独立无标签栏窗口打开（无需重复登录）；"
            "平时在 Chrome 里直接进 Google Meet 会议也会自动监听录屏。Zoom 直接复用本机客户端登录态。"
        )
        m_desc.setWordWrap(True)
        m_desc.setObjectName("MutedLabel")
        m_left.addWidget(m_title)
        m_left.addWidget(m_desc)
        m_layout.addLayout(m_left, 1)

        g_login_btn = QPushButton("打开 Google Meet 确认账号")
        g_login_btn.setObjectName("GhostButton")
        g_login_btn.clicked.connect(self._on_open_google_login)
        m_layout.addWidget(g_login_btn)
        root.addWidget(multi_card)

        # Accounts Table Card
        acc_card = QFrame()
        acc_card.setObjectName("Card")
        a_layout = QVBoxLayout(acc_card)
        a_layout.setContentsMargins(16, 14, 16, 14)

        bar = QHBoxLayout()
        h = QLabel("已配置的腾讯会议账号")
        h.setObjectName("SectionTitle")
        bar.addWidget(h)
        bar.addStretch()

        add_btn = QPushButton("+ 添加我的腾讯会议账号")
        add_btn.setObjectName("PrimaryButton")
        add_btn.clicked.connect(self._on_add)
        bar.addWidget(add_btn)
        a_layout.addLayout(bar)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["备注名", "腾讯会议账号", "登录方式", "默认昵称", "最近验证登录", "操作"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(5, 220)

        a_layout.addWidget(self.table)
        root.addWidget(acc_card, 1)

    def update_client_snapshot(self, snap: WeMeetSnapshot) -> None:
        self.client_status_label.setText(f"状态：{snap.detail}")

    def refresh(self) -> None:
        if self.orchestrator.settings.session_persisted:
            ts = self.orchestrator.settings.last_login_verified_at
            self.persist_pill.setText(f"● 已持久化登录{f' ({ts})' if ts else ''}")
            self.persist_pill.setStyleSheet(
                "padding: 4px 10px; border-radius: 10px; font-size: 11px; font-weight: 600; "
                "background-color: rgba(34, 197, 94, 0.14); border: 1px solid rgba(74, 222, 128, 0.35); color: #86efac;"
            )
        else:
            self.persist_pill.setText("○ 尚未持久化登录")
            self.persist_pill.setStyleSheet(
                "padding: 4px 10px; border-radius: 10px; font-size: 11px; font-weight: 600; "
                "background-color: rgba(251, 191, 36, 0.14); border: 1px solid rgba(251, 191, 36, 0.35); color: #fde68a;"
            )
        accounts = self.db.list_accounts()
        self.table.setRowCount(len(accounts))
        for row, acc in enumerate(accounts):
            alias_str = f"{acc.alias} [默认]" if acc.is_default else acc.alias
            self.table.setItem(row, 0, QTableWidgetItem(alias_str))
            self.table.setItem(row, 1, QTableWidgetItem(acc.identifier))
            mode_short = {
                "client_session": "持久化客户端登录",
                "password_assist": "密码自动填入辅助",
                "qr_assist": "扫码登录提醒",
            }.get(acc.login_mode, acc.login_mode)
            self.table.setItem(row, 2, QTableWidgetItem(mode_short))
            self.table.setItem(row, 3, QTableWidgetItem(acc.display_name or "-"))
            self.table.setItem(row, 4, QTableWidgetItem(acc.last_verified_at or "未验证"))

            ops = QWidget()
            ops_layout = QHBoxLayout(ops)
            ops_layout.setContentsMargins(4, 2, 4, 2)
            ops_layout.setSpacing(6)

            verify_btn = QPushButton("登录验证")
            verify_btn.clicked.connect(
                lambda _=False, aid=acc.id: self._trigger_verify(aid)
            )
            edit_btn = QPushButton("编辑")
            edit_btn.clicked.connect(lambda _=False, a=acc: self._on_edit(a))
            del_btn = QPushButton("删除")
            del_btn.clicked.connect(lambda _=False, aid=acc.id: self._on_delete(aid))

            ops_layout.addWidget(verify_btn)
            ops_layout.addWidget(edit_btn)
            ops_layout.addWidget(del_btn)
            self.table.setCellWidget(row, 5, ops)
            self.table.setRowHeight(row, 44)

    def _on_open_google_login(self) -> None:
        try:
            self.orchestrator.open_google_meet_login()
            QMessageBox.information(
                self,
                "已打开 Google Meet 独立登录窗口",
                "请在弹出的独立浏览器窗口中登录一次你的 Google 账号，登录完成后即可关闭窗口，后续所有 Google Meet 任务会自动复用该登录态。",
            )
        except Exception as exc:
            QMessageBox.warning(self, "打开浏览器失败", str(exc))

    def _open_qr_dialog(self) -> None:
        from src.ui.qr_login_dialog import QRLoginDialog

        dlg = QRLoginDialog(self.db, self.orchestrator, parent=self)
        dlg.exec()
        self.refresh()

    def _trigger_verify(self, account_id: int | None) -> None:
        self.verify_btn.setEnabled(False)
        self.client_status_label.setText("正在唤起腾讯会议客户端并检测登录状态...")
        self.orchestrator.verify_account_login_async(account_id)

    def on_verify_finished(self, ok: bool, message: str) -> None:
        self.verify_btn.setEnabled(True)
        self.client_status_label.setText(message)
        if ok:
            QMessageBox.information(self, "登录态验证成功", message)
        else:
            QMessageBox.warning(self, "登录态未就绪", message)

    def _on_add(self) -> None:
        dlg = AccountDialog(None, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.db.upsert_account(**dlg.get_values())  # type: ignore[arg-type]
            self.orchestrator.accounts_updated.emit()
            self.refresh()

    def _on_edit(self, account: Account) -> None:
        dlg = AccountDialog(account, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.db.upsert_account(**dlg.get_values())  # type: ignore[arg-type]
            self.orchestrator.accounts_updated.emit()
            self.refresh()

    def _on_delete(self, account_id: int | None) -> None:
        if account_id is None:
            return
        self.db.delete_account(account_id)
        self.orchestrator.accounts_updated.emit()
        self.refresh()
