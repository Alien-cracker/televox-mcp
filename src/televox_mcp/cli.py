"""Command-line entry point for TeleVox MCP.

    televox-mcp           # run the MCP server on stdio (default)
    televox-mcp serve     # run the MCP server on stdio
    televox-mcp login     # one-time interactive Telegram user-account sign-in
    televox-mcp check     # verify config, ffmpeg, session, target user, TTS, Gemini
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import sys
from pathlib import Path
from typing import Any

from .config import ConfigError


def _setup_logging() -> None:
    # stderr ONLY: stdout is strictly reserved for MCP JSON-RPC in stdio mode.
    logging.basicConfig(
        stream=sys.stderr,
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    for noisy in ("telethon", "pytgcalls", "httpx"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    logging.getLogger("ntgcalls").setLevel(logging.ERROR)


def _display_name(user: Any) -> str:
    name = " ".join(
        part
        for part in (getattr(user, "first_name", None), getattr(user, "last_name", None))
        if part
    )
    username = getattr(user, "username", None)
    if username:
        name = f"{name} (@{username})" if name else f"@{username}"
    return name or "?"


async def _login() -> None:
    from telethon import TelegramClient

    from .config import load_settings

    settings = load_settings(require_tts=False)
    Path(settings.session_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
    client = TelegramClient(
        settings.session_path, settings.api_id, settings.api_hash, proxy=settings.proxy
    )
    await client.start()  # type: ignore[misc]
    me = await client.get_me()
    print(f"Signed in as {getattr(me, 'first_name', '')} (id={me.id})")
    print(f"Session saved to {settings.session_path}.session")
    if me.id == settings.target_user_id:
        print(
            "WARNING: CALL_TARGET_USER_ID is this same account. "
            "Telegram cannot call itself — use a separate account for the caller."
        )
    await client.disconnect()  # type: ignore[misc]


async def _check() -> int:
    """Verify everything needed for a real Telegram voice call without ringing anyone."""
    from telethon import TelegramClient

    from .audio.playback import ffmpeg_available
    from .config import load_settings
    from .providers.kokoro import TTSError, synthesize

    results: dict[str, str] = {}

    def report(name: str, status: str, detail: str) -> None:
        results[name] = status
        print(f"{status:<5}{name:<10}{detail}")

    settings = None
    try:
        settings = load_settings()
    except ConfigError as exc:
        report("config", "FAIL", str(exc))
    else:
        report("config", "OK", "all required variables set")

    if ffmpeg_available():
        report("ffmpeg", "OK", "ffmpeg and ffprobe found in PATH")
    else:
        report(
            "ffmpeg",
            "FAIL",
            "ffmpeg/ffprobe not found in PATH — install ffmpeg",
        )

    if settings is None:
        for name in ("session", "target", "tts", "gemini"):
            report(name, "SKIP", "fix the configuration first")
    else:
        me: Any = None
        client = TelegramClient(
            settings.session_path, settings.api_id, settings.api_hash, proxy=settings.proxy
        )
        try:
            await asyncio.wait_for(client.connect(), timeout=30)
            if await client.is_user_authorized():
                me = await client.get_me()
                report("session", "OK", f"signed in as {_display_name(me)}")
            else:
                report(
                    "session",
                    "FAIL",
                    f"session at '{settings.session_path}' is not authorized — "
                    "run `televox-mcp login`",
                )
        except asyncio.TimeoutError:
            report(
                "session",
                "FAIL",
                "timed out connecting to Telegram — set TELEGRAM_PROXY if needed",
            )
        except Exception as exc:
            report("session", "FAIL", f"cannot connect to Telegram: {exc!r}")

        if me is None:
            report("target", "SKIP", "needs an authorized session")
        elif me.id == settings.target_user_id:
            report(
                "target",
                "FAIL",
                "CALL_TARGET_USER_ID is the server's own account — Telegram cannot call itself",
            )
        else:
            try:
                entity = await client.get_entity(settings.target_user_id)
                if getattr(entity, "bot", False):
                    report("target", "FAIL", "target user is a bot — bots cannot receive calls")
                else:
                    report("target", "OK", f"can call {_display_name(entity)}")
            except Exception as exc:
                report(
                    "target",
                    "FAIL",
                    f"cannot resolve target user ({type(exc).__name__}) — message the server account once or add to contacts",
                )

        with contextlib.suppress(Exception):
            await client.disconnect()

        try:
            audio = await synthesize(settings, "This is a TeleVox configuration check.")
            size = audio.stat().st_size
            audio.unlink(missing_ok=True)
            report("tts", "OK", f"{settings.tts_repo_id} synthesized {size} bytes")
        except TTSError as exc:
            report("tts", "FAIL", str(exc))
        except Exception as exc:
            report("tts", "FAIL", repr(exc))

        if settings.gemini_api_key:
            report(
                "gemini",
                "OK",
                f"API key configured (models: {', '.join(settings.gemini_models)})",
            )
        else:
            report(
                "gemini",
                "WARN",
                "GEMINI_API_KEY / GOOGLE_API_KEY not set — calls will run transcribe-only",
            )

    failed = [name for name, status in results.items() if status == "FAIL"]
    ran = sum(1 for status in results.items() if status[1] != "SKIP")
    print()
    if failed:
        print(f"{len(failed)} of {ran} checks failed: {', '.join(failed)}")
        return 1
    print("All required checks passed — ready to place calls.")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="televox-mcp",
        description="TeleVox MCP: AI-powered Telegram voice calls and conversations.",
    )
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="run the MCP server on stdio (default)")
    sub.add_parser(
        "login",
        help="one-time interactive Telegram user-account sign-in (creates session file)",
    )
    sub.add_parser(
        "check",
        aliases=["doctor"],
        help="verify config, ffmpeg, session, target user, TTS, and Gemini config",
    )
    args = parser.parse_args()

    if args.command in ("check", "doctor"):
        os.environ.setdefault("LOG_LEVEL", "WARNING")
    _setup_logging()

    try:
        if args.command == "login":
            asyncio.run(_login())
        elif args.command in ("check", "doctor"):
            sys.exit(asyncio.run(_check()))
        else:
            from .server import server

            server.run(transport="stdio")
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
