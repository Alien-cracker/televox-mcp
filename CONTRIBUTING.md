# Contributing to TeleVox MCP

Thank you for your interest in improving **TeleVox MCP**!

## Development Setup

```bash
git clone https://github.com/Alien-cracker/televox-mcp.git
cd televox-mcp
python -m venv .venv
# Linux / macOS:
source .venv/bin/activate
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1

pip install -e ".[dev]"
```

## Running Tests

Run the unit test suite (no real Telegram call or API key required):

```bash
python -m unittest discover -s tests -v
# or with pytest:
pytest -v
```

Opt-in live Telegram integration test (rings your configured target account!):

```bash
TELEVOX_RUN_INTEGRATION=1 python -m unittest tests/test_integration_telegram.py -v
```

## Guidelines

- Keep `stdout` strictly reserved for MCP JSON-RPC messages when running `serve` mode. Direct all logs and third-party warnings to `stderr`.
- Never commit `.env`, `.env.telegram`, API keys, or Telegram `.session` files.
- Keep `py-tgcalls==2.3.3` pinned unless you re-verify real P2P call setup, `calls.record()`, and `Direction.INCOMING` + `Device.MICROPHONE` frame delivery.
- Add unit tests for any new provider, audio, config, or tool behavior.
- Open pull requests with a concise description of what changed and how it was tested.
