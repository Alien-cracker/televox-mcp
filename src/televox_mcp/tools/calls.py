"""MCP voice-calling tools: make_call, start_voice_conversation, end_call, get_call_status."""
from __future__ import annotations

import logging
from typing import Annotated, Callable, TypedDict

from mcp.server import MCPServer
from pydantic import Field

from ..audio.playback import ffmpeg_available
from ..caller import CallResult, SessionNotAuthorizedError, TelegramCaller
from ..config import ConfigError, Settings, load_settings
from ..providers.kokoro import TTSError, sanitize_text, synthesize

logger = logging.getLogger(__name__)


class CallOutcome(TypedDict):
    """Structured result of a blocking `make_call` invocation."""

    status: str  # answered | no_answer | busy | declined | error
    detail: str
    message_spoken: str
    text_sent: bool


class StartConversationOutcome(TypedDict):
    """Structured result of launching a background two-way voice conversation."""

    status: str  # starting | already_in_call
    state: str
    mode: str
    message_spoken: str
    detail: str


class EndCallOutcome(TypedDict):
    """Structured result of requesting termination of the active call."""

    ended: bool
    state: str
    detail: str


class CallStatusOutcome(TypedDict):
    """Live snapshot of the active or most recent Telegram call."""

    state: str
    in_call: bool
    incoming_capture_active: bool
    frames_received: int
    turns_completed: int
    history_messages: int
    mode: str
    duration_seconds: float
    last_transcript: str
    last_ai_reply: str
    last_error: str


async def _prepare_opening_audio(
    settings: Settings,
    message: str,
) -> tuple[str, object]:
    if not ffmpeg_available():
        raise RuntimeError(
            "ffmpeg and ffprobe are required but were not found in PATH. "
            "Install ffmpeg (e.g. `winget install Gyan.FFmpeg`, `brew install ffmpeg`, "
            "or `apt install ffmpeg`)."
        )
    text = sanitize_text(message)
    if not text:
        raise ValueError(
            "message is empty after sanitization — provide plain speakable text"
        )
    if len(text) > settings.max_message_length:
        raise ValueError(
            f"Message is {len(text)} characters after sanitization, above the "
            f"{settings.max_message_length}-character limit — no call was placed. "
            "Shorten the message or raise MAX_MESSAGE_LENGTH."
        )
    try:
        audio = await synthesize(settings, text)
    except TTSError as exc:
        raise RuntimeError(f"Speech synthesis failed: {exc}") from exc
    return text, audio


