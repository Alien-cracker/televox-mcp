# TeleVox MCP Architecture

## Overview

TeleVox MCP wraps Telegram P2P voice calling (`Telethon` + `py-tgcalls==2.3.3` / `ntgcalls`), local speech-to-text (`faster-whisper`), local text-to-speech (`Kokoro-82M`), and cloud reasoning (`Google Gemini REST API`) inside a single MCP `stdio` server.

## Module Layout

| Package / Module | Responsibility |
| --- | --- |
| `televox_mcp.config` | Loads `.env.telegram` / `.env` (`override=False`), validates Telegram + numeric/VAD settings, exposes immutable `Settings`. |
| `televox_mcp.audio.capture` | Verified incoming P2P PCM constants (`48 kHz`, mono, `s16le`, `10 ms` / `960 B`) and FFmpeg conversion to `16 kHz` mono PCM WAV. |
| `televox_mcp.audio.detector` | `SpeechTurnDetector`: RMS-based utterance segmentation (`audioop.rms` with stdlib `struct` fallback for Python 3.13+), pre-roll ring buffer, silence end-of-turn detection, min/max duration bounds, `last_discard_reason` diagnostics, and hang-up `flush()`. |
| `televox_mcp.audio.playback` | FFmpeg/ffprobe helpers for converting Kokoro `24 kHz` WAV to Telegram `48 kHz` mono `s16le` WAV (`build_call_audio`, `probe_duration`, `ffmpeg_available`). |
| `televox_mcp.providers.kokoro` | Singleton `KPipeline(lang_code="a", repo_id="hexgrad/Kokoro-82M")` with `stdout` redirected to `stderr`, `sanitize_text()`, and `synthesize_call_audio_sync()` for off-loop execution. |
| `televox_mcp.providers.whisper` | Singleton `WhisperModel(device="cpu", compute_type="int8")`, executor-friendly `ensure_loaded()` / `transcribe_pcm_sync()`, and confidence gating (`no_speech_prob <= 0.85`, `avg_logprob >= -1.5`). |
| `televox_mcp.providers.gemini` | Reusable keep-alive async `httpx.AsyncClient` REST client sending `x-goog-api-key` header, failover across `gemini_models`, history capping (`20` messages), explicit `aclose()`, and safe error logging (status codes / exception class names only). |
| `televox_mcp.caller` | `TelegramCaller`: manages Telethon/PyTgCalls connection, call lifecycle, `StreamEnded` vs `ChatUpdate.Status.LEFT_CALL`, background worker queue, echo/turn gating, `TURN_TIMING` telemetry, live status snapshot, and full cleanup (`aclose()` stops active bindings before disconnecting). |
| `televox_mcp.tools.calls` | Registers `make_call`, `start_voice_conversation`, `end_call`, and `get_call_status`. |
| `televox_mcp.tools.messages` | Registers `send_message`. |
| `televox_mcp.server` | Creates `MCPServer("televox-mcp")`, runs startup checks (warnings to `stderr` only), registers tools, and handles clean shutdown via lifespan. |
| `televox_mcp.cli` | `televox-mcp` CLI entry point (`serve`, `login`, `check`/`doctor`). |

## Verified PyTgCalls 2.3.3 Private P2P Behavior

1. **`calls.play()` alone does NOT deliver incoming frames.** Incoming audio requires calling `calls.record(user_id, RecordStream(audio=True, audio_parameters=AudioParameters(bitrate=48000, channels=1)))`.
2. **Correct incoming filter:** `update.direction == Direction.INCOMING and update.device == Device.MICROPHONE` (NOT `Device.SPEAKER`).
3. **Coexistence:** `calls.play()` configures `StreamMode.CAPTURE` while `calls.record()` configures `StreamMode.PLAYBACK`, so calling `calls.play()` again on an active call plays a Kokoro reply without redialing or interrupting recording.
4. **Audio format:** Raw `s16le` PCM, `48,000 Hz`, mono, `960 bytes` per `10 ms` frame (`Frame.Info.capture_time` is `0` on audio frames).

## Turn-Taking & Concurrency Model

- `_on_update()` stays lightweight (in-memory RMS + `bytearray` only; zero disk I/O, FFmpeg, Whisper, or HTTP calls).
- Whisper is preloaded concurrently during opening audio playback so Turn 1 does not clip.
- One background `_conversation_worker` task per active call drains a bounded `asyncio.Queue(maxsize=16)` and executes strictly serialized turns: `Whisper → Gemini → Kokoro → calls.play() → StreamEnded → 0.35s echo guard → detector reset → resume listening`.
- Both Gemini HTTP calls and executor-offloaded Kokoro synthesis race against `call_ended.wait()` via `asyncio.FIRST_COMPLETED`, preventing any reply or playback after hang-up.
