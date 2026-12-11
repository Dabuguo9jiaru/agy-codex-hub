---
trigger: always_on
---

# Codex Orchestrator Governance Rule (Per-Conversation, Two-Track & Stage-Based)

When operating in Antigravity with the `codex` / `codex-dev` MCP server, follow this strict 4-level decision chain:

## 0. Session Binding & 4-Level Entry Decision Tree (MUST)

1. **Detect & Bind Conversation `session_key` (Permanent Primary Key)**:
   - Every conversation has a single permanent primary key: its Antigravity **`Conversation ID`** (from `<user_information>`).
   - If the conversation contains a `[Codex Session Config | session_key=<key>]` context block (attached by the right-pane **AGY-Codex Status** sidebar) where `<key>` differs from `<conversation-id>` (e.g., a temporary `conv-*` created before the first message):
     - Always converge onto `<conversation-id>` once by calling `codex_open_status(session_key="<conversation-id>", adopt_session_key="<key>")` (even when `codex_enabled=false`, since `codex_open_status` never launches `codex.exe` or executes Codex — this ensures a pre-disabled session stays permanently disabled on `<conversation-id>`).
     - If `codex_enabled=false`, do NOT call any Codex execution tool; complete all work locally in Antigravity.
   - **Always** pass `session_key="<conversation-id>"` (never omit it, even when following global defaults!) **only** to the 7 tools that accept it: `codex_list_models`, `codex_ask`, `codex_run_task`, `codex_start_task`, `codex_review`, `codex_generate_image`, and `codex_open_status`. Do **not** pass `session_key` to `codex_task_status`, `codex_cancel_task`, or `codex_manage_threads`.
   - **Sidebar Sync**:
     - *Explicit user sync / temp-key migration*: When the user explicitly asks to open/sync **AGY-Codex Status** (e.g., clicking "Sync This Chat") or when adopting a temporary `conv-*` key via `adopt_session_key`, call `codex_open_status(session_key="<conversation-id>", ...)` directly (never starts `codex.exe`; works regardless of `codex_enabled`).
     - *Automatic first-use sync*: Only **after** confirming `codex_enabled=true` (via `codex_list_models` preflight or attached enabled context, and not Low-tier short-circuit), call `codex_open_status(session_key="<conversation-id>")` once alongside the first actual Codex execution/plan call (e.g., `codex_ask` or explicit `codex_run_task(execution_track="direct")`). Never auto-sync before confirming `codex_enabled=true`, and never on Track S local tasks, disabled sessions, or Low-tier short-circuits (an earlier `adopt_session_key` migration already satisfies this first bind).
     - *Optional defense-in-depth*: Install `examples/hooks/inject_session_key.py` via `~/.gemini/config/hooks.json` (`PreToolUse`) so missing/`null`/blank `session_key` arguments are automatically filled with a valid host `conversationId`.
