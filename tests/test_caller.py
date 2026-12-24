"""Unit tests for televox_mcp.caller lifecycle, filtering, and cleanup."""
from __future__ import annotations

import asyncio
import unittest
from unittest import mock

from pytgcalls.types import Device, Direction, Frame, StreamFrames

from televox_mcp.caller import TelegramCaller
from televox_mcp.config import Settings


def _settings(gemini_key: str = "test-key") -> Settings:
    return Settings(
        api_id=123,
        api_hash="hash",
        session_path="dummy_session",
        target_user_id=777,
        gemini_api_key=gemini_key,
    )


class TestTelegramCaller(unittest.IsolatedAsyncioTestCase):
    async def test_initial_status_is_idle(self) -> None:
        c = TelegramCaller(_settings())
        st = c.get_status()
        self.assertEqual(st["state"], "idle")
        self.assertFalse(st["in_call"])
        self.assertEqual(st["turns_completed"], 0)

    async def test_await_or_call_ended_respects_hangup_and_futures(self) -> None:
        c = TelegramCaller(_settings())
        ended = asyncio.Event()

        ok, val = await c._await_or_call_ended(asyncio.to_thread(lambda: 42), ended)
        self.assertTrue(ok)
        self.assertEqual(val, 42)

        loop = asyncio.get_running_loop()
        ok_fut, val_fut = await c._await_or_call_ended(
            loop.run_in_executor(None, lambda: "future-ok"), ended
        )
        self.assertTrue(ok_fut)
        self.assertEqual(val_fut, "future-ok")

        ended.set()
        ran = False

        async def _should_not_run() -> None:
            nonlocal ran
            ran = True

        ok_skip, res_skip = await c._await_or_call_ended(_should_not_run(), ended)
        self.assertFalse(ok_skip)
        self.assertIsNone(res_skip)
        self.assertFalse(ran)

    async def test_on_update_filters_device_and_gates_turn_active(self) -> None:
        c = TelegramCaller(_settings())
        fake_det = mock.Mock()
        fake_det.feed.return_value = (False, None)
        c._listening_calls.add(777)
        c._detectors[777] = fake_det
        c._frame_counts[777] = 0

        speaker_update = StreamFrames(
            777,
            Direction.INCOMING,
            Device.SPEAKER,
            [Frame(1, b"\x00" * 960, Frame.Info())],
        )
        await c._on_update(None, speaker_update)  # type: ignore[arg-type]
        fake_det.feed.assert_not_called()

        mic_update = StreamFrames(
            777,
            Direction.INCOMING,
            Device.MICROPHONE,
            [Frame(1, b"\x00" * 960, Frame.Info())],
        )
        c._turn_active.add(777)
        await c._on_update(None, mic_update)  # type: ignore[arg-type]
        fake_det.feed.assert_not_called()

        c._turn_active.discard(777)
        await c._on_update(None, mic_update)  # type: ignore[arg-type]
        fake_det.feed.assert_called_once()
        self.assertEqual(c._frame_counts[777], 1)

    async def test_end_active_call_clears_history_and_workers(self) -> None:
        c = TelegramCaller(_settings())
        ended_ev = asyncio.Event()
        c._active_user_id = 777
        c._state = "listening"
        c._call_ended[777] = ended_ev
        c._listening_calls.add(777)
        c._conversations[777] = [{"role": "user", "parts": [{"text": "secret"}]}]
        c._opening_texts[777] = "Hello"
        q: asyncio.Queue[bytes | None] = asyncio.Queue()
        c._segment_queues[777] = q
        c._worker_tasks[777] = asyncio.create_task(c._conversation_worker(777, q))

        res = await c.end_active_call()
        self.assertTrue(res["ended"])
        self.assertTrue(ended_ev.is_set())
        self.assertEqual(res["state"], "idle")
        self.assertNotIn(777, c._conversations)
        self.assertNotIn(777, c._opening_texts)
        self.assertNotIn(777, c._worker_tasks)


if __name__ == "__main__":
    unittest.main()
