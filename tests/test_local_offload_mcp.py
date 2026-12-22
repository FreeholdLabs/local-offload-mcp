"""Unit and integration smoke tests for local-offload-mcp (stdio + Streamable HTTP + SEP-1865 UI)."""

from __future__ import annotations

import base64
import http.server
import json
import os
import struct
import subprocess
import sys
import threading
import unittest
import urllib.request
import zlib

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import server


def _make_tiny_png(width: int = 320, height: int = 180) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw_scanlines = b"".join(b"\x00" + (b"\x07\x0a\x10" * width) for _ in range(height))
    idat = zlib.compress(raw_scanlines)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


class _MockLocalLLM(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_args) -> None:
        return

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or "0")
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        user_msg = payload["messages"][-1]["content"]
        if isinstance(user_msg, list):
            reply = "- Contrast Pass: Dark background #070a10 verified locally."
        else:
            reply = "- Local LLM summary: 1 file changed, auth guard verified."
        raw = json.dumps({
            "choices": [{"finish_reason": "stop", "message": {"content": reply}}],
            "usage": {"prompt_tokens": 256, "completion_tokens": 16},
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class TestLocalOffloadMCP(unittest.TestCase):
    def test_sep1865_metadata_resource_and_all_five_tools(self) -> None:
        os.environ["LOCAL_OFFLOAD_FORCE_DETERMINISTIC"] = "1"
        try:
            adapter = server.LocalInferenceAdapter("http://127.0.0.1:9/v1", "mock-local")
            ledger = server.QuotaLedger(turn_horizon=8)
            mcp = server.LocalOffloadMCPServer(adapter=adapter, ledger=ledger)

            init_res = mcp.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
            caps = init_res["result"]["capabilities"]
            self.assertIn("resources", caps)
            self.assertEqual(
                caps["extensions"]["io.modelcontextprotocol/ui"]["mimeTypes"],
                ["text/html;profile=mcp-app"],
            )

            tools_res = mcp.handle_rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            tools = {t["name"]: t for t in tools_res["result"]["tools"]}
            for tname in (
                "triage_git_diff",
                "condense_failure_log",
                "extract_symbol_context",
                "draft_unit_test_scaffold",
                "inspect_ui_screenshot",
                "open_quota_hud",
            ):
                self.assertIn(tname, tools)
                meta = tools[tname]["_meta"]
                self.assertEqual(meta["ui"]["resourceUri"], "ui://local-offload/quota-hud.html")
                self.assertEqual(meta["ui/resourceUri"], "ui://local-offload/quota-hud.html")

            pane_eps = tools["open_quota_hud"]["_meta"]["com.google.antigravity/ui"]["entrypoints"]
            self.assertTrue(any(ep["type"] == "aux_pane" for ep in pane_eps))

            # Empty {} call required for Antigravity entrypoint launches
            empty_pane = mcp.handle_rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "open_quota_hud", "arguments": {}}})
            self.assertIn("Quota Shield HUD", empty_pane["result"]["content"][0]["text"])

            # Resource read must return text/html;profile=mcp-app in text field
            res_read = mcp.handle_rpc({"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": "ui://local-offload/quota-hud.html"}})
            c0 = res_read["result"]["contents"][0]
            self.assertEqual(c0["mimeType"], "text/html;profile=mcp-app")
            self.assertIn("ui/initialize", c0["text"])
            self.assertIn("#070a10", c0["text"])

            # Exercise all 5 tools with large inputs and verify compounded savings
            big_diff = (
                "--- a/auth.py\n+++ b/auth.py\n@@ -10,4 +10,8 @@\n"
                + ("+    verify_token_hmac(request.headers)\n" * 120)
            )
            r1 = mcp.handle_rpc({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "triage_git_diff", "arguments": {"diff_text": big_diff}}})
            self.assertIn("auth.py", r1["result"]["content"][0]["text"])

            big_log = ("\x1b[31mINFO compiling crate...\x1b[0m\n" * 200) + '  File "worker.py", line 142, in run\nRuntimeError: RDMA queue timeout\n'
            r2 = mcp.handle_rpc({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "condense_failure_log", "arguments": {"log_text": big_log}}})
            self.assertIn("worker.py:142", r2["result"]["content"][0]["text"])

            big_py = "import os\nimport json\n\n" + ("def filler_fn():\n    return 1\n\n" * 150) + "def target_calc(a: int, b: int) -> int:\n    return a + b\n"
            r3 = mcp.handle_rpc({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "extract_symbol_context", "arguments": {"source_text": big_py, "symbols": ["target_calc"]}}})
            self.assertIn("def target_calc", r3["result"]["content"][0]["text"])
            self.assertNotIn("filler_fn", r3["result"]["content"][0]["text"])

            r4 = mcp.handle_rpc({"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "draft_unit_test_scaffold", "arguments": {"target_code": "def compute_crc(buf: bytes) -> int:\n    return len(buf)\n"}}})
            self.assertIn("test_compute_crc", r4["result"]["content"][0]["text"])

            png_b64 = base64.b64encode(_make_tiny_png()).decode("ascii")
            r5 = mcp.handle_rpc({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "inspect_ui_screenshot", "arguments": {"image_base64": png_b64}}})
            self.assertIn("320×180 px", r5["result"]["content"][0]["text"])

            snap = r5["result"]["structuredContent"]["session_ledger"]
            self.assertEqual(snap["calls_count"], 5)
            self.assertGreater(snap["total_direct_saved_tokens"], 2500)
            self.assertEqual(snap["total_compounded_saved_tokens"], snap["total_direct_saved_tokens"] * 8)
        finally:
            os.environ.pop("LOCAL_OFFLOAD_FORCE_DETERMINISTIC", None)

    def test_streamable_http_and_stdio_transports_with_live_local_llm(self) -> None:
        llm_srv = server.ThreadedMCPHTTPServer(("127.0.0.1", 0), _MockLocalLLM)
        llm_port = llm_srv.server_address[1]
        threading.Thread(target=llm_srv.serve_forever, daemon=True).start()

        adapter = server.LocalInferenceAdapter(f"http://127.0.0.1:{llm_port}/v1", "mock-qwen")
        ledger = server.QuotaLedger(turn_horizon=6)
        mcp = server.LocalOffloadMCPServer(adapter=adapter, ledger=ledger)

        http_srv = server.ThreadedMCPHTTPServer(("127.0.0.1", 0), server.make_streamable_http_handler(mcp))
        mcp_port = http_srv.server_address[1]
        threading.Thread(target=http_srv.serve_forever, daemon=True).start()

        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{mcp_port}/mcp",
                data=json.dumps({
                    "jsonrpc": "2.0",
                    "id": 11,
                    "method": "tools/call",
                    "params": {"name": "triage_git_diff", "arguments": {"diff_text": "+++ b/app.py\n+x=1\n" * 80}},
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                out = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(out["result"]["structuredContent"]["engine_mode"].startswith("local_llm:"))

            # Also verify stdio transport subprocess roundtrip
            proc = subprocess.run(
                [sys.executable, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "server.py")), "--url", f"http://127.0.0.1:{llm_port}/v1"],
                input='{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}\n{"jsonrpc":"2.0","method":"notifications/initialized"}\n{"jsonrpc":"2.0","id":2,"method":"resources/list"}\n',
                text=True,
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(proc.returncode, 0)
            lines = [json.loads(ln) for ln in proc.stdout.strip().splitlines()]
            self.assertEqual(len(lines), 2)
            self.assertEqual(lines[1]["result"]["resources"][0]["uri"], "ui://local-offload/quota-hud.html")
        finally:
            http_srv.shutdown()
            llm_srv.shutdown()
            http_srv.server_close()
            llm_srv.server_close()


if __name__ == "__main__":
    unittest.main()