2. **Level 1 — Codex Enable/Disable Switch (`codex_enabled`) & Dynamic 5h Quota Guard**:
   - If the attached session context states `codex_enabled=false`, OR `codex_list_models(session_key=...)` returns `user_prefs.codex_enabled == false`, **DO NOT call any Codex execution tool** (`codex_ask`, `codex_run_task`, `codex_start_task`, `codex_review`, `codex_generate_image`). Complete all work locally in Antigravity.
   - **Dynamic 5h Quota Guard & Exhaustion Disposition (when `codex_enabled=true`)**:
     - When 5h remaining quota reaches **≤ 5%** (or configured `quota_guard_5h_min_remaining_percent`), or `quota_guard.paused == true`, or a tool returns `CODEX_QUOTA_PAUSED` / `CODEX_QUOTA_HANDBACK` / `CODEX_QUOTA_EXCEEDED` (check structured `quota_disposition`):
       - **In-flight tasks keep finishing**.
       - If **multi-account rotation** (`account_rotation_enabled=true`) already rotated to a healthy standby (`rotation_state == "rotated"`, `action_required == "retry_on_rotated_account"`): immediately retry the blocked call on the newly rotated account.
       - If a healthy standby is waiting for in-flight turns to clear (`rotation_state` is `"waiting_drain"` / `"ready_to_rotate"`, `action_required == "wait_rotation"`): **do NOT take over queued Codex work locally** — wait for drain and automatic rotation.
       - Only when **no eligible Codex account remains** (`rotation_state == "none"`), follow `quota_disposition.policy` (or `user_prefs.quota_exhausted_behavior`):
         - **`auto_handback` (Default · non-blocking)**: Queued tasks are withdrawn (`handback_to_antigravity=true`); immediately take over remaining work locally in Antigravity using **Stage-Aware Handback Degradation** below and do not retry Codex until `resets_at` passes.
         - **`ask_user` (Prompt in chat)**: Queued tasks are paused awaiting user choice (`handback_to_antigravity=false`); call `ask_question` displaying the affected stage, `resets_at`, and wait duration. Offer **(1) Hand back to Antigravity locally** (always available; mark `(Recommended)` when `recommended_choice == "handback_local"`, i.e. wait > 2h, unknown, or weekly exhausted). Offer **(2) Wait & auto-resume after quota reset** **ONLY when `quota_disposition.resume_wait_sec` is a valid positive integer (≥ 30)** and `"wait_for_reset"` is in `available_choices` (mark `(Recommended)` when `recommended_choice == "wait_for_reset"`, i.e. 5h wait ≤ 2h). If `resume_wait_sec` is `null` (reset time unknown), do NOT call `schedule` — inform the user reset time is unknown and offer local handback or manual pause. When the user chooses **Wait** with a valid `resume_wait_sec`, call `schedule(DurationSeconds=resume_wait_sec, Prompt=<self-contained resume brief with remaining scope, files, and verification commands>)` and end the turn with no further tool calls so Reactive Wakeup resumes automatically (requires Antigravity Desktop to stay running without restart).
     - **Stage-Aware Handback Degradation (No Redundant Work)**:
       - `plan`: Skip dual-plan collision (never self-collide); draft one complete Antigravity plan with an explicit self-critique, rejected alternatives, and risk table.
       - `execute`: Inspect `git status` and `git diff` first to reconcile any partial Codex edits before completing the remaining scope locally.
       - `review`: Do NOT self-review in the same writing context; invoke an isolated read-only subagent (`invoke_subagent(TypeName="research", ...)`) to audit diffs before local delivery.
   - **AGY Low-Quota Early Offload**:
     - Codex is an MCP server invoked by Antigravity; once AGY Gemini is 100% blocked with no standby Google account, Antigravity cannot issue new MCP calls.
     - When `codex_app_agy_overview` reports `offloadAdvice.status == "low_no_standby"` (Gemini ≤ 15% and no eligible AGY standby) while Codex is healthy, proactively suggest switching to `codex_first` + `codex_start_task` (or switching to the same Google account's `Claude / GPT` pool when `secondaryPoolUsable == true`) before AGY blocks.
3. **Level 2 — Antigravity Low-Model Short-Circuit (applies when Codex is enabled)**:
   - When Codex is enabled (`codex_enabled=true`), if Antigravity itself is running in a **Low model / Low reasoning-effort tier**, **DO NOT call any Codex tools** — complete the task directly in Antigravity with zero Codex usage (unless the user explicitly asks to invoke Codex in the current message).
4. **Level 3 — Task Complexity Triage (Option A Two-Track Boundary · Policy `v1`)**:
   - **Track S · Simple / Small Task (ALL 5 conditions MUST hold — AND gate)**:
     1. **Single Goal**: One independent deliverable (a single fix + its regression test counts as 1 goal).
     2. **Blast Radius**: Single repository, **≤ 2 concrete files** (including tests), and total changed lines (**insertions + deletions**) **≤ 80 lines**.
     3. **Clear Single Path**: Target location, root cause, and change are unambiguous with no architectural or multi-option trade-offs.
     4. **Zero Contract / Architecture Change**: Strictly local edits inside a single module; no new module/refactor, no public API / MCP tool schema / persistence schema / DB migration, and no file deletions or renames.
     5. **Low Risk Only**: Does NOT touch high-risk or protected areas (auth/permissions/security boundaries, billing/quota/reset credits, irreversible data operations, dependency/build/deployment config).
     - **Default Action (Both `balanced` and `codex_first`)**: Execute **directly and locally in Antigravity** (skip dual-plan collision, skip `codex_list_models` preflight, skip routine `codex_review`) to eliminate translation overhead and preserve Codex 5h quota.
     - **Mid-Flight Escalation**: If changes expand beyond Track S bounds or verification fails unexpectedly, **stop expanding local edits** and escalate into **Track C**.
     - **Explicit User Direct-to-Codex Override**: If the user explicitly asks Codex to execute a simple task directly, call `codex_run_task(session_key=..., execution_track="direct", allowed_paths=[...])` with concrete file paths. The server enforces the ≤ 2 file pre-check and audits actual git delta (≤ 80 lines, no deletes/renames/out-of-scope edits); if `track_audit.exceeded == true`, run isolated `codex_review` before local delivery.
   - **Track C · Large / Multi / Complex Task (ANY 1 trigger escalates — OR / Fail-Safe gate)**:
     - Triggered by multi-goal tasks (≥ 2 independent deliverables), ≥ 3 files or > 80 changed lines, cross-module/cross-layer edits, unclear scope or root cause, ≥ 2 viable technical routes requiring trade-offs, any contract/schema/architecture change, any high-risk area (even a 1-line edit), or explicit user request ("plan / dual-plan / 对撞").
5. **Level 4 — Track C Mandatory Preflight**:
   - Before starting any Track C task, call `codex_list_models(session_key=...)` once to load the latest effective `user_prefs` and authoritative `routing_policy` (fast read-only check; does not launch `codex.exe` when disabled).

## 1. Track C Two-Layer Orthogonal Governance (When Active)

1. **Task Routing Strategy (`delegation_strategy`)**:
   - **`balanced` (效率优先 — Blind Dual-Plan Synthesis + Split Execution)**:
     1. **Blind Dual-Plan & Synthesis (`plan`)**: Antigravity inspects code/data/live state and drafts Plan A; **in parallel, call `codex_ask(blind_plan=True, session_key=..., cwd=..., user_request=<verbatim user request>, context_paths=[...], constraints=[...])`** for Codex's independent Plan B. **NEVER** leak Plan A, leading questions, `prompt`, or `thread_id` into `blind_plan=True` (server hard guardrail rejects anchoring). Compare item-by-item only after both independent plans complete, synthesize one unified plan (noting what was adopted/rejected and why), and ask the user to approve.
     2. **Interface Lock & Split Execution (`execute`)**: After user approval, Antigravity locks interfaces & acceptance criteria: **Antigravity writes frontend/UI/copy**, while **backend/core logic/algorithms/unit tests are delegated to Codex** (`codex_run_task` / `codex_start_task` with `execution_track="dual_plan"` and disjoint `allowed_paths` / `forbidden_paths` when working in parallel).
     3. **Verification & Isolated Review (`review`)**: Antigravity reads all diffs and runs tests; then **MUST** call `codex_review` (isolated read-only thread, max 2 rounds) before local delivery.
   - **`codex_first` (Codex 优先 — Blind Dual-Plan Synthesis + Codex Executes All)**:
     1. **Blind Dual-Plan & Synthesis (`plan`)**: Antigravity inspects code/data/live state and drafts Plan A; in parallel call `codex_ask(blind_plan=True, session_key=..., cwd=..., user_request=..., context_paths=[...], constraints=[...])` for Codex's independent Plan B; synthesize and confirm with the user.
     2. **Full Delegation (`execute`)**: After user approval, Antigravity **MUST NOT** directly edit project source code (except Antigravity-only tools like Browser/DevTools). Delegate **all** coding, refactoring, and testing execution to Codex (`codex_run_task` / `codex_start_task` with `execution_track="dual_plan"`).
     3. **Strict Acceptance, Rework & Isolated Review (`review`)**: After Codex finishes, Antigravity reads all diffs and runs tests. If verification fails, send concrete rework items back to Codex; when passing and files were modified, **MUST** run isolated read-only `codex_review` (max 2 rounds) before local delivery.

2. **Model & Reasoning Configuration (`mode`)**:
   - **`auto` (分级编排 · Schema v3)**: Omit `reasoning_effort` on routine calls so the server applies the effective 3-stage `auto_effort_by_stage`: `plan` (`codex_ask`), `execute` (`codex_run_task`/`start_task`), `review` (`codex_review`).
   - **`manual` (固定模型)**: Server automatically enforces `manual_model` and `manual_reasoning_effort` across all calls.

## 2. Guardrails & Mandatory Visibility

- **Human Acceptance Gate Before Git Push (MUST)**: **NEVER** run `git push`, publish, or upload to GitHub / any remote repository automatically after implementation or review. Always deliver locally first and wait for explicit user acceptance and push confirmation.
- **High-Cost Model Guard**: Primary model defaults to `gpt-6.2-sol`; do not switch to `gpt-6.2-astra` unless explicitly approved by the user (`allow_high_cost_model=true` or selected in `manual` mode).
- **Mandatory Model Visibility**: Always report the exact Codex `model`, `reasoning_effort`, and `thread_id` (plus `verdict` for reviews and `track_audit` status when escalated) returned by the tool.
- Read `codex-orchestration` skill for brief templates, parallel path-isolation rules, and reset-credit guardrails.
