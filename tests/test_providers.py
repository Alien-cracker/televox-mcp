"""Unit tests for televox_mcp.providers (Gemini, Whisper, Kokoro) using mocks."""
from __future__ import annotations

import asyncio
import io
import sys
import types
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest import mock

import httpx
import numpy as np

from televox_mcp.providers.gemini import GeminiClient
from televox_mcp.providers.kokoro import sanitize_text, synthesize
from televox_mcp.providers.whisper import WhisperTranscriber


@dataclass
class _FakeSegment:
    text: str
    avg_logprob: float = -0.3
    no_speech_prob: float = 0.05


class TestGeminiProvider(unittest.IsolatedAsyncioTestCase):
    async def test_unconfigured_returns_none(self) -> None:
        g = GeminiClient(api_key="")
        self.assertFalse(g.configured)
        reply = await g.generate_reply("hello", [])
        self.assertIsNone(reply)

    async def test_failover_header_auth_and_history(self) -> None:
        seen_urls: list[str] = []
        seen_headers: list[str] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            seen_urls.append(str(request.url))
            seen_headers.append(request.headers.get("x-goog-api-key", ""))
            if "primary-model" in str(request.url):
                return httpx.Response(503, json={"error": "busy"})
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [{"text": "**Hello!** Visit https://example.com"}]
                            }
                        }
                    ]
                },
            )

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as http:
            g = GeminiClient(
                api_key="secret-test-key",
                models=("primary-model", "backup-model"),
                http_client=http,
            )
            history: list[dict] = []
            reply = await g.generate_reply("Hi there", history, opening_text="Welcome!")
            self.assertEqual(reply, "Hello! Visit")
            self.assertEqual(len(history), 2)
            self.assertEqual(history[0]["role"], "user")
            self.assertEqual(history[1]["role"], "model")
            # Key sent via header, NEVER in URL query string.
            self.assertTrue(all("secret-test-key" not in u for u in seen_urls))
            self.assertTrue(all(h == "secret-test-key" for h in seen_headers))
            self.assertIn("primary-model", seen_urls[0])
            self.assertIn("backup-model", seen_urls[1])

    async def test_timeout_returns_none_without_mutating_history(self) -> None:
        async def handler(_: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timed out")

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            g = GeminiClient(api_key="k", models=("m1",), http_client=http)
            history: list[dict] = []
            reply = await g.generate_reply("Hello", history)
            self.assertIsNone(reply)
            self.assertEqual(history, [])

    async def test_managed_client_reused_and_closed(self) -> None:
        g = GeminiClient(api_key="k", models=("m1",))
        c1 = g._get_client()
        c2 = g._get_client()
        self.assertIs(c1, c2)
        await g.aclose()
        self.assertTrue(c1.is_closed)
        self.assertIsNone(g._managed_client)


class TestWhisperProvider(unittest.TestCase):
    def test_confidence_filter(self) -> None:
        self.assertTrue(WhisperTranscriber.is_confident("Hello", -0.4, 0.1))
        self.assertFalse(WhisperTranscriber.is_confident("", -0.1, 0.0))
        self.assertFalse(WhisperTranscriber.is_confident("noise", -2.0, 0.1))
        self.assertFalse(WhisperTranscriber.is_confident("silence", -0.2, 0.95))

    def test_transcribe_uses_singleton_and_cleans_temp_files(self) -> None:
        fake_model = mock.Mock()
        fake_model.transcribe.return_value = (
            [_FakeSegment("Hello world", avg_logprob=-0.25, no_speech_prob=0.02)],
            None,
        )
        t = WhisperTranscriber(model_size="tiny", language="en")
        t._model = fake_model

        created: list[Path] = []

        def fake_convert(_: bytes) -> tuple[Path, Path]:
            src = Path("fake_src_televox_test.wav")
            dst = Path("fake_dst_televox_test.wav")
            src.write_bytes(b"0")
            dst.write_bytes(b"0")
            created.extend([src, dst])
            return src, dst

        with mock.patch("televox_mcp.providers.whisper.convert_pcm_to_16k_wav", fake_convert):
            text, lp, nsp = t.transcribe_pcm_sync(b"\x00" * 960)
        self.assertEqual(text, "Hello world")
        self.assertAlmostEqual(lp, -0.25)
        self.assertAlmostEqual(nsp, 0.02)
        self.assertTrue(all(not p.exists() for p in created))


class TestKokoroProvider(unittest.IsolatedAsyncioTestCase):
    def test_sanitize_text(self) -> None:
        cleaned = sanitize_text("**Hi!** See https://example.com #1 01234567-89ab-cdef-0123-456789abcdef 🚀")
        self.assertNotIn("https://", cleaned)
        self.assertNotIn("**", cleaned)
        self.assertNotIn("01234567", cleaned)
        self.assertIn("Hi!", cleaned)

    async def test_synthesize_passes_repo_id_and_keeps_stdout_clean(self) -> None:
        captured_kwargs: dict = {}

        class _FakePipeline:
            def __init__(self, lang_code: str, repo_id: str | None = None) -> None:
                captured_kwargs["lang_code"] = lang_code
                captured_kwargs["repo_id"] = repo_id
                print("fake third-party warning")  # Must be redirected to stderr!

            def __call__(self, text: str, voice: str = "af_heart"):
                print("fake synth print")
                yield ("", "", np.zeros(2400, dtype=np.float32))

        fake_mod = types.SimpleNamespace(KPipeline=_FakePipeline)
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        with mock.patch.dict(sys.modules, {"kokoro": fake_mod}), \
             mock.patch("televox_mcp.providers.kokoro._kokoro_pipelines", {}), \
             mock.patch.object(sys, "stdout", stdout_buf), \
             mock.patch.object(sys, "stderr", stderr_buf):
            wav_path = await synthesize(None, "Hello test.")
        try:
            self.assertEqual(captured_kwargs["repo_id"], "hexgrad/Kokoro-82M")
            self.assertEqual(stdout_buf.getvalue(), "")
            self.assertIn("fake third-party warning", stderr_buf.getvalue())
            self.assertTrue(wav_path.exists())
            self.assertGreater(wav_path.stat().st_size, 44)
        finally:
            wav_path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
