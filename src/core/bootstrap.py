"""Out-of-the-box Windows runtime bootstrapper: GPU encoder detection & portable OBS/FFmpeg downloader."""

from __future__ import annotations

import io
import json
import logging
import shutil
import subprocess
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from src.storage.config import PROJECT_ROOT, AppSettings

logger = logging.getLogger(__name__)

RUNTIME_DIR = PROJECT_ROOT / "runtime"
PORTABLE_OBS_DIR = RUNTIME_DIR / "obs-studio"
PORTABLE_FFMPEG_DIR = RUNTIME_DIR / "ffmpeg"

OBS_RELEASES_API = "https://api.github.com/repos/obsproject/obs-studio/releases/latest"
FFMPEG_ESSENTIALS_ZIP_URLS = [
    "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
    "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
]
WEMEET_DOWNLOAD_URL = "https://meeting.tencent.com/download/"


@dataclass
class GPUProbeResult:
    adapters: list[str]
    recommended_obs_encoder: str  # "jim_nvenc" | "obs_qsv11" | "h264_texture_amf" | "obs_x264"
    label: str


@dataclass
class BootstrapStatus:
    wemeet_ready: bool
    wemeet_path: str
    obs_ready: bool
    obs_path: str
    obs_is_portable: bool
    ffmpeg_ready: bool
    ffmpeg_path: str
    gpu: GPUProbeResult

    @property
    def all_ready(self) -> bool:
        return self.wemeet_ready and self.obs_ready and self.ffmpeg_ready


def detect_gpu_encoder() -> GPUProbeResult:
    """Auto-detect local Windows GPU adapters and pick the best OBS H.264 encoder."""
    adapters: list[str] = []
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name) -join '`n'",
            ],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=creationflags,
            check=False,
        )
        if res.returncode == 0:
            adapters = [line.strip() for line in res.stdout.splitlines() if line.strip()]
    except Exception as exc:
        logger.debug("GPU probe skipped: %s", exc)

    joined = " | ".join(adapters).lower()
    if any(tok in joined for tok in ("nvidia", "geforce", "rtx", "gtx", "quadro")):
        return GPUProbeResult(adapters, "jim_nvenc", "NVIDIA NVENC 硬件编码")
    if any(tok in joined for tok in ("intel", "uhd graphics", "iris", "arc")):
        return GPUProbeResult(adapters, "obs_qsv11", "Intel QuickSync (QSV) 硬件编码")
    if any(tok in joined for tok in ("amd", "radeon")):
        return GPUProbeResult(adapters, "h264_texture_amf", "AMD AMF 硬件编码")
    return GPUProbeResult(adapters, "obs_x264", "CPU x264 软件编码（通用兼容）")


def find_portable_obs_exe() -> str:
    candidate = PORTABLE_OBS_DIR / "bin" / "64bit" / "obs64.exe"
    return str(candidate) if candidate.is_file() else ""


def find_portable_ffmpeg_exes() -> tuple[str, str]:
    ff = PORTABLE_FFMPEG_DIR / "ffmpeg.exe"
    fp = PORTABLE_FFMPEG_DIR / "ffprobe.exe"
    return (str(ff) if ff.is_file() else "", str(fp) if fp.is_file() else "")


def is_portable_obs_path(obs_exe: str) -> bool:
    if not obs_exe:
        return False
    p = Path(obs_exe)
    try:
        root = p.resolve().parents[2]
        return (root / "portable_mode.txt").is_file() or root == PORTABLE_OBS_DIR.resolve()
    except Exception:
        return False


def get_obs_config_dir_for_exe(obs_exe: str) -> Path | None:
    """Return portable OBS config directory if obs_exe is a portable installation, else None."""
    if not is_portable_obs_path(obs_exe):
        return None
    root = Path(obs_exe).resolve().parents[2]
    return root / "config" / "obs-studio"


def inspect_bootstrap_status(settings: AppSettings) -> BootstrapStatus:
    """Inspect all required external runtimes (checking portable runtime/ first, then host)."""
    wemeet_ok = bool(settings.wemeet_exe and Path(settings.wemeet_exe).is_file())

    obs_path = settings.obs_exe
    if not (obs_path and Path(obs_path).is_file()):
        obs_path = find_portable_obs_exe()
    obs_ok = bool(obs_path and Path(obs_path).is_file())

    ff_path = settings.ffmpeg_exe
    if not (ff_path and Path(ff_path).is_file()):
        p_ff, _ = find_portable_ffmpeg_exes()
        ff_path = p_ff
    ff_ok = bool(ff_path and Path(ff_path).is_file())

    return BootstrapStatus(
        wemeet_ready=wemeet_ok,
        wemeet_path=settings.wemeet_exe if wemeet_ok else "",
        obs_ready=obs_ok,
        obs_path=obs_path if obs_ok else "",
        obs_is_portable=is_portable_obs_path(obs_path) if obs_ok else False,
        ffmpeg_ready=ff_ok,
        ffmpeg_path=ff_path if ff_ok else "",
        gpu=detect_gpu_encoder(),
    )


