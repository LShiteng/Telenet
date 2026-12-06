"""OBS Studio WebSocket v5 controller for isolated Tencent Meeting capture."""

from __future__ import annotations

import base64
import logging
import math
import socket
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

import obsws_python as obs
from obsws_python.subs import Subs

from src.core.bootstrap import is_portable_obs_path
from src.recorder.obs_provisioner import OBSProvisioner
from src.storage.config import AppSettings
from src.wemeet.detector import WindowInfo

logger = logging.getLogger(__name__)

VIDEO_INPUT_NAME = "WeMeet_Video"
APP_AUDIO_INPUT_NAME = "WeMeet_AppAudio"
MIC_INPUT_NAME = "WeMeet_Mic"


class OBSController:
    """Controls local OBS Studio instance via obs-websocket v5."""

    def __init__(
        self,
        settings: AppSettings,
        provisioner: OBSProvisioner | None = None,
    ) -> None:
        self.settings = settings
        self.provisioner = provisioner or OBSProvisioner(obs_exe=settings.obs_exe)
        self._client: obs.ReqClient | None = None
        self._event_client: obs.EventClient | None = None
        self._obs_proc: subprocess.Popen | None = None
        self._ws_lock = threading.RLock()
        self._event_lock = threading.RLock()
        self._last_meter_emit: float = 0.0
        self._active_scene_name: str = ""
        self._last_video_selector: str = ""
        self._last_video_kind: str = ""
        self._last_audio_key: str = ""
        self._last_audio_kind: str = ""
        self._last_mic_enabled: bool | None = None

    def _reset_source_caches(self) -> None:
        self._active_scene_name = ""
        self._last_video_selector = ""
        self._last_video_kind = ""
        self._last_audio_key = ""
        self._last_audio_kind = ""
        self._last_mic_enabled = None

    def update_settings(self, settings: AppSettings) -> None:
        with self._ws_lock:
            self.settings = settings
            self.provisioner = OBSProvisioner(obs_exe=settings.obs_exe)
            self._reset_source_caches()

    def is_connected(self) -> bool:
        with self._ws_lock:
            if self._client is None:
                return False
            try:
                self._client.get_version()
                return True
            except Exception:
                self._client = None
                self._reset_source_caches()
                return False

    def disconnect(self) -> None:
        self.stop_audio_meter()
        with self._ws_lock:
            if self._client is not None:
                try:
                    self._client.disconnect()
                except Exception:
                    pass
                self._client = None
            self._reset_source_caches()

    def _is_ws_port_open(self, timeout: float = 0.2) -> bool:
        try:
            with socket.create_connection(
                (self.settings.obs_ws_host, int(self.settings.obs_ws_port)),
                timeout=timeout,
            ):
                return True
        except OSError:
            return False

    def connect(self, timeout: float = 4.0) -> obs.ReqClient:
        with self._ws_lock:
            if self.is_connected() and self._client is not None:
                return self._client
            if not self._is_ws_port_open(timeout=min(0.3, timeout)):
                raise ConnectionRefusedError(
                    f"OBS WebSocket 端口 {self.settings.obs_ws_port} 未监听"
                )
            password = self.settings.ensure_obs_password()
            client = obs.ReqClient(
                host=self.settings.obs_ws_host,
                port=self.settings.obs_ws_port,
                password=password,
                timeout=timeout,
            )
            self._client = client
            return client

    def ensure_ready(self, launch_timeout: float = 25.0) -> obs.ReqClient:
        """Connect to managed OBS WebSocket, provisioning and launching OBS if needed."""
        with self._ws_lock:
            try:
                return self.connect(timeout=2.0)
            except Exception:
                pass

            obs_exe = Path(self.settings.obs_exe)
            if not obs_exe.is_file():
                raise FileNotFoundError(f"未找到 OBS Studio 可执行文件: {self.settings.obs_exe}")

            if not self.provisioner.is_websocket_enabled():
                logger.info("Provisioning isolated OBS profile & enabling obs-websocket...")
                self.provisioner.provision(self.settings)

            password = self.settings.ensure_obs_password()
            cmd = [str(obs_exe)]
            if is_portable_obs_path(str(obs_exe)):
                cmd.append("--portable")
            cmd.extend(
                [
                    "--multi",
                    "--minimize-to-tray",
                    "--disable-updater",
                    "--profile",
                    self.settings.obs_profile_name,
                    "--collection",
                    self.settings.obs_collection_name,
                    "--scene",
                    self.settings.obs_scene_name,
                    "--websocket_port",
                    str(self.settings.obs_ws_port),
                    "--websocket_password",
                    password,
                ]
            )
            logger.info("Launching OBS Studio on dedicated WS port %s", self.settings.obs_ws_port)
            self._obs_proc = subprocess.Popen(cmd, cwd=str(obs_exe.parent))

            deadline = time.monotonic() + launch_timeout
            last_err: Exception | None = None
            while time.monotonic() < deadline:
                time.sleep(1.0)
                try:
                    client = self.connect(timeout=2.0)
                    ver = client.get_version()
                    logger.info(
                        "Connected to OBS %s (obs-websocket %s)",
                        getattr(ver, "obs_version", "?"),
                        getattr(ver, "obs_web_socket_version", "?"),
                    )
                    return client
                except Exception as exc:
                    last_err = exc
            raise RuntimeError(
                f"启动 OBS 后无法连接 WebSocket (端口 {self.settings.obs_ws_port}): {last_err}"
            )

    def _ensure_scene(self, client: obs.ReqClient) -> str:
        scene_name = self.settings.obs_scene_name
        if self._active_scene_name == scene_name:
            return scene_name
        scene_list = client.get_scene_list()
        existing = {s.get("sceneName") for s in (getattr(scene_list, "scenes", []) or [])}
        if scene_name not in existing:
            client.create_scene(scene_name)
        client.set_current_program_scene(scene_name)
        self._active_scene_name = scene_name
        return scene_name

    def _list_inputs(self, client: obs.ReqClient) -> dict[str, str]:
        resp = client.get_input_list()
        inputs = getattr(resp, "inputs", []) or []
        return {
            str(item.get("inputName")): str(item.get("inputKind"))
            for item in inputs
            if item.get("inputName")
        }

    def _upsert_input(
        self,
        client: obs.ReqClient,
        *,
        scene_name: str,
        input_name: str,
        input_kind: str,
        settings_dict: dict[str, object],
        existing_inputs: dict[str, str],
    ) -> None:
        if input_name in existing_inputs and existing_inputs[input_name] != input_kind:
            try:
                client.remove_input(input_name)
                existing_inputs.pop(input_name, None)
            except Exception as exc:
                logger.debug("Failed removing mismatched input %s: %s", input_name, exc)

        if input_name not in existing_inputs:
            try:
                client.create_input(
                    sceneName=scene_name,
                    inputName=input_name,
                    inputKind=input_kind,
                    inputSettings=settings_dict,
                    sceneItemEnabled=True,
                )
                existing_inputs[input_name] = input_kind
            except Exception as exc:
                err_text = str(exc)
                if "601" in err_text or "already exists" in err_text.lower():
                    logger.debug(
                        "Input %s already exists (601); falling back to set_input_settings",
                        input_name,
                    )
                    client.set_input_settings(
                        name=input_name,
                        settings=settings_dict,
                        overlay=True,
                    )
                    existing_inputs[input_name] = input_kind
                else:
                    raise
        else:
            client.set_input_settings(
                name=input_name,
                settings=settings_dict,
                overlay=True,
            )

    def _ensure_audio_unmuted(self, client: obs.ReqClient, input_name: str) -> None:
        """Guarantee audio source is unmuted at 100% volume."""
        try:
            client.set_input_mute(name=input_name, muted=False)
            client.set_input_volume(name=input_name, vol_mul=1.0)
        except Exception as exc:
            logger.debug("Could not ensure audio unmuted for %s: %s", input_name, exc)

    def bind_wemeet_sources(self, window: WindowInfo | None) -> None:
        """Bind OBS video & application-audio capture to the target meeting window."""
        with self._ws_lock:
            client = self.ensure_ready()
            scene_name = self._ensure_scene(client)
            existing_inputs = self._list_inputs(client)

            use_monitor = self.settings.capture_mode == "monitor" or window is None
            if use_monitor:
                video_kind = "monitor_capture"
                video_settings: dict[str, object] = {
                    "method": 2,  # WGC display capture
                    "capture_cursor": True,
                }
                selector_key = "monitor_capture"
            else:
                video_kind = "window_capture"
                method_int = 1 if self.settings.capture_mode == "bitblt" else 2
                selector = window.obs_window_selector()
                video_settings = {
                    "window": selector,
                    "method": method_int,
                    "priority": 1,
                    "cursor": True,
                    "client_area": True,
                }
                selector_key = f"{video_kind}:{method_int}:{selector}"

            if (
                selector_key != self._last_video_selector
                or video_kind != self._last_video_kind
                or VIDEO_INPUT_NAME not in existing_inputs
            ):
                self._upsert_input(
                    client,
                    scene_name=scene_name,
                    input_name=VIDEO_INPUT_NAME,
                    input_kind=video_kind,
                    settings_dict=video_settings,
                    existing_inputs=existing_inputs,
                )
                self._fit_video_to_canvas(client, scene_name, VIDEO_INPUT_NAME)
                self._last_video_selector = selector_key
                self._last_video_kind = video_kind

            # Audio capture:
            # - Silent record mode: capture from dedicated virtual/silent playback device (e.g. VB-Cable)
            #   so user hears nothing on headphones while MP4 records full-volume meeting audio.
            # - App isolated mode: capture ONLY target meeting app process audio.
            # - Desktop default mode (default): capture system default playback audio (100% reliable across multi-process apps).
            if (
                self.settings.silent_record_mode
                or self.settings.audio_capture_mode == "silent_device"
            ) and self.settings.silent_audio_device_id:
                audio_kind = "wasapi_output_capture"
                audio_settings: dict[str, object] = {
                    "device_id": self.settings.silent_audio_device_id,
                }
                audio_key = f"silent:{self.settings.silent_audio_device_id}"
            elif self.settings.audio_capture_mode == "app_isolated" and window is not None:
                audio_kind = "wasapi_process_output_capture"
                audio_settings = {
                    "window": window.obs_window_selector(),
                    "priority": 2,  # Match executable name (wemeetapp.exe / Zoom.exe / chrome.exe)
                }
                audio_key = f"app_isolated:{window.exe_name.lower()}"
            else:
                audio_kind = "wasapi_output_capture"
                audio_settings = {"device_id": "default"}
                audio_key = "desktop_default:default"

            if (
                audio_key != self._last_audio_key
                or audio_kind != self._last_audio_kind
                or APP_AUDIO_INPUT_NAME not in existing_inputs
            ):
                self._upsert_input(
                    client,
                    scene_name=scene_name,
                    input_name=APP_AUDIO_INPUT_NAME,
                    input_kind=audio_kind,
                    settings_dict=audio_settings,
                    existing_inputs=existing_inputs,
                )
                self._ensure_audio_unmuted(client, APP_AUDIO_INPUT_NAME)
                self._last_audio_key = audio_key
                self._last_audio_kind = audio_kind

            # Optional microphone input
            mic_enabled = bool(self.settings.record_microphone)
            if mic_enabled != self._last_mic_enabled or (
                mic_enabled and MIC_INPUT_NAME not in existing_inputs
            ):
                if mic_enabled:
                    self._upsert_input(
                        client,
                        scene_name=scene_name,
                        input_name=MIC_INPUT_NAME,
                        input_kind="wasapi_input_capture",
                        settings_dict={"device_id": "default"},
                        existing_inputs=existing_inputs,
                    )
                    self._ensure_audio_unmuted(client, MIC_INPUT_NAME)
                elif MIC_INPUT_NAME in existing_inputs:
                    try:
                        client.remove_input(MIC_INPUT_NAME)
                    except Exception:
                        pass
                self._last_mic_enabled = mic_enabled

    def _fit_video_to_canvas(
        self, client: obs.ReqClient, scene_name: str, source_name: str
    ) -> None:
        try:
            item_resp = client.get_scene_item_id(
                scene_name=scene_name, source_name=source_name
            )
            item_id = int(getattr(item_resp, "scene_item_id"))
            client.set_scene_item_transform(
                scene_name=scene_name,
                item_id=item_id,
                transform={
                    "positionX": 0.0,
                    "positionY": 0.0,
                    "boundsType": "OBS_BOUNDS_SCALE_INNER",
                    "boundsAlignment": 0,
                    "boundsWidth": float(self.settings.video_width),
                    "boundsHeight": float(self.settings.video_height),
                },
            )
        except Exception as exc:
            logger.debug("Could not apply canvas fit transform: %s", exc)

    def start_recording(self, output_dir: Path | None = None) -> None:
        with self._ws_lock:
            client = self.ensure_ready()
            target_dir = output_dir or self.settings.ensure_output_dir()
            target_dir.mkdir(parents=True, exist_ok=True)
            client.set_record_directory(recordDirectory=str(target_dir))

            status = client.get_record_status()
            if getattr(status, "output_active", False):
                logger.warning("OBS is already recording; continuing active session.")
                return
            client.start_record()
            logger.info("OBS recording started -> %s", target_dir)

    def stop_recording(self) -> Path | None:
        with self._ws_lock:
            client = self.connect()
            status = client.get_record_status()
            if not getattr(status, "output_active", False):
                return None
            resp = client.stop_record()
            out_path = getattr(resp, "output_path", "") or ""
            logger.info("OBS recording stopped -> %s", out_path)
            return Path(out_path) if out_path else None

    def get_record_status(self) -> tuple[bool, float]:
        """Return (is_recording, duration_seconds)."""
        with self._ws_lock:
            try:
                client = self.connect(timeout=2.0)
                st = client.get_record_status()
                active = bool(getattr(st, "output_active", False))
                dur_ms = float(getattr(st, "output_duration", 0) or 0)
                return active, dur_ms / 1000.0
            except Exception:
                return False, 0.0

    def list_audio_output_devices(self) -> list[tuple[str, str]]:
        """Return list of (device_name, device_id) from OBS WASAPI output capture."""
        with self._ws_lock:
            try:
                client = self.ensure_ready()
                scene_name = self._ensure_scene(client)
                existing = self._list_inputs(client)
                probe_name = "_WeMeet_AudioProbe"
                created = False
                if probe_name not in existing:
                    client.create_input(
                        sceneName=scene_name,
                        inputName=probe_name,
                        inputKind="wasapi_output_capture",
                        inputSettings={},
                        sceneItemEnabled=False,
                    )
                    created = True
                try:
                    resp = client.get_input_properties_list_property_items(
                        input_name=probe_name, prop_name="device_id"
                    )
                    items = getattr(resp, "property_items", []) or []
                    result: list[tuple[str, str]] = []
                    for it in items:
                        val = str(it.get("itemValue", "") or "")
                        lbl = str(it.get("itemName", "") or val)
                        if val and val != "default":
                            result.append((lbl, val))
                    result.sort(
                        key=lambda x: (
                            0 if any(k in x[0].lower() for k in ("cable", "virtual", "vb-audio")) else 1,
                            x[0].lower(),
                        )
                    )
                    return result
                finally:
                    if created:
                        try:
                            client.remove_input(probe_name)
                        except Exception:
                            pass
            except Exception as exc:
                logger.debug("Could not enumerate OBS WASAPI output devices: %s", exc)
                return []

    def capture_preview_png(self, width: int = 960, height: int = 540) -> bytes:
        """Capture a PNG preview snapshot of the active OBS scene."""
        with self._ws_lock:
            client = self.ensure_ready()
            scene_name = self._ensure_scene(client)
            resp = client.get_source_screenshot(
                name=scene_name,
                img_format="png",
                width=width,
                height=height,
                quality=80,
            )
            data_uri = str(getattr(resp, "image_data", "") or "")
            if "," in data_uri:
                data_uri = data_uri.split(",", 1)[1]
            return base64.b64decode(data_uri)

    def start_audio_meter(self, on_level: Callable[[float], None]) -> bool:
        """Subscribe asynchronously to OBS InputVolumeMeters to stream live audio levels."""
        self.stop_audio_meter()
        host = self.settings.obs_ws_host
        port = int(self.settings.obs_ws_port)
        password = self.settings.ensure_obs_password()

        def _connect_worker() -> None:
            try:
                ev = obs.EventClient(
                    host=host,
                    port=port,
                    password=password,
                    subs=Subs.INPUTVOLUMEMETERS,
                    timeout=3.0,
                )

                def on_input_volume_meters(data) -> None:
                    now = time.monotonic()
                    if (now - self._last_meter_emit) < 0.08:
                        return
                    self._last_meter_emit = now
                    inputs = getattr(data, "inputs", None) or []
                    peak = 0.0
                    for item in inputs:
                        if isinstance(item, dict):
                            name = str(item.get("inputName", "") or item.get("input_name", ""))
                            levels = item.get("inputLevelsMul") or item.get("input_levels_mul") or []
                        else:
                            name = str(getattr(item, "input_name", "") or getattr(item, "inputName", ""))
                            levels = getattr(item, "input_levels_mul", None) or getattr(item, "inputLevelsMul", None) or []
                        if name not in (APP_AUDIO_INPUT_NAME, MIC_INPUT_NAME):
                            continue
                        for ch in levels:
                            if isinstance(ch, (list, tuple)) and len(ch) >= 2:
                                try:
                                    peak = max(peak, float(ch[1]))
                                except (TypeError, ValueError):
                                    pass
                    db = 20.0 * math.log10(max(peak, 1e-4))
                    norm = max(0.0, min(1.0, (db + 60.0) / 60.0))
                    try:
                        on_level(norm)
                    except Exception:
                        pass

                ev.callback.register(on_input_volume_meters)
                with self._event_lock:
                    if self._event_client is not None:
                        try:
                            self._event_client.disconnect()
                        except Exception:
                            pass
                    self._event_client = ev
            except Exception as exc:
                logger.debug("OBS audio meter subscription skipped: %s", exc)

        threading.Thread(
            target=_connect_worker, name="OBSAudioMeterWorker", daemon=True
        ).start()
        return True

    def stop_audio_meter(self) -> None:
        with self._event_lock:
            if self._event_client is not None:
                try:
                    self._event_client.disconnect()
                except Exception:
                    pass
                self._event_client = None

    def run_diagnostics(self) -> dict[str, tuple[bool, str]]:
        """Run non-destructive environment diagnostics."""
        results: dict[str, tuple[bool, str]] = {}

        wm_ok = bool(self.settings.wemeet_exe and Path(self.settings.wemeet_exe).is_file())
        results["腾讯会议客户端"] = (
            wm_ok,
            self.settings.wemeet_exe if wm_ok else "未找到 wemeetapp.exe，请在设置中指定路径",
        )

        obs_ok = bool(self.settings.obs_exe and Path(self.settings.obs_exe).is_file())
        results["OBS Studio"] = (
            obs_ok,
            self.settings.obs_exe if obs_ok else "未找到 obs64.exe",
        )

        ws_enabled = self.provisioner.is_websocket_enabled()
        results["OBS WebSocket 配置"] = (
            ws_enabled,
            f"已启用（独立控制端口 {self.settings.obs_ws_port}）"
            if ws_enabled
            else "尚未启用，请点击“一键初始化 OBS 环境”",
        )

        ff_ok = bool(self.settings.ffmpeg_exe and Path(self.settings.ffmpeg_exe).is_file())
        results["FFmpeg 转封装"] = (
            ff_ok,
            self.settings.ffmpeg_exe if ff_ok else "未找到 ffmpeg.exe",
        )

        out_dir = Path(self.settings.output_dir)
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            out_ok = out_dir.is_dir()
            out_msg = str(out_dir)
        except OSError as exc:
            out_ok = False
            out_msg = str(exc)
        results["本地保存目录"] = (out_ok, out_msg)

        # Check live WebSocket connectivity without force-launching
        try:
            cl = self.connect(timeout=1.5)
            ver = cl.get_version()
            results["OBS 实时连接"] = (
                True,
                f"已连接 OBS {getattr(ver, 'obs_version', '')} (端口 {self.settings.obs_ws_port})",
            )
        except Exception:
            results["OBS 实时连接"] = (
                False,
                "OBS 未启动或未连接（开录/试录时会自动拉起）",
            )

        return results
