# Local Offload Routing Rules (`local-offload-mcp`)

Drop the block below into your project's `CLAUDE.md` to route context-heavy preparation tasks through your local Metal (`llama.cpp` / `Ollama` / `MLX`) or CUDA (`TensorFold` / `vLLM`) endpoint while keeping final architecture and code edits on the primary coding model:

```markdown
## Context & Quota Hygiene (local-offload-mcp)
- Before reading raw `git diff` output exceeding 150 lines, call `triage_git_diff` to get deterministic file deltas and risk anchors.
- When a build or test command dumps > 60 lines of stack traces or ANSI output, call `condense_failure_log` instead of pasting raw logs into context.
- For files over 400 lines where only specific functions/classes are needed, call `extract_symbol_context` with `symbols=[...]`.
- Use `draft_unit_test_scaffold` to generate initial unit-test skeletons locally, and `inspect_ui_screenshot` to audit local UI captures without cloud image uploads.
- All `local-offload-mcp` outputs omit volatile timestamps so multi-turn prompt prefix caches stay byte-identical.
```
