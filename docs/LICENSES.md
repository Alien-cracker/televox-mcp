# Third-Party Licenses & Redistribution Notes

**TeleVox MCP** source code is licensed under the [MIT License](../LICENSE), with attribution to the original [`telegram-call-mcp`](https://github.com/maloleg/telegram-call-mcp) contributors.

The TeleVox MCP wheel (`televox_mcp-0.1.0-py3-none-any.whl`) contains **only pure Python source code** and does **not** bundle third-party binaries, GPL/LGPL libraries, or model weights. However, installing and running TeleVox MCP pulls in third-party packages, system binaries, and runtime models governed by their own licenses.

## Python Dependencies (Inspected from Installed Metadata)

| Package | Version Tested | License | Notes |
| --- | --- | --- | --- |
| `mcp` | `2.3.0` | MIT | Official Model Context Protocol SDK |
| `Telethon` | `1.45.0` | MIT | Telegram MTProto user client |
| `py-tgcalls` | `2.3.3` | **LGPL-3.0-or-later** | Confirmed from `dist-info/licenses/LICENSE` |
| `ntgcalls` | `2.2.5` | **LGPL-3.0-or-later** | Confirmed from `dist-info/licenses/LICENSE` |
| `faster-whisper` | `1.2.1` | MIT | Local Whisper inference wrapper |
| `ctranslate2` | `4.8.3` | MIT | C++ inference backend |
| `onnxruntime` | `1.23.2` | MIT | VAD filter runtime |
| `kokoro` | `0.9.4` | Apache-2.0 | Local neural TTS pipeline |
| `misaki` | `0.9.4` | Apache-2.0 | G2P frontend used by Kokoro |
| `phonemizer-fork` | `3.3.2` | **GPL-3.0-or-later** | Transitive dependency of Kokoro |
| `espeakng-loader` | `0.2.4` | *(no license file in dist-info)* | Bundles eSpeak NG (upstream **GPL-3.0**) |
| `torch` | `2.14.1` | Apache-2.0 / BSD / MIT / BSL-1.0 | Transitive runtime for Kokoro |
| `httpx` | `0.28.1` | BSD-3-Clause | Async HTTP client for Gemini REST |
| `python-dotenv` | `1.2.4` | BSD-3-Clause | `.env` file loading |
| `python-socks` | `3.1.1` | Apache-2.0 | Optional proxy support |
| `soundfile` | `0.14.0` | BSD-3-Clause | WAV writing |
| `numpy` | `2.2.6` | BSD-3-Clause | Audio array handling |
| `av` | `17.1.0` | BSD-3-Clause | Media decoding for faster-whisper |
| `spacy` | `3.8.16` | MIT | Transitive NLP dep of Misaki |

## Runtime-Downloaded Models (Verified via Hugging Face API)

| Model | Hugging Face Repo | License |
| --- | --- | --- |
| Kokoro-82M TTS | `hexgrad/Kokoro-82M` | **Apache-2.0** |
| Faster-Whisper Tiny | `Systran/faster-whisper-tiny` | **MIT** |
| Faster-Whisper Base | `Systran/faster-whisper-base` | **MIT** |

## External System Binaries (User-Installed)

| Binary | Role | License Note |
| --- | --- | --- |
| `ffmpeg` / `ffprobe` | Invoked via subprocess for `48 kHz <-> 16 kHz` WAV conversion | Depends on the build the user installs (`Gyan.FFmpeg` full build is GPL-3.0; LGPL builds exist). Not bundled by TeleVox MCP. |

## Redistribution Caution

Installing via `pip` on an end-user machine leaves each package under its own license. If you **redistribute** a frozen executable, container image, or commercial bundle that combines TeleVox MCP with `phonemizer-fork` (GPL-3.0+), `espeak-ng` (GPL-3.0), `py-tgcalls`/`ntgcalls` (LGPL-3.0+), or a GPL build of FFmpeg, consult legal counsel and comply with the source-offer / relinking obligations of GPL-3.0 and LGPL-3.0.
