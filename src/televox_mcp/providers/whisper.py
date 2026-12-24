"""Local faster-whisper speech-to-text provider (CPU int8 singleton)."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
from pathlib import Path
from typing import Any

from ..audio.capture import convert_pcm_to_16k_wav
from ..config import DEFAULT_WHISPER_LANGUAGE, DEFAULT_WHISPER_MODEL

logger = logging.getLogger(__name__)

MAX_NO_SPEECH_PROB = 0.85
MIN_AVG_LOGPROB = -1.5


class WhisperTranscriber:
    """Lazy-loading singleton wrapper around `faster-whisper`."""

    def __init__(
        self,
        model_size: str = DEFAULT_WHISPER_MODEL,
        language: str = DEFAULT_WHISPER_LANGUAGE,
        *,
        device: str = "cpu",
        compute_type: str = "int8",
    ) -> None:
        self.model_size = model_size
        self.language = language
        self.device = device
        self.compute_type = compute_type
        self._model: Any = None
        self._load_lock = asyncio.Lock()

    def load_sync(self) -> Any:
        """Load the Whisper model synchronously if not already cached."""
        if self._model is not None:
            return self._model
        from faster_whisper import WhisperModel

        logger.info(
            "Loading faster-whisper model (%s, %s, %s) ...",
            self.model_size,
            self.device,
            self.compute_type,
        )
        with contextlib.redirect_stdout(sys.stderr):
            self._model = WhisperModel(
                self.model_size,
                device=self.device,
                compute_type=self.compute_type,
            )
        logger.info("faster-whisper model ready.")
        return self._model

    async def ensure_loaded(self) -> None:
        """Load the Whisper model off the asyncio event loop."""
        async with self._load_lock:
            if self._model is None:
                await asyncio.to_thread(self.load_sync)

    def transcribe_pcm_sync(self, pcm_bytes: bytes) -> tuple[str, float, float]:
        """Convert 48 kHz mono s16le PCM to 16 kHz mono WAV and transcribe.

        Returns `(text, avg_logprob, no_speech_prob)`.
        """
        src_path: Path | None = None
        dst_path: Path | None = None
        try:
            src_path, dst_path = convert_pcm_to_16k_wav(pcm_bytes)
            model = self.load_sync()
            with contextlib.redirect_stdout(sys.stderr):
                segments_iter, _ = model.transcribe(
                    str(dst_path),
                    beam_size=5,
                    language=self.language,
                    vad_filter=True,
                    vad_parameters={"min_silence_duration_ms": 300},
                )
            segments = list(segments_iter)
            if not segments:
                return "", 0.0, 1.0

            text = " ".join(
                seg.text.strip() for seg in segments if seg.text.strip()
            ).strip()
            avg_logprob = sum(float(seg.avg_logprob) for seg in segments) / len(segments)
            no_speech_prob = max(float(seg.no_speech_prob) for seg in segments)
            return text, avg_logprob, no_speech_prob
        finally:
            if src_path is not None:
                src_path.unlink(missing_ok=True)
            if dst_path is not None:
                dst_path.unlink(missing_ok=True)

    @staticmethod
    def is_confident(text: str, avg_logprob: float, no_speech_prob: float) -> bool:
        """Return True when a transcript passes basic confidence thresholds."""
        if not text:
            return False
        return no_speech_prob <= MAX_NO_SPEECH_PROB and avg_logprob >= MIN_AVG_LOGPROB
