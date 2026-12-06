"""Tasks, smart invitation parser, and one-click join page."""

from __future__ import annotations

from PySide6.QtCore import QDateTime, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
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
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.core.orchestrator import RecordingOrchestrator
from src.platforms import PLATFORM_LABELS
from src.platforms.parser import ParsedMeeting, parse_meeting_input
from src.storage.database import Account, Database, MeetingTask

WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
STATUS_LABELS = {
    "pending": "等待执行",
    "running": "执行中",
    "completed": "已完成",
    "failed": "失败",
    "cancelled": "已取消",
}


class CreateTaskDialog(QDialog):
    def __init__(
        self,
        accounts: list[Account],
        parent: QWidget | None = None,
        *,
        task: MeetingTask | None = None,
        prefill: ParsedMeeting | None = None,
    ) -> None:
        super().__init__(parent)
        self._editing_task = task
        self.setWindowTitle("编辑定时自动入会任务" if task else "新建定时自动入会录屏任务")
        self.setMinimumWidth(500)

        layout = QVBoxLayout(self)

        paste_bar = QHBoxLayout()
        paste_btn = QPushButton("📋 从剪贴板粘贴完整会议邀请自动填充")
        paste_btn.clicked.connect(self._fill_from_clipboard)
        paste_bar.addWidget(paste_btn)
        paste_bar.addStretch()
        layout.addLayout(paste_bar)

        form = QFormLayout()

        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("例如：每周技术例会")
        form.addRow("会议主题：", self.title_edit)

        self.platform_combo = QComboBox()
        self.platform_combo.addItem("自动识别（粘贴链接或会议号）", "auto")
        self.platform_combo.addItem("腾讯会议", "wemeet")
        self.platform_combo.addItem("Zoom（桌面客户端）", "zoom")
        self.platform_combo.addItem("Google Meet（独立网页窗口）", "google_meet")
        form.addRow("会议平台：", self.platform_combo)

        self.code_edit = QLineEdit()
        self.code_edit.setPlaceholderText("腾讯会议号 / Zoom 链接或会议号 / meet.google.com/xxx-xxxx-xxx")
        form.addRow("会议号 / 链接 *：", self.code_edit)

        self.pwd_edit = QLineEdit()
        self.pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.pwd_edit.setPlaceholderText(
            "留空保持原密码不变" if task else "无密码可留空"
        )
        form.addRow("入会密码：", self.pwd_edit)

        self.account_combo = QComboBox()
        self.account_combo.addItem("默认已登录账号", None)
        for acc in accounts:
            suffix = "（默认）" if acc.is_default else ""
            self.account_combo.addItem(f"{acc.alias} ({acc.identifier}){suffix}", acc.id)
        form.addRow("使用账号：", self.account_combo)

        self.trigger_combo = QComboBox()
        self.trigger_combo.addItem("单次定时会议", "once")
        self.trigger_combo.addItem("每周周期会议", "weekly")
        self.trigger_combo.currentIndexChanged.connect(self._on_trigger_changed)
        form.addRow("重复方式：", self.trigger_combo)

        self.weekday_combo = QComboBox()
        for idx, name in enumerate(WEEKDAYS):
            self.weekday_combo.addItem(name, idx)
        self.weekday_combo.setVisible(False)
        self.weekday_label = QLabel("每周几：")
        self.weekday_label.setVisible(False)
        form.addRow(self.weekday_label, self.weekday_combo)

        self.datetime_edit = QDateTimeEdit(QDateTime.currentDateTime().addSecs(300))
        self.datetime_edit.setCalendarPopup(True)
        self.datetime_edit.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        form.addRow("会议开始时间：", self.datetime_edit)

        self.duration_spin = QSpinBox()
        self.duration_spin.setRange(5, 720)
        self.duration_spin.setValue(120)
        self.duration_spin.setSuffix(" 分钟")
        form.addRow("最长录制时长：", self.duration_spin)

        self.mute_cb = QCheckBox("入会时自动静音麦克风")
        self.mute_cb.setChecked(True)
        self.cam_cb = QCheckBox("入会时关闭摄像头")
        self.cam_cb.setChecked(True)
        self.leave_cb = QCheckBox("到达最长时长后自动离开会议")
        self.leave_cb.setChecked(True)
        form.addRow("", self.mute_cb)
        form.addRow("", self.cam_cb)
        form.addRow("", self.leave_cb)

        layout.addLayout(form)

        if task is not None:
            self._populate_from_task(task)
        elif prefill is not None:
            self._apply_parsed(prefill)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _populate_from_task(self, task: MeetingTask) -> None:
        self.title_edit.setText(task.title)
        p_idx = self.platform_combo.findData(task.platform)
        if p_idx >= 0:
            self.platform_combo.setCurrentIndex(p_idx)
        self.code_edit.setText(task.meeting_url or task.meeting_code)
        if task.account_id is not None:
            a_idx = self.account_combo.findData(task.account_id)
            if a_idx >= 0:
                self.account_combo.setCurrentIndex(a_idx)
        t_idx = self.trigger_combo.findData(task.trigger_type)
        if t_idx >= 0:
            self.trigger_combo.setCurrentIndex(t_idx)
        self._on_trigger_changed()
        if task.trigger_type == "weekly" and task.weekday is not None:
            w_idx = self.weekday_combo.findData(task.weekday)
            if w_idx >= 0:
                self.weekday_combo.setCurrentIndex(w_idx)
            if task.start_time:
                dt = QDateTime.fromString(task.start_time, "HH:mm")
                if dt.isValid():
                    self.datetime_edit.setTime(dt.time())
        elif task.start_time:
            dt = QDateTime.fromString(task.start_time, "yyyy-MM-dd HH:mm:ss")
            if dt.isValid():
                self.datetime_edit.setDateTime(dt)
        self.duration_spin.setValue(max(5, task.max_duration_minutes))
        self.mute_cb.setChecked(task.mute_mic)
        self.cam_cb.setChecked(task.disable_camera)
        self.leave_cb.setChecked(task.auto_leave_on_end)

    def _apply_parsed(self, parsed: ParsedMeeting) -> None:
        p_idx = self.platform_combo.findData(parsed.platform)
        if p_idx >= 0:
            self.platform_combo.setCurrentIndex(p_idx)
        self.code_edit.setText(parsed.meeting_code or parsed.meeting_url)
        if parsed.title:
            self.title_edit.setText(parsed.title)
        if parsed.meeting_password:
            self.pwd_edit.setText(parsed.meeting_password)
        if parsed.start_time:
            dt = QDateTime.fromString(parsed.start_time, "yyyy-MM-dd HH:mm:ss")
            if dt.isValid():
                self.datetime_edit.setDateTime(dt)
        if parsed.duration_minutes > 0:
            self.duration_spin.setValue(max(5, min(720, parsed.duration_minutes)))

    def _fill_from_clipboard(self) -> None:
        cb = QApplication.clipboard()
        text = cb.text().strip() if cb is not None else ""
        if not text:
            QMessageBox.information(self, "剪贴板为空", "请先复制一段微信/飞书/邮件中的会议邀请信息。")
            return
        parsed = parse_meeting_input(text)
        if not parsed.meeting_code and not parsed.meeting_url:
            QMessageBox.warning(self, "未能识别", "剪贴板文本中未找到有效的会议号或会议链接。")
            return
        self._apply_parsed(parsed)

    def _on_trigger_changed(self) -> None:
        is_weekly = self.trigger_combo.currentData() == "weekly"
        self.weekday_label.setVisible(is_weekly)
        self.weekday_combo.setVisible(is_weekly)
        self.datetime_edit.setDisplayFormat("HH:mm" if is_weekly else "yyyy-MM-dd HH:mm:ss")

    def _validate_and_accept(self) -> None:
        raw = self.code_edit.text().strip()
        parsed = parse_meeting_input(
            raw,
            explicit_platform=str(self.platform_combo.currentData()),
            explicit_password=self.pwd_edit.text().strip(),
        )
        if not parsed.meeting_code and not parsed.meeting_url:
            QMessageBox.warning(self, "输入无效", "请输入有效的腾讯会议号、Zoom 链接/会议号或 Google Meet 链接。")
            return
        self.accept()

    def get_payload(self) -> dict[str, object]:
        trigger_type = str(self.trigger_combo.currentData())
        start_str = (
            self.datetime_edit.time().toString("HH:mm")
            if trigger_type == "weekly"
            else self.datetime_edit.dateTime().toString("yyyy-MM-dd HH:mm:ss")
        )
        parsed = parse_meeting_input(
            self.code_edit.text().strip(),
            explicit_platform=str(self.platform_combo.currentData()),
            explicit_password=self.pwd_edit.text().strip(),
        )
        pwd_val: str | None = parsed.meeting_password
        if self._editing_task is not None and not self.pwd_edit.text().strip():
            pwd_val = None
        return {
            "title": self.title_edit.text().strip(),
            "meeting_code": parsed.meeting_code,
            "meeting_password": pwd_val,
            "platform": parsed.platform,
            "meeting_url": parsed.meeting_url,
            "account_id": self.account_combo.currentData(),
            "trigger_type": trigger_type,
            "start_time": start_str,
            "weekday": self.weekday_combo.currentData() if trigger_type == "weekly" else None,
            "max_duration_minutes": self.duration_spin.value(),
            "mute_mic": self.mute_cb.isChecked(),
            "disable_camera": self.cam_cb.isChecked(),
            "auto_leave_on_end": self.leave_cb.isChecked(),
        }


