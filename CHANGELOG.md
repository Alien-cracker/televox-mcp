# Changelog

All notable changes to **TeleVox MCP** are documented in this file.

## [0.1.0] - 2026-12-24

### Added
- Standalone `src`-layout Python package (`televox-mcp` / `televox_mcp`) extracted from `telegram-call-mcp`.
- Modular architecture: `audio/` (`capture`, `detector`, `playback`), `providers/` (`gemini`, `whisper`, `kokoro`), and `tools/` (`calls`, `messages`).
- CLI entry point `televox-mcp` supporting `serve` (default), `login`, and `check` (alias: `doctor`).
- Backward-compatible MCP tools: `make_call` and `send_message`.
- New real-time MCP tools: `start_voice_conversation`, `end_call`, and `get_call_status`.
- Verified Telegram P2P incoming audio capture via `calls.record()` (`48 kHz`, mono, `s16le`, `10 ms` / `960 B` frames on `Direction.INCOMING` + `Device.MICROPHONE`).
- RMS-based `SpeechTurnDetector` with pre-roll buffer, minimum speech duration, end-of-turn silence detection, max segment cap, and hang-up flush (with Python 3.13+ fallback when `audioop` is absent).
- Local `faster-whisper` (`cpu`, `int8`) singleton transcriber with FFmpeg `16 kHz` mono WAV conversion and confidence filtering.
- Async `httpx` Google Gemini REST client using `x-goog-api-key` header, automatic model failover, and isolated per-call conversation history cleared on call end.
- Local Kokoro-82M TTS provider (`repo_id="hexgrad/Kokoro-82M"`, `stdout` redirected to `stderr` for clean MCP stdio JSON-RPC).
- Turn gating and post-playback echo guard (`0.35s`) preventing self-transcription and overlapping replies.
- Unit test suite (config, audio, providers, caller lifecycle, MCP tool schemas & stdio cleanliness) plus opt-in stdio JSON-RPC live integration test.
- Documentation (`README.md`, `docs/ARCHITECTURE.md`, `docs/TROUBLESHOOTING.md`, `docs/LICENSES.md`, `docs/RELEASE_NOTES_v0.1.0.md`, `CONTRIBUTING.md`) and MCP client config examples.
- Reusable keep-alive `httpx.AsyncClient` in `GeminiClient` with explicit `aclose()`.
- Structured per-turn `TURN_TIMING` latency logging (`whisper_ms`, `gemini_ms`, `kokoro_ms`, `time_to_first_audio_ms`, `total_turn_ms`).
- Diagnostic logging for short/quiet speech candidates discarded by `SpeechTurnDetector` (`last_discard_reason`).

### Fixed
- Cleaned up temporary `call_audio` WAV files on early call setup failures (`TimedOutAnswer`, `TimeoutError`, `CallBusy`, `CallDeclined`, `CallDiscarded`).
- Ensured `TelegramCaller.aclose()` awaits/cancels background call tasks, stops active `ntgcalls` bindings before disconnecting Telethon, and closes the Gemini HTTP client.
