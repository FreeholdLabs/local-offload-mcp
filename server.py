#!/usr/bin/env python3
"""
local-offload-mcp — Cache-safe local Metal/CUDA prep offload MCP server + SEP-1865 Quota Shield HUD.
By FreeholdLabs (https://github.com/FreeholdLabs) | MIT Licence

Supports BOTH stdio JSON-RPC (default) and Streamable HTTP (/mcp via --http <port>) with zero pip
dependencies (Python 3.9+ stdlib only).

Offloads 5 context-bloating developer preparation tasks to a local OpenAI-compatible Metal or CUDA
endpoint (llama.cpp, TensorFold, vLLM, SGLang, Ollama, MLX) with deterministic AST/heuristic fallback:
  1. triage_git_diff
  2. condense_failure_log
  3. extract_symbol_context
  4. draft_unit_test_scaffold
  5. inspect_ui_screenshot

Attaches an inline & side-pane SEP-1865 Quota Shield HUD (ui://local-offload/quota-hud.html,
mimeType: "text/html;profile=mcp-app") populating both _meta.ui.resourceUri and legacy
_meta["ui/resourceUri"] plus Antigravity com.google.antigravity/ui aux_pane support.
"""

from __future__ import annotations

import argparse
import ast
import base64
import http.server
import json
import os
import re
import socketserver
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from typing import Any

SERVER_NAME = "local-offload-mcp"
SERVER_VERSION = "1.0.0"
HUD_URI = "ui://local-offload/quota-hud.html"
HUD_MIME = "text/html;profile=mcp-app"

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
HIGH_RISK_RE = re.compile(
    r"\b(auth|token|secret|password|permission|sudo|sql|execute|drop\s+table|eval|subprocess|"
    r"iptables|nft|ufw|docker|cors|csrf|crypto|hmac|verify)\b",
    re.IGNORECASE,
)


def est_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, (len(text.encode("utf-8", errors="replace")) + 3) // 4)


INLINE_HUD_META: dict[str, Any] = {
    "ui": {
        "resourceUri": HUD_URI,
        "visibility": ["model", "app"],
    },
    "ui/resourceUri": HUD_URI,
}

PANE_HUD_META: dict[str, Any] = {
    "ui": {
        "resourceUri": HUD_URI,
        "visibility": ["model", "app"],
    },
    "ui/resourceUri": HUD_URI,
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "Quota Shield HUD"},
            {"type": "global", "title": "Quota Shield HUD"},
        ]
    },
}

APP_ONLY_META: dict[str, Any] = {
    "ui": {
        "visibility": ["app"],
    }
}


