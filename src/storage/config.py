"""Application settings with auto-detection for WeMeet, OBS, and FFmpeg."""

from __future__ import annotations

import json
import os
import shutil
import sys
import winreg
from dataclasses import asdict, dataclass, field
from pathlib import Path

from src.storage.secrets import decrypt_secret, encrypt_secret, generate_token

if getattr(sys, "frozen", False):
    PROJECT_ROOT = Path(sys.executable).resolve().parent
else:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
LOGS_DIR = PROJECT_ROOT / "logs"
DEFAULT_SETTINGS_PATH = DATA_DIR / "settings.json"
DEFAULT_DB_PATH = DATA_DIR / "wemeet_recorder.db"


def detect_wemeet_exe() -> str:
    """Locate local Tencent Meeting executable via registry or common paths."""
    try:
        with winreg.OpenKey(
            winreg.HKEY_CLASSES_ROOT, r"wemeet\shell\open\command"
        ) as key:
            cmd, _ = winreg.QueryValueEx(key, "")
            if cmd:
                exe = cmd.split('"')[1] if '"' in cmd else cmd.split()[0]
                if Path(exe).is_file():
                    return exe
    except OSError:
        pass

    candidates = [
        r"D:\PC\腾讯会议\WeMeet\wemeetapp.exe",
        r"C:\Program Files (x86)\Tencent\WeMeet\wemeetapp.exe",
        r"C:\Program Files\Tencent\WeMeet\wemeetapp.exe",
    ]
    for path in candidates:
        if Path(path).is_file():
            return path
    return ""


def detect_obs_exe() -> str:
    """Locate local or portable OBS Studio 64-bit executable."""
    candidates = [
        str(PROJECT_ROOT / "runtime" / "obs-studio" / "bin" / "64bit" / "obs64.exe"),
        r"D:\PC\obs-studio\bin\64bit\obs64.exe",
        r"C:\Program Files\obs-studio\bin\64bit\obs64.exe",
        r"D:\Program Files\obs-studio\bin\64bit\obs64.exe",
    ]
    for path in candidates:
        if Path(path).is_file():
            return path

    reg_roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for root, subkey in reg_roots:
        try:
            with winreg.OpenKey(root, subkey) as key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    name = winreg.EnumKey(key, i)
                    try:
                        with winreg.OpenKey(key, name) as item:
                            display_name, _ = winreg.QueryValueEx(item, "DisplayName")
                            if "OBS Studio" in str(display_name):
                                uninstall, _ = winreg.QueryValueEx(item, "UninstallString")
                                base_dir = Path(str(uninstall).strip('"')).parent
                                exe = base_dir / "bin" / "64bit" / "obs64.exe"
                                if exe.is_file():
                                    return str(exe)
                    except OSError:
                        continue
        except OSError:
            continue
    return ""


def detect_ffmpeg_exe() -> str:
    portable = PROJECT_ROOT / "runtime" / "ffmpeg" / "ffmpeg.exe"
    if portable.is_file():
        return str(portable)
    return shutil.which("ffmpeg") or ""


def detect_ffprobe_exe() -> str:
    portable = PROJECT_ROOT / "runtime" / "ffmpeg" / "ffprobe.exe"
    if portable.is_file():
        return str(portable)
    return shutil.which("ffprobe") or ""


def detect_zoom_exe() -> str:
    """Locate Zoom desktop client executable."""
    appdata = os.environ.get("APPDATA", "")
    candidates = [
        str(Path(appdata) / "Zoom" / "bin" / "Zoom.exe") if appdata else "",
        r"C:\Program Files\Zoom\bin\Zoom.exe",
        r"C:\Program Files (x86)\Zoom\bin\Zoom.exe",
    ]
    for path in candidates:
        if path and Path(path).is_file():
            return path
    return ""


def detect_meet_browser_exe() -> str:
    """Locate local Chrome (preferred to reuse existing Google account) or Edge for Google Meet."""
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for path in candidates:
        if Path(path).is_file():
            return path
    return ""


