"""TeleVox MCP stdio server.

Exposes:
- `make_call` (blocking call + opening TTS + two-way Gemini voice conversation)
- `send_message` (plain Telegram text message)
- `start_voice_conversation` (non-blocking background voice conversation)
- `end_call` (terminate active call and clean up workers)
- `get_call_status` (live call metrics and last transcript/reply)

stdout is reserved exclusively for MCP JSON-RPC messages; all logs go to stderr.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from mcp.server import MCPServer

from . import __version__
from .audio.playback import ffmpeg_available
from .caller import TelegramCaller
from .config import ConfigError, Settings, load_settings
from .tools import register_call_tools, register_message_tools

logger = logging.getLogger(__name__)

_caller: TelegramCaller | None = None


def _get_caller(settings: Settings) -> TelegramCaller:
    global _caller
    if _caller is None:
        _caller = TelegramCaller(settings)
    return _caller


def _get_existing_caller() -> TelegramCaller | None:
    return _caller


@asynccontextmanager
async def _lifespan(_: MCPServer) -> AsyncIterator[None]:
    if not ffmpeg_available():
        logger.warning(
            "ffmpeg/ffprobe not found in PATH — voice calls will fail until installed"
        )
    try:
        cfg = load_settings(require_tts=False)
        if not cfg.gemini_api_key:
            logger.warning(
                "No GEMINI_API_KEY / GOOGLE_API_KEY set — voice calls will run in "
                "transcribe-only mode (no AI replies)"
            )
    except ConfigError as exc:
        logger.warning("Startup configuration check warning: %s", exc)
    try:
        yield None
    finally:
        global _caller
        if _caller is not None:
            await _caller.aclose()
            _caller = None
        logger.info("televox-mcp stopped")


server = MCPServer(
    name="televox-mcp",
    version=__version__,
    instructions=(
        "Give AI agents the ability to make and participate in Telegram voice calls. "
        "Use `make_call` for a blocking call with spoken opening and live two-way "
        "Gemini voice conversation, `start_voice_conversation` to run a conversation "
        "in the background alongside `get_call_status` and `end_call`, and "
        "`send_message` for plain Telegram texts."
    ),
    lifespan=_lifespan,
)

register_call_tools(server, _get_caller, _get_existing_caller)
register_message_tools(server, _get_caller)
