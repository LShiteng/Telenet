"""Integration test for real local FFmpeg MKV -> MP4 lossless remuxing."""

import shutil
import subprocess
from pathlib import Path

import pytest

from src.recorder.remuxer import build_output_mp4_path, remux_mkv_to_mp4, sanitize_filename


def test_sanitize_and_unique_output_path(tmp_path: Path):
    assert sanitize_filename('项目:周会/2026*?"<>|') == "项目_周会_2026"
    p1 = build_output_mp4_path(tmp_path, title="架构评审", meeting_code="123456789")
    p1.write_bytes(b"1")
    p2 = build_output_mp4_path(tmp_path, title="架构评审", meeting_code="123456789")
    assert p1 != p2
    assert p2.name.endswith("_1.mp4")


def test_real_ffmpeg_mkv_to_mp4_remux(tmp_path: Path):
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe") or ""
    if not ffmpeg:
        pytest.skip("FFmpeg not found on PATH")

    raw_mkv = tmp_path / "sample.mkv"
    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "lavfi",
        "-i",
        "color=c=blue:s=320x180:d=2:r=15",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=2",
        "-c:v",
        "libx264",
        "-c:a",
        "aac",
        str(raw_mkv),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr
    assert raw_mkv.is_file()

    target_mp4 = tmp_path / "out.mp4"
    remuxed = remux_mkv_to_mp4(
        ffmpeg_exe=ffmpeg,
        ffprobe_exe=ffprobe,
        raw_mkv_path=raw_mkv,
        target_mp4_path=target_mp4,
        delete_source=True,
    )
    assert remuxed.mp4_path.is_file()
    assert remuxed.file_size_bytes > 1000
    assert remuxed.duration_seconds >= 1.5
    assert not raw_mkv.exists()
