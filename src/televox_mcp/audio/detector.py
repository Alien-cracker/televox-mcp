"""Lightweight RMS-based speech-turn detector for incoming 48 kHz mono s16le PCM."""
from __future__ import annotations

import math
import struct
from collections import deque

from ..config import AudioDetectionConfig
from .capture import BYTES_PER_FRAME, FRAME_DURATION_MS, INCOMING_SAMPLE_WIDTH

try:
    import audioop  # type: ignore[import-not-found]
except ImportError:  # Python 3.13+ fallback
    audioop = None


def compute_rms_s16le(frame_bytes: bytes) -> float:
    """Compute RMS amplitude (0..32767) of signed 16-bit little-endian PCM bytes."""
    usable_len = len(frame_bytes) - (len(frame_bytes) % INCOMING_SAMPLE_WIDTH)
    if usable_len <= 0:
        return 0.0
    data = frame_bytes[:usable_len]
    if audioop is not None:
        return float(audioop.rms(data, INCOMING_SAMPLE_WIDTH))
    samples = struct.unpack(f"<{usable_len // 2}h", data)
    return math.sqrt(sum(s * s for s in samples) / len(samples))


class SpeechTurnDetector:
    """Segments continuous 10 ms PCM frames into discrete speech turns."""

    def __init__(self, config: AudioDetectionConfig | None = None) -> None:
        cfg = config or AudioDetectionConfig()
        self._rms_threshold = cfg.rms_threshold
        self._start_frames = max(1, cfg.start_frames)
        self._silence_end_frames = max(1, cfg.silence_end_ms // FRAME_DURATION_MS)
        self._silence_tail_keep_frames = max(
            0, cfg.silence_tail_keep_ms // FRAME_DURATION_MS
        )
        self._min_speech_frames = max(1, cfg.min_speech_ms // FRAME_DURATION_MS)
        self._max_segment_bytes = max(
            BYTES_PER_FRAME,
            (cfg.max_segment_ms // FRAME_DURATION_MS) * BYTES_PER_FRAME,
        )

        self._pre_roll: deque[bytes] = deque(maxlen=max(0, cfg.pre_roll_frames))
        self._active = bytearray()
        self._in_speech = False
        self._consecutive_speech = 0
        self._consecutive_silence = 0
        self._speech_frames = 0
        self._peak_rms = 0.0
        self.last_discard_reason: str = ""

    def reset(self) -> None:
        """Clear buffered audio and state (used after playback to discard echo)."""
        self._active.clear()
        self._pre_roll.clear()
        self._in_speech = False
        self._consecutive_speech = 0
        self._consecutive_silence = 0
        self._speech_frames = 0
        self._peak_rms = 0.0

    def feed(self, frame_bytes: bytes) -> tuple[bool, bytes | None]:
        """Feed one incoming PCM frame.

        Returns `(speech_started, completed_segment_or_none)`.
        """
        usable_len = len(frame_bytes) - (len(frame_bytes) % INCOMING_SAMPLE_WIDTH)
        if usable_len <= 0:
            return False, None
        frame = frame_bytes[:usable_len]
        rms = compute_rms_s16le(frame)
        if rms > self._peak_rms:
            self._peak_rms = rms
        is_speech = rms >= self._rms_threshold

        if not self._in_speech:
            if self._pre_roll.maxlen:
                self._pre_roll.append(frame)
            if is_speech:
                self._consecutive_speech += 1
                if self._consecutive_speech >= self._start_frames:
                    self._in_speech = True
                    self._active = bytearray()
                    for prev in self._pre_roll:
                        self._active.extend(prev)
                    if not self._pre_roll:
                        self._active.extend(frame)
                    self._pre_roll.clear()
                    self._speech_frames = self._consecutive_speech
                    self._consecutive_silence = 0
                    self._consecutive_speech = 0
                    return True, None
            else:
                self._consecutive_speech = 0
            return False, None

        self._active.extend(frame)
        if is_speech:
            self._speech_frames += 1
            self._consecutive_silence = 0
        else:
            self._consecutive_silence += 1

        reached_silence = self._consecutive_silence >= self._silence_end_frames
        reached_max_len = len(self._active) >= self._max_segment_bytes
        if reached_silence or reached_max_len:
            return False, self._finalize(trim_silence=reached_silence)
        return False, None

    def flush(self) -> bytes | None:
        """Flush any active utterance when the call ends."""
        if not self._in_speech:
            return None
        return self._finalize(trim_silence=False)

    def _finalize(self, *, trim_silence: bool) -> bytes | None:
        data = bytes(self._active)
        speech_frames = self._speech_frames
        silence_frames = self._consecutive_silence
        peak_rms = self._peak_rms

        self.reset()

        if speech_frames < self._min_speech_frames:
            self.last_discard_reason = (
                f"too_short speech_ms={speech_frames * FRAME_DURATION_MS} "
                f"min_ms={self._min_speech_frames * FRAME_DURATION_MS} peak_rms={peak_rms:.1f}"
            )
            return None
        self.last_discard_reason = ""

        if trim_silence and silence_frames > self._silence_tail_keep_frames:
            trim_bytes = (
                (silence_frames - self._silence_tail_keep_frames) * BYTES_PER_FRAME
            )
            if trim_bytes < len(data):
                data = data[:-trim_bytes]
        return data