QUOTA_HUD_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Quota Shield HUD · FreeholdLabs</title>
<style>
  :root {
    --bg: #070a10;
    --panel: #0d131f;
    --border: #1e293b;
    --cyan: #38bdf8;
    --green: #22c55e;
    --red: #ef4444;
    --text: #f8fafc;
    --muted: #94a3b8;
    --dim: #64748b;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: 'Geist', var(--font-sans, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif);
    padding: 14px;
    line-height: 1.45;
  }
  .mono { font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace; }
  .shell {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 16px;
  }
  .top {
    display: flex; justify-content: space-between; align-items: center; gap: 10px;
    padding-bottom: 12px; border-bottom: 1px solid var(--border); flex-wrap: wrap;
  }
  .eyebrow { color: var(--cyan); font-size: 10.5px; font-weight: 700; letter-spacing: 0.12em; text-transform: uppercase; }
  .title { font-size: 16px; font-weight: 800; margin-top: 2px; }
  .pill {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 4px 10px; border-radius: 999px; font-size: 11.5px; font-weight: 700;
    background: rgba(34, 197, 94, 0.14); color: var(--green); border: 1px solid rgba(34, 197, 94, 0.36);
  }
  .grid {
    display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-top: 12px;
  }
  @media (max-width: 680px) { .grid { grid-template-columns: repeat(2, 1fr); } }
  .box {
    background: #070b13; border: 1px solid var(--border); border-radius: 9px; padding: 10px 12px;
  }
  .k { font-size: 10.5px; color: var(--dim); font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; }
  .v { font-size: 17px; font-weight: 800; margin-top: 3px; }
  .bar-wrap { margin-top: 12px; }
  .bar-track { height: 10px; background: #162033; border-radius: 6px; overflow: hidden; display: flex; }
  .bar-saved { background: var(--green); height: 100%; transition: width 0.25s ease; }
  .bar-sent { background: var(--cyan); height: 100%; transition: width 0.25s ease; }
  .recent {
    margin-top: 12px; border-top: 1px solid var(--border); padding-top: 10px;
    font-size: 12px; color: var(--muted);
  }
  .row-item {
    display: flex; justify-content: space-between; padding: 4px 0;
    border-bottom: 1px dashed rgba(30, 41, 59, 0.6); gap: 8px;
  }
  .row-item:last-child { border-bottom: none; }
  button {
    background: #070b13; color: var(--text); border: 1px solid var(--border);
    border-radius: 7px; padding: 5px 10px; font-size: 11.5px; font-weight: 600; cursor: pointer;
  }
  button:hover { border-color: var(--cyan); color: var(--cyan); }
</style>
</head>
<body>
<div class="shell" id="root">
  <div class="top">
    <div>
      <div class="eyebrow">FreeholdLabs · Local Offload Quota Shield</div>
      <div class="title" id="hudTitle">Prefix-Safe Local Metal / CUDA Prep Offload</div>
    </div>
    <div style="display:flex;gap:8px;align-items:center;">
      <span class="pill mono" id="compressionBadge">94.0% Compression</span>
      <button class="mono" id="refreshBtn" title="Refresh session totals">Refresh</button>
    </div>
  </div>

  <div class="grid">
    <div class="box">
      <div class="k">Direct Offloaded</div>
      <div class="v mono" id="vDirect" style="color:var(--cyan);">0 tok</div>
    </div>
    <div class="box">
      <div class="k">Returned to Frontier</div>
      <div class="v mono" id="vReturned">0 tok</div>
    </div>
    <div class="box">
      <div class="k">Net Direct Saved</div>
      <div class="v mono" id="vNet" style="color:var(--green);">0 tok</div>
    </div>
    <div class="box">
      <div class="k">Compounded Multi-Turn</div>
      <div class="v mono" id="vCompounded" style="color:var(--green);">0 tok</div>
    </div>
  </div>

  <div class="bar-wrap">
    <div style="display:flex;justify-content:space-between;font-size:11.5px;color:var(--muted);margin-bottom:5px;">
      <span id="barCaption">Session Footprint Shielded from Frontier Context</span>
      <span class="mono" id="engineTag">local_endpoint</span>
    </div>
    <div class="bar-track">
      <div class="bar-saved" id="barSaved" style="width:90%"></div>
      <div class="bar-sent" id="barSent" style="width:10%"></div>
    </div>
  </div>

  <div class="recent" id="recentList">
    <div class="mono" style="font-size:11px;color:var(--dim);">Waiting for offload call…</div>
  </div>
</div>

<script>
(function() {
  let rpcId = 1;
  const pending = new Map();

  function post(msg) {
    if (window.parent && window.parent !== window) {
      window.parent.postMessage(msg, "*");
    }
  }

  function sendRequest(method, params) {
    const id = rpcId++;
    return new Promise((resolve, reject) => {
      pending.set(id, {resolve, reject});
      post({jsonrpc: "2.0", id, method, params: params || {}});
      setTimeout(() => {
        if (pending.has(id)) {
          pending.delete(id);
          reject(new Error("RPC timeout"));
        }
      }, 5000);
    });
  }

  function notifySize() {
    const h = Math.ceil(document.documentElement.scrollHeight || document.body.scrollHeight || 240);
    const w = Math.ceil(document.documentElement.scrollWidth || 640);
    post({jsonrpc: "2.0", method: "ui/notifications/size-changed", params: {width: w, height: h}});
  }

  function renderLedger(sc) {
    if (!sc) return;
    const ledger = sc.session_ledger || sc;
    const direct = Number(ledger.total_raw_input_tokens || 0);
    const ret = Number(ledger.total_returned_tokens || 0);
    const net = Number(ledger.total_direct_saved_tokens || 0);
    const comp = Number(ledger.total_compounded_saved_tokens || 0);
    const horizon = Number(ledger.turn_horizon || 8);
    const pct = direct > 0 ? Math.max(0, Math.min(99.9, (net / direct) * 100)) : 0;

    document.getElementById("vDirect").textContent = direct.toLocaleString() + " tok";
    document.getElementById("vReturned").textContent = ret.toLocaleString() + " tok";
    document.getElementById("vNet").textContent = net.toLocaleString() + " tok";
    document.getElementById("vCompounded").textContent = comp.toLocaleString() + " tok";
    document.getElementById("compressionBadge").textContent = pct.toFixed(1) + "% Shielded";
    document.getElementById("barCaption").textContent =
      `Compounded across ${horizon}-turn horizon · ${Number(ledger.calls_count || 0)} offload calls`;
    document.getElementById("engineTag").textContent = sc.engine_mode || ledger.last_engine_mode || "local-ready";

    const savedW = direct > 0 ? Math.max(4, (net / direct) * 100) : 88;
    document.getElementById("barSaved").style.width = savedW.toFixed(1) + "%";
    document.getElementById("barSent").style.width = Math.max(0, 100 - savedW).toFixed(1) + "%";

    const hist = ledger.recent_calls || [];
    const listEl = document.getElementById("recentList");
    if (hist.length) {
      listEl.innerHTML = hist.slice(-4).reverse().map(item => {
        const t = String(item.tool || "").replace(/</g, "&lt;");
        return `<div class="row-item mono">
          <span style="color:var(--text);font-weight:600;">${t}</span>
          <span>${Number(item.raw_tokens).toLocaleString()} → ${Number(item.returned_tokens).toLocaleString()} tok <span style="color:var(--green)">(-${Number(item.compounded_saved).toLocaleString()} compounded)</span></span>
        </div>`;
      }).join("");
    }
    notifySize();
  }

  window.addEventListener("message", (ev) => {
    const msg = ev.data;
    if (!msg || msg.jsonrpc !== "2.0") return;

    if (msg.id !== undefined && (msg.result !== undefined || msg.error !== undefined)) {
      const p = pending.get(msg.id);
      if (p) {
        pending.delete(msg.id);
        if (msg.error) p.reject(msg.error);
        else p.resolve(msg.result);
      }
      return;
    }

    if (msg.method === "ping") {
      post({jsonrpc: "2.0", id: msg.id, result: {}});
      return;
    }

    if (msg.method === "ui/notifications/tool-input") {
      const args = (msg.params && msg.params.arguments) || {};
      if (args) document.getElementById("engineTag").textContent = "running local offload…";
      notifySize();
    } else if (msg.method === "ui/notifications/tool-result") {
      const res = msg.params || {};
      if (res.structuredContent) renderLedger(res.structuredContent);
    }
  });

  document.getElementById("refreshBtn").addEventListener("click", async () => {
    try {
      const r = await sendRequest("tools/call", {name: "refresh_quota_ledger", arguments: {}});
      if (r && r.structuredContent) renderLedger(r.structuredContent);
    } catch (_e) {}
  });

  if (typeof ResizeObserver !== "undefined") {
    new ResizeObserver(() => notifySize()).observe(document.body);
  }

  // SEP-1865 handshake
  sendRequest("ui/initialize", {
    protocolVersion: "2026-01-26",
    appInfo: {name: "Quota Shield HUD", version: "1.0.0"},
    appCapabilities: {}
  }).then(() => {
    post({jsonrpc: "2.0", method: "ui/notifications/initialized", params: {}});
    notifySize();
  }).catch(() => {
    notifySize();
  });
})();
</script>
</body>
</html>
"""


class QuotaLedger:
    """Thread-safe tracker of direct offloaded tokens & compounded multi-turn context savings."""

    def __init__(self, turn_horizon: int = 8) -> None:
        self.turn_horizon = max(1, turn_horizon)
        self._lock = threading.Lock()
        self.calls_count = 0
        self.total_raw_input_tokens = 0
        self.total_returned_tokens = 0
        self.total_direct_saved_tokens = 0
        self.total_compounded_saved_tokens = 0
        self.last_engine_mode = "ready"
        self.recent_calls: list[dict[str, Any]] = []

    def record(self, tool: str, raw_tokens: int, returned_tokens: int, engine_mode: str, elapsed_s: float) -> dict[str, Any]:
        direct_saved = max(0, raw_tokens - returned_tokens)
        compounded_saved = direct_saved * self.turn_horizon
        with self._lock:
            self.calls_count += 1
            self.total_raw_input_tokens += raw_tokens
            self.total_returned_tokens += returned_tokens
            self.total_direct_saved_tokens += direct_saved
            self.total_compounded_saved_tokens += compounded_saved
            self.last_engine_mode = engine_mode
            self.recent_calls.append({
                "call_index": self.calls_count,
                "tool": tool,
                "raw_tokens": raw_tokens,
                "returned_tokens": returned_tokens,
                "direct_saved": direct_saved,
                "compounded_saved": compounded_saved,
                "elapsed_s": round(elapsed_s, 3),
                "engine_mode": engine_mode,
            })
            if len(self.recent_calls) > 24:
                self.recent_calls = self.recent_calls[-24:]
            return self.snapshot_unlocked()

    def snapshot_unlocked(self) -> dict[str, Any]:
        return {
            "calls_count": self.calls_count,
            "turn_horizon": self.turn_horizon,
            "total_raw_input_tokens": self.total_raw_input_tokens,
            "total_returned_tokens": self.total_returned_tokens,
            "total_direct_saved_tokens": self.total_direct_saved_tokens,
            "total_compounded_saved_tokens": self.total_compounded_saved_tokens,
            "last_engine_mode": self.last_engine_mode,
            "recent_calls": list(self.recent_calls),
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self.snapshot_unlocked()


class LocalInferenceAdapter:
    """Calls local Metal/CUDA OpenAI-compatible endpoint with deterministic offline AST fallback."""

    def __init__(self, base_url: str, model: str, vision_model: str | None = None, timeout_s: int = 45) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.vision_model = vision_model or model
        self.timeout_s = timeout_s

    def try_chat(self, system_prompt: str, user_content: Any, is_vision: bool = False, max_tokens: int = 600) -> tuple[str | None, str]:
        if os.environ.get("LOCAL_OFFLOAD_FORCE_DETERMINISTIC") == "1":
            return None, "deterministic_local_ast"

        payload = {
            "model": self.vision_model if is_vision else self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "temperature": 0.0,
            "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            msg = ((data.get("choices") or [{}])[0]).get("message") or {}
            txt = str(msg.get("content") or "").strip()
            txt = re.sub(r"<think>.*?</think>", "", txt, flags=re.DOTALL | re.IGNORECASE).strip()
            if txt:
                return txt, f"local_llm:{payload['model']}"
        except Exception:
            pass
        return None, "deterministic_local_ast"


# ---------------------------------------------------------------------------
# 5 Cache-Safe Prep Tool Implementations (Deterministic, Timestamp-Free Output)
# ---------------------------------------------------------------------------
def tool_triage_git_diff(args: dict[str, Any], adapter: LocalInferenceAdapter) -> tuple[str, int, str]:
    diff_text = str(args.get("diff_text") or "")
    repo_path = args.get("repo_path")
    git_ref = str(args.get("git_ref") or "HEAD")
    if not diff_text and repo_path and os.path.isdir(str(repo_path)):
        try:
            diff_text = subprocess.check_output(
                ["git", "-C", str(repo_path), "diff", git_ref],
                text=True,
                errors="replace",
                timeout=10,
            )
        except Exception as exc:
            diff_text = f"ERROR reading git diff: {exc}"

    raw_tok = est_tokens(diff_text)
    files: dict[str, dict[str, Any]] = {}
    cur_file = "unknown"
    for line in diff_text.splitlines():
        if line.startswith("+++ b/"):
            cur_file = line[6:].strip()
            files.setdefault(cur_file, {"added": 0, "removed": 0, "risks": set(), "hunks": []})
        elif line.startswith("@@ ") and cur_file in files:
            hunk_hdr = line.split("@@")[1].strip() if "@@" in line else line
            files[cur_file]["hunks"].append(hunk_hdr)
        elif line.startswith("+") and not line.startswith("+++"):
            files.setdefault(cur_file, {"added": 0, "removed": 0, "risks": set(), "hunks": []})
            files[cur_file]["added"] += 1
            for m in HIGH_RISK_RE.findall(line):
                files[cur_file]["risks"].add(m.lower())
        elif line.startswith("-") and not line.startswith("---"):
            files.setdefault(cur_file, {"added": 0, "removed": 0, "risks": set(), "hunks": []})
            files[cur_file]["removed"] += 1

    llm_out, mode = adapter.try_chat(
        "Summarise this git diff deterministically by file, listing line deltas and security/breaking risks in <= 180 words. No timestamps.",
        diff_text[:24000],
        max_tokens=360,
    )
    if llm_out:
        return llm_out, raw_tok, mode

    rows = ["### Git Diff Triage (Deterministic Local Summary)"]
    for fname in sorted(files.keys()):
        meta = files[fname]
        risk_str = f" · risks={','.join(sorted(meta['risks']))}" if meta["risks"] else ""
        hunk_str = f" · hunks={','.join(meta['hunks'][:3])}" if meta["hunks"] else ""
        rows.append(f"- `{fname}` (+{meta['added']} / -{meta['removed']}){risk_str}{hunk_str}")
    if len(rows) == 1:
        rows.append("- No modified files detected in diff.")
    return "\n".join(rows), raw_tok, mode


def tool_condense_failure_log(args: dict[str, Any], adapter: LocalInferenceAdapter) -> tuple[str, int, str]:
    log_text = str(args.get("log_text") or "")
    log_path = args.get("log_path")
    if not log_text and log_path and os.path.isfile(str(log_path)):
        with open(str(log_path), "r", encoding="utf-8", errors="replace") as fh:
            log_text = fh.read()

    raw_tok = est_tokens(log_text)
    cleaned = ANSI_RE.sub("", log_text)
    lines = [ln.rstrip() for ln in cleaned.splitlines() if ln.strip()]

    err_re = re.compile(r"(error|exception|traceback|failed|fatal|panic|assert|errno)", re.IGNORECASE)
    file_line_re = re.compile(r'([A-Za-z0-9_./-]+\.(?:py|ts|tsx|js|rs|go|zig|c|cc|cu))(?::(\d+)|", line (\d+))')

    anchors: list[str] = []
    seen_anchors: set[str] = set()
    key_errors: list[str] = []
    seen_errs: set[str] = set()

    for ln in lines:
        for m in file_line_re.finditer(ln):
            lno = m.group(2) or m.group(3) or "?"
            anc = f"{m.group(1)}:{lno}"
            if anc not in seen_anchors:
                seen_anchors.add(anc)
                anchors.append(anc)
        if err_re.search(ln):
            norm = re.sub(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}\S*", "", ln).strip()[:180]
            if norm and norm not in seen_errs:
                seen_errs.add(norm)
                key_errors.append(norm)

    llm_out, mode = adapter.try_chat(
        "Extract root-cause failure signatures and exact file:line locations from this build/test log in <= 160 words. Omit timestamps.",
        "\n".join(lines[-250:]),
        max_tokens=340,
    )
    if llm_out:
        return llm_out, raw_tok, mode

    out = ["### Condensed Failure Log"]
    if anchors:
        out.append("- **Failing Locations:** " + ", ".join(f"`{a}`" for a in anchors[:8]))
    if key_errors:
        out.append("- **Unique Error Signatures:**")
        for e in key_errors[:8]:
            out.append(f"  - `{e}`")
    else:
        for tail_ln in lines[-6:]:
            out.append(f"  - `{tail_ln[:180]}`")
    return "\n".join(out), raw_tok, mode


def tool_extract_symbol_context(args: dict[str, Any], _adapter: LocalInferenceAdapter) -> tuple[str, int, str]:
    source = str(args.get("source_text") or "")
    file_path = args.get("file_path")
    if not source and file_path and os.path.isfile(str(file_path)):
        with open(str(file_path), "r", encoding="utf-8", errors="replace") as fh:
            source = fh.read()

    symbols = [str(s).strip() for s in (args.get("symbols") or []) if str(s).strip()]
    raw_tok = est_tokens(source)
    src_lines = source.splitlines()
    extracted: list[str] = ["### Extracted Symbol Context"]

    try:
        tree = ast.parse(source)
        imports = []
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)) and hasattr(node, "lineno"):
                imports.append(src_lines[node.lineno - 1])
        if imports:
            extracted.append("```python\n" + "\n".join(imports[:12]) + "\n```")
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if (not symbols) or (node.name in symbols):
                    start = max(0, node.lineno - 1)
                    end = min(len(src_lines), getattr(node, "end_lineno", node.lineno + 20))
                    snippet = "\n".join(src_lines[start:end])
                    extracted.append(f"#### `{node.name}` (lines {start + 1}–{end})\n```python\n{snippet}\n```")
        if len(extracted) > 1:
            return "\n".join(extracted), raw_tok, "deterministic_local_ast"
    except SyntaxError:
        pass

    # Language-agnostic fallback slicer
    for sym in symbols or ["main"]:
        pat = re.compile(rf"\b(?:def|class|function|fn|pub\s+fn|const|interface|type)\s+{re.escape(sym)}\b")
        for idx, ln in enumerate(src_lines):
            if pat.search(ln):
                end = min(len(src_lines), idx + 30)
                extracted.append(f"#### `{sym}` (lines {idx + 1}–{end})\n```\n" + "\n".join(src_lines[idx:end]) + "\n```")
                break
    return "\n".join(extracted), raw_tok, "deterministic_local_ast"


def tool_draft_unit_test_scaffold(args: dict[str, Any], adapter: LocalInferenceAdapter) -> tuple[str, int, str]:
    target_code = str(args.get("target_code") or "")
    framework = str(args.get("framework") or "unittest")
    focus_cases = [str(c) for c in (args.get("focus_cases") or [])]
    raw_tok = max(est_tokens(target_code), 120)

    llm_out, mode = adapter.try_chat(
        f"Generate a concise {framework} unit test scaffold covering edge cases ({', '.join(focus_cases) or 'happy path, boundary, error'}). Code only.",
        target_code[:16000],
        max_tokens=500,
    )
    if llm_out:
        return llm_out, raw_tok, mode

    fn_names: list[str] = []
    try:
        t = ast.parse(target_code)
        fn_names = [n.name for n in t.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    except Exception:
        fn_names = re.findall(r"\bdef\s+([A-Za-z_][A-Za-z0-9_]*)", target_code)

    fn_names = fn_names or ["target_behavior"]
    lines = [
        f"### Unit Test Scaffold (`{framework}`)",
        "```python",
        "import unittest",
        "",
        "class TestGeneratedScaffold(unittest.TestCase):",
    ]
    for fn in fn_names[:6]:
        lines.append(f"    def test_{fn}_happy_and_edge_cases(self) -> None:")
        for c in (focus_cases or ["nominal input", "empty/null boundary", "malformed input"]):
            lines.append(f"        # Verify: {c}")
        lines.append("        self.assertTrue(True)")
        lines.append("")
    lines.append("if __name__ == '__main__':\n    unittest.main()\n```")
    return "\n".join(lines), raw_tok, "deterministic_local_ast"


def _inspect_png_or_jpeg_dims(raw: bytes) -> tuple[str, int, int]:
    if raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) >= 24:
        w, h = struct.unpack(">II", raw[16:24])
        return "image/png", w, h
    if raw.startswith(b"\xff\xd8"):
        return "image/jpeg", 0, 0
    return "application/octet-stream", 0, 0


def tool_inspect_ui_screenshot(args: dict[str, Any], adapter: LocalInferenceAdapter) -> tuple[str, int, str]:
    image_path = args.get("image_path")
    b64 = str(args.get("image_base64") or "")
    checks = str(args.get("checks") or "Check layout alignment, overflow, contrast, and broken UI states.")

    raw_bytes = b""
    if image_path and os.path.isfile(str(image_path)):
        with open(str(image_path), "rb") as fh:
            raw_bytes = fh.read()
        b64 = base64.b64encode(raw_bytes).decode("ascii")
    elif b64:
        raw_bytes = base64.b64decode(b64)

    mime, w, h = _inspect_png_or_jpeg_dims(raw_bytes)
    # Cloud multimodal image cost equivalent (~1,100–1,600 vision tokens avoided per high-res screenshot)
    raw_tok = max(1100, len(raw_bytes) // 900)

    if b64:
        user_payload = [
            {"type": "text", "text": f"UI QA Audit ({checks}). Return concise bullet findings only."},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
        ]
        llm_out, mode = adapter.try_chat(
            "You are a deterministic local VLM UI auditor. Report layout, contrast, clipping, and text legibility concisely.",
            user_payload,
            is_vision=True,
            max_tokens=360,
        )
        if llm_out:
            return llm_out, raw_tok, mode

    dim_note = f"{w}×{h} px" if (w and h) else f"{len(raw_bytes):,} bytes"
    summary = (
        f"### Local UI Screenshot Preflight (Zero-Cloud Image Audit)\n"
        f"- **Format & Footprint:** `{mime}` ({dim_note}) verified locally without cloud upload.\n"
        f"- **Requested Checks:** {checks}\n"
        f"- **Note:** Start local vision sidecar (`LOCAL_OFFLOAD_URL`) for pixel-level VLM semantic critique."
    )
    return summary, raw_tok, "deterministic_local_ast"


TOOLS_MANIFEST: list[dict[str, Any]] = [
    {
        "name": "triage_git_diff",
        "title": "Triage Git Diff Locally",
        "description": "Offload large multi-file git diffs to local Metal/CUDA and return a compact, prefix-cache-safe risk summary.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "diff_text": {"type": "string", "description": "Raw unified git diff text"},
                "repo_path": {"type": "string", "description": "Optional local git repo path if diff_text omitted"},
                "git_ref": {"type": "string", "description": "Optional git ref (default HEAD)"},
            },
        },
        "_meta": INLINE_HUD_META,
    },
    {
        "name": "condense_failure_log",
        "title": "Condense Failure Log Locally",
        "description": "Strip ANSI clutter and repetitive stack frames from noisy build/test logs into root-cause file:line signatures.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "log_text": {"type": "string", "description": "Raw terminal/test failure log"},
                "log_path": {"type": "string", "description": "Optional path to local log file"},
            },
        },
        "_meta": INLINE_HUD_META,
    },
    {
        "name": "extract_symbol_context",
        "title": "Extract Symbol Context Locally",
        "description": "Slice targeted function/class AST definitions and imports without loading entire multi-thousand-line files into frontier context.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_path": {"type": "string", "description": "Local source file path"},
                "source_text": {"type": "string", "description": "Optional inline source text"},
                "symbols": {"type": "array", "items": {"type": "string"}, "description": "Target function or class names"},
            },
        },
        "_meta": INLINE_HUD_META,
    },
    {
        "name": "draft_unit_test_scaffold",
        "title": "Draft Unit Test Scaffold Locally",
        "description": "Generate deterministic unit-test skeletons and edge-case matrices on local Metal/CUDA before frontier refinement.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_code": {"type": "string", "description": "Function or module code under test"},
                "framework": {"type": "string", "description": "Test framework (e.g. unittest, pytest, vitest)"},
                "focus_cases": {"type": "array", "items": {"type": "string"}, "description": "Specific edge cases to cover"},
            },
        },
        "_meta": INLINE_HUD_META,
    },
    {
        "name": "inspect_ui_screenshot",
        "title": "Inspect UI Screenshot Locally",
        "description": "Route local UI screenshots to an on-device VLM for layout, contrast, and overflow triage with zero cloud upload.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "image_path": {"type": "string", "description": "Path to local PNG/JPEG screenshot"},
                "image_base64": {"type": "string", "description": "Optional base64-encoded screenshot"},
                "checks": {"type": "string", "description": "Specific visual checks to run"},
            },
        },
        "_meta": INLINE_HUD_META,
    },
    {
        "name": "open_quota_hud",
        "title": "Quota Shield HUD",
        "description": "Open the live SEP-1865 Quota Shield HUD showing direct offloaded tokens and compounded multi-turn context savings.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
        "_meta": PANE_HUD_META,
    },
    {
        "name": "refresh_quota_ledger",
        "title": "Refresh Quota Ledger",
        "description": "App-only refresh endpoint for Quota Shield HUD.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
        "_meta": APP_ONLY_META,
    },
]


class LocalOffloadMCPServer:
    def __init__(self, adapter: LocalInferenceAdapter, ledger: QuotaLedger) -> None:
        self.adapter = adapter
        self.ledger = ledger

    def handle_rpc(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        method = msg.get("method")
        msg_id = msg.get("id")
        params = msg.get("params") or {}

        # Notifications have no id -> return None
        if msg_id is None:
            return None

        if method == "initialize":
            client_proto = str(params.get("protocolVersion") or "2025-06-18")
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": client_proto,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False},
                        "extensions": {
                            "io.modelcontextprotocol/ui": {
                                "mimeTypes": [HUD_MIME],
                            }
                        },
                    },
                    "serverInfo": {
                        "name": SERVER_NAME,
                        "version": SERVER_VERSION,
                    },
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS_MANIFEST}}

        if method == "resources/list":
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "resources": [
                        {
                            "uri": HUD_URI,
                            "name": "Quota Shield HUD",
                            "description": "Interactive SEP-1865 Quota Shield HUD tracking direct offloaded & compounded multi-turn saved tokens.",
                            "mimeType": HUD_MIME,
                            "_meta": {
                                "ui": {"prefersBorder": False},
                                "com.google.antigravity/ui": {"scrollable": False},
                            },
                        }
                    ]
                },
            }

        if method == "resources/read":
            uri = str(params.get("uri") or "")
            if uri != HUD_URI:
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32602, "message": f"Unknown resource URI: {uri}"},
                }
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "contents": [
                        {
                            "uri": HUD_URI,
                            "mimeType": HUD_MIME,
                            "text": QUOTA_HUD_HTML,
                            "_meta": {
                                "ui": {"prefersBorder": False},
                                "com.google.antigravity/ui": {"scrollable": False},
                            },
                        }
                    ]
                },
            }

        if method == "tools/call":
            name = str(params.get("name") or "")
            args = params.get("arguments") or {}
            t0 = time.perf_counter()

            if name in ("open_quota_hud", "refresh_quota_ledger"):
                snap = self.ledger.snapshot()
                text_summary = (
                    f"Quota Shield HUD: {snap['total_raw_input_tokens']:,} direct tokens offloaded, "
                    f"{snap['total_compounded_saved_tokens']:,} compounded multi-turn tokens shielded."
                )
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": text_summary}],
                        "structuredContent": {"tool": name, "engine_mode": snap["last_engine_mode"], "session_ledger": snap},
                    },
                }

            dispatch = {
                "triage_git_diff": tool_triage_git_diff,
                "condense_failure_log": tool_condense_failure_log,
                "extract_symbol_context": tool_extract_symbol_context,
                "draft_unit_test_scaffold": tool_draft_unit_test_scaffold,
                "inspect_ui_screenshot": tool_inspect_ui_screenshot,
            }
            fn = dispatch.get(name)
            if fn is None:
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {name}"},
                }

            summary_text, raw_tok, engine_mode = fn(args, self.adapter)
            ret_tok = est_tokens(summary_text)
            elapsed_s = time.perf_counter() - t0
            snap = self.ledger.record(name, raw_tok, ret_tok, engine_mode, elapsed_s)

            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": summary_text}],
                    "structuredContent": {
                        "tool": name,
                        "engine_mode": engine_mode,
                        "call_metrics": {
                            "raw_input_tokens": raw_tok,
                            "returned_tokens": ret_tok,
                            "direct_saved_tokens": max(0, raw_tok - ret_tok),
                            "compounded_saved_tokens": max(0, raw_tok - ret_tok) * snap["turn_horizon"],
                            "elapsed_s": round(elapsed_s, 3),
                        },
                        "session_ledger": snap,
                    },
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }


class ThreadedMCPHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_streamable_http_handler(mcp_server: LocalOffloadMCPServer):
    class MCPHTTPHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_args) -> None:
            return

        def do_GET(self) -> None:
            if self.path == "/health":
                raw = json.dumps({"status": "ok", "server": SERVER_NAME, "version": SERVER_VERSION}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            self.send_error(405, "Use POST /mcp for Streamable HTTP JSON-RPC")

        def do_POST(self) -> None:
            if not self.path.startswith("/mcp"):
                self.send_error(404, "Endpoint is /mcp")
                return
            length = int(self.headers.get("Content-Length", "0") or "0")
            body = json.loads(self.rfile.read(length).decode("utf-8"))

            if isinstance(body, list):
                responses = [r for m in body if (r := mcp_server.handle_rpc(m)) is not None]
                if not responses:
                    self.send_response(202)
                    self.end_headers()
                    return
                raw = json.dumps(responses, ensure_ascii=False).encode("utf-8")
            else:
                resp = mcp_server.handle_rpc(body)
                if resp is None:
                    self.send_response(202)
                    self.end_headers()
                    return
                raw = json.dumps(resp, ensure_ascii=False).encode("utf-8")

            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    return MCPHTTPHandler


def run_stdio(mcp_server: LocalOffloadMCPServer) -> int:
    for line in sys.stdin:
        s = line.strip()
        if not s:
            continue
        try:
            msg = json.loads(s)
        except json.JSONDecodeError:
            continue
        resp = mcp_server.handle_rpc(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="local-offload-mcp server (stdio or Streamable HTTP /mcp).")
    ap.add_argument("--url", default=os.environ.get("LOCAL_OFFLOAD_URL", "http://127.0.0.1:8888/v1"), help="Local OpenAI-compatible Metal/CUDA /v1 endpoint")
    ap.add_argument("--model", default=os.environ.get("LOCAL_OFFLOAD_MODEL", "DeepSeek-V4.1-Flash-1214"), help="Local text/code model ID")
    ap.add_argument("--vision-model", default=os.environ.get("LOCAL_OFFLOAD_VISION_MODEL"), help="Optional local VLM ID")
    ap.add_argument("--turn-horizon", type=int, default=int(os.environ.get("LOCAL_OFFLOAD_TURN_HORIZON", "8")), help="Subsequent frontier turn horizon for compounded context savings")
    ap.add_argument("--http", type=int, default=None, help="Serve Streamable HTTP on 127.0.0.1:<port>/mcp instead of stdio")
    ap.add_argument("--host", default="127.0.0.1", help="Bind host for --http mode (default 127.0.0.1)")
    args = ap.parse_args()

    adapter = LocalInferenceAdapter(base_url=args.url, model=args.model, vision_model=args.vision_model)
    ledger = QuotaLedger(turn_horizon=args.turn_horizon)
    server = LocalOffloadMCPServer(adapter=adapter, ledger=ledger)

    if args.http is not None:
        httpd = ThreadedMCPHTTPServer((args.host, args.http), make_streamable_http_handler(server))
        sys.stderr.write(f"{SERVER_NAME} v{SERVER_VERSION} listening on http://{args.host}:{args.http}/mcp\n")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            httpd.server_close()
        return 0

    return run_stdio(server)


if __name__ == "__main__":
    raise SystemExit(main())