def _download_with_progress(
    url: str,
    dest_path: Path,
    *,
    label: str,
    on_progress: Callable[[str, int], None] | None = None,
) -> Path:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(
        url, headers={"User-Agent": "WeMeetAutoRecorder/0.2"}
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        downloaded = 0
        chunk_size = 256 * 1024
        with dest_path.open("wb") as out:
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if on_progress:
                    pct = int((downloaded * 100) / total) if total > 0 else -1
                    mb = downloaded / (1024 * 1024)
                    on_progress(f"正在下载 {label} ({mb:.1f} MB)...", pct)
    return dest_path


def install_portable_ffmpeg(
    on_progress: Callable[[str, int], None] | None = None,
) -> tuple[str, str]:
    """Download and extract portable static ffmpeg.exe + ffprobe.exe into runtime/ffmpeg/."""
    existing_ff, existing_fp = find_portable_ffmpeg_exes()
    if existing_ff and existing_fp:
        return existing_ff, existing_fp

    PORTABLE_FFMPEG_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = RUNTIME_DIR / "_ffmpeg_download.zip"
    last_err: Exception | None = None

    for url in FFMPEG_ESSENTIALS_ZIP_URLS:
        try:
            if on_progress:
                on_progress("正在拉取绿色便携版 FFmpeg...", 0)
            _download_with_progress(
                url, zip_path, label="FFmpeg 便携版", on_progress=on_progress
            )
            if on_progress:
                on_progress("正在解压 ffmpeg.exe 与 ffprobe.exe...", 95)
            with zipfile.ZipFile(zip_path, "r") as zf:
                for member in zf.namelist():
                    lower = member.lower()
                    if lower.endswith("/ffmpeg.exe") or lower == "ffmpeg.exe":
                        with zf.open(member) as src, (PORTABLE_FFMPEG_DIR / "ffmpeg.exe").open("wb") as dst:
                            shutil.copyfileobj(src, dst)
                    elif lower.endswith("/ffprobe.exe") or lower == "ffprobe.exe":
                        with zf.open(member) as src, (PORTABLE_FFMPEG_DIR / "ffprobe.exe").open("wb") as dst:
                            shutil.copyfileobj(src, dst)
            zip_path.unlink(missing_ok=True)
            ff, fp = find_portable_ffmpeg_exes()
            if ff:
                if on_progress:
                    on_progress("FFmpeg 便携版准备就绪！", 100)
                return ff, fp
        except Exception as exc:
            last_err = exc
            zip_path.unlink(missing_ok=True)
            logger.warning("Portable FFmpeg download failed from %s: %s", url, exc)

    raise RuntimeError(f"自动下载便携版 FFmpeg 失败: {last_err}")


def _resolve_latest_obs_windows_zip_url() -> str:
    req = urllib.request.Request(
        OBS_RELEASES_API,
        headers={
            "User-Agent": "WeMeetAutoRecorder/0.2",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    for asset in data.get("assets", []):
        name = str(asset.get("name", ""))
        lower = name.lower()
        if lower.endswith(".zip") and "windows" in lower and ("x64" in lower or "64" in lower) and "pdb" not in lower:
            return str(asset["browser_download_url"])
    raise RuntimeError("未能从 OBS GitHub Releases 解析到 Windows 便携版压缩包地址")


def install_portable_obs(
    on_progress: Callable[[str, int], None] | None = None,
) -> str:
    """Download and unpack official OBS Studio Windows Portable into runtime/obs-studio/."""
    existing = find_portable_obs_exe()
    if existing:
        (PORTABLE_OBS_DIR / "portable_mode.txt").write_text("", encoding="utf-8")
        return existing

    if on_progress:
        on_progress("正在查询最新 OBS Studio 绿色便携版...", 0)
    url = _resolve_latest_obs_windows_zip_url()
    zip_path = RUNTIME_DIR / "_obs_portable.zip"
    try:
        _download_with_progress(
            url, zip_path, label="OBS Studio 绿色便携版", on_progress=on_progress
        )
        if on_progress:
            on_progress("正在解压 OBS Studio 绿色便携版（不写注册表）...", 92)
        if PORTABLE_OBS_DIR.exists():
            shutil.rmtree(PORTABLE_OBS_DIR, ignore_errors=True)
        PORTABLE_OBS_DIR.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(PORTABLE_OBS_DIR)
        # Enable official OBS Portable Mode so all config stays isolated in runtime/obs-studio/config/
        (PORTABLE_OBS_DIR / "portable_mode.txt").write_text(
            "Portable mode enabled by WeMeetAutoRecorder\n", encoding="utf-8"
        )
    finally:
        zip_path.unlink(missing_ok=True)

    exe = find_portable_obs_exe()
    if not exe:
        raise RuntimeError("解压 OBS 便携版后未找到 bin/64bit/obs64.exe")
    if on_progress:
        on_progress("OBS Studio 绿色便携版准备就绪！", 100)
    return exe
