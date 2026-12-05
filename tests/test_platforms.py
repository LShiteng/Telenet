"""Tests for multi-platform meeting parser, Zoom, and Google Meet orchestration."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from src.core.orchestrator import RecorderState, RecordingOrchestrator
from src.platforms.google_meet import is_google_meet_room_title
from src.platforms.parser import parse_meeting_input
from src.storage.config import AppSettings, SettingsManager
from src.storage.database import Database
from src.wemeet.detector import WeMeetClientState, WeMeetSnapshot, WindowInfo


def _sample_mkv(path: Path) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=purple:s=320x180:d=1:r=10",
            "-c:v",
            "libx264",
            str(path),
        ],
        capture_output=True,
        check=True,
    )
    return path


def test_parse_meeting_inputs_across_all_platforms():
    gm = parse_meeting_input("https://meet.google.com/abc-defg-hij")
    assert gm.platform == "google_meet"
    assert gm.meeting_code == "abc-defg-hij"
    assert gm.meeting_url == "https://meet.google.com/abc-defg-hij"

    gm2 = parse_meeting_input("xyz-abcd-efg")
    assert gm2.platform == "google_meet"
    assert gm2.meeting_url == "https://meet.google.com/xyz-abcd-efg"

    zm = parse_meeting_input("https://us05web.zoom.us/j/81234567890?pwd=MyZoomPwd123")
    assert zm.platform == "zoom"
    assert zm.meeting_code == "81234567890"
    assert zm.meeting_password == "MyZoomPwd123"

    wm = parse_meeting_input("846 704 395")
    assert wm.platform == "wemeet"
    assert wm.meeting_code == "846704395"

    ok, code = is_google_meet_room_title("Meet - abc-defg-hij - Google Chrome")
    assert ok is True and code == "abc-defg-hij"
    ok2, code2 = is_google_meet_room_title("Meet - Weekly Design Sync")
    assert ok2 is True and code2 == ""
    ok3, _ = is_google_meet_room_title("Google Meet - Online Video Calls")
    assert ok3 is False


class _StubDetector:
    def __init__(self, state: WeMeetClientState = WeMeetClientState.NOT_RUNNING) -> None:
        self.snapshot = WeMeetSnapshot(state=state)

    def inspect(self) -> WeMeetSnapshot:
        return self.snapshot


class _StubZoomCtrl:
    def __init__(self, detector: _StubDetector, win: WindowInfo) -> None:
        self.detector = detector
        self.win = win
        self.joined = []

    def join_meeting(self, **kwargs) -> WeMeetSnapshot:
        self.joined.append(kwargs)
        self.detector.snapshot = WeMeetSnapshot(
            state=WeMeetClientState.IN_MEETING,
            windows=[self.win],
            meeting_window=self.win,
            meeting_code=kwargs.get("meeting_code", ""),
        )
        return self.detector.snapshot

    def dismiss_recording_notice_popup(self, _w) -> bool:
        return False

    def leave_meeting(self) -> bool:
        return True


class _StubMeetCtrl:
    def __init__(self, detector: _StubDetector, win: WindowInfo) -> None:
        self.detector = detector
        self.win = win
        self.joined_urls = []

    def join_meeting(self, **kwargs) -> WeMeetSnapshot:
        self.joined_urls.append(kwargs.get("meeting_url"))
        self.detector.snapshot = WeMeetSnapshot(
            state=WeMeetClientState.IN_MEETING,
            windows=[self.win],
            meeting_window=self.win,
            meeting_code="abc-defg-hij",
        )
        return self.detector.snapshot

    def dismiss_recording_notice_popup(self, _w) -> bool:
        return False

    def leave_meeting(self) -> bool:
        return True


class _StubOBS:
    def __init__(self, mkv_factory) -> None:
        self.mkv_factory = mkv_factory
        self.bound = []

    def bind_wemeet_sources(self, win) -> None:
        self.bound.append(win)

    def start_recording(self, _d=None) -> None:
        pass

    def stop_recording(self) -> Path:
        return self.mkv_factory()

    def disconnect(self) -> None:
        pass

    def update_settings(self, _s) -> None:
        pass


class _StubPower:
    def acquire(self) -> None:
        pass

    def release(self) -> None:
        pass


def test_zoom_auto_watch_and_auto_stop(tmp_path: Path):
    sm = SettingsManager(tmp_path / "s.json")
    sm.save(AppSettings(output_dir=str(tmp_path / "out"), end_grace_seconds=0))
    db = Database(tmp_path / "d.db")

    wm_det = _StubDetector(WeMeetClientState.NOT_RUNNING)
    gm_det = _StubDetector(WeMeetClientState.NOT_RUNNING)
    zm_det = _StubDetector(WeMeetClientState.LOGGED_IN_IDLE)
    zm_win = WindowInfo(
        hwnd=5001,
        pid=999,
        title="Zoom Meeting",
        class_name="ZPContentViewWndClass",
        exe_name="Zoom.exe",
        left=0,
        top=0,
        right=1280,
        bottom=720,
    )
    obs = _StubOBS(lambda: _sample_mkv(tmp_path / "zoom.mkv"))

    orch = RecordingOrchestrator(
        settings_manager=sm,
        db=db,
        detector=wm_det,  # type: ignore[arg-type]
        zoom_detector=zm_det,  # type: ignore[arg-type]
        zoom_ctrl=_StubZoomCtrl(zm_det, zm_win),  # type: ignore[arg-type]
        google_meet_detector=gm_det,  # type: ignore[arg-type]
        google_meet_ctrl=_StubMeetCtrl(gm_det, zm_win),  # type: ignore[arg-type]
        obs_ctrl=obs,  # type: ignore[arg-type]
        power_guard=_StubPower(),  # type: ignore[arg-type]
    )

    # User joins Zoom manually -> 2 ticks confirm auto-recording
    zm_det.snapshot = WeMeetSnapshot(
        state=WeMeetClientState.IN_MEETING,
        windows=[zm_win],
        meeting_window=zm_win,
        meeting_code="81234567890",
    )
    orch.poll_once()
    orch.poll_once()
    assert orch.state == RecorderState.RECORDING
    assert orch.active_session is not None
    assert orch.active_session.platform == "zoom"

    # Zoom meeting window closes -> auto-stop & remux MP4
    zm_det.snapshot = WeMeetSnapshot(
        state=WeMeetClientState.LOGGED_IN_IDLE, windows=[], lobby_confirmed=True
    )
    orch.poll_once()
    orch.poll_once()
    assert orch.state == RecorderState.IDLE
    recs = db.list_recordings()
    assert len(recs) == 1
    assert recs[0].platform == "zoom"
    assert recs[0].status == "completed"
    assert Path(recs[0].mp4_path).is_file()


def test_google_meet_scheduled_join_and_ended_auto_stop(tmp_path: Path):
    sm = SettingsManager(tmp_path / "s.json")
    sm.save(AppSettings(output_dir=str(tmp_path / "out"), end_grace_seconds=0))
    db = Database(tmp_path / "d.db")

    wm_det = _StubDetector(WeMeetClientState.NOT_RUNNING)
    zm_det = _StubDetector(WeMeetClientState.NOT_RUNNING)
    gm_det = _StubDetector(WeMeetClientState.NOT_RUNNING)
    gm_win = WindowInfo(
        hwnd=6001,
        pid=888,
        title="Meet - abc-defg-hij",
        class_name="Chrome_WidgetWin_1",
        exe_name="msedge.exe",
        left=0,
        top=0,
        right=1280,
        bottom=760,
    )
    gm_ctrl = _StubMeetCtrl(gm_det, gm_win)
    obs = _StubOBS(lambda: _sample_mkv(tmp_path / "gmeet.mkv"))

    orch = RecordingOrchestrator(
        settings_manager=sm,
        db=db,
        detector=wm_det,  # type: ignore[arg-type]
        zoom_detector=zm_det,  # type: ignore[arg-type]
        zoom_ctrl=_StubZoomCtrl(zm_det, gm_win),  # type: ignore[arg-type]
        google_meet_detector=gm_det,  # type: ignore[arg-type]
        google_meet_ctrl=gm_ctrl,  # type: ignore[arg-type]
        obs_ctrl=obs,  # type: ignore[arg-type]
        power_guard=_StubPower(),  # type: ignore[arg-type]
    )

    task = db.create_task(
        title="Google Meet 同步会",
        meeting_code="abc-defg-hij",
        platform="google_meet",
        meeting_url="https://meet.google.com/abc-defg-hij",
        trigger_type="once",
        start_time="2026-12-06 11:00:00",
    )
    orch.execute_meeting_task(task, "scheduled")
    assert orch.state == RecorderState.RECORDING
    assert gm_ctrl.joined_urls == ["https://meet.google.com/abc-defg-hij"]

    # Google Meet DOM reports meeting ended -> auto-stop & remux MP4
    gm_det.snapshot = WeMeetSnapshot(
        state=WeMeetClientState.LOGGED_IN_IDLE,
        windows=[gm_win],
        meeting_ended_dialog=True,
        lobby_confirmed=True,
    )
    orch.poll_once()
    orch.poll_once()
    assert orch.state == RecorderState.IDLE
    recs = db.list_recordings()
    assert len(recs) == 1
    assert recs[0].platform == "google_meet"
    assert recs[0].status == "completed"
    assert Path(recs[0].mp4_path).is_file()
