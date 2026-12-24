# TeleVox MCP

> **Give AI agents the ability to make and participate in Telegram voice calls.**

**TeleVox MCP** is an open-source [Model Context Protocol (MCP)](https://modelcontextprotocol.io) server that lets AI agents place real Telegram peer-to-peer (P2P) voice calls, speak using local **Kokoro-82M** TTS, listen to the other participant using **PyTgCalls** + local **faster-whisper**, reason with **Google Gemini** (with automatic model failover and multi-turn memory), and hold live two-way voice conversations — all over clean MCP `stdio` JSON-RPC.

*(Status: `0.1.0` — source-installable beta. Not yet published to PyPI.)*

---

## Features

### Implemented & Verified on Live Telegram P2P Calls
- **Telegram P2P outgoing voice calls** via Telethon + `py-tgcalls==2.3.3` (`ntgcalls`).
- **Real-time incoming audio capture** via `calls.record()` (`48 kHz`, mono, `s16le`, `10 ms` / `960 B` frames on `Direction.INCOMING` + `Device.MICROPHONE`).
- **Speech-turn detection** (`SpeechTurnDetector`): RMS-based onset detection, `150 ms` pre-roll buffer, `1.2 s` end-of-turn silence tolerance, `500 ms` minimum utterance length, `30 s` max cap, and hang-up flush.
- **Local CPU Speech-to-Text** via `faster-whisper` (`int8` on CPU, FFmpeg `16 kHz` mono WAV conversion, singleton model cache, confidence filtering).
- **Two-way Google Gemini voice conversation** via async `httpx` REST API (`x-goog-api-key` header — never placed in URLs or logged) with automatic model failover (`gemini-3.5-flash-lite` &rarr; `gemini-flash-lite-latest` &rarr; `gemini-3.1-flash-lite`).
- **Local Neural Text-to-Speech** via `Kokoro-82M` (`repo_id="hexgrad/Kokoro-82M"`, voice `af_heart`, `24 kHz` &rarr; FFmpeg `48 kHz` mono PCM WAV).
- **Self-transcription & overlap prevention**: gates incoming frames during opening playback, Gemini/TTS generation, reply playback, and a `0.35 s` post-playback echo tail while resetting the turn detector.
- **Isolated per-call conversation history**: stored in memory per call and cleared on call end.
- **Clean MCP `stdio` JSON-RPC**: all logs and third-party warnings go to `stderr` (`0` stdout pollution lines verified).
- **MCP tools**: `make_call`, `send_message`, `start_voice_conversation`, `end_call`, `get_call_status`.
- **CLI**: `televox-mcp` (`serve`, `login`, `check`/`doctor`).

### Planned (Not Yet Implemented)
- PyPI release (`pip install televox-mcp` / `uvx televox-mcp`).
- Barge-in / mid-sentence interruption while Kokoro is speaking.
- Configurable non-Gemini LLM providers (OpenAI, Anthropic, Ollama).
- Multi-contact dynamic target resolution per call.
- Optional higher-accuracy WebRTC/Silero streaming VAD directly on 10 ms frames.
- Clean teardown of `ntgcalls` native background thread on process exit (currently MCP lifespan stops cleanly in `<20 ms`, while the native thread may keep the Python process alive briefly after shutdown).

---

## Architecture

```mermaid
flowchart LR
    AGENT["MCP Client / AI Agent"] <-->|"stdio JSON-RPC (stdout only)"| MCP["televox-mcp server"]
    MCP --> CALLER["TelegramCaller (Telethon + PyTgCalls)"]
    CALLER -->|"calls.play() [CAPTURE]"| TG["Telegram P2P Voice Call"]
    TG -->|"calls.record() [PLAYBACK: INCOMING + MICROPHONE]"| DET["SpeechTurnDetector (48 kHz s16le RMS VAD)"]
    DET --> WHISPER["WhisperTranscriber (FFmpeg 16 kHz + faster-whisper)"]
    WHISPER --> GEMINI["GeminiClient (httpx REST + failover + history)"]
    GEMINI --> KOKORO["Kokoro-82M TTS (24 kHz -> 48 kHz WAV)"]
    KOKORO --> CALLER
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for full details on PyTgCalls `StreamMode` coexistence, audio parameters, and concurrency design.

---

## Example Verified Live Conversation

From a real 5-turn Telegram P2P call test against the migrated architecture (with `faster-whisper tiny` + `gemini-3.5-flash-lite` / `gemini-flash-lite-latest` failover + Kokoro-82M):

1. **User:** *"If your acceleration is blue, can you remember that?"*  
   **AI:** *"That is definitely an interesting way to describe it! I will try to keep that in mind. What else can I help you with today?"*
2. **User:** *"What is the fun fact about that color blue?"*  
   **AI (`gemini-flash-lite-latest`):** *"Blue is the most popular favorite color in the world, and it is also the rarest color found in natural foods."*
3. **User:** *"What is your favorite color?"*  
   **AI:** *"As an AI, I don't really have personal preferences, but I do think blue is quite fascinating, especially since you mentioned your acceleration is that color! Do you have a favorite color?"*
4. **User:** *"is what's the color of?"*  
   **AI (`gemini-flash-lite-latest`):** *"It looks like your sentence got cut off. What were you going to ask me about?"*
5. **User:** *"how many shades does blue have?"*  
   **AI:** *"There are actually over one hundred officially recognized shades of blue, ranging from light sky blue to deep navy. Some color systems even list thousands of distinct hues."*

*(Tip: use `WHISPER_MODEL_SIZE=base` to improve accuracy on phrases like `"favorite color"` over phone codecs.)*

---

## Supported Platforms & Dependencies

- **Python:** `>=3.10` (tested on **Python 3.10.11**, Windows 64-bit; compatible with 3.10–3.12+).
- **System dependency:** **`ffmpeg` and `ffprobe`** must be installed and available on `PATH`.
  - Windows: `winget install Gyan.FFmpeg`
  - macOS: `brew install ffmpeg`
  - Ubuntu/Debian: `sudo apt install ffmpeg`
- **Hardware:** Runs fully on **CPU** (no CUDA/GPU required). On first use, Hugging Face downloads:
  - `Systran/faster-whisper-tiny` (~75 MB)
  - `hexgrad/Kokoro-82M` (~313 MB)

---

## Installation

> **Planned future experience:** `pip install televox-mcp` / `uvx televox-mcp` once published to PyPI.  
> **Right now:** install from source:

```bash
git clone https://github.com/Alien-cracker/televox-mcp.git
cd televox-mcp
python -m venv .venv

# Windows PowerShell
.\.venv\Scripts\Activate.ps1
# Linux / macOS
# source .venv/bin/activate

pip install .
```

For development and tests:

```bash
pip install -e ".[dev]"
```

---

## Telegram Authentication Setup

> **Important:** Telegram P2P voice calling requires an **authenticated user account session**, **not a bot token**. Telegram bots cannot place or receive P2P voice calls, and a Telegram account **cannot call itself** — use a dedicated caller account separate from your target personal account.

1. Visit <https://my.telegram.org>, sign in with your caller Telegram account, and create an app under **API development tools** to get `TELEGRAM_API_ID` and `TELEGRAM_API_HASH`.
2. Find the numeric user ID of the target account you want TeleVox MCP to call (`CALL_TARGET_USER_ID`).
3. Ensure the caller account has interacted with (or added to contacts) the target account at least once.
4. Copy `.env.example` to `.env` (or `.env.telegram`) and fill in your credentials.
5. Sign in once interactively to create your local session file:

```bash
televox-mcp login
```

This stores `telegram.session` locally under `~/.televox-mcp/` (or your custom `STATE_DIR` / `TELEGRAM_SESSION_PATH`). **Keep this file private and never commit it.**

---

## Gemini API Setup

1. Get an API key from [Google AI Studio](https://aistudio.google.com/).
2. Set `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) in `.env`.
3. If omitted, TeleVox MCP still runs in **transcribe-only mode** (calls play opening TTS and log Whisper transcripts, without generating AI replies).

