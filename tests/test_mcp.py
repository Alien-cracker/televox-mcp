"""Unit tests for TeleVox MCP tool schemas and stdio JSON-RPC cleanliness."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import unittest
from pathlib import Path

EXPECTED_TOOLS = {
    "make_call",
    "send_message",
    "start_voice_conversation",
    "end_call",
    "get_call_status",
}


class TestMCPStdioAndSchemas(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_protocol_cleanliness_and_tool_schemas(self) -> None:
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
        pollution: list[str] = []

        async def send(obj: dict) -> None:
            proc.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))  # type: ignore[union-attr]
            await proc.stdin.drain()  # type: ignore[union-attr]

        async def recv(expected_id: int) -> dict:
            while True:
                raw = await asyncio.wait_for(proc.stdout.readline(), timeout=15.0)  # type: ignore[union-attr]
                if not raw:
                    raise AssertionError(f"stdout closed waiting for id={expected_id}")
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    pollution.append(line)
                    continue
                if msg.get("id") == expected_id:
                    return msg

        try:
            await send(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "unittest", "version": "0.1.0"},
                    },
                }
            )
            init_resp = await recv(1)
            self.assertEqual(init_resp["result"]["serverInfo"]["name"], "televox-mcp")

            await send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            await send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
            tools_resp = await recv(2)
            tools = tools_resp["result"]["tools"]
            names = {t["name"] for t in tools}
            self.assertTrue(EXPECTED_TOOLS.issubset(names), f"Missing tools: {EXPECTED_TOOLS - names}")
            for t in tools:
                self.assertIn("inputSchema", t)
                self.assertTrue(t.get("description"))

            await send(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "get_call_status", "arguments": {}},
                }
            )
            status_resp = await recv(3)
            sc = status_resp["result"]["structuredContent"]
            self.assertEqual(sc["state"], "idle")
            self.assertFalse(sc["in_call"])
        finally:
            proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), timeout=10.0)
            except asyncio.TimeoutError:
                proc.terminate()
                await proc.wait()

        self.assertEqual(pollution, [], f"Unexpected non-JSON stdout: {pollution}")


if __name__ == "__main__":
    unittest.main()
