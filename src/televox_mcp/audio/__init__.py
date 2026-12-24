"""Audio processing helpers for incoming capture, VAD, and outgoing playback."""

from .capture import (
    BYTES_PER_FRAME,
    FRAME_DURATION_MS,
    INCOMING_CHANNELS,
    INCOMING_SAMPLE_RATE,
    INCOMING_SAMPLE_WIDTH,
    convert_pcm_to_16k_wav,
    write_pcm_wav,
)
from .detector import SpeechTurnDetector, compute_rms_s16le
from .playback import build_call_audio, ffmpeg_available, probe_duration

__all__ = [
    "BYTES_PER_FRAME",
    "FRAME_DURATION_MS",
    "INCOMING_CHANNELS",
    "INCOMING_SAMPLE_RATE",
    "INCOMING_SAMPLE_WIDTH",
    "SpeechTurnDetector",
    "build_call_audio",
    "compute_rms_s16le",
    "convert_pcm_to_16k_wav",
    "ffmpeg_available",
    "probe_duration",
    "write_pcm_wav",
]