Verify your complete setup without ringing anyone:

```bash
televox-mcp check
```

---

## Environment Configuration

Copy `.env.example` to `.env` or `.env.telegram`. Loading priority (highest &rarr; lowest, `override=False`):
1. Existing process environment variables (`os.environ`)
2. `<cwd>/.env.telegram`
3. `<project_root>/.env.telegram`
4. `<cwd>/.env`
5. `<project_root>/.env`

| Variable | Required | Default | Description |
| --- | :---: | --- | --- |
| `TELEGRAM_API_ID` | Yes | — | Integer API ID from `my.telegram.org` |
| `TELEGRAM_API_HASH` | Yes | — | API hash from `my.telegram.org` |
| `CALL_TARGET_USER_ID` | Yes | — | Numeric Telegram user ID to call/message |
| `STATE_DIR` | No | `~/.televox-mcp` | Local directory for session files |
| `TELEGRAM_SESSION_PATH` | No | `<STATE_DIR>/telegram` | Session file path (without `.session`) |
| `TELEGRAM_PROXY` | No | — | Optional `socks5://host:port` or `http://host:port` |
| `CALL_ANSWER_TIMEOUT` | No | `45` | Seconds to wait for answer |
| `CALL_REPEAT_PAUSE` | No | `2` | Pause seconds between repeated opening prompts |
| `MAX_MESSAGE_LENGTH` | No | `500` | Max sanitized opening message characters |
| `GEMINI_API_KEY` / `GOOGLE_API_KEY` | No | — | Gemini API key for live AI voice replies |
| `GEMINI_MODEL` | No | `gemini-3.5-flash-lite` | Preferred primary Gemini model |
| `GEMINI_FALLBACK_MODELS` | No | `gemini-3.5-flash-lite,gemini-flash-lite-latest,gemini-3.1-flash-lite` | Comma-separated failover chain |
| `GEMINI_TIMEOUT` | No | `15` | Per-model HTTP timeout in seconds |
| `GEMINI_SYSTEM_PROMPT` | No | Voice assistant prompt | Default system instruction for Gemini |
| `WHISPER_MODEL_SIZE` | No | `tiny` | `faster-whisper` model (`tiny`, `base`, `small`, etc.) |
| `WHISPER_LANGUAGE` | No | `en` | Transcription language code |
| `KOKORO_REPO_ID` | No | `hexgrad/Kokoro-82M` | Hugging Face Kokoro model repo ID |
| `KOKORO_VOICE` | No | `af_heart` | Kokoro voice identifier |
| `KOKORO_LANG_CODE` | No | `a` | Kokoro language code |
| `INCOMING_SPEECH_RMS_THRESHOLD` | No | `250` | RMS energy threshold (0–32767) |
| `SPEECH_START_FRAMES` | No | `3` | Consecutive speech frames (10 ms each) for onset |
| `SILENCE_END_MS` | No | `1200` | Trailing silence duration to close a turn |
| `SILENCE_TAIL_KEEP_MS` | No | `200` | Trailing silence retained for Whisper context |
| `MIN_SPEECH_MS` | No | `500` | Minimum voiced duration to keep a segment |
| `MAX_SEGMENT_MS` | No | `30000` | Maximum single segment duration |
| `PRE_ROLL_FRAMES` | No | `15` | Pre-onset frames kept (150 ms) |
| `LOG_LEVEL` | No | `INFO` | Logging level (`stderr` only) |

