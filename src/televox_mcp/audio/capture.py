"""Incoming Telegram P2P PCM constants and WAV conversion helpers.

Verified format from py-tgcalls 2.3.3 + ntgcalls 2.2.5 private P2P calls:
- 48,000 Hz
- Mono (1 channel)
- Signed 16-bit little-endian PCM (s16le)
- 960 bytes per 10 ms frame
"""
from __future__ import annotations

import subprocess
import tempfile
import wave
from pathlib import Path

INCOMING_SAMPLE_RATE = 48000
INCOMING_CHANNELS = 1
INCOMING_SAMPLE_WIDTH = 2  # s16le (16-bit signed little-endian PCM)
FRAME_DURATION_MS = 10
BYTES_PER_FRAME = (
    (INCOMING_SAMPLE_RATE // (1000 // FRAME_DURATION_MS))
    * INCOMING_CHANNELS
    * INCOMING_SAMPLE_WIDTH
)  # 960 bytes


def write_pcm_wav(
    pcm_bytes: bytes,
    path: Path,
    *,
    sample_rate: int = INCOMING_SAMPLE_RATE,
    channels: int = INCOMING_CHANNELS,
    sample_width: int = INCOMING_SAMPLE_WIDTH,
) -> Path:
    """Write raw PCM bytes to a WAV file, truncating any partial trailing sample."""
    usable_len = len(pcm_bytes) - (len(pcm_bytes) % sample_width)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes[:usable_len])
    return path


def convert_pcm_to_16k_wav(pcm_bytes: bytes) -> tuple[Path, Path]:
    """Write 48 kHz mono s16le PCM to a unique temp WAV and convert to 16 kHz mono WAV.

    Returns `(source_48k_path, target_16k_path)`. Caller is responsible for cleanup.
    """
    with tempfile.NamedTemporaryFile(
        prefix="televox_in_48k_", suffix=".wav", delete=False
    ) as tmp_in:
        src_path = Path(tmp_in.name)
    with tempfile.NamedTemporaryFile(
        prefix="televox_in_16k_", suffix=".wav", delete=False
    ) as tmp_out:
        dst_path = Path(tmp_out.name)

    try:
        write_pcm_wav(pcm_bytes, src_path)
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(src_path),
            "-ar",
            "16000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(dst_path),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg conversion failed: {result.stderr.strip()}")
        return src_path, dst_path
    except Exception:
        src_path.unlink(missing_ok=True)
        dst_path.unlink(missing_ok=True)
        raise
