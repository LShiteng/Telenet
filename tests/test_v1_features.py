"""Tests for v1.0.0 usability evolution: smart invite parser, bookmarks, MP3 extraction, HUD/Toast."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QWidget

from src.core.orchestrator import RecorderState, RecordingOrchestrator
from src.platforms.parser import parse_meeting_input
from src.recorder.remuxer import extract_audio_to_mp3
from src.storage.config import AppSettings, SettingsManager
from src.storage.database import Database
from src.ui.effects import ToastOverlay
from src.ui.floating_hud import FloatingHudWidget
from src.wemeet.detector import WindowInfo


def test_smart_invitation_parser_wemeet_full_block():
    invite = """
    张三 邀请您参加腾讯会议
    会议主题：产品架构与用户体验评审会
    会议时间：2026/12/07 14:30-16:00 (GMT+08:00) China Standard Time

    点击链接入会，或添加至会议列表：
    https://meeting.tencent.com/dm/AbCdEfGh123

    #腾讯会议：588-863-455
    会议密码：654321
    """
    parsed = parse_meeting_input(invite)
    assert parsed.platform == "wemeet"
    assert parsed.meeting_code == "588863455"
    assert parsed.meeting_password == "654321"
    assert parsed.title == "产品架构与用户体验评审会"
    assert parsed.start_time == "2026-12-07 14:30:00"
    assert parsed.duration_minutes == 90
    assert "meeting.tencent.com/dm/AbCdEfGh123" in parsed.meeting_url


def test_smart_invitation_parser_zoom_and_google_meet():
    zoom_invite = """
    Topic: Weekly Engineering Sync
    Time: 2026-12-08 09:00-10:30 Asia/Shanghai
    Join Zoom Meeting
    https://us05web.zoom.us/j/81234567890?pwd=secret99
    Meeting ID: 812 3456 7890
    Passcode: 889900
    """
    z = parse_meeting_input(zoom_invite)
    assert z.platform == "zoom"
    assert z.meeting_code == "81234567890"
    assert z.meeting_password == "secret99"
    assert z.title == "Weekly Engineering Sync"
    assert z.start_time == "2026-12-08 09:00:00"
    assert z.duration_minutes == 90

    gm_invite = """
    Topic: Design Review
    2026/12/09 15:00 - 15:45
    https://meet.google.com/abc-defg-hij
    """
    gm = parse_meeting_input(gm_invite)
    assert gm.platform == "google_meet"
    assert gm.meeting_code == "abc-defg-hij"
    assert gm.meeting_url == "https://meet.google.com/abc-defg-hij"
    assert gm.title == "Design Review"
    assert gm.start_time == "2026-12-09 15:00:00"
    assert gm.duration_minutes == 45


def test_database_update_task_and_bookmarks_and_rename(tmp_path: Path):
    db = Database(tmp_path / "test_v1.db")
    task = db.create_task(
        title="旧会议",
        meeting_code="111222333",
        meeting_password="999",
        trigger_type="once",
        start_time="2026-12-07 10:00:00",
    )
    assert task.id is not None

    # Update keeping password (meeting_password=None)
    updated = db.update_task(
        task.id,
        title="新架构会议",
        meeting_code="444555666",
        meeting_password=None,
        platform="wemeet",
        start_time="2026-12-07 11:00:00",
        max_duration_minutes=90,
    )
    assert updated is not None
    assert updated.title == "新架构会议"
    assert updated.meeting_code == "444555666"
    assert updated.get_meeting_password() == "999"
    assert updated.max_duration_minutes == 90

    rec = db.create_recording(
        task_id=task.id,
        title="测试录屏",
        meeting_code="444555666",
        trigger_source="manual",
    )
    assert rec.id is not None
    db.update_recording_bookmarks(rec.id, [{"sec": 12, "ts": "00:00:12", "note": "关键结论"}])
    db.rename_recording(rec.id, "关键复盘会议", str(tmp_path / "renamed.mp4"))

    recs = db.list_recordings()
    assert recs[0].title == "关键复盘会议"
    assert recs[0].mp4_path.endswith("renamed.mp4")
    assert recs[0].get_bookmarks() == [{"sec": 12, "ts": "00:00:12", "note": "关键结论"}]


def test_recording_bookmarks_and_markdown_export(tmp_path: Path):
    sm = SettingsManager(tmp_path / "settings.json")
    sm.save(AppSettings(output_dir=str(tmp_path / "out"), end_grace_seconds=0))
    db = Database(tmp_path / "app.db")

    class StubOBS:
        def bind_wemeet_sources(self, _w):
            pass

        def start_recording(self, _d=None):
            pass

        def stop_recording(self):
            ffmpeg = shutil.which("ffmpeg")
            assert ffmpeg
            mkv = tmp_path / "bm.mkv"
            subprocess.run(
                [ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=blue:s=160x90:d=1", "-c:v", "libx264", str(mkv)],
                capture_output=True,
                check=True,
            )
            return mkv

        def disconnect(self):
            pass

        def update_settings(self, _s):
            pass

    orch = RecordingOrchestrator(settings_manager=sm, db=db, obs_ctrl=StubOBS())  # type: ignore[arg-type]
    win = WindowInfo(1, 2, "预算评审", "Cls", "wemeetapp.exe", 0, 0, 1280, 720)
    orch._begin_recording_session(
        window=win,
        title="预算评审",
        meeting_code="588863455",
        trigger_source="manual",
        task=None,
        max_duration_seconds=None,
        auto_leave_on_end=False,
    )
    assert orch.state == RecorderState.RECORDING

    e1 = orch.add_recording_bookmark("Q1 预算拍板")
    e2 = orch.add_recording_bookmark("")
    assert e1 is not None and e1["note"] == "Q1 预算拍板"
    assert e2 is not None and "重点标记 #2" in str(e2["note"])

    orch._finalize_active_session(reason="测试结束", should_leave=False)
    recs = db.list_recordings()
    assert len(recs) == 1
    mp4 = Path(recs[0].mp4_path)
    assert mp4.is_file()
    md = mp4.with_name(f"{mp4.stem}_重点笔记.md")
    assert md.is_file()
    md_text = md.read_text(encoding="utf-8")
    assert "Q1 预算拍板" in md_text
    assert "重点标记 #2" in md_text


def test_extract_audio_to_mp3_real_ffmpeg(tmp_path: Path):
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg
    src_mp4 = tmp_path / "meeting.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=160x90:d=1",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(src_mp4),
        ],
        capture_output=True,
        check=True,
    )
    mp3 = extract_audio_to_mp3(ffmpeg_exe=ffmpeg, source_mp4_path=src_mp4)
    assert mp3.is_file()
    assert mp3.suffix == ".mp3"
    assert mp3.stat().st_size > 1000


def test_floating_hud_and_toast_offscreen():
    app = QApplication.instance() or QApplication([])
    hud = FloatingHudWidget()
    hud.set_recording_active(True)
    hud.update_tick(65, "测试悬浮胶囊")
    hud.set_audio_level(0.65)
    assert hud.timer_label.text() == "REC 00:01:05"
    hud.close()

    host = QWidget()
    host.resize(600, 400)
    toast = ToastOverlay(host)
    toast.show_message("操作完成", kind="success")
    assert toast.text_label.text() == "操作完成"
    host.close()
    app.processEvents()
