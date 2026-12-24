"""MCP messaging tool: send_message."""
from __future__ import annotations

import logging
from typing import Annotated, Callable, TypedDict

from mcp.server import MCPServer
from pydantic import Field

from ..caller import SessionNotAuthorizedError, TelegramCaller
from ..config import ConfigError, Settings, load_settings

logger = logging.getLogger(__name__)


class MessageOutcome(TypedDict):
    """Structured result of sending a plain Telegram text message."""

    status: str  # sent
    detail: str


def register_message_tools(
    server: MCPServer,
    get_caller: Callable[[Settings], TelegramCaller],
) -> None:
    """Register Telegram text-messaging MCP tools on `server`."""

    @server.tool()
    async def send_message(
        message: Annotated[
            str,
            Field(
                description=(
                    "Plain text to deliver verbatim to the configured Telegram user. "
                    "Links, identifiers, and full context are allowed."
                ),
                min_length=1,
                max_length=4000,
            ),
        ],
    ) -> MessageOutcome:
        """Send a plain Telegram text message without placing a voice call."""
        try:
            settings = load_settings(require_tts=False)
        except ConfigError as exc:
            raise RuntimeError(str(exc)) from exc

        caller = get_caller(settings)
        try:
            await caller.send_text(message)
        except SessionNotAuthorizedError as exc:
            raise RuntimeError(str(exc)) from exc
        except Exception as exc:
            raise RuntimeError(
                f"Failed to send the Telegram message: {exc!r}. "
                "Run `televox-mcp check` to diagnose the setup."
            ) from exc

        logger.info("send_message delivered %d chars", len(message))
        return MessageOutcome(
            status="sent",
            detail=f"text message sent ({len(message)} chars)",
        )
