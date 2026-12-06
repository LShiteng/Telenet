"""Tests for OBSController audio caching/unmuting, 601 recovery, popup filtering, and preview safety."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

from src.core.orchestrator import RecorderState, RecordingOrchestrator
from src.recorder.obs_controller import APP_AUDIO_INPUT_NAME, OBSController
from src.storage.config import AppSettings, SettingsManager
from src.storage.database import Database
from src.wemeet import detector as detector_mod
from src.wemeet.detector import WeMeetClientState, WeMeetDetector, WindowInfo


class FakeReqClient:
    def __init__(self, *, raise_601_on_create: bool = False) -> None:
        self.raise_601_on_create = raise_601_on_create
        self.inputs: dict[str, tuple[str, dict[str, object]]] = {}
        self.create_calls: list[tuple[str, str, dict[str, object]]] = []
        self.set_settings_calls: list[tuple[str, dict[str, object]]] = []
        self.set_program_scene_calls: list[str] = []
        self.mute_calls: list[tuple[str, bool]] = []
        self.volume_calls: list[tuple[str, float | None]] = []

    def get_version(self):
        return SimpleNamespace(obs_version="32.2.2", obs_web_socket_version="5.5.0")

    def get_scene_list(self):
        return SimpleNamespace(scenes=[{"sceneName": "WeMeetScene"}])

    def create_scene(self, scene_name: str):
        return None

    def set_current_program_scene(self, scene_name: str):
        self.set_program_scene_calls.append(scene_name)

    def get_input_list(self):
        return SimpleNamespace(
            inputs=[
                {"inputName": name, "inputKind": kind}
                for name, (kind, _) in self.inputs.items()
            ]
        )

    def create_input(
        self,
        *,
        sceneName: str,
        inputName: str,
        inputKind: str,
        inputSettings: dict[str, object],
        sceneItemEnabled: bool,
    ):
        if self.raise_601_on_create:
            raise RuntimeError(
                "Request CreateInput returned code 601. With message: A source already exists by that input name."
            )
        self.create_calls.append((inputName, inputKind, dict(inputSettings)))
        self.inputs[inputName] = (inputKind, dict(inputSettings))

    def set_input_settings(self, *, name: str, settings: dict[str, object], overlay: bool = True):
        self.set_settings_calls.append((name, dict(settings)))
        kind = self.inputs.get(name, ("unknown", {}))[0]
        self.inputs[name] = (kind, dict(settings))

    def remove_input(self, input_name: str):
        self.inputs.pop(input_name, None)

    def get_scene_item_id(self, *, scene_name: str, source_name: str):
        return SimpleNamespace(scene_item_id=1)

    def set_scene_item_transform(self, **_kwargs):
        return None

    def set_input_mute(self, *, name: str, muted: bool):
        self.mute_calls.append((name, muted))

    def set_input_volume(self, *, name: str, vol_mul: float | None = None, vol_db: float | None = None):
        self.volume_calls.append((name, vol_mul))


def _win(hwnd: int, title: str, w: int = 1280, h: int = 720, exe: str = "wemeetapp.exe") -> WindowInfo:
    return WindowInfo(
        hwnd=hwnd,
        pid=1234,
        title=title,
        class_name="Qt680QWindowIcon",
        exe_name=exe,
        left=0,
        top=0,
        right=w,
        bottom=h,
    )


def test_bind_caches_audio_and_unmutes_desktop_default():
    settings = AppSettings(audio_capture_mode="desktop_default")
    ctrl = OBSController(settings)
    fake_client = FakeReqClient()
    ctrl._client = fake_client  # type: ignore[assignment]

    win = _win(101, "腾讯会议 - 123 456 789")
    for _ in range(5):
        ctrl.bind_wemeet_sources(win)

    audio_creates = [c for c in fake_client.create_calls if c[0] == APP_AUDIO_INPUT_NAME]
    audio_updates = [c for c in fake_client.set_settings_calls if c[0] == APP_AUDIO_INPUT_NAME]
    assert len(audio_creates) == 1
    assert audio_creates[0][1] == "wasapi_output_capture"
    assert audio_creates[0][2] == {"device_id": "default"}
    assert len(audio_updates) == 0
    assert fake_client.mute_calls == [(APP_AUDIO_INPUT_NAME, False)]
    assert fake_client.volume_calls == [(APP_AUDIO_INPUT_NAME, 1.0)]
    assert len(fake_client.set_program_scene_calls) == 1


def test_bind_app_isolated_does_not_reset_audio_on_title_change():
    settings = AppSettings(audio_capture_mode="app_isolated")
    ctrl = OBSController(settings)
    fake_client = FakeReqClient()
    ctrl._client = fake_client  # type: ignore[assignment]

    win1 = _win(101, "产品周会 - 123 456 789")
    win2 = _win(102, "共享屏幕 - 产品周会")
    ctrl.bind_wemeet_sources(win1)
    ctrl.bind_wemeet_sources(win2)

    audio_creates = [c for c in fake_client.create_calls if c[0] == APP_AUDIO_INPUT_NAME]
    audio_updates = [c for c in fake_client.set_settings_calls if c[0] == APP_AUDIO_INPUT_NAME]
    video_updates = [c for c in fake_client.set_settings_calls if c[0] == "WeMeet_Video"]
    assert len(audio_creates) == 1
    assert audio_creates[0][1] == "wasapi_process_output_capture"
    assert len(audio_updates) == 0
    assert len(video_updates) == 1


def test_upsert_input_recovers_from_code_601():
    settings = AppSettings(audio_capture_mode="desktop_default")
    ctrl = OBSController(settings)
    fake_client = FakeReqClient(raise_601_on_create=True)
    fake_client.inputs[APP_AUDIO_INPUT_NAME] = ("wasapi_output_capture", {"device_id": "old"})

    existing: dict[str, str] = {}  # Intentionally stale cache triggers create_input -> 601
    ctrl._upsert_input(
        fake_client,  # type: ignore[arg-type]
        scene_name="WeMeetScene",
        input_name=APP_AUDIO_INPUT_NAME,
        input_kind="wasapi_output_capture",
        settings_dict={"device_id": "default"},
        existing_inputs=existing,
    )

    assert existing[APP_AUDIO_INPUT_NAME] == "wasapi_output_capture"
    assert fake_client.set_settings_calls[-1] == (APP_AUDIO_INPUT_NAME, {"device_id": "default"})


def test_detector_ignores_yuanbao_notes_popup(monkeypatch):
    lobby_win = _win(201, "腾讯会议", w=900, h=600)
    notes_win = _win(202, "元宝纪要", w=1050, h=700)

    monkeypatch.setattr(detector_mod, "find_wemeet_pids", lambda: {1234: "wemeetapp.exe"})
    monkeypatch.setattr(
        detector_mod,
        "enumerate_windows_for_pids",
        lambda _pids: [lobby_win, notes_win],
    )

    snap = WeMeetDetector(enable_uia=False).inspect()
    assert snap.state == WeMeetClientState.LOGGED_IN_IDLE
    assert snap.meeting_window is None


def test_preview_while_recording_skips_rebind(tmp_path: Path):
    sm = SettingsManager(tmp_path / "settings.json")
    sm.save(AppSettings(output_dir=str(tmp_path / "out"), end_grace_seconds=0))
    db = Database(tmp_path / "app.db")

    class SpyOBS:
        def __init__(self) -> None:
            self.bind_count = 0
            self.preview_count = 0

        def bind_wemeet_sources(self, _window):
            self.bind_count += 1

        def start_recording(self, _output_dir=None):
            pass

        def stop_recording(self):
            ffmpeg = shutil.which("ffmpeg")
            assert ffmpeg
            p = tmp_path / "raw.mkv"
            subprocess.run(
                [ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=black:s=160x90:d=1", "-c:v", "libx264", str(p)],
                capture_output=True,
                check=True,
            )
            return p

        def capture_preview_png(self, width: int = 1280, height: int = 720) -> bytes:
            self.preview_count += 1
            return b"PNG_BYTES"

        def disconnect(self):
            pass

        def update_settings(self, _s):
            pass

    class StubDetector:
        def inspect(self):
            raise AssertionError("Preview while recording should not re-inspect or rebind")

    obs = SpyOBS()
    orch = RecordingOrchestrator(
        settings_manager=sm,
        db=db,
        detector=StubDetector(),  # type: ignore[arg-type]
        obs_ctrl=obs,  # type: ignore[arg-type]
    )
    orch._begin_recording_session(
        window=_win(301, "真实会议室"),
        title="真实会议室",
        meeting_code="123456789",
        trigger_source="manual",
        task=None,
        max_duration_seconds=None,
        auto_leave_on_end=False,
    )
    assert orch.state == RecorderState.RECORDING
    assert obs.bind_count == 1

    png, desc = orch.capture_live_preview_frame(target_mode="auto")
    assert png == b"PNG_BYTES"
    assert "真实会议室" in desc
    assert obs.bind_count == 1
    assert obs.preview_count == 1