def register_call_tools(
    server: MCPServer,
    get_caller: Callable[[Settings], TelegramCaller],
    get_existing_caller: Callable[[], TelegramCaller | None],
) -> None:
    """Register all voice-call MCP tools on `server`."""

    @server.tool()
    async def make_call(
        message: Annotated[
            str,
            Field(
                description=(
                    "Opening text to speak aloud via Kokoro TTS once the Telegram call "
                    "is answered. Plain speakable language only (markdown, URLs, emojis, "
                    "and long IDs are stripped)."
                ),
                min_length=1,
            ),
        ],
        details: Annotated[
            str | None,
            Field(
                description=(
                    "Optional full text sent to the user's Telegram chat right before "
                    "dialing so context is readable even if the call is missed. Defaults "
                    "to `message` when omitted."
                ),
            ),
        ] = None,
        repeat: Annotated[
            int,
            Field(
                description="How many times to speak the opening message before listening.",
                ge=1,
                le=5,
            ),
        ] = 1,
    ) -> CallOutcome:
        """Place a Telegram P2P voice call, speak an opening message, and converse.

        Blocks until the call ends. When `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) is
        configured, the server captures incoming speech, transcribes it with local
        faster-whisper, generates replies via Gemini with automatic model failover,
        and speaks them aloud using Kokoro TTS inside the same active call.
        """
        try:
            settings = load_settings()
        except ConfigError as exc:
            raise RuntimeError(str(exc)) from exc

        text, audio = await _prepare_opening_audio(settings, message)
        caller = get_caller(settings)
        try:
            result: CallResult = await caller.call_and_play(
                audio,  # type: ignore[arg-type]
                repeat=repeat,
                text=details or message,
                opening_text=text,
            )
        except SessionNotAuthorizedError as exc:
            raise RuntimeError(str(exc)) from exc
        finally:
            audio.unlink(missing_ok=True)  # type: ignore[attr-defined]

        logger.info("call finished: %s (%s)", result.status, result.detail)
        return CallOutcome(
            status=result.status,
            detail=result.detail or "",
            message_spoken=text,
            text_sent=result.text_sent,
        )

    @server.tool()
    async def start_voice_conversation(
        opening_message: Annotated[
            str,
            Field(
                description="Spoken opening greeting delivered once the recipient answers.",
                min_length=1,
            ),
        ],
        system_prompt: Annotated[
            str | None,
            Field(
                description=(
                    "Optional custom system instruction for Gemini during this call only "
                    "(falls back to GEMINI_SYSTEM_PROMPT or the default voice assistant prompt)."
                ),
            ),
        ] = None,
        details: Annotated[
            str | None,
            Field(
                description="Optional pre-call Telegram text message sent before dialing.",
            ),
        ] = None,
        repeat: Annotated[
            int,
            Field(
                description="How many times to speak the opening greeting.",
                ge=1,
                le=5,
            ),
        ] = 1,
    ) -> StartConversationOutcome:
        """Start a Telegram P2P two-way AI voice conversation in the background.

        Returns immediately once dialing begins so the MCP client can monitor the call
        with `get_call_status` or terminate it with `end_call`.
        """
        try:
            settings = load_settings()
        except ConfigError as exc:
            raise RuntimeError(str(exc)) from exc

        existing = get_existing_caller()
        if existing is not None:
            st = existing.get_status()
            if st["in_call"]:
                return StartConversationOutcome(
                    status="already_in_call",
                    state=st["state"],
                    mode=st["mode"],
                    message_spoken="",
                    detail="A Telegram call is already active. Use get_call_status or end_call.",
                )

        text, audio = await _prepare_opening_audio(settings, opening_message)
        caller = get_caller(settings)
        status = await caller.start_call_background(
            audio,  # type: ignore[arg-type]
            repeat=repeat,
            text=details or opening_message,
            opening_text=text,
            system_prompt=system_prompt,
        )
        if status.get("already_in_call"):
            audio.unlink(missing_ok=True)  # type: ignore[attr-defined]
            return StartConversationOutcome(
                status="already_in_call",
                state=status["state"],
                mode=status["mode"],
                message_spoken="",
                detail="A Telegram call is already active. Use get_call_status or end_call.",
            )
        return StartConversationOutcome(
            status="starting",
            state=status["state"],
            mode=status["mode"],
            message_spoken=text,
            detail="Background voice conversation started. Monitor with get_call_status or stop with end_call.",
        )

    @server.tool()
    async def end_call() -> EndCallOutcome:
        """End the currently active Telegram call and clean up all audio/AI workers."""
        caller = get_existing_caller()
        if caller is None:
            return EndCallOutcome(
                ended=False,
                state="idle",
                detail="no active call",
            )
        result = await caller.end_active_call()
        return EndCallOutcome(
            ended=bool(result.get("ended", False)),
            state=str(result.get("state", "idle")),
            detail=str(result.get("detail", "")),
        )

    @server.tool()
    async def get_call_status() -> CallStatusOutcome:
        """Return live status metrics for the active or most recent Telegram call."""
        caller = get_existing_caller()
        if caller is None:
            return CallStatusOutcome(
                state="idle",
                in_call=False,
                incoming_capture_active=False,
                frames_received=0,
                turns_completed=0,
                history_messages=0,
                mode="none",
                duration_seconds=0.0,
                last_transcript="",
                last_ai_reply="",
                last_error="",
            )
        st = caller.get_status()
        return CallStatusOutcome(
            state=str(st["state"]),
            in_call=bool(st["in_call"]),
            incoming_capture_active=bool(st["incoming_capture_active"]),
            frames_received=int(st["frames_received"]),
            turns_completed=int(st["turns_completed"]),
            history_messages=int(st["history_messages"]),
            mode=str(st["mode"]),
            duration_seconds=float(st["duration_seconds"]),
            last_transcript=str(st["last_transcript"]),
            last_ai_reply=str(st["last_ai_reply"]),
            last_error=str(st["last_error"]),
        )
