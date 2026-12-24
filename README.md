# TeleVox MCP

**Give AI agents the ability to make and participate in Telegram voice calls.**

TeleVox MCP is an open-source [Model Context Protocol (MCP)](https://modelcontextprotocol.io) server that lets AI agents place Telegram peer-to-peer (P2P) voice calls and hold real-time, two-way spoken conversations over clean MCP `stdio` JSON-RPC.

**How it works:** TeleVox MCP dials a Telegram user via **Telethon + PyTgCalls**, speaks using local **Kokoro-82M** TTS, captures incoming caller audio, transcribes it locally with **faster-whisper**, generates replies with **Google Gemini**, and speaks them back in the same active call—repeating until someone hangs up or the call is ended.

---

## Features

- Outgoing Telegram P2P voice calls (`Telethon` + `py-tgcalls==2.3.3`).
- Two-way AI voice conversations with self-transcription / echo protection.
- Incoming P2P audio capture (`48 kHz`, mono, `s16le`) with RMS speech-turn detection.
- Local CPU speech-to-text using `faster-whisper`.
- AI responses using Google Gemini with automatic model failover.
- Local text-to-speech using `Kokoro-82M`.
- **Unlimited conversation turns** until the caller hangs up or the call is explicitly ended *(the prompt keeps a sliding window of the most recent 20 messages / 10 exchanges)*.
- Telegram plain text messaging (`send_message`).
- Five MCP tools for call management and messaging, plus a CLI (`televox-mcp serve | login | check`).

---

## Requirements

- **Python:** `>=3.10`
- **Telegram API credentials:** `TELEGRAM_API_ID` and `TELEGRAM_API_HASH` from [my.telegram.org](https://my.telegram.org) (user account, not a bot)
- **Gemini API key:** from [Google AI Studio](https://aistudio.google.com/) *(optional; without it, calls run transcribe-only)*
- **FFmpeg & FFprobe:** installed and available on `PATH` (e.g. `winget install Gyan.FFmpeg`, `brew install ffmpeg`, or `sudo apt install ffmpeg`)
- **Operating system:** runs on CPU (no GPU/CUDA required). Live voice calls have been tested on **Windows 64-bit (Python 3.10.11)**. Linux and macOS are **not yet live-tested**.

---

## Installation & Setup

### 1. Install the package

```bash
pip install televox-mcp
```

> **Note:** Until `televox-mcp` `0.1.0` is published to PyPI, install directly from source:
> ```bash
> git clone https://github.com/Alien-cracker/televox-mcp.git
> cd televox-mcp
> pip install .
> ```

### 2. Configure environment variables

Copy [`.env.example`](https://github.com/Alien-cracker/televox-mcp/blob/main/.env.example) to `.env` (or `.env.telegram`) and fill in your values. Environment variables are read in order (without overriding existing process env vars): `os.environ` → `.env.telegram` → `.env`.

| Variable | Required | Default | Description |
| --- | :---: | --- | --- |
| `TELEGRAM_API_ID` | Yes | — | Integer API ID from `my.telegram.org` |
| `TELEGRAM_API_HASH` | Yes | — | API hash from `my.telegram.org` |
| `CALL_TARGET_USER_ID` | Yes | — | Numeric Telegram user ID to call or message |
| `GEMINI_API_KEY` | No* | — | Gemini API key (`GOOGLE_API_KEY` also accepted) |
| `GEMINI_MODEL` | No | `gemini-3.5-flash-lite` | Preferred Gemini model |
| `GEMINI_FALLBACK_MODELS` | No | `gemini-3.5-flash-lite,gemini-flash-lite-latest,gemini-3.1-flash-lite` | Comma-separated failover models |
| `GEMINI_TIMEOUT` | No | `15` | Per-model timeout in seconds |
| `GEMINI_SYSTEM_PROMPT` | No | Built-in voice prompt | System instruction for Gemini |
| `STATE_DIR` | No | `~/.televox-mcp` | Directory for local session files |
| `TELEGRAM_SESSION_PATH` | No | `<STATE_DIR>/telegram` | Session path (without `.session`) |
| `TELEGRAM_PROXY` | No | — | Optional `socks5://host:port` or `http://host:port` |
| `WHISPER_MODEL_SIZE` | No | `tiny` | `faster-whisper` model (`tiny`, `base`, etc.) |
| `WHISPER_LANGUAGE` | No | `en` | Transcription language code |
| `KOKORO_REPO_ID` | No | `hexgrad/Kokoro-82M` | Hugging Face Kokoro repo ID |
| `KOKORO_VOICE` | No | `af_heart` | Kokoro voice name |
| `KOKORO_LANG_CODE` | No | `a` | Kokoro language code |
| `MIN_SPEECH_MS` | No | `500` | Minimum voiced duration to accept a turn |
| `SILENCE_END_MS` | No | `1200` | Silence duration that closes a turn |
| `CALL_ANSWER_TIMEOUT` | No | `45` | Ring timeout in seconds |
| `MAX_MESSAGE_LENGTH` | No | `500` | Max sanitized opening message length |
| `LOG_LEVEL` | No | `INFO` | Logging level (`stderr` only) |

*\*Required for AI voice replies; without it, TeleVox MCP runs in transcribe-only mode.*

### 3. Obtain Telegram API credentials

1. Sign in at [my.telegram.org](https://my.telegram.org) with your **caller** Telegram account.
2. Open **API development tools** and create an app to get `TELEGRAM_API_ID` and `TELEGRAM_API_HASH`.
3. Note the numeric user ID of the separate **target** account (`CALL_TARGET_USER_ID`), and make sure the caller account has messaged or added it to contacts.

### 4. Authenticate the Telegram user account

Run once interactively to create the local session file (saved under `~/.televox-mcp/telegram.session` by default):

```bash
televox-mcp login
```

### 5. Configure the Gemini API key

Create a key in [Google AI Studio](https://aistudio.google.com/) and set `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) in `.env` or your MCP client config.

### 6. Verify & start the MCP server

Check config, FFmpeg, Telegram session, target user, Kokoro TTS, and Gemini setup without placing a call:

```bash
televox-mcp check
```

Start the MCP server over `stdio` (both commands are equivalent):

```bash
televox-mcp
# or
televox-mcp serve
```

---

## MCP Client Configuration

Add TeleVox MCP to your MCP-compatible client configuration (replacing placeholders with your own values):

```json
{
  "mcpServers": {
    "televox-mcp": {
      "command": "televox-mcp",
      "args": ["serve"],
      "env": {
        "TELEGRAM_API_ID": "YOUR_TELEGRAM_API_ID",
        "TELEGRAM_API_HASH": "YOUR_TELEGRAM_API_HASH",
        "CALL_TARGET_USER_ID": "YOUR_TARGET_NUMERIC_USER_ID",
        "GEMINI_API_KEY": "YOUR_GEMINI_API_KEY",
        "WHISPER_MODEL_SIZE": "tiny",
        "KOKORO_VOICE": "af_heart"
      }
    }
  }
}
```

See also [examples/mcp_generic_config.json](https://github.com/Alien-cracker/televox-mcp/blob/main/examples/mcp_generic_config.json) and [examples/claude_desktop_config.json](https://github.com/Alien-cracker/televox-mcp/blob/main/examples/claude_desktop_config.json).

---

## Available Tools

| Tool | Parameters | Description |
| --- | --- | --- |
| `make_call` | `message` (str, required), `details?` (str), `repeat?` (int, `1–5`, default `1`) | Places a blocking P2P voice call, sends an optional pre-call text, speaks `message` via Kokoro (`repeat` times), and runs the live two-way voice loop until the call ends. |
| `send_message` | `message` (str, `1–4000` chars, required) | Sends a plain Telegram text message verbatim to `CALL_TARGET_USER_ID` without placing a call. |
| `start_voice_conversation` | `opening_message` (str, required), `system_prompt?` (str), `details?` (str), `repeat?` (int, `1–5`, default `1`) | Starts a two-way AI voice conversation in the background and returns immediately so you can monitor it with `get_call_status` or stop it with `end_call`. |
| `end_call` | *(none)* | Stops capture, cancels/drains background workers, clears in-memory call history, and hangs up the active call. |
| `get_call_status` | *(none)* | Returns live call state (`idle`, `connecting`, `playing_opening`, `listening`, `ai_responding`, `ending`, `error`), frame count, turn count, history message count, mode, duration, last transcript, last AI reply, and last error. |

---

## Important Notes

- **User-account auth required:** Telegram P2P calling requires an authenticated **user** session (`televox-mcp login`). A bot token alone cannot place or receive P2P calls.
- **Two separate accounts required:** A Telegram account cannot call itself; use one account for TeleVox MCP and a different account as `CALL_TARGET_USER_ID`.
- **Protect secrets & sessions:** Your `.session` file grants full access to the caller Telegram account. Keep `.env`, `.env.telegram`, API keys, and `*.session` files private and never commit them.
- **Privacy:** Incoming call audio is transcribed **locally** with `faster-whisper`; only the resulting text transcript is sent to the Gemini API. Conversation history stays in memory for the active call and is cleared on hang-up.
- **Known limitations:**
  - Live voice calls are verified on **Windows 64-bit / Python 3.10.11** (Linux and macOS are untested).
  - `py-tgcalls` is pinned at `2.3.3` due to version-sensitive P2P APIs.
  - On Windows, `ntgcalls` may keep a native background thread alive briefly after `televox-mcp` shuts down.
  - `make_call` (two-way Gemini voice) and `send_message` are live-tested; `start_voice_conversation`, `end_call`, and `get_call_status` are unit-tested only.
  - Lower `MIN_SPEECH_MS` (e.g. `250–300`) if very short replies are skipped.

---

## Testing & Docs

```bash
python -m unittest discover -s tests -v
```

- [Architecture](https://github.com/Alien-cracker/televox-mcp/blob/main/docs/ARCHITECTURE.md) · [Troubleshooting](https://github.com/Alien-cracker/televox-mcp/blob/main/docs/TROUBLESHOOTING.md) · [Licenses](https://github.com/Alien-cracker/televox-mcp/blob/main/docs/LICENSES.md) · [Contributing](https://github.com/Alien-cracker/televox-mcp/blob/main/CONTRIBUTING.md) · [Issues](https://github.com/Alien-cracker/televox-mcp/issues)

---

## License

Licensed under the [MIT License](https://github.com/Alien-cracker/televox-mcp/blob/main/LICENSE). Third-party package and runtime model licenses are documented in [docs/LICENSES.md](https://github.com/Alien-cracker/televox-mcp/blob/main/docs/LICENSES.md).