---

## MCP Client Configuration

### Claude Desktop (`claude_desktop_config.json`)

See [examples/claude_desktop_config.json](examples/claude_desktop_config.json):

```json
{
  "mcpServers": {
    "televox-mcp": {
      "command": "televox-mcp",
      "env": {
        "TELEGRAM_API_ID": "YOUR_API_ID",
        "TELEGRAM_API_HASH": "YOUR_API_HASH",
        "CALL_TARGET_USER_ID": "YOUR_TARGET_USER_ID",
        "GEMINI_API_KEY": "YOUR_GEMINI_API_KEY",
        "WHISPER_MODEL_SIZE": "base"
      }
    }
  }
}
```

A generic MCP client config is also available at [examples/mcp_generic_config.json](examples/mcp_generic_config.json).

---

## Available MCP Tools

| Tool | Parameters | Description |
| --- | --- | --- |
| `make_call` | `message` (str), `details?` (str), `repeat?` (1–5) | Blocking call: sends optional pre-call text, speaks opening via Kokoro, runs live two-way Gemini voice loop until hang-up, returns `CallOutcome`. |
| `send_message` | `message` (str, 1–4000 chars) | Sends a plain Telegram text message verbatim without calling. |
| `start_voice_conversation` | `opening_message` (str), `system_prompt?` (str), `details?` (str), `repeat?` (1–5) | Starts a two-way AI voice conversation in the background and returns immediately so clients can monitor or stop it. |
| `end_call` | *(none)* | Stops capture, cancels/drains workers, clears conversation history, and hangs up the active call. |
| `get_call_status` | *(none)* | Returns live state (`idle` / `connecting` / `playing_opening` / `listening` / `ai_responding` / `ending` / `error`), frame count, turn count, last transcript, last AI reply, duration, and last error. |

