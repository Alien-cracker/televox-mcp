"""Configuration loading and validation for TeleVox MCP.

Loads settings from environment variables, automatically reading `.env.telegram`
and `.env` (without overriding already-set process environment variables).
Never logs secrets or API keys.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

DEFAULT_STATE_DIR = Path.home() / ".televox-mcp"
DEFAULT_TTS_MODEL = "kokoro-local"
DEFAULT_TTS_REPO_ID = "hexgrad/Kokoro-82M"
DEFAULT_TTS_VOICE = "af_heart"
DEFAULT_TTS_LANG_CODE = "a"

DEFAULT_WHISPER_MODEL = "tiny"
DEFAULT_WHISPER_LANGUAGE = "en"

DEFAULT_GEMINI_MODELS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3.1-flash-lite",
)
DEFAULT_GEMINI_SYSTEM_PROMPT = (
    "You are a helpful AI voice assistant on a live Telegram phone call. "
    "Respond naturally in 1 to 3 concise spoken sentences. "
    "Never use markdown, bullet points, asterisks, emojis, or URLs."
)

# Default RMS speech-turn detection settings for 48 kHz mono s16le PCM.
DEFAULT_SPEECH_RMS_THRESHOLD = 250.0
DEFAULT_SPEECH_START_FRAMES = 3
DEFAULT_SILENCE_END_MS = 1200
DEFAULT_SILENCE_TAIL_KEEP_MS = 200
DEFAULT_MIN_SPEECH_MS = 500
DEFAULT_MAX_SEGMENT_MS = 30000
DEFAULT_PRE_ROLL_FRAMES = 15

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


class ConfigError(Exception):
    """Raised when required configuration is missing or malformed."""


@dataclass(frozen=True)
class AudioDetectionConfig:
    """Speech-turn / RMS VAD settings for incoming Telegram P2P PCM."""

    rms_threshold: float = DEFAULT_SPEECH_RMS_THRESHOLD
    start_frames: int = DEFAULT_SPEECH_START_FRAMES
    silence_end_ms: int = DEFAULT_SILENCE_END_MS
    silence_tail_keep_ms: int = DEFAULT_SILENCE_TAIL_KEEP_MS
    min_speech_ms: int = DEFAULT_MIN_SPEECH_MS
    max_segment_ms: int = DEFAULT_MAX_SEGMENT_MS
    pre_roll_frames: int = DEFAULT_PRE_ROLL_FRAMES


@dataclass(frozen=True)
class Settings:
    """Validated runtime settings for TeleVox MCP."""

    api_id: int
    api_hash: str
    session_path: str
    target_user_id: int

    # Local Kokoro TTS
    tts_model: str = DEFAULT_TTS_MODEL
    tts_repo_id: str = DEFAULT_TTS_REPO_ID
    tts_voice: str = DEFAULT_TTS_VOICE
    tts_lang_code: str = DEFAULT_TTS_LANG_CODE

    # Local faster-whisper STT
    whisper_model: str = DEFAULT_WHISPER_MODEL
    whisper_language: str = DEFAULT_WHISPER_LANGUAGE

    # Google Gemini LLM (optional; when empty, server falls back to transcribe-only)
    gemini_api_key: str = ""
    gemini_timeout: float = 15.0
    gemini_models: tuple[str, ...] = DEFAULT_GEMINI_MODELS
    gemini_system_prompt: str = DEFAULT_GEMINI_SYSTEM_PROMPT

    # Call / network settings
    proxy: tuple[str, str, int] | None = None
    answer_timeout: float = 45.0
    repeat_pause: float = 2.0
    max_message_length: int = 500
    state_dir: Path = field(default_factory=lambda: DEFAULT_STATE_DIR)

    # Voice activity detection
    vad: AudioDetectionConfig = field(default_factory=AudioDetectionConfig)


def load_env_files(*, cwd: Path | None = None) -> list[Path]:
    """Load `.env.telegram` and `.env` into `os.environ` without overriding existing vars.

    Precedence (highest to lowest):
      1. Existing process environment variables (`os.environ`)
      2. `<cwd>/.env.telegram`
      3. `<project_root>/.env.telegram`
      4. `<cwd>/.env`
      5. `<project_root>/.env`
    """
    try:
        from dotenv import load_dotenv
    except ImportError:
        return []

    base_cwd = cwd if cwd is not None else Path.cwd()
    candidates = [
        base_cwd / ".env.telegram",
        _PROJECT_ROOT / ".env.telegram",
        base_cwd / ".env",
        _PROJECT_ROOT / ".env",
    ]
    loaded: list[Path] = []
    seen: set[Path] = set()
    for env_path in candidates:
        try:
            resolved = env_path.resolve()
        except OSError:
            continue
        if resolved in seen or not env_path.is_file():
            continue
        seen.add(resolved)
        load_dotenv(dotenv_path=env_path, override=False)
        loaded.append(resolved)
    return loaded


def _require(name: str, missing: list[str]) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        missing.append(name)
    return value


def _parse_proxy(value: str) -> tuple[str, str, int]:
    parsed = urlparse(value)
    if not parsed.scheme or not parsed.hostname or not parsed.port:
        raise ConfigError(
            "TELEGRAM_PROXY must look like socks5://host:port or http://host:port, "
            f"got: {value!r}"
        )
    return (parsed.scheme, parsed.hostname, parsed.port)


def _parse_gemini_models() -> tuple[str, ...]:
    primary = os.environ.get("GEMINI_MODEL", "").strip()
    fallbacks_raw = os.environ.get("GEMINI_FALLBACK_MODELS", "").strip()
    if fallbacks_raw:
        fallbacks = tuple(m.strip() for m in fallbacks_raw.split(",") if m.strip())
    else:
        fallbacks = DEFAULT_GEMINI_MODELS

    ordered: list[str] = []
    if primary:
        ordered.append(primary)
    for model in fallbacks:
        if model not in ordered:
            ordered.append(model)
    return tuple(ordered) if ordered else DEFAULT_GEMINI_MODELS


def _parse_int_env(name: str, default: int, errors: list[str], *, min_value: int = 1) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
    except ValueError:
        errors.append(f"{name} must be an integer")
        return default
    if val < min_value:
        errors.append(f"{name} must be >= {min_value}")
        return default
    return val


def _parse_float_env(
    name: str, default: float, errors: list[str], *, min_value: float = 0.0, allow_equal: bool = True
) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        val = float(raw)
    except ValueError:
        errors.append(f"{name} must be a number")
        return default
    if allow_equal:
        if val < min_value:
            errors.append(f"{name} must be >= {min_value}")
            return default
    else:
        if val <= min_value:
            errors.append(f"{name} must be > {min_value}")
            return default
    return val


def load_settings(*, require_tts: bool = True, load_dotenv_files: bool = True) -> Settings:
    """Read and validate configuration from environment variables.

    `require_tts` is kept for compatibility with existing callers; local Kokoro
    TTS does not require an external API key.
    """
    _ = require_tts
    if load_dotenv_files:
        load_env_files()

    missing: list[str] = []
    api_id_raw = _require("TELEGRAM_API_ID", missing)
    api_hash = _require("TELEGRAM_API_HASH", missing)
    target_raw = _require("CALL_TARGET_USER_ID", missing)

    if missing:
        raise ConfigError(
            "Missing required environment variables: "
            + ", ".join(missing)
            + ". Copy `.env.example` to `.env` (or `.env.telegram`) and fill in your values."
        )

    errors: list[str] = []

    try:
        api_id = int(api_id_raw)
    except ValueError:
        api_id = 0
        errors.append("TELEGRAM_API_ID must be an integer")

    try:
        target_user_id = int(target_raw)
    except ValueError:
        target_user_id = 0
        errors.append("CALL_TARGET_USER_ID must be an integer Telegram user id")

    proxy: tuple[str, str, int] | None = None
    proxy_raw = os.environ.get("TELEGRAM_PROXY", "").strip()
    if proxy_raw:
        try:
            proxy = _parse_proxy(proxy_raw)
        except ConfigError as exc:
            errors.append(str(exc))

    answer_timeout = _parse_float_env(
        "CALL_ANSWER_TIMEOUT", 45.0, errors, min_value=0.0, allow_equal=False
    )
    repeat_pause = _parse_float_env(
        "CALL_REPEAT_PAUSE", 2.0, errors, min_value=0.0, allow_equal=True
    )
    max_message_length = _parse_int_env(
        "MAX_MESSAGE_LENGTH", 500, errors, min_value=1
    )
    gemini_timeout = _parse_float_env(
        "GEMINI_TIMEOUT", 15.0, errors, min_value=0.0, allow_equal=False
    )

    vad = AudioDetectionConfig(
        rms_threshold=_parse_float_env(
            "INCOMING_SPEECH_RMS_THRESHOLD",
            DEFAULT_SPEECH_RMS_THRESHOLD,
            errors,
            min_value=1.0,
        ),
        start_frames=_parse_int_env(
            "SPEECH_START_FRAMES", DEFAULT_SPEECH_START_FRAMES, errors, min_value=1
        ),
        silence_end_ms=_parse_int_env(
            "SILENCE_END_MS", DEFAULT_SILENCE_END_MS, errors, min_value=100
        ),
        silence_tail_keep_ms=_parse_int_env(
            "SILENCE_TAIL_KEEP_MS", DEFAULT_SILENCE_TAIL_KEEP_MS, errors, min_value=0
        ),
        min_speech_ms=_parse_int_env(
            "MIN_SPEECH_MS", DEFAULT_MIN_SPEECH_MS, errors, min_value=100
        ),
        max_segment_ms=_parse_int_env(
            "MAX_SEGMENT_MS", DEFAULT_MAX_SEGMENT_MS, errors, min_value=1000
        ),
        pre_roll_frames=_parse_int_env(
            "PRE_ROLL_FRAMES", DEFAULT_PRE_ROLL_FRAMES, errors, min_value=0
        ),
    )

    if errors:
        raise ConfigError("; ".join(errors))

    state_dir = Path(
        os.environ.get("STATE_DIR", str(DEFAULT_STATE_DIR))
    ).expanduser()

    session_path = os.environ.get(
        "TELEGRAM_SESSION_PATH",
        str(state_dir / "telegram"),
    ).strip()

    gemini_api_key = (
        os.environ.get("GEMINI_API_KEY", "").strip()
        or os.environ.get("GOOGLE_API_KEY", "").strip()
    )
    gemini_system_prompt = (
        os.environ.get("GEMINI_SYSTEM_PROMPT", "").strip()
        or DEFAULT_GEMINI_SYSTEM_PROMPT
    )

    tts_voice = (
        os.environ.get("KOKORO_VOICE", "").strip() or DEFAULT_TTS_VOICE
    )
    tts_lang_code = (
        os.environ.get("KOKORO_LANG_CODE", "").strip() or DEFAULT_TTS_LANG_CODE
    )
    tts_repo_id = (
        os.environ.get("KOKORO_REPO_ID", "").strip() or DEFAULT_TTS_REPO_ID
    )

    whisper_model = (
        os.environ.get("WHISPER_MODEL_SIZE", "").strip() or DEFAULT_WHISPER_MODEL
    )
    whisper_language = (
        os.environ.get("WHISPER_LANGUAGE", "").strip() or DEFAULT_WHISPER_LANGUAGE
    )

    return Settings(
        api_id=api_id,
        api_hash=api_hash,
        session_path=session_path,
        target_user_id=target_user_id,
        tts_model=DEFAULT_TTS_MODEL,
        tts_repo_id=tts_repo_id,
        tts_voice=tts_voice,
        tts_lang_code=tts_lang_code,
        whisper_model=whisper_model,
        whisper_language=whisper_language,
        gemini_api_key=gemini_api_key,
        gemini_timeout=gemini_timeout,
        gemini_models=_parse_gemini_models(),
        gemini_system_prompt=gemini_system_prompt,
        proxy=proxy,
        answer_timeout=answer_timeout,
        repeat_pause=repeat_pause,
        max_message_length=max_message_length,
        state_dir=state_dir,
        vad=vad,
    )
