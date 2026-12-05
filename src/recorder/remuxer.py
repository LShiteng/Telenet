"""Lossless MKV-to-MP4 remuxer and media probe powered by local FFmpeg."""

from __future__ import annotations

import json
import logging
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


@dataclass
class RemuxResult:
    mp4_path: Path
    duration_seconds: float
    file_size_bytes: int


def sanitize_filename(name: str, max_len: int = 60) -> str:
    cleaned = INVALID_FILENAME_CHARS.sub("_", name.strip())
    cleaned = re.sub(r"\s+", "_", cleaned).strip("._")
    return (cleaned or "腾讯会议")[:max_len]


def build_output_mp4_path(
    output_dir: Path,
    *,
    title: str,
    meeting_code: str = "",
    timestamp: datetime | None = None,
) -> Path:
    ts = (timestamp or datetime.now()).strftime("%Y%m%d_%H%M%S")
    safe_title = sanitize_filename(title)
    parts = [ts, safe_title]
    if meeting_code and meeting_code not in safe_title:
        parts.append(meeting_code)
    base_name = "_".join(parts)
    output_dir.mkdir(parents=True, exist_ok=True)
    candidate = output_dir / f"{base_name}.mp4"
    idx = 1
    while candidate.exists():
        candidate = output_dir / f"{base_name}_{idx}.mp4"
        idx += 1
    return candidate


def probe_media_duration(ffprobe_exe: str, media_path: Path) -> float:
    """Return media duration in seconds using ffprobe, or 0.0 on failure."""
    if not ffprobe_exe or not media_path.is_file():
        return 0.0
    cmd = [
        ffprobe_exe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "json",
        str(media_path),
    ]
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=creationflags,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout)
            return float(data.get("format", {}).get("duration", 0.0) or 0.0)
    except Exception as exc:
        logger.debug("ffprobe failed for %s: %s", media_path, exc)
    return 0.0


def remux_mkv_to_mp4(
    *,
    ffmpeg_exe: str,
    ffprobe_exe: str,
    raw_mkv_path: Path,
    target_mp4_path: Path,
    delete_source: bool = True,
) -> RemuxResult:
    """Losslessly remux an OBS MKV recording into a fast-start MP4 file."""
    if not raw_mkv_path.is_file():
        raise FileNotFoundError(f"未找到原始录制文件: {raw_mkv_path}")
    if not ffmpeg_exe or not Path(ffmpeg_exe).is_file():
        raise FileNotFoundError(f"未找到 FFmpeg: {ffmpeg_exe}")

    target_mp4_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_exe,
        "-y",
        "-i",
        str(raw_mkv_path),
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        str(target_mp4_path),
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    logger.info("Remuxing %s -> %s", raw_mkv_path, target_mp4_path)
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=600,
        creationflags=creationflags,
        check=False,
    )
    if proc.returncode != 0 or not target_mp4_path.is_file():
        raise RuntimeError(
            f"FFmpeg 转封装失败 (code={proc.returncode}): {proc.stderr[-500:]}"
        )

    size_bytes = target_mp4_path.stat().st_size
    if size_bytes <= 0:
        raise RuntimeError("转封装后的 MP4 文件为空")

    duration = probe_media_duration(ffprobe_exe, target_mp4_path)

    if delete_source and raw_mkv_path.resolve() != target_mp4_path.resolve():
        try:
            raw_mkv_path.unlink()
        except OSError as exc:
            logger.warning("Could not delete raw MKV %s: %s", raw_mkv_path, exc)

    return RemuxResult(
        mp4_path=target_mp4_path,
        duration_seconds=duration,
        file_size_bytes=size_bytes,
    )
