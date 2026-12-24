"""Audio preparation and probing utilities for outgoing Telegram call playback."""
from __future__ import annotations

import logging
import subprocess
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)


class AudioError(RuntimeError):
    """Raised when audio conversion or probing fails."""


def _tmp_path(suffix: str) -> Path:
    with tempfile.NamedTemporaryFile(
        prefix="televox_out_", suffix=suffix, delete=False
    ) as temp_file:
        return Path(temp_file.name)


async def build_call_audio(
    source_path: Path,
    repeat_count: int,
    pause_seconds: float,
) -> Path:
    """Convert generated speech into Telegram call format (48 kHz mono s16le WAV)."""
    if not source_path.exists():
        raise AudioError(f"Source audio file does not exist: {source_path}")
    if repeat_count < 1:
        raise AudioError("repeat_count must be at least 1.")
    if pause_seconds < 0:
        raise AudioError("pause_seconds cannot be negative.")

    output_path = _tmp_path(".wav")
    try:
        command = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source_path),
            "-af",
            (
                f"apad=pad_dur={pause_seconds},"
                f"aloop=loop={repeat_count - 1}:size=2147483647"
            ),
            "-ar",
            "48000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(output_path),
        ]
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise AudioError(
                f"FFmpeg audio conversion failed: {result.stderr.strip()}"
            )
        if not output_path.exists() or output_path.stat().st_size == 0:
            raise AudioError("FFmpeg produced an empty audio file.")
        logger.info("Prepared Telegram call audio: %s", output_path)
        return output_path
    except AudioError:
        output_path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        output_path.unlink(missing_ok=True)
        raise AudioError(f"Could not prepare call audio: {exc}") from exc


async def probe_duration(path: Path) -> float:
    """Return the duration of an audio file in seconds using ffprobe."""
    if not path.exists():
        raise AudioError(f"Audio file does not exist: {path}")

    command = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise AudioError(
                f"Could not read audio duration: {result.stderr.strip()}"
            )
        return float(result.stdout.strip())
    except AudioError:
        raise
    except Exception as exc:
        raise AudioError(f"Failed to probe audio duration: {exc}") from exc


def ffmpeg_available() -> bool:
    """Return True when both `ffmpeg` and `ffprobe` are available on PATH."""
    for binary in ("ffmpeg", "ffprobe"):
        try:
            result = subprocess.run(
                [binary, "-version"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if result.returncode != 0:
                return False
        except (OSError, subprocess.TimeoutExpired):
            return False
    return True
