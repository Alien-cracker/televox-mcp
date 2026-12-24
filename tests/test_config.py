"""Unit tests for televox_mcp.config."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from televox_mcp.config import (
    DEFAULT_GEMINI_MODELS,
    ConfigError,
    load_env_files,
    load_settings,
)


class TestConfig(unittest.TestCase):
    def _clean_env(self) -> dict[str, str]:
        return {}

    def test_missing_required_raises_useful_error(self) -> None:
        with mock.patch.dict(os.environ, self._clean_env(), clear=True):
            with self.assertRaises(ConfigError) as ctx:
                load_settings(load_dotenv_files=False)
            msg = str(ctx.exception)
            self.assertIn("TELEGRAM_API_ID", msg)
            self.assertIn("TELEGRAM_API_HASH", msg)
            self.assertIn("CALL_TARGET_USER_ID", msg)

    def test_valid_minimal_settings_without_gemini(self) -> None:
        env = {
            "TELEGRAM_API_ID": "12345",
            "TELEGRAM_API_HASH": "abc123",
            "CALL_TARGET_USER_ID": "99999",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            s = load_settings(load_dotenv_files=False)
            self.assertEqual(s.api_id, 12345)
            self.assertEqual(s.target_user_id, 99999)
            self.assertEqual(s.gemini_api_key, "")
            self.assertEqual(s.gemini_models, DEFAULT_GEMINI_MODELS)
            self.assertEqual(s.tts_repo_id, "hexgrad/Kokoro-82M")
            self.assertEqual(s.whisper_model, "tiny")

    def test_invalid_numbers_and_proxy_raise(self) -> None:
        env = {
            "TELEGRAM_API_ID": "not-an-int",
            "TELEGRAM_API_HASH": "abc",
            "CALL_TARGET_USER_ID": "bad-id",
            "TELEGRAM_PROXY": "invalid-proxy",
            "CALL_ANSWER_TIMEOUT": "-5",
            "GEMINI_TIMEOUT": "0",
            "INCOMING_SPEECH_RMS_THRESHOLD": "0",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaises(ConfigError) as ctx:
                load_settings(load_dotenv_files=False)
            msg = str(ctx.exception)
            self.assertIn("TELEGRAM_API_ID", msg)
            self.assertIn("CALL_TARGET_USER_ID", msg)
            self.assertIn("TELEGRAM_PROXY", msg)
            self.assertIn("CALL_ANSWER_TIMEOUT", msg)
            self.assertIn("GEMINI_TIMEOUT", msg)

    def test_gemini_model_ordering_and_google_alias(self) -> None:
        env = {
            "TELEGRAM_API_ID": "123",
            "TELEGRAM_API_HASH": "h",
            "CALL_TARGET_USER_ID": "456",
            "GOOGLE_API_KEY": "dummy-key",
            "GEMINI_MODEL": "custom-primary",
            "GEMINI_FALLBACK_MODELS": "fallback-a, custom-primary, fallback-b",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            s = load_settings(load_dotenv_files=False)
            self.assertEqual(s.gemini_api_key, "dummy-key")
            self.assertEqual(s.gemini_models, ("custom-primary", "fallback-a", "fallback-b"))

    def test_env_file_precedence_no_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / ".env.telegram").write_text(
                "TELEGRAM_API_ID=111\nTELEGRAM_API_HASH=from_tg\n",
                encoding="utf-8",
            )
            (p / ".env").write_text(
                "TELEGRAM_API_ID=222\nCALL_TARGET_USER_ID=333\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"TELEGRAM_API_ID": "999"}, clear=True):
                loaded = load_env_files(cwd=p)
                self.assertTrue(len(loaded) >= 2)
                self.assertEqual(os.environ["TELEGRAM_API_ID"], "999")
                self.assertEqual(os.environ["TELEGRAM_API_HASH"], "from_tg")
                self.assertEqual(os.environ["CALL_TARGET_USER_ID"], "333")


if __name__ == "__main__":
    unittest.main()
