"""Supercharged local recordings library with search, MP3 export, bookmarks & disk monitor."""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.core.orchestrator import RecordingOrchestrator
from src.platforms import PLATFORM_LABELS
from src.recorder.remuxer import (
    export_bookmarks_markdown,
    extract_audio_to_mp3,
    sanitize_filename,
)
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
    val = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024 or unit == "GB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return "-"


class _Mp3ExtractBridge(QObject):
    finished = Signal(str)
    failed = Signal(str)


class BookmarksDialog(QDialog):
    """View, add, delete, and export timestamped meeting bookmarks."""

    def __init__(
        self, db: Database, rec: RecordingRecord, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.rec = rec
        self._bookmarks = list(rec.get_bookmarks())
        self.setWindowTitle(f"会议重点笔记 — {rec.title}")
        self.setMinimumSize(520, 380)

        layout = QVBoxLayout(self)
        info = QLabel(
            f"录屏文件：{Path(rec.mp4_path).name if rec.mp4_path else rec.title}  ·  "
            f"共 {len(self._bookmarks)} 条重点记录"
        )
        info.setObjectName("MutedLabel")
        layout.addWidget(info)

        self.list_widget = QListWidget()
        layout.addWidget(self.list_widget, 1)

        add_row = QHBoxLayout()
        self.ts_edit = QLineEdit("00:00:00")
        self.ts_edit.setMaximumWidth(95)
        self.ts_edit.setPlaceholderText("HH:MM:SS")
        self.note_edit = QLineEdit()
        self.note_edit.setPlaceholderText("补记一条会议要点或待办...")
        add_btn = QPushButton("+ 添加要点")
        add_btn.setObjectName("PrimaryButton")
        add_btn.clicked.connect(self._on_add)
        add_row.addWidget(self.ts_edit)
        add_row.addWidget(self.note_edit, 1)
        add_row.addWidget(add_btn)
        layout.addLayout(add_row)

        btn_row = QHBoxLayout()
        del_btn = QPushButton("删除选中")
        del_btn.clicked.connect(self._on_delete)
        export_btn = QPushButton("导出并打开 Markdown 笔记")
        export_btn.setObjectName("PrimaryButton")
        export_btn.setEnabled(bool(rec.mp4_path and Path(rec.mp4_path).is_file()))
        export_btn.clicked.connect(self._on_export)
        close_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_box.rejected.connect(self.accept)
        btn_row.addWidget(del_btn)
        btn_row.addWidget(export_btn)
        btn_row.addStretch()
        btn_row.addWidget(close_box)
        layout.addLayout(btn_row)

        self._reload_list()

    def _reload_list(self) -> None:
        self.list_widget.clear()
        for bm in self._bookmarks:
            ts = str(bm.get("ts", "00:00:00"))
            note = str(bm.get("note", ""))
            self.list_widget.addItem(QListWidgetItem(f"[{ts}]  {note}"))

    def _persist(self) -> None:
        if self.rec.id is not None:
            self.db.update_recording_bookmarks(self.rec.id, self._bookmarks)
        if self.rec.mp4_path and Path(self.rec.mp4_path).is_file():
            try:
                export_bookmarks_markdown(
                    Path(self.rec.mp4_path), self.rec.title, self._bookmarks
                )
            except Exception:
                pass

    def _on_add(self) -> None:
        note = self.note_edit.text().strip()
        if not note:
            return
        ts = self.ts_edit.text().strip() or "00:00:00"
        sec = 0
        parts = ts.split(":")
        try:
            if len(parts) == 3:
                sec = int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
            elif len(parts) == 2:
                sec = int(parts[0]) * 60 + int(parts[1])
        except ValueError:
            sec = 0
        self._bookmarks.append({"sec": sec, "ts": ts, "note": note})
        self.note_edit.clear()
        self._persist()
        self._reload_list()

    def _on_delete(self) -> None:
        row = self.list_widget.currentRow()
        if 0 <= row < len(self._bookmarks):
            self._bookmarks.pop(row)
            self._persist()
            self._reload_list()

    def _on_export(self) -> None:
        if not self.rec.mp4_path:
            return
        md = export_bookmarks_markdown(
            Path(self.rec.mp4_path), self.rec.title, self._bookmarks
        )
        os.startfile(str(md))  # type: ignore[attr-defined]


class RecordingsPage(QWidget):
    toast_requested = Signal(str, str)

    def __init__(
        self, db: Database, orchestrator: RecordingOrchestrator, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.orchestrator = orchestrator
        self._records_by_row: list[RecordingRecord] = []
        self._mp3_bridge = _Mp3ExtractBridge()
        self._mp3_bridge.finished.connect(self._on_mp3_finished)
        self._mp3_bridge.failed.connect(self._on_mp3_failed)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)

        top = QHBoxLayout()
        title = QLabel("本地录屏库 & AI 音频工作站")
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

        # Stats + Search Strip
        filter_card = QFrame()
        filter_card.setObjectName("Card")
        f_layout = QHBoxLayout(filter_card)
        f_layout.setContentsMargins(14, 10, 14, 10)
        f_layout.setSpacing(10)

        self.search_edit = QLineEdit()
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setPlaceholderText("🔍 按会议标题或会议号快速检索...")
        self.search_edit.textChanged.connect(self.refresh)
        f_layout.addWidget(self.search_edit, 2)

        self.platform_filter = QComboBox()
        self.platform_filter.addItem("全部平台", "")
        self.platform_filter.addItem("腾讯会议", "wemeet")
        self.platform_filter.addItem("Zoom", "zoom")
        self.platform_filter.addItem("Google Meet", "google_meet")
        self.platform_filter.currentIndexChanged.connect(self.refresh)
        f_layout.addWidget(self.platform_filter)

        self.stats_label = QLabel("")
        self.stats_label.setObjectName("MutedLabel")
        f_layout.addWidget(self.stats_label, 2)
        root.addWidget(filter_card)

        card = QFrame()
        card.setObjectName("Card")
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(16, 14, 16, 14)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["开始时间", "会议标题（双击行直接播放）", "会议号", "触发来源", "时长", "大小 / 状态", "操作"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.cellDoubleClicked.connect(self._on_row_double_clicked)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col in (2, 3, 4, 5):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(6, 365)

        c_layout.addWidget(self.table)
        root.addWidget(card, 1)

    def refresh(self) -> None:
        out_dir = Path(self.orchestrator.settings.output_dir)
        self.dir_label.setText(f"输出目录：{out_dir}")
        all_records = self.db.list_recordings()

        # Stats & disk space readout
        total_sec = sum(r.duration_seconds for r in all_records if r.status == "completed")
        total_bytes = sum(r.file_size_bytes for r in all_records if r.status == "completed")
        free_text = ""
        low_disk = False
        try:
            probe_dir = out_dir if out_dir.exists() else out_dir.parent
            if probe_dir.exists():
                free_gb = shutil.disk_usage(probe_dir).free / (1024**3)
                free_text = f" · 磁盘可用 {free_gb:.1f} GB"
                low_disk = free_gb < 2.0
        except OSError:
            pass
        stats = (
            f"共 {len(all_records)} 场 · 总时长 {_fmt_duration(total_sec)} · "
            f"占用 {_fmt_size(total_bytes)}{free_text}"
        )
        if low_disk:
            stats += "  ⚠️ 磁盘剩余不足 2 GB"
            self.stats_label.setStyleSheet("color: #fbbf24; font-weight: 700;")
        else:
            self.stats_label.setStyleSheet("")
        self.stats_label.setText(stats)

        query = self.search_edit.text().strip().lower()
        plat_filter = str(self.platform_filter.currentData() or "")
        filtered = [
            rec
            for rec in all_records
            if (not plat_filter or rec.platform == plat_filter)
            and (
                not query
                or query in rec.title.lower()
                or query in (rec.meeting_code or "").lower()
            )
        ]

        self._records_by_row = filtered
        self.table.setRowCount(len(filtered))
        compact_css = "padding: 4px 7px; font-size: 11px;"

        for row, rec in enumerate(filtered):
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

            has_file = bool(rec.mp4_path and Path(rec.mp4_path).is_file())
            bm_count = len(rec.get_bookmarks())

            ops = QWidget()
            ops_layout = QHBoxLayout(ops)
            ops_layout.setContentsMargins(4, 2, 4, 2)
            ops_layout.setSpacing(4)

            play_btn = QPushButton("▶ 播放")
            play_btn.setStyleSheet(compact_css)
            play_btn.setEnabled(has_file)
            play_btn.clicked.connect(lambda _=False, r=rec: self._play(r))

            mp3_btn = QPushButton("🎵 MP3")
            mp3_btn.setStyleSheet(compact_css)
            mp3_btn.setEnabled(has_file)
            mp3_btn.setToolTip("一键提取轻量 MP3 音频（适合导入 NotebookLM / 通义听悟做 AI 纪要）")
            mp3_btn.clicked.connect(lambda _=False, r=rec: self._extract_mp3(r))

            note_btn = QPushButton(f"🔖({bm_count})" if bm_count else "🔖 笔记")
            note_btn.setStyleSheet(compact_css)
            note_btn.setToolTip("查看或补充时间轴重点笔记")
            note_btn.clicked.connect(lambda _=False, r=rec: self._open_bookmarks(r))

            rename_btn = QPushButton("✏ 重命名")
            rename_btn.setStyleSheet(compact_css)
            rename_btn.clicked.connect(lambda _=False, r=rec: self._rename(r))

            locate_btn = QPushButton("📂")
            locate_btn.setStyleSheet(compact_css)
            locate_btn.setEnabled(has_file)
            locate_btn.setToolTip("在资源管理器中定位文件")
            locate_btn.clicked.connect(lambda _=False, r=rec: self._locate(r))

            del_btn = QPushButton("🗑")
            del_btn.setStyleSheet(compact_css)
            del_btn.setToolTip("删除记录或本地文件")
            del_btn.clicked.connect(lambda _=False, r=rec: self._delete(r))

            ops_layout.addWidget(play_btn)
            ops_layout.addWidget(mp3_btn)
            ops_layout.addWidget(note_btn)
            ops_layout.addWidget(rename_btn)
            ops_layout.addWidget(locate_btn)
            ops_layout.addWidget(del_btn)
            self.table.setCellWidget(row, 6, ops)
            self.table.setRowHeight(row, 44)

    def _on_row_double_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._records_by_row):
            self._play(self._records_by_row[row])

    def _open_output_dir(self) -> None:
        out = self.orchestrator.settings.ensure_output_dir()
        os.startfile(str(out))  # type: ignore[attr-defined]

    def _play(self, rec: RecordingRecord) -> None:
        if rec.mp4_path and Path(rec.mp4_path).is_file():
            os.startfile(rec.mp4_path)  # type: ignore[attr-defined]
        else:
            QMessageBox.warning(self, "文件不存在", "该录屏文件已被移动或删除。")

    def _extract_mp3(self, rec: RecordingRecord) -> None:
        if not rec.mp4_path or not Path(rec.mp4_path).is_file():
            QMessageBox.warning(self, "文件不存在", "未找到源 MP4 视频文件。")
            return
        self.toast_requested.emit(f"正在从「{rec.title}」提取 MP3 音频...", "info")
        src_path = Path(rec.mp4_path)
        ff = self.orchestrator.settings.ffmpeg_exe

        def _worker() -> None:
            try:
                mp3 = extract_audio_to_mp3(ffmpeg_exe=ff, source_mp4_path=src_path)
                self._mp3_bridge.finished.emit(str(mp3))
            except Exception as exc:
                self._mp3_bridge.failed.emit(str(exc))

        threading.Thread(target=_worker, name="Mp3ExtractWorker", daemon=True).start()

    def _on_mp3_finished(self, mp3_path: str) -> None:
        self.toast_requested.emit(f"MP3 已就绪：{Path(mp3_path).name}", "success")
        if Path(mp3_path).is_file():
            subprocess.Popen(["explorer", "/select,", mp3_path])

    def _on_mp3_failed(self, err: str) -> None:
        self.toast_requested.emit("提取 MP3 失败", "warn")
        QMessageBox.warning(self, "提取 MP3 失败", err)

    def _open_bookmarks(self, rec: RecordingRecord) -> None:
        dlg = BookmarksDialog(self.db, rec, self)
        dlg.exec()
        self.refresh()

    def _rename(self, rec: RecordingRecord) -> None:
        if rec.id is None:
            return
        new_title, ok = QInputDialog.getText(
            self, "重命名会议录屏", "请输入新的会议名称：", text=rec.title
        )
        new_title = new_title.strip()
        if not ok or not new_title or new_title == rec.title:
            return

        new_mp4_str: str | None = None
        if rec.mp4_path and Path(rec.mp4_path).is_file():
            old_mp4 = Path(rec.mp4_path)
            safe_stem = sanitize_filename(new_title)
            prefix = old_mp4.stem[:15]
            if len(prefix) == 15 and prefix[:8].isdigit() and prefix[8] == "_":
                target_stem = f"{prefix}_{safe_stem}"
            else:
                target_stem = safe_stem
            new_mp4 = old_mp4.with_name(f"{target_stem}.mp4")
            if new_mp4 != old_mp4 and not new_mp4.exists():
                try:
                    old_md = old_mp4.with_name(f"{old_mp4.stem}_重点笔记.md")
                    old_mp4.rename(new_mp4)
                    new_mp4_str = str(new_mp4)
                    if old_md.is_file():
                        old_md.rename(new_mp4.with_name(f"{new_mp4.stem}_重点笔记.md"))
                except OSError as exc:
                    QMessageBox.warning(self, "文件重命名失败", f"仅更新记录标题：{exc}")

        self.db.rename_recording(rec.id, new_title, new_mp4_str)
        self.refresh()
        self.toast_requested.emit(f"已重命名为「{new_title}」", "success")

    def _locate(self, rec: RecordingRecord) -> None:
        if rec.mp4_path and Path(rec.mp4_path).is_file():
            subprocess.Popen(["explorer", "/select,", rec.mp4_path])

    def _delete(self, rec: RecordingRecord) -> None:
        if rec.id is None:
            return
        has_file = bool(rec.mp4_path and Path(rec.mp4_path).is_file())
        if not has_file:
            self.db.delete_recording(rec.id)
            self.refresh()
            self.toast_requested.emit("已删除录屏记录", "info")
            return

        box = QMessageBox(self)
        box.setWindowTitle("删除录屏")
        box.setText(f"如何删除「{rec.title}」？")
        only_db = box.addButton("仅删除列表记录", QMessageBox.ButtonRole.AcceptRole)
        both_btn = box.addButton("同时删除本地 MP4 文件", QMessageBox.ButtonRole.DestructiveRole)
        cancel_btn = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(only_db)
        box.exec()
        clicked = box.clickedButton()
        if clicked == cancel_btn:
            return
        if clicked == both_btn:
            try:
                Path(rec.mp4_path).unlink(missing_ok=True)
                mp3 = Path(rec.mp4_path).with_suffix(".mp3")
                mp3.unlink(missing_ok=True)
                md = Path(rec.mp4_path).with_name(f"{Path(rec.mp4_path).stem}_重点笔记.md")
                md.unlink(missing_ok=True)
            except OSError:
                pass
        self.db.delete_recording(rec.id)
        self.refresh()
        self.toast_requested.emit("已清理录屏记录", "info")
