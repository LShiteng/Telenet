"""Tests for GPU encoder detection and portable OBS/FFmpeg bootstrapper."""

from pathlib import Path

from src.core.bootstrap import (
    detect_gpu_encoder,
    get_obs_config_dir_for_exe,
    inspect_bootstrap_status,
    is_portable_obs_path,
)
from src.storage.config import AppSettings


def test_gpu_encoder_detection_returns_valid_encoder():
    gpu = detect_gpu_encoder()
    assert gpu.recommended_obs_encoder in {
        "jim_nvenc",
        "obs_qsv11",
        "h264_texture_amf",
        "obs_x264",
    }
    assert gpu.label != ""


def test_portable_obs_detection_and_config_dir(tmp_path: Path):
    obs_root = tmp_path / "obs-studio"
    obs_exe = obs_root / "bin" / "64bit" / "obs64.exe"
    obs_exe.parent.mkdir(parents=True)
    obs_exe.write_bytes(b"MZ")

    assert is_portable_obs_path(str(obs_exe)) is False
    assert get_obs_config_dir_for_exe(str(obs_exe)) is None

    (obs_root / "portable_mode.txt").write_text("", encoding="utf-8")
    assert is_portable_obs_path(str(obs_exe)) is True
    assert get_obs_config_dir_for_exe(str(obs_exe)) == obs_root / "config" / "obs-studio"


def test_inspect_bootstrap_status_detects_missing(tmp_path: Path):
    settings = AppSettings(
        wemeet_exe=str(tmp_path / "missing_wemeet.exe"),
        obs_exe=str(tmp_path / "missing_obs.exe"),
        ffmpeg_exe=str(tmp_path / "missing_ffmpeg.exe"),
    )
    st = inspect_bootstrap_status(settings)
    assert st.wemeet_ready is False
    assert st.all_ready is False
