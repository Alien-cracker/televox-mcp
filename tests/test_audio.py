"""Unit tests for televox_mcp.audio (detector, capture, playback helpers)."""
from __future__ import annotations

import math
import struct
import tempfile
import unittest
import wave
from pathlib import Path

from televox_mcp.audio.capture import (
    BYTES_PER_FRAME,
    INCOMING_CHANNELS,
    INCOMING_SAMPLE_RATE,
    INCOMING_SAMPLE_WIDTH,
    convert_pcm_to_16k_wav,
    write_pcm_wav,
)
from televox_mcp.audio.detector import SpeechTurnDetector, compute_rms_s16le
from televox_mcp.audio.playback import ffmpeg_available
from televox_mcp.config import AudioDetectionConfig


def _tone_frame(amplitude: int = 3000, freq: float = 440.0) -> bytes:
    n = BYTES_PER_FRAME // 2
    samples = [
        int(amplitude * math.sin(2.0 * math.pi * freq * i / INCOMING_SAMPLE_RATE))
        for i in range(n)
    ]
    return struct.pack(f"<{n}h", *samples)


def _silence_frame() -> bytes:
    return b"\x00" * BYTES_PER_FRAME


class TestAudio(unittest.TestCase):
    def test_rms_silence_vs_tone(self) -> None:
        self.assertEqual(compute_rms_s16le(_silence_frame()), 0.0)
        self.assertGreater(compute_rms_s16le(_tone_frame(4000)), 2500.0)
        self.assertEqual(compute_rms_s16le(b""), 0.0)

    def test_detector_segments_speech_tolerates_short_pause(self) -> None:
        cfg = AudioDetectionConfig(
            rms_threshold=250.0,
            start_frames=3,
            silence_end_ms=300,  # 30 frames
            silence_tail_keep_ms=100,
            min_speech_ms=200,  # 20 frames
            pre_roll_frames=5,
        )
        det = SpeechTurnDetector(cfg)
        tone = _tone_frame(3000)
        sil = _silence_frame()

        # Pre-silence should not trigger onset.
        for _ in range(10):
            started, seg = det.feed(sil)
            self.assertFalse(started)
            self.assertIsNone(seg)

        # Speech burst (15 frames) -> onset on frame 3.
        onsets = 0
        for _ in range(15):
            started, seg = det.feed(tone)
            if started:
                onsets += 1
            self.assertIsNone(seg)
        self.assertEqual(onsets, 1)

        # Short mid-sentence pause (10 frames = 100ms < 300ms) must NOT split turn.
        for _ in range(10):
            _, seg = det.feed(sil)
            self.assertIsNone(seg)

        # Speech continues (15 frames -> total 30 speech frames >= 20 min).
        for _ in range(15):
            _, seg = det.feed(tone)
            self.assertIsNone(seg)

        # Long trailing silence (30 frames = 300ms) closes the segment.
        completed = None
        for _ in range(30):
            _, seg = det.feed(sil)
            if seg is not None:
                completed = seg
        self.assertIsNotNone(completed)
        assert completed is not None
        # Pre-roll silence (2) + speech (15) + short pause (10) + speech (15) + tail (10) = 52 frames.
        self.assertEqual(len(completed), 52 * BYTES_PER_FRAME)

    def test_detector_ignores_short_blip(self) -> None:
        cfg = AudioDetectionConfig(
            rms_threshold=250.0,
            start_frames=2,
            silence_end_ms=100,
            min_speech_ms=300,
        )
        det = SpeechTurnDetector(cfg)
        for _ in range(5):
            det.feed(_tone_frame(3000))
        completed = None
        for _ in range(15):
            _, seg = det.feed(_silence_frame())
            if seg is not None:
                completed = seg
        self.assertIsNone(completed)

    def test_detector_flush_and_reset(self) -> None:
        cfg = AudioDetectionConfig(min_speech_ms=100, start_frames=2)
        det = SpeechTurnDetector(cfg)
        for _ in range(20):
            det.feed(_tone_frame(3000))
        seg = det.flush()
        self.assertIsNotNone(seg)
        self.assertIsNone(det.flush())

        for _ in range(20):
            det.feed(_tone_frame(3000))
        det.reset()
        self.assertIsNone(det.flush())

    def test_write_pcm_wav_header(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / "test.wav"
            pcm = _tone_frame(2000) * 10
            write_pcm_wav(pcm, wav_path)
            with wave.open(str(wav_path), "rb") as wf:
                self.assertEqual(wf.getframerate(), INCOMING_SAMPLE_RATE)
                self.assertEqual(wf.getnchannels(), INCOMING_CHANNELS)
                self.assertEqual(wf.getsampwidth(), INCOMING_SAMPLE_WIDTH)
                self.assertEqual(wf.getnframes(), len(pcm) // 2)

    @unittest.skipUnless(ffmpeg_available(), "ffmpeg not installed")
    def test_convert_pcm_to_16k_wav(self) -> None:
        pcm = _tone_frame(2000) * 50  # 0.5 s at 48 kHz
        src, dst = convert_pcm_to_16k_wav(pcm)
        try:
            with wave.open(str(dst), "rb") as wf:
                self.assertEqual(wf.getframerate(), 16000)
                self.assertEqual(wf.getnchannels(), 1)
                self.assertEqual(wf.getsampwidth(), 2)
                self.assertAlmostEqual(wf.getnframes() / 16000.0, 0.5, delta=0.05)
        finally:
            src.unlink(missing_ok=True)
            dst.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