class TasksPage(QWidget):
    toast_requested = Signal(str, str)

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

        title = QLabel("多平台会议任务与一键自动入会录屏")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        # Card 1: Quick Immediate Join & Record
        quick_card = QFrame()
        quick_card.setObjectName("Card")
        quick_layout = QVBoxLayout(quick_card)
        quick_layout.setContentsMargins(16, 14, 16, 14)

        q_top = QHBoxLayout()
        q_head = QLabel("立即入会并自动录屏（可直接整段粘贴微信/Zoom/Meet 会议邀请自动填表）")
        q_head.setObjectName("SectionTitle")
        q_top.addWidget(q_head)
        q_top.addStretch()

        paste_quick_btn = QPushButton("📋 一键读取剪贴板识别")
        paste_quick_btn.clicked.connect(self._on_paste_clipboard_to_quick)
        q_top.addWidget(paste_quick_btn)
        quick_layout.addLayout(q_top)

        row1 = QHBoxLayout()
        self.quick_platform = QComboBox()
        self.quick_platform.addItem("自动识别平台", "auto")
        self.quick_platform.addItem("腾讯会议", "wemeet")
        self.quick_platform.addItem("Zoom", "zoom")
        self.quick_platform.addItem("Google Meet", "google_meet")
        self.quick_platform.setMinimumWidth(125)

        self.quick_code = QLineEdit()
        self.quick_code.setPlaceholderText("粘贴完整会议邀请 / 会议号 / Zoom 链接 / meet.google.com/...")
        self.quick_code.textChanged.connect(self._on_quick_code_changed)
        self.quick_pwd = QLineEdit()
        self.quick_pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self.quick_pwd.setPlaceholderText("密码（可选）")
        self.quick_title = QLineEdit()
        self.quick_title.setPlaceholderText("录屏文件名备注（可选）")
        self.quick_account = QComboBox()
        self.quick_account.setMinimumWidth(145)

        row1.addWidget(self.quick_platform)
        row1.addWidget(self.quick_code, 3)
        row1.addWidget(self.quick_pwd, 1)
        row1.addWidget(self.quick_title, 2)
        row1.addWidget(self.quick_account, 1)
        quick_layout.addLayout(row1)

        self.parse_hint_label = QLabel("")
        self.parse_hint_label.setObjectName("MutedLabel")
        self.parse_hint_label.setVisible(False)
        quick_layout.addWidget(self.parse_hint_label)

        row2 = QHBoxLayout()
        self.quick_mute = QCheckBox("静音入会")
        self.quick_mute.setChecked(True)
        self.quick_cam = QCheckBox("关摄像头")
        self.quick_cam.setChecked(True)
        self.quick_leave = QCheckBox("超时自动离会")
        self.quick_leave.setChecked(True)
        self.quick_duration = QSpinBox()
        self.quick_duration.setRange(5, 720)
        self.quick_duration.setValue(180)
        self.quick_duration.setPrefix("最长 ")
        self.quick_duration.setSuffix(" 分钟")

        self.quick_btn = QPushButton("立即入会并开始录屏")
        self.quick_btn.setObjectName("PrimaryButton")
        self.quick_btn.clicked.connect(self._on_quick_join)

        row2.addWidget(self.quick_mute)
        row2.addWidget(self.quick_cam)
        row2.addWidget(self.quick_leave)
        row2.addWidget(self.quick_duration)
        row2.addStretch()
        row2.addWidget(self.quick_btn)
        quick_layout.addLayout(row2)
        root.addWidget(quick_card)

        # Card 2: Scheduled Tasks Table
        sched_card = QFrame()
        sched_card.setObjectName("Card")
        sched_layout = QVBoxLayout(sched_card)
        sched_layout.setContentsMargins(16, 14, 16, 14)

        bar = QHBoxLayout()
        s_head = QLabel("定时任务队列")
        s_head.setObjectName("SectionTitle")
        bar.addWidget(s_head)
        bar.addStretch()

        clip_task_btn = QPushButton("📋 从剪贴板建定时任务")
        clip_task_btn.clicked.connect(self._on_create_task_from_clipboard)
        bar.addWidget(clip_task_btn)

        new_btn = QPushButton("+ 新建定时会议任务")
        new_btn.setObjectName("PrimaryButton")
        new_btn.clicked.connect(self._on_create_task)
        bar.addWidget(new_btn)
        sched_layout.addLayout(bar)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["主题", "会议号", "触发方式", "开始时间", "最长时长", "状态", "操作"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3, 4, 5):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(6, 215)

        sched_layout.addWidget(self.table)
        root.addWidget(sched_card, 1)

    def _apply_invite_text_to_quick(self, raw_text: str) -> bool:
        parsed = parse_meeting_input(raw_text)
        if not parsed.meeting_code and not parsed.meeting_url:
            return False
        self.quick_code.blockSignals(True)
        self.quick_code.setText(parsed.meeting_code or parsed.meeting_url)
        self.quick_code.blockSignals(False)

        p_idx = self.quick_platform.findData(parsed.platform)
        if p_idx >= 0:
            self.quick_platform.setCurrentIndex(p_idx)
        if parsed.meeting_password:
            self.quick_pwd.setText(parsed.meeting_password)
        if parsed.title:
            self.quick_title.setText(parsed.title)
        if parsed.duration_minutes > 0:
            self.quick_duration.setValue(max(5, min(720, parsed.duration_minutes)))

        plat_name = PLATFORM_LABELS.get(parsed.platform, parsed.platform)
        parts = [f"平台: {plat_name}", f"会议号: {parsed.meeting_code or parsed.meeting_url}"]
        if parsed.title:
            parts.append(f"主题: {parsed.title}")
        if parsed.meeting_password:
            parts.append("含密码")
        self.parse_hint_label.setText("✨ 已智能提取 — " + " · ".join(parts))
        self.parse_hint_label.setVisible(True)
        return True

    def _on_quick_code_changed(self, text: str) -> None:
        triggers = ("\n", "#腾讯会议", "会议主题", "Meeting ID", "Topic:", "Subject:")
        if any(t in text for t in triggers):
            self._apply_invite_text_to_quick(text)
        elif not text.strip():
            self.parse_hint_label.setVisible(False)

    def _on_paste_clipboard_to_quick(self) -> None:
        cb = QApplication.clipboard()
        text = cb.text().strip() if cb is not None else ""
        if not text:
            self.toast_requested.emit("剪贴板为空，请先复制会议邀请内容", "warn")
            return
        if self._apply_invite_text_to_quick(text):
            self.toast_requested.emit("已从剪贴板智能填充会议信息", "success")
        else:
            self.toast_requested.emit("未能从剪贴板识别到会议号或链接", "warn")

    def refresh(self) -> None:
        accounts = self.db.list_accounts()
        cur_acc = self.quick_account.currentData()
        self.quick_account.clear()
        self.quick_account.addItem("默认已登录账号", None)
        for acc in accounts:
            self.quick_account.addItem(f"{acc.alias} ({acc.identifier})", acc.id)
        if cur_acc is not None:
            idx = self.quick_account.findData(cur_acc)
            if idx >= 0:
                self.quick_account.setCurrentIndex(idx)

        tasks = self.db.list_tasks(include_finished=True)
        self.table.setRowCount(len(tasks))
        for row, task in enumerate(tasks):
            plat_tag = PLATFORM_LABELS.get(task.platform, task.platform)
            self.table.setItem(row, 0, QTableWidgetItem(f"[{plat_tag}] {task.title}"))
            self.table.setItem(row, 1, QTableWidgetItem(task.meeting_code or task.meeting_url))
            trig = (
                f"每周{WEEKDAYS[task.weekday]}"
                if task.trigger_type == "weekly" and task.weekday is not None
                else ("立即" if task.trigger_type == "immediate" else "单次定时")
            )
            self.table.setItem(row, 2, QTableWidgetItem(trig))
            self.table.setItem(row, 3, QTableWidgetItem(task.start_time))
            self.table.setItem(row, 4, QTableWidgetItem(f"{task.max_duration_minutes} 分钟"))
            status_text = STATUS_LABELS.get(task.status, task.status)
            if task.last_error:
                status_text += f" ({task.last_error[:18]})"
            status_item = QTableWidgetItem(status_text)
            status_item.setToolTip(task.last_error or status_text)
            self.table.setItem(row, 5, status_item)

            ops = QWidget()
            ops_layout = QHBoxLayout(ops)
            ops_layout.setContentsMargins(4, 2, 4, 2)
            ops_layout.setSpacing(4)

            compact_css = "padding: 4px 8px; font-size: 12px;"
            run_btn = QPushButton("执行")
            run_btn.setStyleSheet(compact_css)
            run_btn.setToolTip("立即执行此任务")
            run_btn.clicked.connect(lambda _=False, t=task: self._run_task_now(t))

            edit_btn = QPushButton("编辑")
            edit_btn.setStyleSheet(compact_css)
            edit_btn.clicked.connect(lambda _=False, t=task: self._edit_task(t))

            del_btn = QPushButton("删除")
            del_btn.setStyleSheet(compact_css)
            del_btn.clicked.connect(lambda _=False, tid=task.id: self._delete_task(tid))

            ops_layout.addWidget(run_btn)
            ops_layout.addWidget(edit_btn)
            ops_layout.addWidget(del_btn)
            self.table.setCellWidget(row, 6, ops)
            self.table.setRowHeight(row, 44)

    def _on_quick_join(self) -> None:
        raw = self.quick_code.text().strip()
        if not raw:
            QMessageBox.warning(self, "输入为空", "请输入腾讯会议号、Zoom 链接/会议号或 Google Meet 链接。")
            return
        parsed = parse_meeting_input(
            raw,
            explicit_platform=str(self.quick_platform.currentData()),
            explicit_password=self.quick_pwd.text().strip(),
        )
        if not parsed.meeting_code and not parsed.meeting_url:
            QMessageBox.warning(self, "会议信息无效", "未能解析出有效的会议号或会议链接。")
            return
        self.orchestrator.trigger_immediate_join(
            title=self.quick_title.text().strip() or parsed.title,
            meeting_code=parsed.meeting_code,
            meeting_password=parsed.meeting_password,
            platform=parsed.platform,
            meeting_url=parsed.meeting_url,
            account_id=self.quick_account.currentData(),
            max_duration_minutes=self.quick_duration.value(),
            mute_mic=self.quick_mute.isChecked(),
            disable_camera=self.quick_cam.isChecked(),
            auto_leave_on_end=self.quick_leave.isChecked(),
        )
        self.quick_code.clear()
        self.quick_pwd.clear()
        self.quick_title.clear()
        self.parse_hint_label.setVisible(False)

    def _on_create_task(self) -> None:
        dlg = CreateTaskDialog(self.db.list_accounts(), self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            payload = dlg.get_payload()
            if payload.get("meeting_password") is None:
                payload["meeting_password"] = ""
            self.db.create_task(**payload)  # type: ignore[arg-type]
            self.orchestrator.reload_scheduler()
            self.orchestrator.tasks_updated.emit()
            self.refresh()
            self.toast_requested.emit("定时任务已创建并加入调度队列", "success")

    def _on_create_task_from_clipboard(self) -> None:
        cb = QApplication.clipboard()
        text = cb.text().strip() if cb is not None else ""
        prefill = parse_meeting_input(text) if text else None
        if prefill is not None and not prefill.meeting_code and not prefill.meeting_url:
            prefill = None
        dlg = CreateTaskDialog(self.db.list_accounts(), self, prefill=prefill)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            payload = dlg.get_payload()
            if payload.get("meeting_password") is None:
                payload["meeting_password"] = ""
            self.db.create_task(**payload)  # type: ignore[arg-type]
            self.orchestrator.reload_scheduler()
            self.orchestrator.tasks_updated.emit()
            self.refresh()
            self.toast_requested.emit("已从剪贴板创建定时任务", "success")

    def _edit_task(self, task: MeetingTask) -> None:
        if task.id is None:
            return
        dlg = CreateTaskDialog(self.db.list_accounts(), self, task=task)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            payload = dlg.get_payload()
            self.db.update_task(task.id, **payload)  # type: ignore[arg-type]
            self.orchestrator.reload_scheduler()
            self.orchestrator.tasks_updated.emit()
            self.refresh()
            self.toast_requested.emit(f"任务「{payload['title'] or task.title}」已更新", "success")

    def _run_task_now(self, task: MeetingTask) -> None:
        import threading

        threading.Thread(
            target=self.orchestrator.execute_meeting_task,
            args=(task, "immediate"),
            daemon=True,
        ).start()

    def _delete_task(self, task_id: int | None) -> None:
        if task_id is None:
            return
        self.db.delete_task(task_id)
        self.orchestrator.reload_scheduler()
        self.orchestrator.tasks_updated.emit()
        self.refresh()
        self.toast_requested.emit("已删除任务", "info")