@dataclass
class AppSettings:
    wemeet_exe: str = field(default_factory=detect_wemeet_exe)
    zoom_exe: str = field(default_factory=detect_zoom_exe)
    meet_browser_exe: str = field(default_factory=detect_meet_browser_exe)
    meet_browser_mode: str = "system_browser"  # "system_browser" (reuse Chrome/Edge Google login) | "isolated_browser"
    meet_cdp_port: int = 9229
    obs_exe: str = field(default_factory=detect_obs_exe)
    ffmpeg_exe: str = field(default_factory=detect_ffmpeg_exe)
    ffprobe_exe: str = field(default_factory=detect_ffprobe_exe)
    output_dir: str = r"D:\WeMeetRecordings"

    # Trigger & watcher behavior
    auto_watch_enabled: bool = True
    watch_wemeet: bool = True
    watch_zoom: bool = True
    watch_google_meet: bool = True
    pre_join_seconds: int = 60
    end_grace_seconds: int = 5
    poll_interval_seconds: float = 2.0

    # OBS configuration (isolated profile & port)
    obs_profile_name: str = "WeMeetAutoRec"
    obs_collection_name: str = "WeMeetAutoRec"
    obs_scene_name: str = "WeMeetScene"
    obs_ws_host: str = "127.0.0.1"
    obs_ws_port: int = 4458
    obs_ws_password_enc: str = ""

    # Video / Audio capture options
    capture_mode: str = "wgc"  # "wgc" | "bitblt" | "monitor"
    audio_capture_mode: str = "desktop_default"  # "desktop_default" | "app_isolated" | "silent_device"
    record_microphone: bool = False
    silent_record_mode: bool = False
    silent_audio_device_id: str = ""
    silent_audio_device_name: str = ""
    video_width: int = 1920
    video_height: int = 1080
    video_fps: int = 30
    video_cqp: int = 23
    prefer_nvenc: bool = True
    obs_encoder: str = "auto"  # "auto" | "jim_nvenc" | "obs_qsv11" | "h264_texture_amf" | "obs_x264"
    keep_raw_mkv: bool = False

    # UI / System / Non-intrusive recording
    minimize_to_tray_on_close: bool = True
    prevent_sleep_while_recording: bool = True
    auto_dismiss_recording_popup: bool = True
    non_intrusive_mode: str = "send_to_back"  # "none" | "send_to_back" | "secondary_monitor"
    show_floating_hud: bool = True
    enable_global_hotkeys: bool = True
    autostart_enabled: bool = False
    # Persistent login state cache (avoids redundant QR popups once client session is logged in)
    session_persisted: bool = False
    last_login_verified_at: str = ""
    # Built-in UI theme ID
    ui_theme: str = "nebula_violet"

    def ensure_obs_password(self) -> str:
        """Return plaintext OBS WebSocket password, generating and encrypting if absent."""
        if not self.obs_ws_password_enc:
            token = generate_token(24)
            self.obs_ws_password_enc = encrypt_secret(token)
            return token
        return decrypt_secret(self.obs_ws_password_enc)

    def set_obs_password(self, plaintext: str) -> None:
        self.obs_ws_password_enc = encrypt_secret(plaintext)

    def ensure_output_dir(self) -> Path:
        out = Path(self.output_dir)
        out.mkdir(parents=True, exist_ok=True)
        return out


class SettingsManager:
    """Loads and saves AppSettings to JSON."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or DEFAULT_SETTINGS_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> AppSettings:
        if not self.path.is_file():
            settings = AppSettings()
            settings.ensure_obs_password()
            self.save(settings)
            return settings

        with self.path.open("r", encoding="utf-8") as f:
            raw = json.load(f)

        defaults = asdict(AppSettings())
        merged = {k: raw.get(k, v) for k, v in defaults.items()}
        settings = AppSettings(**merged)

        # Refresh missing executable paths automatically
        changed = False
        if not settings.wemeet_exe or not Path(settings.wemeet_exe).is_file():
            detected = detect_wemeet_exe()
            if detected:
                settings.wemeet_exe = detected
                changed = True
        if not settings.obs_exe or not Path(settings.obs_exe).is_file():
            detected = detect_obs_exe()
            if detected:
                settings.obs_exe = detected
                changed = True
        if not settings.ffmpeg_exe or not Path(settings.ffmpeg_exe).is_file():
            detected = detect_ffmpeg_exe()
            if detected:
                settings.ffmpeg_exe = detected
                changed = True
        if not settings.ffprobe_exe or not Path(settings.ffprobe_exe).is_file():
            detected = detect_ffprobe_exe()
            if detected:
                settings.ffprobe_exe = detected
                changed = True
        if not settings.zoom_exe or not Path(settings.zoom_exe).is_file():
            detected = detect_zoom_exe()
            if detected:
                settings.zoom_exe = detected
                changed = True
        if not settings.meet_browser_exe or not Path(settings.meet_browser_exe).is_file():
            detected = detect_meet_browser_exe()
            if detected:
                settings.meet_browser_exe = detected
                changed = True
        if not settings.obs_ws_password_enc:
            settings.ensure_obs_password()
            changed = True

        if changed:
            self.save(settings)
        return settings

    def save(self, settings: AppSettings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(".tmp")
        with tmp_path.open("w", encoding="utf-8") as f:
            json.dump(asdict(settings), f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, self.path)
