"""Local Kokoro-82M text-to-speech provider.

Explicitly sets `repo_id="hexgrad/Kokoro-82M"` and redirects any third-party
stdout output to stderr so MCP stdio JSON-RPC remains clean.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import sys
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from ..audio.playback import build_call_audio, probe_duration
from ..config import DEFAULT_TTS_LANG_CODE, DEFAULT_TTS_REPO_ID, DEFAULT_TTS_VOICE, Settings

logger = logging.getLogger(__name__)


class TTSError(RuntimeError):
    """Raised when text-to-speech generation or audio conversion fails."""


# Reuse the pipeline across utterances so the model is only loaded once.
_kokoro_pipelines: dict[tuple[str, str], Any] = {}


def _tmp_path(suffix: str) -> Path:
    with tempfile.NamedTemporaryFile(
        prefix="televox_tts_", suffix=suffix, delete=False
    ) as temp_file:
        return Path(temp_file.name)


def sanitize_text(text: str) -> str:
    """Remove text formatting and symbols that sound poor in spoken audio."""
    text = re.sub(r"https?://\S+|www\.\S+", " ", text)
    text = re.sub(r"\b[0-9a-fA-F][0-9a-fA-F-]{15,}\b", " ", text)
    text = re.sub(r"[*_`#\[\]<>~|]", " ", text)
    text = "".join(
        ch
        for ch in text
        if unicodedata.category(ch) not in ("So", "Sk", "Co", "Cs", "Cn")
    )
    return re.sub(r"\s+", " ", text).strip()


def _get_pipeline(lang_code: str, repo_id: str) -> Any:
    key = (lang_code, repo_id)
    pipeline = _kokoro_pipelines.get(key)
    if pipeline is None:
        from kokoro import KPipeline

        logger.info("Loading local Kokoro TTS model (%s, lang=%s)...", repo_id, lang_code)
        with contextlib.redirect_stdout(sys.stderr):
            pipeline = KPipeline(lang_code=lang_code, repo_id=repo_id)
        _kokoro_pipelines[key] = pipeline
        logger.info("Kokoro TTS model loaded.")
    return pipeline


async def synthesize(settings: Settings | None, text: str) -> Path:
    """Generate speech locally using Kokoro and save it as a 24 kHz PCM WAV file."""
    if not text or not text.strip():
        raise TTSError("Cannot synthesize empty text.")

    repo_id = getattr(settings, "tts_repo_id", DEFAULT_TTS_REPO_ID)
    lang_code = getattr(settings, "tts_lang_code", DEFAULT_TTS_LANG_CODE)
    voice = getattr(settings, "tts_voice", DEFAULT_TTS_VOICE)

    try:
        pipeline = _get_pipeline(lang_code, repo_id)
        output_path = _tmp_path(".wav")
        audio_chunks: list[np.ndarray] = []

        with contextlib.redirect_stdout(sys.stderr):
            for _, _, audio in pipeline(text, voice=voice):
                audio_chunks.append(np.asarray(audio, dtype=np.float32))

        if not audio_chunks:
            output_path.unlink(missing_ok=True)
            raise TTSError("Kokoro generated no audio.")

        waveform = np.concatenate(audio_chunks)
        sf.write(str(output_path), waveform, 24000, subtype="PCM_16")
        logger.info(
            "Kokoro synthesized %d samples from %d characters.",
            len(waveform),
            len(text),
        )
        return output_path
    except TTSError:
        raise
    except Exception as exc:
        raise TTSError(f"Local Kokoro synthesis failed: {exc}") from exc


def synthesize_call_audio_sync(
    settings: Settings,
    text: str,
    *,
    repeat_count: int = 1,
    pause_seconds: float = 0.2,
) -> tuple[Path, Path, float]:
    """Synthesize speech and convert to 48 kHz mono WAV off the main asyncio loop.

    Returns `(raw_24k_wav, call_48k_wav, duration_seconds)`.
    """

    async def _run() -> tuple[Path, Path, float]:
        raw_wav = await synthesize(settings, text)
        try:
            call_wav = await build_call_audio(raw_wav, repeat_count, pause_seconds)
            try:
                dur = await probe_duration(call_wav)
                return raw_wav, call_wav, dur
            except Exception:
                call_wav.unlink(missing_ok=True)
                raise
        except Exception:
            raw_wav.unlink(missing_ok=True)
            raise

    return asyncio.run(_run())
