"""Interactive live demo client for TeleVox MCP over stdio JSON-RPC.

Spawns `televox-mcp` with separate stdout and stderr pipes:
- stdout: strictly reserved for newline-delimited MCP JSON-RPC responses
- stderr: continuously read and printed live prefixed with `[SERVER]`
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from typing import Any


async def _send(stdin: asyncio.StreamWriter, payload: dict[str, Any]) -> None:
    stdin.write((json.dumps(payload) + "\n").encode("utf-8"))
    await stdin.drain()


async def _read_response(
    stdout: asyncio.StreamReader,
    expected_id: int,
    pollution: list[str],
) -> dict[str, Any]:
    while True:
        raw = await stdout.readline()
        if not raw:
            raise RuntimeError(f"Server closed stdout waiting for id={expected_id}")
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            pollution.append(line)
            print(f"[STDOUT-POLLUTION] {line}", flush=True)
            continue
        if msg.get("id") == expected_id:
            return msg


async def _drain_stderr(stderr: asyncio.StreamReader) -> None:
    while True:
        raw = await stderr.readline()
        if not raw:
            return
        print(f"[SERVER] {raw.decode('utf-8', errors='replace').rstrip()}", flush=True)


async def main() -> int:
    exe = shutil.which("televox-mcp")
    cmd = [exe] if exe else [sys.executable, "-m", "televox_mcp.cli"]
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"

    pollution: list[str] = []
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    assert proc.stdin and proc.stdout and proc.stderr
    stderr_task = asyncio.create_task(_drain_stderr(proc.stderr))

    try:
        await _send(
            proc.stdin,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "televox-live-demo", "version": "0.1.0"},
                },
            },
        )
        print("INIT:", await _read_response(proc.stdout, 1, pollution), flush=True)
        await _send(proc.stdin, {"jsonrpc": "2.0", "method": "notifications/initialized"})

        await _send(proc.stdin, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tools = await _read_response(proc.stdout, 2, pollution)
        print("TOOLS:", [t["name"] for t in tools["result"]["tools"]], flush=True)

        print("Calling make_call — answer the call, talk to Gemini, then hang up...", flush=True)
        await _send(
            proc.stdin,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "make_call",
                    "arguments": {
                        "message": "Hello! I am TeleVox, your AI voice assistant. Ask me anything on this call.",
                        "repeat": 1,
                    },
                },
            },
        )
        res = await _read_response(proc.stdout, 3, pollution)
        print("RESULT:", json.dumps(res, indent=2), flush=True)
    finally:
        proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), timeout=10.0)
        except asyncio.TimeoutError:
            proc.terminate()
            await proc.wait()
        try:
            await asyncio.wait_for(stderr_task, timeout=3.0)
        except asyncio.TimeoutError:
            stderr_task.cancel()
            await asyncio.gather(stderr_task, return_exceptions=True)

    print(f"STDOUT POLLUTION LINES: {len(pollution)}", flush=True)
    return 0 if not pollution else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
