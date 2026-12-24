"""Async Google Gemini REST provider with model failover and isolated history.

Uses the `x-goog-api-key` header (never URL query parameters) and logs only
HTTP status codes or exception class names so API keys cannot leak into logs.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from ..config import DEFAULT_GEMINI_MODELS, DEFAULT_GEMINI_SYSTEM_PROMPT
from .kokoro import sanitize_text

logger = logging.getLogger(__name__)

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
MAX_HISTORY_MESSAGES = 20


class GeminiClient:
    """Calls Gemini `generateContent` with automatic failover across configured models."""

    def __init__(
        self,
        api_key: str,
        models: tuple[str, ...] = DEFAULT_GEMINI_MODELS,
        *,
        timeout: float = 15.0,
        system_prompt: str = DEFAULT_GEMINI_SYSTEM_PROMPT,
        max_output_tokens: int = 160,
        temperature: float = 0.6,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key.strip()
        self.models = models or DEFAULT_GEMINI_MODELS
        self.timeout = timeout
        self.system_prompt = system_prompt.strip() or DEFAULT_GEMINI_SYSTEM_PROMPT
        self.max_output_tokens = max_output_tokens
        self.temperature = temperature
        self._http_client = http_client
        self._managed_client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._http_client is not None:
            return self._http_client
        if self._managed_client is None or self._managed_client.is_closed:
            self._managed_client = httpx.AsyncClient(timeout=self.timeout)
        return self._managed_client

    async def aclose(self) -> None:
        """Close the managed keep-alive HTTP client if one was created."""
        if self._managed_client is not None and not self._managed_client.is_closed:
            await self._managed_client.aclose()
        self._managed_client = None

    @property
    def configured(self) -> bool:
        """Return True when an API key is available."""
        return bool(self.api_key)

    def build_system_instruction(
        self,
        *,
        opening_text: str = "",
        custom_prompt: str | None = None,
    ) -> str:
        """Build the spoken-conversation system instruction for a call."""
        base = (custom_prompt or self.system_prompt).strip()
        opening = opening_text.strip()
        if opening:
            return f'{base}\nYou already greeted the user by saying: "{opening}"'
        return base

    async def generate_reply(
        self,
        user_text: str,
        history: list[dict[str, Any]],
        *,
        opening_text: str = "",
        custom_prompt: str | None = None,
    ) -> str | None:
        """Send `user_text` with `history` to Gemini and append both turns on success."""
        if not self.configured:
            return None

        contents = history[-MAX_HISTORY_MESSAGES:] + [
            {"role": "user", "parts": [{"text": user_text}]}
        ]
        payload: dict[str, Any] = {
            "system_instruction": {
                "parts": [
                    {
                        "text": self.build_system_instruction(
                            opening_text=opening_text,
                            custom_prompt=custom_prompt,
                        )
                    }
                ]
            },
            "contents": contents,
            "generationConfig": {
                "temperature": self.temperature,
                "maxOutputTokens": self.max_output_tokens,
            },
        }
        headers = {"x-goog-api-key": self.api_key}
        client = self._get_client()
        for model_name in self.models:
            url = f"{GEMINI_API_BASE}/{model_name}:generateContent"
            try:
                resp = await client.post(url, json=payload, headers=headers)
                if resp.status_code != 200:
                    logger.warning(
                        "Gemini model %s returned HTTP %d",
                        model_name,
                        resp.status_code,
                    )
                    continue
                data = resp.json()
                candidates = data.get("candidates", [])
                if not candidates:
                    logger.warning("Gemini model %s returned no candidates", model_name)
                    continue
                parts = candidates[0].get("content", {}).get("parts", [])
                raw_text = " ".join(
                    str(p.get("text", "")).strip() for p in parts if p.get("text")
                ).strip()
                clean_text = sanitize_text(raw_text)
                if not clean_text:
                    logger.warning("Gemini model %s returned empty text", model_name)
                    continue

                history.append({"role": "user", "parts": [{"text": user_text}]})
                history.append({"role": "model", "parts": [{"text": clean_text}]})
                if len(history) > MAX_HISTORY_MESSAGES:
                    del history[:-MAX_HISTORY_MESSAGES]

                logger.info("GEMINI RESPONSE (%s): %s", model_name, clean_text)
                return clean_text
            except httpx.TimeoutException:
                logger.warning("Gemini request timed out for model %s", model_name)
            except Exception as exc:
                logger.warning(
                    "Gemini request failed for model %s: %s",
                    model_name,
                    type(exc).__name__,
                )
        return None