---

## Testing

Run unit tests (no real call, no API keys needed):

```bash
python -m unittest discover -s tests -v
```

Run the interactive live demo over real MCP stdio JSON-RPC (with separate `stdout`/`stderr` pipes):

```bash
python examples/live_call_demo.py
```

Opt-in real Telegram integration test (places a real call!):

```bash
TELEVOX_RUN_INTEGRATION=1 python -m unittest tests/test_integration_telegram.py -v
```

---

## Security Considerations

- **Never commit** `.env`, `.env.telegram`, API keys, or `*.session` files (all ignored in `.gitignore`).
- A Telegram `.session` file grants full access to that user account — store it locally with restricted permissions (`~/.televox-mcp/`).
- Gemini API keys are passed exclusively in the `x-goog-api-key` HTTP header (never in URLs or logs).
- All voice-processing logs go to `stderr`; `stdout` is reserved strictly for MCP JSON-RPC.
- Conversation history is kept in memory for the active call only and cleared immediately when the call ends.
- **Note on privacy:** incoming audio is transcribed **locally** via `faster-whisper`, and only the resulting text transcript is sent to the Google Gemini API.

---

## Troubleshooting & Known Limitations

See [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) for detailed fixes.

**Known limitations:**
- Private P2P calls require two separate Telegram user accounts (caller cannot call itself; bots cannot call).
- `py-tgcalls` is pinned at `2.3.3` because its private-call API and `StreamFrames` behavior are version-sensitive.
- `faster-whisper tiny` may mishear acronyms/short phrases over compressed phone audio; use `WHISPER_MODEL_SIZE=base` for better accuracy.
- After `televox-mcp stopped` logs cleanly, `ntgcalls`'s native background thread may keep the process alive briefly on Windows until terminated by the MCP host.
- `start_voice_conversation` / `end_call` / `get_call_status` are covered by unit tests, while `make_call` (5-turn two-way Gemini voice) and `send_message` have been verified on live Telegram calls.

---

## Contributing & License

See [CONTRIBUTING.md](CONTRIBUTING.md).

Licensed under the [MIT License](LICENSE). Built upon the open-source foundation of [`telegram-call-mcp`](https://github.com/maloleg/telegram-call-mcp). Model weights downloaded at runtime (`hexgrad/Kokoro-82M`, `Systran/faster-whisper-*`) remain subject to their respective upstream licenses.
