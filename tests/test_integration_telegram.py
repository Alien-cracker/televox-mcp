"""Opt-in real Telegram integration test (rings your configured target user!).

Run only explicitly:
    TELEVOX_RUN_INTEGRATION=1 python -m unittest tests/test_integration_telegram.py -v
"""
from __future__ import annotations

import os
import unittest

from televox_mcp.config import load_settings
from televox_mcp.providers.kokoro import synthesize


@unittest.skipUnless(
    os.environ.get("TELEVOX_RUN_INTEGRATION") == "1",
    "Set TELEVOX_RUN_INTEGRATION=1 to place a real Telegram call.",
)
class TestLiveTelegramCall(unittest.IsolatedAsyncioTestCase):
    async def test_live_make_call(self) -> None:
        from televox_mcp.caller import TelegramCaller

        settings = load_settings()
        audio = await synthesize(
            settings,
            "Hello! This is a TeleVox MCP live integration test. Say a sentence and hang up.",
        )
        caller = TelegramCaller(settings)
        try:
            res = await caller.call_and_play(audio, repeat=1, opening_text="TeleVox live test.")
            self.assertIn(res.status, ("answered", "no_answer", "declined", "busy"))
        finally:
            await caller.aclose()
            audio.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
