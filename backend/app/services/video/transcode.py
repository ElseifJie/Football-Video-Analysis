"""FFmpeg-based AVI transcoding and media probing (design doc §7.3).

``ffmpeg`` is a system binary expected in the worker image. Probing is best
effort: when ffprobe is unavailable we return ``None`` and the pipeline only
validates non-negative, ordered timestamps.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Callable

from app.core.errors import TranscodeFailedError
from app.core.logging import get_logger

logger = get_logger(__name__)

CommandRunner = Callable[[list[str]], "subprocess.CompletedProcess"]


def _default_runner(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def transcode_avi_to_mp4(
    input_path: str,
    output_path: str,
    runner: CommandRunner | None = None,
) -> str:
    """Transcode an AVI to H.264/AAC MP4 with faststart for streaming."""
    if not shutil.which("ffmpeg"):
        raise TranscodeFailedError("ffmpeg binary not found in PATH")
    runner = runner or _default_runner
    cmd = [
        "ffmpeg", "-y", "-i", input_path,
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-c:a", "aac", "-movflags", "+faststart",
        output_path,
    ]
    result = runner(cmd)
    if result.returncode != 0 or not os.path.exists(output_path):
        stderr = (result.stderr or "")[-2000:]
        raise TranscodeFailedError(f"ffmpeg exited {result.returncode}: {stderr}")
    return output_path


def probe_duration_ms(path: str, runner: CommandRunner | None = None) -> int | None:
    """Return media duration in ms via ffprobe, or None if unavailable."""
    if not shutil.which("ffprobe"):
        return None
    runner = runner or _default_runner
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "json", path,
    ]
    result = runner(cmd)
    if result.returncode != 0:
        return None
    try:
        data = json.loads(result.stdout or "{}")
        dur = float(data["format"]["duration"])
    except (ValueError, KeyError, TypeError):
        return None
    return int(dur * 1000)


def ensure_temp_dir(base: str) -> str:
    os.makedirs(base, exist_ok=True)
    return base
