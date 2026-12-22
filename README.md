# `local-offload-mcp`

**Zero-dependency MCP server offloading noisy prep tasks to local Metal/CUDA + inline SEP-1865 Quota Shield HUD.**

[![MIT Licence](https://img.shields.io/badge/licence-MIT-22c55e)](LICENSE)
[![Python 3.9+ Stdlib Only](https://img.shields.io/badge/python-3.9%2B%20stdlib%20only-38bdf8)](server.py)
[![SEP-1865 MCP App](https://img.shields.io/badge/MCP%20App-SEP--1865%20UI-22c55e)](server.py)

Every 15,000-token build failure log or sprawling `git diff` dumped into a cloud coding agent (`Antigravity`, `Claude Code`, `Cursor`, `OpenCode`) does **not** get billed just once — it sits inside the conversation trajectory and is re-read against your frontier quota on **every subsequent turn**.

`local-offload-mcp` (`server.py`, Python 3 stdlib only, `0` `pip` packages) intercepts five high-noise preparation tasks, executes them on your local Apple Silicon Metal (`llama.cpp`, `Ollama`, `MLX`) or NVIDIA CUDA (`TensorFold`, `vLLM`, `SGLang`) server — with instant deterministic AST fallback when offline — and returns compact, timestamp-free, **prefix-cache-safe** summaries.

---

## The 5 Cache-Safe Offload Tools

| Tool | What Gets Offloaded Locally | Returned to Frontier Context |
|---|---|---|
| `triage_git_diff` | Multi-file unified diffs (`repo_path` or `diff_text`) | Sorted file deltas, hunk ranges & security/breaking-change risk flags |
| `condense_failure_log` | Multi-megabyte test/compiler logs with ANSI clutter | Deduplicated exception signatures + exact `file:line` failure pointers |
| `extract_symbol_context` | Multi-thousand-line source files (`file_path` + `symbols`) | Exact AST function/class slices + top-level imports |
| `draft_unit_test_scaffold` | Boilerplate test matrices & edge-case skeletons | Clean `unittest` / `pytest` / `vitest` scaffold ready for refinement |
| `inspect_ui_screenshot` | Proprietary local PNG/JPEG screenshots (`image_path`) | On-device VLM layout, contrast & overflow audit (zero cloud upload) |

---

## Inline SEP-1865 & Antigravity `aux_pane` Quota Shield HUD

Every tool attaches the self-contained dark-lab **Quota Shield HUD** (`ui://local-offload/quota-hud.html`, `mimeType: "text/html;profile=mcp-app"`, served in the resource `text` field):
- Populates **both** `_meta.ui.resourceUri` and legacy `_meta["ui/resourceUri"]` for cross-host SEP-1865 compatibility.
- Declares `com.google.antigravity/ui` `entrypoints` (`aux_pane` and `global`) on `open_quota_hud` (safe for `{}` empty-argument launches).
- Tracks **Direct Offloaded Tokens**, **Net Direct Saved Tokens**, and **Compounded Multi-Turn Frontier Context Savings** across your active session turn horizon.

---

## Configuration (`stdio` & Streamable HTTP)

> **Important Antigravity Configuration Note:**  
> In Google Antigravity's `~/.gemini/config/mcp_config.json` and workspace `.agents/mcp_config.json`, Streamable HTTP MCP servers **require the key `"serverUrl"`** (do **not** use `"url"`, which is ignored for Streamable HTTP).

### Option A — Antigravity Streamable HTTP (`"serverUrl"`)

Start the local HTTP server on loopback:
```bash
python3 server.py --url http://127.0.0.1:8888/v1 --model DeepSeek-V4.1-Flash-1214 --http 8795
```

Add to `~/.gemini/config/mcp_config.json` or `.agents/mcp_config.json`:
```json
{
  "mcpServers": {
    "local-offload": {
      "serverUrl": "http://127.0.0.1:8795/mcp"
    }
  }
}
```

### Option B — Standard `stdio` (Antigravity / Claude Code / Cursor)

```json
{
  "mcpServers": {
    "local-offload": {
      "command": "python3",
      "args": ["/absolute/path/to/local-offload-mcp/server.py"],
      "env": {
        "LOCAL_OFFLOAD_URL": "http://127.0.0.1:11434/v1",
        "LOCAL_OFFLOAD_MODEL": "qwen3.6:35b-a3b",
        "LOCAL_OFFLOAD_TURN_HORIZON": "8"
      }
    }
  }
}
```

---

## Drop-In Agent Routing Rules

- **Antigravity / `.agents` Skill:** Copy [`.agents/skills/local-offload/SKILL.md`](.agents/skills/local-offload/SKILL.md) into your workspace.
- **Claude Code / OpenCode:** Copy the routing snippet from [`CLAUDE.md`](CLAUDE.md).

## Running Unit & Smoke Tests

```bash
python3 -m unittest discover -s tests -v
```

---

Built by **[FreeholdLabs](https://github.com/FreeholdLabs)** · MIT Licence · Companion to [`prompt-cache-xray`](https://github.com/FreeholdLabs/prompt-cache-xray) and [`spark-1s-cache-kit`](https://github.com/FreeholdLabs/spark-1s-cache-kit).

*Independent third-party air-gap attestation, custom MCP PII vault connectors, or sovereign enclave deployment: [freeholdlabs.org/advisory](https://freeholdlabs.org/advisory) · `advisory@freeholdlabs.org` (4-field zero-tracker scoping brief; optional PGP key).*
