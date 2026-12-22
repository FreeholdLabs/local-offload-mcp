---
name: local-offload
description: >-
  Offload noisy, context-bloating preparation work (large git diffs, multi-thousand-line
  build/test failure logs, targeted AST symbol extraction, boilerplate unit-test scaffolds,
  and local UI screenshot triage) to local Metal or CUDA inference via local-offload-mcp,
  keeping frontier context lean and prefix-cache intact.
---

# Local Offload Routing Protocol (`local-offload-mcp`)

Preserve frontier quota and KV prefix cache stability by delegating noisy pre-processing to `local-offload-mcp` tools before loading raw dumps into the conversation history:

1. **Diffs > 150 lines (`triage_git_diff`):** Pass `repo_path` or `diff_text` to rank modified files, line deltas, and high-risk hunks before reading only the specific hunks that require edits.
2. **Failing CI / Build / Test Logs > 60 lines (`condense_failure_log`):** Pass `log_path` or `log_text` to strip ANSI noise and duplicate frames into exact `file:line` failure signatures.
3. **Large Source Files > 400 lines (`extract_symbol_context`):** Slice target functions/classes and imports locally rather than ingesting entire files.
4. **Test Boilerplate (`draft_unit_test_scaffold`):** Draft skeleton test suites and edge-case matrices locally, then refine assertions directly.
5. **Private UI Verification (`inspect_ui_screenshot`):** Triage local screenshots through an on-device VLM without uploading proprietary screens to cloud vision APIs.
6. **Quota Inspection (`open_quota_hud`):** Open or update the SEP-1865 Quota Shield HUD in the side pane (`aux_pane`) to inspect direct offloaded tokens and compounded multi-turn context savings.
