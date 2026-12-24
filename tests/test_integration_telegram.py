"""Opt-in real Telegram integration test exercising the `televox_mcp` MCP server.

Run explicitly (this rings your configured target Telegram account!):
    TELEVOX_RUN_INTEGRATION=1 TELEVOX_MIN_TURNS=5 python -m unittest tests/test_integration_telegram.py -v
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import unittest
from pathlib import Path
from typing import Any


@unittest.skipUnless(
    os.environ.get("TELEVOX_RUN_INTEGRATION") == "1",
    "Set TELEVOX_RUN_INTEGRATION=1 to place a real Telegram call.",
)
class TestLiveTelegramMCPCall(unittest.IsolatedAsyncioTestCase):
    async def test_live_mcp_make_call(self) -> None:
        min_turns = int(os.environ.get("TELEVOX_MIN_TURNS", "1"))
        src_dir = str(Path(__file__).resolve().parents[1] / "src")
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONPATH"] = (
            src_dir + os.pathsep + env["PYTHONPATH"]
            if env.get("PYTHONPATH")
            else src_dir
        )

        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "televox_mcp.cli",
            "serve",
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        assert proc.stdin and proc.stdout and proc.stderr

        capture_started = False
        transcripts: list[str] = []
        gemini_replies: list[str] = []
        turns_completed = 0
        timings: list[str] = []
        call_ended = False
        mcp_stopped = False
        stdout_pollution: list[str] = []

        async def _send(payload: dict[str, Any]) -> None:
            proc.stdin.write((json.dumps(payload) + "\n").encode("utf-8"))  # type: ignore[union-attr]
            await proc.stdin.drain()  # type: ignore[union-attr]

        async def _recv(expected_id: int) -> dict[str, Any]:
            while True:
                raw = await proc.stdout.readline()  # type: ignore[union-attr]
                if not raw:
                    raise AssertionError(f"stdout closed waiting for id={expected_id}")
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    stdout_pollution.append(line)
                    print(f"[STDOUT-POLLUTION] {line}", flush=True)
                    continue
                if msg.get("id") == expected_id:
                    return msg

        async def _stream_stderr() -> None:
            nonlocal capture_started, turns_completed, call_ended, mcp_stopped
            while True:
                raw = await proc.stderr.readline()  # type: ignore[union-attr]
                if not raw:
                    return
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                print(f"[SERVER] {line}", flush=True)
                if "Incoming audio capture enabled" in line:
                    capture_started = True
                if "WHISPER TRANSCRIPT" in line:
                    transcripts.append(line)
                if "GEMINI RESPONSE" in line:
                    gemini_replies.append(line)
                if "TURN_TIMING" in line:
                    timings.append(line)
                if "CONVERSATION TURN" in line and "COMPLETED" in line:
                    turns_completed += 1
                if "Call ended by a participant" in line or "Call-left event received" in line:
                    call_ended = True
                if "televox-mcp stopped" in line:
                    mcp_stopped = True

        stderr_task = asyncio.create_task(_stream_stderr())
        try:
            await _send(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "televox-integration", "version": "0.1.0"},
                    },
                }
            )
            init_resp = await _recv(1)
            self.assertEqual(init_resp["result"]["serverInfo"]["name"], "televox-mcp")
            await _send({"jsonrpc": "2.0", "method": "notifications/initialized"})

            await _send(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/list",
                    "params": {},
                }
            )
            tools_resp = await _recv(2)
            tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
            self.assertIn("make_call", tool_names)

            await _send(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "make_call",
                        "arguments": {
                            "message": (
                                "Hello! This is TeleVox MCP running its live verification test. "
                                "Please have a brief conversation with me, then hang up when ready."
                            ),
                            "repeat": 1,
                        },
                    },
                }
            )
            call_resp = await _recv(3)
            self.assertFalse(call_resp["result"].get("isError", False))
            sc = call_resp["result"]["structuredContent"]
            self.assertEqual(sc["status"], "answered")
        finally:
            if not proc.stdin.is_closing():
                proc.stdin.close()
                try:
                    await proc.stdin.wait_closed()
                except Exception:
                    pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=10.0)
            except asyncio.TimeoutError:
                print("[INTEGRATION] Server lingered >10s after stop; terminating.", flush=True)
                proc.terminate()
                await proc.wait()
            try:
                await asyncio.wait_for(stderr_task, timeout=5.0)
            except asyncio.TimeoutError:
                stderr_task.cancel()
                await asyncio.gather(stderr_task, return_exceptions=True)

        print("\n=== LIVE INTEGRATION SUMMARY ===", flush=True)
        print(f"capture_started  : {capture_started}", flush=True)
        print(f"transcripts      : {len(transcripts)}", flush=True)
        print(f"gemini_replies   : {len(gemini_replies)}", flush=True)
        print(f"turns_completed  : {turns_completed} (min required: {min_turns})", flush=True)
        print(f"call_ended       : {call_ended}", flush=True)
        print(f"mcp_stopped      : {mcp_stopped}", flush=True)
        print(f"stdout_pollution : {len(stdout_pollution)}", flush=True)
        for t in timings:
            print(f"timing           : {t}", flush=True)

        self.assertTrue(capture_started)
        self.assertEqual(stdout_pollution, [])
        self.assertTrue(call_ended)
        self.assertTrue(mcp_stopped)
        self.assertGreaterEqual(turns_completed, min_turns)


if __name__ == "__main__":
    unittest.main()
