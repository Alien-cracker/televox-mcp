# Troubleshooting TeleVox MCP

## `Telegram session ... is not authorized`
- Run `televox-mcp login` once interactively to create/refresh `telegram.session`.
- Make sure `TELEGRAM_API_ID` and `TELEGRAM_API_HASH` match the app used when creating the session.

## `CALL_TARGET_USER_ID is the server's own account`
- Telegram cannot call itself. Use one Telegram user account for the caller session and a different account as `CALL_TARGET_USER_ID`.

## `ffmpeg/ffprobe not found in PATH`
- Install FFmpeg and restart your terminal:
  - Windows: `winget install Gyan.FFmpeg`
  - macOS: `brew install ffmpeg`
  - Ubuntu/Debian: `sudo apt install ffmpeg`
- Verify with `televox-mcp check`.

## MCP JSON-RPC parse error / unexpected `stdout` text
- Third-party libraries (such as Kokoro) may print warnings to `stdout` if misconfigured.
- TeleVox MCP passes `repo_id="hexgrad/Kokoro-82M"` explicitly and wraps Kokoro/Whisper initialization and inference in `contextlib.redirect_stdout(sys.stderr)`.
- If testing manually, always capture `stdout` and `stderr` separately (see `examples/live_call_demo.py`).

## Whisper mishears words or acronyms
- The default `WHISPER_MODEL_SIZE=tiny` prioritizes speed (~0.5 s on CPU).
- Set `WHISPER_MODEL_SIZE=base` (or `small`) for higher accuracy over compressed phone audio.

## Slow Gemini responses or occasional timeouts
- If the primary model experiences latency spikes, TeleVox MCP automatically fails over along `GEMINI_FALLBACK_MODELS`.
- Lower `GEMINI_TIMEOUT=6` or set `GEMINI_MODEL=gemini-flash-lite-latest` to speed up failover.

## AI cuts off or picks up background noise
- Raise `INCOMING_SPEECH_RMS_THRESHOLD` (e.g., `400`–`600`) in noisy environments.
- Raise `SILENCE_END_MS` (e.g., `1600`) if speakers pause longer mid-sentence.

## Process lingers after `televox-mcp stopped` on Windows
- `ntgcalls` can keep a native background thread alive briefly after `leave_call()` / `disconnect()`. MCP clients terminate the stdio subprocess after closing `stdin`, and all Python workers/queues/histories are already cleaned up.
