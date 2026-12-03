---
trigger: always_on
---

# Codex Orchestrator Governance Rule (Stage-Based & Per-Project)

When operating in Antigravity with the `codex` / `codex-dev` MCP server, follow this mandatory **per-project**, **two-layer orthogonal** workflow:

## 0. Mandatory Preflight (MUST)

- **Before any code-editing, feature, refactor, or bugfix task**, you **MUST** call `codex_list_models(cwd="<current_workspace_path>")` once to load this project's active `user_prefs` (`prefs_scope`: `"project"` | `"global"`, `delegation_strategy`, `mode`, `auto_effort_by_stage`, `orchestration_note`).
- Only pure Q&A or read-only lookups may skip this preflight. Never assume a previous project's strategy applies to a different workspace.

## 1. Two-Layer Orthogonal Governance

1. **Task Routing Strategy (`delegation_strategy` — Per-Project)**:
   - **`balanced` (效率优先 — Antigravity Lead + Dual-Plan Synthesis + Split Execution)**:
     1. **Dual-Plan & Synthesis (`plan`)**: Antigravity understands requirements, inspects code/data/live state, and drafts a plan; **in parallel, call `codex_ask(cwd=...)` so Codex independently drafts a second plan**. Compare item-by-item, synthesize one unified plan (explicitly noting what was adopted/rejected and why), and ask the user to approve. *(Tiny 1–2 line copy/style fixes may skip dual-plan synthesis.)*
     2. **Interface Lock & Split Execution (`execute`)**: After user approval, Antigravity locks interfaces & acceptance criteria: **Antigravity writes frontend/UI/copy**, while **backend/core logic/algorithms/unit tests are delegated to Codex** (`codex_run_task` / `codex_start_task`, using disjoint `allowed_paths` / `forbidden_paths` when working in parallel).
     3. **Verification & Isolated Review (`review`)**: Antigravity reads all diffs and runs tests; then **MUST** call `codex_review` (isolated read-only thread, max 2 rounds) before delivery.
   - **`codex_first` (Codex 优先 — Antigravity Plans & Verifies, Codex Executes All)**:
     1. **Dual-Plan & Synthesis (`plan`)**: Antigravity inspects code/data/live state and drafts a plan; call `codex_ask(cwd=...)` for Codex's independent plan; synthesize and confirm with the user.
     2. **Full Delegation (`execute`)**: After user approval, Antigravity **MUST NOT** directly edit project source code (except Antigravity-only runtime tools like Browser/DevTools). Translate the approved plan into a structured brief and delegate **all** coding, refactoring, and testing execution to Codex (`codex_run_task` / `codex_start_task`).
     3. **Strict Acceptance & Rework**: After Codex finishes, Antigravity reads the diffs and runs tests. If verification fails, send concrete rework items back to Codex; when passing (plus `codex_review` if needed), deliver in plain language.

2. **Model & Reasoning Configuration (`mode` — Per-Project)**:
   - **`auto` (分级编排)**: Let the MCP server apply the project's `auto_primary_model`, `auto_review_model`, `block_high_cost_models`, and 3-stage `auto_effort_by_stage` automatically — omit `reasoning_effort` on routine calls so stage defaults take effect:
     - `plan` → `codex_ask`
     - `execute` → `codex_run_task` / `codex_start_task`
     - `review` → `codex_review`
   - **`manual` (固定模型)**: Server automatically enforces the project's fixed `manual_model` and `manual_reasoning_effort` across all calls.

## 2. Guardrails & Mandatory Visibility

- **High-Cost Model Guard**: Primary model defaults to `gpt-6.2-sol`; do not switch to `gpt-6.2-astra` unless explicitly approved by the user (`allow_high_cost_model=true` or selected in `manual` mode).
- **Mandatory Model Visibility**: Always report the exact Codex `model`, `reasoning_effort`, and `thread_id` (plus `verdict` for reviews) returned by the tool.
- Read `codex-orchestration` skill for brief templates, parallel path-isolation rules, and reset-credit guardrails.
