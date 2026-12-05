"""Tests for RecordingOrchestrator dual-mode state machine (mocked WeMeet & OBS)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from src.core.orchestrator import RecorderState, RecordingOrchestrator
from src.storage.config import AppSettings, SettingsManager
from src.storage.database import Database
from src.wemeet.detector import WeMeetClientState, WeMeetSnapshot, WindowInfo


def _make_sample_mkv(path: Path) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg, "ffmpeg is required"
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=green:s=320x180:d=1:r=10",
            "-c:v",
            "libx264",
            str(path),
        ],
        capture_output=True,
        check=True,
    )
    return path


class FakeDetector:
    def __init__(self) -> None:
        self.snapshot = WeMeetSnapshot(state=WeMeetClientState.LOGGED_IN_IDLE)

    def inspect(self) -> WeMeetSnapshot:
        return self.snapshot


class FakeWeMeetController:
    def __init__(self, detector: FakeDetector, meeting_win: WindowInfo) -> None:
        self.detector = detector
        self.meeting_win = meeting_win
        self.joined_codes: list[str] = []
        self.left_count = 0

    def ensure_logged_in(self, account, **_kwargs) -> WeMeetSnapshot:
        return WeMeetSnapshot(state=WeMeetClientState.LOGGED_IN_IDLE)

    def join_meeting(self, *, meeting_code: str, **_kwargs) -> WeMeetSnapshot:
        self.joined_codes.append(meeting_code)
        self.detector.snapshot = WeMeetSnapshot(
            state=WeMeetClientState.IN_MEETING,
            meeting_window=self.meeting_win,
            meeting_code=meeting_code,
        )
        return self.detector.snapshot

    def leave_meeting(self) -> bool:
        self.left_count += 1
        self.detector.snapshot = WeMeetSnapshot(state=WeMeetClientState.LOGGED_IN_IDLE)
        return True

    def dismiss_recording_notice_popup(self, _windows) -> bool:
        return False


class FakeOBSController:
    def __init__(self, raw_mkv_factory) -> None:
        self.raw_mkv_factory = raw_mkv_factory
        self.bound_windows: list[WindowInfo | None] = []
        self.recording = False

    def bind_wemeet_sources(self, window: WindowInfo | None) -> None:
        self.bound_windows.append(window)

    def start_recording(self, _output_dir: Path | None = None) -> None:
        self.recording = True

    def stop_recording(self) -> Path | None:
        self.recording = False
        return self.raw_mkv_factory()

    def disconnect(self) -> None:
        pass

    def update_settings(self, _settings) -> None:
        pass


class FakePowerGuard:
    def __init__(self) -> None:
        self.acquired = 0
        self.released = 0

    def acquire(self) -> None:
        self.acquired += 1

    def release(self) -> None:
        self.released += 1


def _win(hwnd: int, title: str) -> WindowInfo:
    return WindowInfo(
        hwnd=hwnd,
        pid=1234,
        title=title,
        class_name="Qt5152QWindowIcon",
        exe_name="wemeetapp.exe",
        left=0,
        top=0,
        right=1280,
        bottom=720,
    )


def test_auto_watch_manual_join_rebind_and_stop(tmp_path: Path):
    sm = SettingsManager(tmp_path / "settings.json")
    settings = AppSettings(
        output_dir=str(tmp_path / "out"),
        auto_watch_enabled=True,
        end_grace_seconds=0,
    )
    sm.save(settings)
    db = Database(tmp_path / "app.db")

    detector = FakeDetector()
    win1 = _win(1001, "产品周会 - 123 456 789")
    win2 = _win(1002, "共享屏幕 - 产品周会")
    obs = FakeOBSController(lambda: _make_sample_mkv(tmp_path / "raw_watch.mkv"))
    power = FakePowerGuard()
    wemeet = FakeWeMeetController(detector, win1)

    orch = RecordingOrchestrator(
        settings_manager=sm,
        db=db,
        detector=detector,  # type: ignore[arg-type]
        wemeet_ctrl=wemeet,  # type: ignore[arg-type]
        obs_ctrl=obs,  # type: ignore[arg-type]
        power_guard=power,  # type: ignore[arg-type]
    )

    # Idle tick
    orch.poll_once()
    assert orch.state == RecorderState.IDLE

    # User manually joins meeting -> needs 2 consecutive ticks to confirm
    detector.snapshot = WeMeetSnapshot(
        state=WeMeetClientState.IN_MEETING,
        meeting_window=win1,
        meeting_code="123456789",
    )
    orch.poll_once()
    assert orch.state == RecorderState.IDLE
    orch.poll_once()
    assert orch.state == RecorderState.RECORDING
    assert len(obs.bound_windows) == 1
    assert power.acquired == 1

    # Window changes during screen sharing -> OBS rebinds dynamically
    detector.snapshot = WeMeetSnapshot(
        state=WeMeetClientState.IN_MEETING,
        meeting_window=win2,
        meeting_code="123456789",
    )
    orch.poll_once()
    assert len(obs.bound_windows) == 2
    assert obs.bound_windows[-1].hwnd == 1002

    # Meeting ends -> grace period triggers finalize & remux
    detector.snapshot = WeMeetSnapshot(state=WeMeetClientState.LOGGED_IN_IDLE)
    orch.poll_once()  # marks not_in_meeting_since
    orch.poll_once()  # grace=0 triggers stop & remux
    assert orch.state == RecorderState.IDLE
    assert power.released == 1

    recs = db.list_recordings()
    assert len(recs) == 1
    assert recs[0].status == "completed"
    assert recs[0].trigger_source == "auto_watch"
    assert Path(recs[0].mp4_path).is_file()


def test_scheduled_task_join_record_and_manual_stop_leave(tmp_path: Path):
    sm = SettingsManager(tmp_path / "settings.json")
    settings = AppSettings(output_dir=str(tmp_path / "out"), end_grace_seconds=0)
    sm.save(settings)
    db = Database(tmp_path / "app.db")

    detector = FakeDetector()
    win1 = _win(2001, "定时架构会议")
    wemeet = FakeWeMeetController(detector, win1)
    obs = FakeOBSController(lambda: _make_sample_mkv(tmp_path / "raw_sched.mkv"))
    power = FakePowerGuard()

    orch = RecordingOrchestrator(
        settings_manager=sm,
        db=db,
        detector=detector,  # type: ignore[arg-type]
        wemeet_ctrl=wemeet,  # type: ignore[arg-type]
        obs_ctrl=obs,  # type: ignore[arg-type]
        power_guard=power,  # type: ignore[arg-type]
    )

    task = db.create_task(
        title="定时架构会议",
        meeting_code="987654321",
        meeting_password="1234",
        trigger_type="once",
        start_time="2026-12-06 09:00:00",
        max_duration_minutes=60,
    )
    orch.execute_meeting_task(task, "scheduled")
    assert orch.state == RecorderState.RECORDING
    assert wemeet.joined_codes == ["987654321"]

    # Manual stop with leave_meeting=True
    orch.stop_current_recording(leave_meeting=True)
    orch.poll_once()

    assert orch.state == RecorderState.IDLE
    assert wemeet.left_count == 1
    assert db.get_task(task.id).status == "completed"
    recs = db.list_recordings()
    assert len(recs) == 1
    assert recs[0].status == "completed"
    assert Path(recs[0].mp4_path).is_file()


def test_meeting_ended_dialog_and_manual_mode_auto_stop(tmp_path: Path):
    sm = SettingsManager(tmp_path / "settings.json")
    settings = AppSettings(output_dir=str(tmp_path / "out"), end_grace_seconds=0)
    sm.save(settings)
    db = Database(tmp_path / "app.db")

    detector = FakeDetector()
    win1 = _win(3001, "手动会议 - 555 666 777")
    detector.snapshot = WeMeetSnapshot(
        state=WeMeetClientState.IN_MEETING,
        windows=[win1],
        meeting_window=win1,
        meeting_code="555666777",
    )
    wemeet = FakeWeMeetController(detector, win1)
    obs = FakeOBSController(lambda: _make_sample_mkv(tmp_path / "raw_manual.mkv"))
    power = FakePowerGuard()

    orch = RecordingOrchestrator(
        settings_manager=sm,
        db=db,
        detector=detector,  # type: ignore[arg-type]
        wemeet_ctrl=wemeet,  # type: ignore[arg-type]
        obs_ctrl=obs,  # type: ignore[arg-type]
        power_guard=power,  # type: ignore[arg-type]
    )

    orch._manual_record_worker()
    assert orch.state == RecorderState.RECORDING

    # Meeting ends (window closes -> back to lobby) -> manual recording must ALSO auto-stop!
    detector.snapshot = WeMeetSnapshot(
        state=WeMeetClientState.LOGGED_IN_IDLE,
        windows=[],
        lobby_confirmed=True,
    )
    orch.poll_once()
    orch.poll_once()
    assert orch.state == RecorderState.IDLE
    recs = db.list_recordings()
    assert len(recs) == 1
    assert recs[0].status == "completed"
    assert Path(recs[0].mp4_path).is_file()


def test_meeting_ended_dialog_triggers_auto_stop(tmp_path: Path):
    sm = SettingsManager(tmp_path / "settings.json")
    settings = AppSettings(output_dir=str(tmp_path / "out"), end_grace_seconds=0)
    sm.save(settings)
    db = Database(tmp_path / "app.db")

    detector = FakeDetector()
    win1 = _win(4001, "主持人结束会议测试")
    wemeet = FakeWeMeetController(detector, win1)
    obs = FakeOBSController(lambda: _make_sample_mkv(tmp_path / "raw_ended.mkv"))
    power = FakePowerGuard()

    orch = RecordingOrchestrator(
        settings_manager=sm,
        db=db,
        detector=detector,  # type: ignore[arg-type]
        wemeet_ctrl=wemeet,  # type: ignore[arg-type]
        obs_ctrl=obs,  # type: ignore[arg-type]
        power_guard=power,  # type: ignore[arg-type]
    )

    task = db.create_task(
        title="主持人结束测试",
        meeting_code="111222333",
        trigger_type="once",
        start_time="2026-12-06 10:00:00",
    )
    orch.execute_meeting_task(task, "scheduled")
    assert orch.state == RecorderState.RECORDING

    # Host ends meeting -> dialog appears while window still open
    detector.snapshot = WeMeetSnapshot(
        state=WeMeetClientState.IN_MEETING,
        windows=[win1],
        meeting_window=win1,
        meeting_ended_dialog=True,
    )
    orch.poll_once()
    orch.poll_once()
    assert orch.state == RecorderState.IDLE
    recs = db.list_recordings()
    assert len(recs) == 1
    assert recs[0].status == "completed"
