# TeleVox MCP `v0.1.0` Release Notes

> Initial open-source release of **TeleVox MCP** — *Give AI agents the ability to make and participate in Telegram voice calls.*

## Highlights
- **Standalone Python package (`televox-mcp` / `televox_mcp`)** with `src`-layout and CLI entry point (`televox-mcp serve | login | check | doctor`).
- **Two-way Telegram P2P AI voice conversations**:
  - Outgoing P2P calls via Telethon + `py-tgcalls==2.3.3`.
  - Incoming audio capture via `calls.record()` (`48 kHz`, mono, `s16le`, `10 ms` / `960 B` frames on `Direction.INCOMING` + `Device.MICROPHONE`).
  - RMS speech-turn detector with pre-roll buffer, mid-sentence pause tolerance, and hang-up flush.
  - Local CPU `faster-whisper` transcription with confidence filtering and FFmpeg `16 kHz` mono WAV conversion.
  - Async `httpx` Google Gemini REST client (reused keep-alive connection pool, `x-goog-api-key` header, automatic model failover, isolated per-call history cleared on hang-up).
  - Local `Kokoro-82M` TTS synthesis (`repo_id="hexgrad/Kokoro-82M"`, `stdout` redirected to `stderr`).
  - Turn gating + `0.35 s` post-playback echo guard to prevent self-transcription and overlapping responses.
- **MCP Tools:** `make_call`, `send_message`, `start_voice_conversation`, `end_call`, `get_call_status`.
- **Clean `stdio` JSON-RPC:** `0` non-JSON lines on `stdout`.
- **Reliability & Cleanup:** Safe `aclose()` stopping active `ntgcalls` bindings and closing the HTTP client; temp-file cleanup on every error/timeout branch; `TURN_TIMING` latency logs.

## Suggested GitHub Topics
`mcp`, `telegram`, `python`, `voice-ai`, `speech-to-text`, `text-to-speech`, `gemini`, `ai-agents`

## Known Limitations
- Live voice testing verified on **Windows 64-bit / Python 3.10.11** (Linux/macOS not yet live-tested).
- Requires two separate Telegram user accounts (caller cannot call itself; bots cannot call).
- `py-tgcalls` is pinned at `2.3.3`.
- On Windows, `ntgcalls` may keep a native background thread alive briefly after `televox-mcp stopped`.

## Install from Source
```bash
git clone https://github.com/Alien-cracker/televox-mcp.git
cd televox-mcp
pip install .
```
*(PyPI publication pending approval.)*
