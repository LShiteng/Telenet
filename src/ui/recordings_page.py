"""Local recordings library page."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.core.orchestrator import RecordingOrchestrator
from src.platforms import PLATFORM_LABELS
from src.storage.database import Database, RecordingRecord

SOURCE_LABELS = {
    "scheduled": "定时自动入会",
    "immediate": "一键自动入会",
    "auto_watch": "手动入会监听",
    "manual": "手动一键录屏",
    "test": "环境试录",
}


def _fmt_duration(seconds: float) -> str:
    sec = int(max(0, seconds))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _fmt_size(size_bytes: int) -> str:
    if size_bytes <= 0:
        return "-"
    for unit in ("B", "KB", "MB", "GB"):
        if size_bytes < 1024 or unit == "GB":
            return f"{size_bytes:.1f} {unit}" if unit != "B" else f"{size_bytes} B"
        size_bytes /= 1024  # type: ignore[assignment]
    return "-"


class RecordingsPage(QWidget):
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

        top = QHBoxLayout()
        title = QLabel("本地录屏库")
        title.setObjectName("PageTitle")
        top.addWidget(title)
        top.addStretch()

        self.dir_label = QLabel()
        self.dir_label.setObjectName("MutedLabel")
        top.addWidget(self.dir_label)

        open_dir_btn = QPushButton("打开保存目录")
        open_dir_btn.setObjectName("PrimaryButton")
        open_dir_btn.clicked.connect(self._open_output_dir)
        top.addWidget(open_dir_btn)

        refresh_btn = QPushButton("刷新")
        refresh_btn.clicked.connect(self.refresh)
        top.addWidget(refresh_btn)
        root.addLayout(top)

        card = QFrame()
        card.setObjectName("Card")
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(16, 14, 16, 14)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["开始时间", "会议标题", "会议号", "触发来源", "时长", "大小 / 状态", "操作"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col in (2, 3, 4, 5):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(6, 210)

        c_layout.addWidget(self.table)
        root.addWidget(card, 1)

    def refresh(self) -> None:
        self.dir_label.setText(f"输出目录：{self.orchestrator.settings.output_dir}")
        records = self.db.list_recordings()
        self.table.setRowCount(len(records))
        for row, rec in enumerate(records):
            self.table.setItem(row, 0, QTableWidgetItem(rec.started_at))
            self.table.setItem(row, 1, QTableWidgetItem(rec.title))
            self.table.setItem(row, 2, QTableWidgetItem(rec.meeting_code or "-"))
            plat_tag = PLATFORM_LABELS.get(rec.platform, rec.platform)
            src_tag = SOURCE_LABELS.get(rec.trigger_source, rec.trigger_source)
            self.table.setItem(row, 3, QTableWidgetItem(f"{plat_tag} · {src_tag}"))
            self.table.setItem(row, 4, QTableWidgetItem(_fmt_duration(rec.duration_seconds)))

            if rec.status == "completed":
                st_text = _fmt_size(rec.file_size_bytes)
            elif rec.status == "recording":
                st_text = "录制中..."
            else:
                st_text = f"失败: {rec.error_message[:16]}"
            st_item = QTableWidgetItem(st_text)
            st_item.setToolTip(rec.mp4_path or rec.error_message)
            self.table.setItem(row, 5, st_item)

            ops = QWidget()
            ops_layout = QHBoxLayout(ops)
            ops_layout.setContentsMargins(4, 2, 4, 2)
            ops_layout.setSpacing(6)

            play_btn = QPushButton("播放")
            play_btn.setEnabled(bool(rec.mp4_path and Path(rec.mp4_path).is_file()))
            play_btn.clicked.connect(lambda _=False, r=rec: self._play(r))

            locate_btn = QPushButton("定位")
            locate_btn.setEnabled(bool(rec.mp4_path and Path(rec.mp4_path).is_file()))
            locate_btn.clicked.connect(lambda _=False, r=rec: self._locate(r))

            del_btn = QPushButton("删记录")
            del_btn.clicked.connect(lambda _=False, rid=rec.id: self._delete(rid))

            ops_layout.addWidget(play_btn)
            ops_layout.addWidget(locate_btn)
            ops_layout.addWidget(del_btn)
            self.table.setCellWidget(row, 6, ops)
            self.table.setRowHeight(row, 44)

    def _open_output_dir(self) -> None:
        out = self.orchestrator.settings.ensure_output_dir()
        os.startfile(str(out))  # type: ignore[attr-defined]

    def _play(self, rec: RecordingRecord) -> None:
        if rec.mp4_path and Path(rec.mp4_path).is_file():
            os.startfile(rec.mp4_path)  # type: ignore[attr-defined]
        else:
            QMessageBox.warning(self, "文件不存在", "该录屏文件已被移动或删除。")

    def _locate(self, rec: RecordingRecord) -> None:
        if rec.mp4_path and Path(rec.mp4_path).is_file():
            subprocess.Popen(["explorer", "/select,", rec.mp4_path])

    def _delete(self, rec_id: int | None) -> None:
        if rec_id is None:
            return
        self.db.delete_recording(rec_id)
        self.refresh()
