---
trigger: always_on
---

# Codex Orchestrator Governance Rule (Per-Conversation & Stage-Based)

When operating in Antigravity with the `codex` / `codex-dev` MCP server, follow this strict 3-level decision chain:

## 0. Session Binding & 3-Level Short-Circuit (MUST)

1. **Detect Conversation `session_key`**: If the conversation contains a `[Codex Session Config | session_key=<key>]` context block (attached by the right-pane **Codex Status** sidebar), record `<key>` as this conversation's `session_key` and pass `session_key="<key>"` **only** to tools that accept it: `codex_list_models`, `codex_ask`, `codex_run_task`, `codex_start_task`, `codex_review`, `codex_generate_image`, and `codex_open_status`. Do **not** pass `session_key` to `codex_task_status`, `codex_cancel_task`, or `codex_manage_threads`. If no `session_key` is present, this conversation inherits the global defaults from **Codex Monitor**.
2. **Level 1 — Codex Enable/Disable Switch (`codex_enabled`)**:
   - If the attached session context states `codex_enabled=false`, OR `codex_list_models(session_key=...)` returns `user_prefs.codex_enabled == false`, **DO NOT call any Codex execution tool** (`codex_ask`, `codex_run_task`, `codex_start_task`, `codex_review`, `codex_generate_image`). Complete all work locally in Antigravity.
3. **Level 2 — Antigravity Low-Model Short-Circuit (applies when Codex is enabled)**:
   - When Codex is enabled (`codex_enabled=true`), if Antigravity itself is running in a **Low model / Low reasoning-effort tier**, **DO NOT call any Codex tools** — complete the task directly in Antigravity with zero Codex usage (unless the user explicitly asks to invoke Codex in the current message).
4. **Level 3 — Mandatory Preflight (when Codex is enabled & non-Low tier)**:
   - Before any code-editing, feature, refactor, or bugfix task, call `codex_list_models(session_key=...)` once to load the latest effective `user_prefs` (fast read-only check; does not launch `codex.exe` when disabled).

## 1. Two-Layer Orthogonal Governance (When Active)

1. **Task Routing Strategy (`delegation_strategy`)**:
   - **`balanced` (效率优先 — Antigravity Lead + Dual-Plan Synthesis + Split Execution)**:
     1. **Dual-Plan & Synthesis (`plan`)**: Antigravity inspects code/data/live state and drafts a plan; **in parallel, call `codex_ask(session_key=..., cwd=...)`** for Codex's independent plan. Compare item-by-item, synthesize one unified plan (noting what was adopted/rejected and why), and ask the user to approve. *(Tiny 1–2 line copy/style tweaks may skip dual-plan synthesis.)*
     2. **Interface Lock & Split Execution (`execute`)**: After user approval, Antigravity locks interfaces & acceptance criteria: **Antigravity writes frontend/UI/copy**, while **backend/core logic/algorithms/unit tests are delegated to Codex** (`codex_run_task` / `codex_start_task`, using disjoint `allowed_paths` / `forbidden_paths` when working in parallel).
     3. **Verification & Isolated Review (`review`)**: Antigravity reads all diffs and runs tests; then **MUST** call `codex_review` (isolated read-only thread, max 2 rounds) before delivery.
   - **`codex_first` (Codex 优先 — Antigravity Plans & Verifies, Codex Executes All)**:
     1. **Dual-Plan & Synthesis (`plan`)**: Antigravity inspects code/data/live state and drafts a plan; call `codex_ask` for Codex's independent plan; synthesize and confirm with the user.
     2. **Full Delegation (`execute`)**: After user approval, Antigravity **MUST NOT** directly edit project source code (except Antigravity-only tools like Browser/DevTools). Delegate **all** coding, refactoring, and testing execution to Codex (`codex_run_task` / `codex_start_task`).
     3. **Strict Acceptance & Rework**: After Codex finishes, Antigravity reads the diffs and runs tests. If verification fails, send concrete rework items back to Codex; when passing (plus `codex_review` if needed), deliver in plain language.

2. **Model & Reasoning Configuration (`mode`)**:
   - **`auto` (分级编排)**: Omit `reasoning_effort` on routine calls so the server applies the effective 3-stage `auto_effort_by_stage`: `plan` (`codex_ask`), `execute` (`codex_run_task`/`start_task`), `review` (`codex_review`).
   - **`manual` (固定模型)**: Server automatically enforces `manual_model` and `manual_reasoning_effort` across all calls.

## 2. Guardrails & Mandatory Visibility

- **Human Acceptance Gate Before Git Push (MUST)**: **NEVER** run `git push`, publish, or upload to GitHub / any remote repository automatically after implementation or review. Always deliver locally first and wait for explicit user acceptance and push confirmation.
- **High-Cost Model Guard**: Primary model defaults to `gpt-6.2-sol`; do not switch to `gpt-6.2-astra` unless explicitly approved by the user (`allow_high_cost_model=true` or selected in `manual` mode).
- **Mandatory Model Visibility**: Always report the exact Codex `model`, `reasoning_effort`, and `thread_id` (plus `verdict` for reviews) returned by the tool.
- Read `codex-orchestration` skill for brief templates, parallel path-isolation rules, and reset-credit guardrails.
