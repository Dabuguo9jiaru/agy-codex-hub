<div align="center">

# AGY-Codex Hub (`antigravity-codex-mcp`)

**Unified Google Antigravity × Local Official OpenAI Codex Orchestration Hub & Dual-Account Manager — featuring smart AGY & Codex auto-switching, collapsed low-quota alerts, per-conversation native isolation, blind dual-plan hard guardrails, isolated read-only code review, official 5h/weekly quota & reset-credit management, and a Frosted Graphite Hub & Status MCP App UI.**

[简体中文](./README.md) · **English**

[![Release](https://img.shields.io/github/v/release/Dabuguo9jiaru/antigravity-codex-mcp?style=flat-square&color=10b981)](https://github.com/Dabuguo9jiaru/antigravity-codex-mcp/releases)
[![CI](https://github.com/Dabuguo9jiaru/antigravity-codex-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/Dabuguo9jiaru/antigravity-codex-mcp/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11%2B%20(Zero%20Deps)-3776ab?style=flat-square)](https://www.python.org/)
[![Protocol](https://img.shields.io/badge/Protocol-Official%20codex%20app--server-10b981?style=flat-square)](https://openai.com/codex/)
[![MCP Apps](https://img.shields.io/badge/MCP-34%20Tools%20%2B%20SEP--1865%20Apps-6366f1?style=flat-square)](https://modelcontextprotocol.io/)
[![Forked From](https://img.shields.io/badge/Forked%20From-poliucode%2Fantigravity--codex--mcp-1f6feb?style=flat-square&logo=github)](https://github.com/poliucode/antigravity-codex-mcp)
[![License: MIT](https://img.shields.io/badge/License-MIT-10b981?style=flat-square)](./LICENSE)

</div>

> [!NOTE]
> **Project Identity & Naming Unification (v2.5.0)**
> - **Unified Plugin & UI Names**: Global dashboard is **AGY-Codex Hub**, and the right auxiliary pane is **AGY-Codex Status**.
> - **Backward-Compatible Identifiers**: The repository/package slug remains `antigravity-codex-mcp`, MCP `serverInfo.name` remains `codex-mcp`, and all `codex_*` tool names and `ui://codex/*` resource URIs stay 100% backward-compatible.
> - **Attribution**: Forked and substantially extended from [poliucode/antigravity-codex-mcp](https://github.com/poliucode/antigravity-codex-mcp) (MIT License), with optional local integration with [antigravity-context-viewer](https://github.com/elviscjn-cjn/antigravity-context-viewer) for desktop & mobile AGY account switching.

---

## Key Features (v2.5.0)

### 1. Unified AGY × Codex Dual-Account Management & Smart Auto-Switch
- **Desktop + Mobile Remote Support**: Manage both **AGY (Google / Gemini)** and **Codex (OpenAI)** accounts inside **AGY-Codex Hub → Accounts** (2-tab segmented switcher) and the **AGY-Codex Status** top bars — making desktop account switching visually accessible even when operating Antigravity remotely from mobile.
- **Dual-Side Smart Auto-Switch**:
  - **AGY Smart Switch** (optional local Node 22.4+ sidecar): Automatically switches when active Gemini quota blocks work and a standby account has remaining weekly quota; supports **Proactive Earliest Weekly Reset** when idle to minimize wasted quota; uses dual lockfiles (`codex-mcp-owner.lock` + `codex-dev-owner.lock`) for safe rolling upgrades.
  - **Codex Multi-Account Rotation Pool**: Add accounts via browser OAuth (`codex login`) or import from `auth.json` / `CODEX_HOME`; supports priority + earliest-weekly-reset rotation, per-account 5h/7d reset tracking, and account-bound reset-credit redemption checks.
  - **Strict Credential Isolation**: AGY switches only touch Antigravity Google credentials; Codex switches only swap local Codex profiles.

### 2. Collapsed Low-Quota Alerts & One-Click Offload
- **Visibility Without Opening Drawers**:
  - **Collapsed Sidebar**: AGY and Codex summary bars display `Low Quota` / `Exhausted` / `5h Guard Paused` chips with amber/red borders. When the AGY drawer is closed and no standby account is available, a compact alert strip renders directly beneath the Accounts group (`5H / 7D` percentages + one-click **Codex First** offload + **Details** button) and hides automatically once the drawer opens.
  - **Hub Non-Detail Tabs**: While viewing Overview, History, or System & Threads, a top compact alert bar and a nav-tab indicator dot surface active AGY or Codex quota warnings without duplicating `context-viewer`'s full AGY analytics charts.
  - **Stale-Snapshot & Reset Guards**: Uses exact `resetAtMs` / `quotaUpdatedAtMs` (AGY) and `resets_at` / `last_checked_at` (Codex) fields plus `restart_pending` / active-account matching to prevent false `0%` alerts after resets or account switches.

### 3. Per-Conversation Isolation, 2×2 Controls & Save-to-Apply Protection
- **Global Defaults vs. Per-Conversation Overrides**: Uses Antigravity's native MCP App `updateModelContext` bridge to bind overrides per conversation without path pasting, even with multiple chats open in the same workspace.
- **Uniform Save-to-Apply & Unsaved-Draft Protection**:
  - Every saveable control across **AGY-Codex Hub → Orchestration & Policy** (uniform 2×2 toggle grid, model/reasoning settings, 5h guard, auto-credit, Tibo monitor) and **AGY-Codex Status** (Model & Quota drawers, including the Codex enable/disable switch) updates only local draft state until saved/applied.
  - Modified blocks highlight in amber with an `Unsaved` tag, `Discard` button, and leave-tab / close-drawer confirmation guards; preserves unsaved edits across cards, background refreshes, and retryable save errors.
  - Default right-sidebar view supports **All Live** (0-token local polling) and **Follow Chat**.

| Control Layer | Options | Behavior & Use Case |
| :--- | :--- | :--- |
| **Codex Model Switch** | **Enable / Disable** | Hard-blocks all 5 execution tools with `CODEX_DISABLED` when off (never spawns `codex.exe`); when on, Antigravity Low-tier sessions short-circuit automatically |
| **Task Complexity Boundary (Server Policy `v1`)** | **Track S (Simple)** / **Track C (Large · Multi · Complex)** | **ALL required for Simple** (single goal · ≤ 2 files · ≤ 80 changed lines · clear single path · zero contract/arch change · low risk) → executes locally on Antigravity under both strategies; **ANY trigger escalates to Complex** → blind dual-plan synthesis first, enforced by `execution_track` pre-checks & `git_audit` |
| **Task Routing Strategy** | **Efficiency-First** (Default) | Simple tasks run locally; complex tasks run blind dual-plan synthesis → Antigravity writes UI/copy while Codex implements backend/logic/tests → Antigravity verifies & `codex_review` audits |
| **Task Routing Strategy** | **Codex-First** | Simple tasks run locally (explicit override can route direct to Codex); complex tasks delegate all coding/refactoring/testing to Codex with Antigravity verification & isolated `codex_review` |
| **Quota Exhausted Behavior** | **Auto Handback** (Default) / **Ask User** | When no Codex account remains or 5h guard pauses, defaults to stage-aware local handback without redundant work; `Ask User` prompts to hand back locally or schedule automatic resume after quota reset |
| **Model & Reasoning Configuration** | **Tiered Orchestration** (Default · v3) / **Fixed Model** | Tiered mode maps effort across **Plan (`codex_ask`)**, **Execute (`codex_run_task`/`start_task`)**, and **Review (`codex_review`)** with optional review model, high-cost guard & planner note; Fixed mode locks one model/effort globally |

### 4. Blind Dual-Plan Hard Guardrails, Isolated Review & 140s Soft Handoff
- **Blind Dual-Plan Guardrail (`codex_ask(blind_plan=True)`)**: Server-side guardrail blocks Plan A leakage, leading prompts, and cross-session transcript reads so Antigravity and Codex produce genuinely independent plans.
- **Isolated Read-Only Code Review (`codex_review`)**: Always spawns a brand-new read-only thread (max 2 rounds), inspecting staged + unstaged diffs and untracked previews and returning structured `verdict` / `blockers` / `suggestions`.
- **Directory-Whitelist Parallel Write Isolation**: `allowed_paths` and `forbidden_paths` with git-root normalized locks allow safe parallel writes across disjoint directories.
- **Unified JobManager & 140s Soft Handoff**: Long synchronous calls seamlessly hand off to background jobs after 140s (avoiding Antigravity's 180s hard MCP timeout) with zero-busy-wait event-driven polling via `codex_task_status`.

### 5. Official Reset-Credit Management & Tibo Monitor
- Direct native `account/rateLimitResetCredit/consume` RPC (zero reverse engineering):
  - **Manual Redeem (`codex_app_consume_reset_credit`)**: 2-step UI confirmation + persisted UUID idempotency key + active-account verification.
  - **Policy-Gated Auto Redeem (`codex_use_reset_credit`)**: Multi-scenario OR rules with `P1..P9` priority sorting, reserve floor, fail-closed checks, and `dry_run` preview.
  - **Tibo (`@thsottiaux`) Monitor**: Optional reset announcement tracking with inline alert & quick quota refresh.

### 6. Realtime Session Mapping, Thread Lifecycle & Adaptive Pagination
- **Concise Session Filter Chips**: Pure-stdlib read-only `codex_mcp/agy_sessions.py` resolves local Antigravity conversation titles into `folder · chat` chips; cumulative `step_count` reports true step totals without truncating at 12.
- **Thread Lifecycle Management**: Automatically prunes idle threads belonging to confirmed deleted conversations while flagging archived chats with a one-click **Prune Archived** action (`prune_archived`).
- **Viewport-Adaptive Zero-Scroll History Pagination**: Hub **History** tab locks to viewport height and dynamically computes rows per page without vertical scrollbars; Active Threads also support pagination.
- **Built-In Diagnostics & Safe One-Click Updates**: Includes `--doctor` config/hook diagnostics, Health-card warnings, and dirty-worktree-protected `git pull --ff-only` updates.

---

## Official Protocol Guarantee · Zero Unofficial Ban Risk

> [!IMPORTANT]
> **AGY-Codex Hub (`antigravity-codex-mcp`) runs 100% on OpenAI's official local `codex app-server --stdio` protocol.**
> It is **NOT** a reverse-engineered web wrapper, cookie harvester, OAuth hijacker, or third-party proxy pool.

| Security Dimension | AGY-Codex Hub (`antigravity-codex-mcp`) | Unofficial Reverse Proxies / Cookie Wrappers |
| :--- | :--- | :--- |
| **Underlying Protocol** | Official OpenAI `codex app-server --stdio` | Reverse-engineered web endpoints / private APIs |
| **Credential Handling** | Managed strictly by official local CLI & isolated local profiles | Extracts & forwards ChatGPT cookies / OAuth tokens |
| **Network Path** | Local official `codex` binary → OpenAI directly | Routed through third-party proxies / shared pools |
| **Telemetry & Prefs** | Local JSONL / JSON files only, zero upload | Often logged on remote relay servers |
| **Account Safety** | **Safe · Official OpenAI client behavior** | High risk of fraud detection or account suspension |

> Tip: To use official API key billing instead, set `CODEX_ALLOW_API_KEY=1`.

---

## Architecture & 9-Step Collaboration Workflow

![Antigravity x Codex 9-Step Workflow](./docs/images/antigravity-codex-workflow.jpg)

```mermaid
flowchart LR
    subgraph AGY["Google Antigravity (Desktop & Mobile)"]
        P["Planner / Orchestrator<br/>Reads codex-orchestrator Rule & Skill"]
        SB["AGY-Codex Status (Right Sidebar)<br/>7-State Orb · AGY/Codex Bars & Alerts · Inline Drawers"]
        DB["AGY-Codex Hub (Global Dashboard)<br/>Overview · Accounts · Orchestration · History · System"]
    end

    subgraph MCP["AGY-Codex Hub / antigravity-codex-mcp (Zero-Dep Python)"]
        SRV["run_server.py<br/>34 MCP Tools + SEP-1865 Apps"]
        PKG["codex_mcp/ Package<br/>client · jobs · routing · prefs · account_pool<br/>agy_bridge · agy_sessions · git_audit · doctor · telemetry"]
    end

    CODEX["Local Official OpenAI Codex<br/>codex app-server --stdio"]
    VIEWER["Optional Node Sidecar (codex_mcp/agy/)<br/>Integrates antigravity-context-viewer"]

    P -->|"Routes Track S/C · Blind Plan · Isolated Review"| SRV
    SB <-->|"App-only polling & draft saves (0 LLM Tokens)"| SRV
    DB <-->|"App-only polling & dual-account controls (0 LLM Tokens)"| SRV
    SRV <--> PKG
    PKG <-->|"Official Local JSON-RPC"| CODEX
    PKG -.->|"Optional Local Stdio Bridge"| VIEWER
```

---

## Interface Preview (Frosted Graphite UI)

Automatic Dark/Light host theme synchronization (zero flash) with instant **`EN / 中文`** switching.

### 1. Right Auxiliary Pane (AGY-Codex Status · Dual Account Bars, Alerts & Inline Drawers)
![AGY-Codex Status Orchestration Drawer](./docs/images/sidebar-orchestration-drawer.png)

### 2. Global Hub — Orchestration & Policy (2×2 Toggle Grid, Save-to-Apply Protection & Reset Credits)
![AGY-Codex Hub Orchestration and Policy](./docs/images/monitor-orchestration-policy.png)

### 3. Global Hub — Overview (Realtime Session Chips, Official 5h/Weekly Quota, KPIs & 7-Day Trend)
![AGY-Codex Hub Overview](./docs/images/monitor-overview.png)

### 4. Global Hub — Dark Theme
![AGY-Codex Hub Dark](./docs/images/dashboard-dark.png)

---

## Quick Start

### 1. Prerequisites
- **Python 3.11+** (zero external dependencies — no `pip install` needed)
- Official **OpenAI Codex** installed and authenticated locally (`codex login`)
- **(Optional) Node.js 22.4+ & `antigravity-context-viewer`**: Only needed for AGY account switching/auto-switch; all Codex features work standalone without Node.js.

### 2. Clone & Register MCP Server

```powershell
git clone https://github.com/Dabuguo9jiaru/antigravity-codex-mcp.git
```

Add the `"codex"` server to `~/.gemini/config/mcp_config.json` (copy the full 34-tool approval list from [examples/mcp_config.json](./examples/mcp_config.json)), then run the built-in self-check:

```powershell
# Self-check (includes mcp_config.json and hooks.json diagnostics)
python run_server.py --doctor

# Check for upstream updates (manual by default)
python run_server.py --check-update

# Safe fast-forward update (syncs backend + prebuilt UI, no Node.js required)
python run_server.py --update
```

### 3. Enable Orchestrator Rules & Session Hook (Recommended)
Copy the bundled governance rule and skill into your Antigravity global config directory:
- Rule: [examples/rules/codex-orchestrator.md](./examples/rules/codex-orchestrator.md) → `~/.gemini/config/rules/codex-orchestrator.md`
- Skill: [examples/skills/codex-orchestration/SKILL.md](./examples/skills/codex-orchestration/SKILL.md) → `~/.gemini/config/skills/codex-orchestration/SKILL.md`
- PreToolUse Hook (optional, automatic `session_key` fallback): Merge `codex-session-key` from [examples/hooks/hooks.json](./examples/hooks/hooks.json) into `~/.gemini/config/hooks.json` using the absolute path to `examples/hooks/inject_session_key.py` (injects host `conversationId` only when `session_key` is missing/blank on the 7 session-scoped tools of `codex` / `codex-dev` / `codex-mcp`).

Restart Antigravity to load the server and rules.

---

## MCP Tools Overview (34 Tools)

| Tool | Category | Visibility | Description |
| :--- | :--- | :--- | :--- |
| `codex_list_models` | Query | Model | Lists local official Codex models, reasoning efforts, defaults, `user_prefs`, and `quota_guard` state |
| `codex_ask` | Read-only / Plan | Model | Read-only advice, root-cause diagnosis, and blind dual-plan (`blind_plan=True` anti-anchoring guardrail) |
| `codex_run_task` | Sync Task | Model | Runs a coding task in `cwd` with `execution_track`, `allowed_paths`/`forbidden_paths` locks, and 140s soft handoff |
| `codex_start_task` | Async Task | Model | Starts a long-running background task and returns `job_id` immediately |
| `codex_review` | Review | Model | Runs an isolated brand-new read-only review returning structured `verdict`, `blockers`, `suggestions` (max 2 rounds) |
| `codex_generate_image` | Image | Model | Optional Codex image generation wrapper with quota-aware fallback hint |
| `codex_task_status` | Status | Model | Event-driven polling for async/handed-off job progress, model, elapsed time, and final result |
| `codex_cancel_task` | Control | Model + App | Cancels a running background job |
| `codex_manage_threads` | Threads | Model | Lists active threads, prunes deleted/archived idle threads (`prune_archived`), closes threads, or resets `app-server` |
| `codex_open_monitor` | Dashboard | Model + Global | Opens full global **AGY-Codex Hub** |
| `codex_open_status` | Sidebar | Model + Right | Opens right-pane **AGY-Codex Status** |
| `codex_use_reset_credit` | Reset Credit | Model | Policy-gated reset-credit consumption via official RPC (`dry_run` supported) |
| `codex_get_telemetry` | Telemetry | App-only | Polls live active calls, 7-day stats, history, and resolved session titles (0 LLM tokens) |
| `codex_clear_telemetry` | Telemetry | App-only | Clears persisted local telemetry history |
| `codex_app_health` | Health | App-only | Reports official transport, config/hook diagnostics, and UI bundle hot-reload status |
| `codex_app_quota` | Quota | App-only | Reads official 5h/7d rate limits and `quota_guard` state (60s + SWR disk cache) |
| `codex_app_models` | Models | App-only | Feeds local model matrix and supported efforts to Hub & Status dropdowns |
| `codex_app_threads` | Threads | App-only | Powers paginated thread listing, archived cleanup, close, and reset from the UI |
| `codex_app_get_prefs` | Prefs | App-only | Loads global or per-conversation routing, model, and reset-credit preferences |
| `codex_app_set_prefs` | Prefs | App-only | Saves updated orchestration, rotation, and reset-credit preferences from the UI |
| `codex_app_consume_reset_credit` | Reset Credit | App-only | Manual UI-confirmed reset-credit redemption with idempotency key and account binding |
| `codex_app_tibo_status` | Alerts | App-only | Checks Tibo (`@thsottiaux`) X posts for official Codex rate-limit reset announcements |
| `codex_app_tibo_dismiss` | Alerts | App-only | Dismisses a specific Tibo reset announcement alert |
| `codex_app_adopt_session` | Session | App-only | Migrates a temporary `conv-*` sidebar override onto a permanent conversation key |
| `codex_app_accounts_status` | Codex Accounts | App-only | Inspects multi-account Codex rotation pool, per-account quotas, and auto-switch status |
| `codex_app_accounts_import` | Codex Accounts | App-only | Adds a Codex account via browser OAuth (`codex login`) or imports from local auth files |
| `codex_app_accounts_switch` | Codex Accounts | App-only | Switches the active Codex account profile or rotates to the next healthy account (`__next__`) |
| `codex_app_accounts_remove` | Codex Accounts | App-only | Removes, enables/disables, or updates priority of a Codex account profile |
| `codex_app_check_update` | Update Check | App-only | Compares local git HEAD with upstream commits (manual by default) |
| `codex_app_apply_update` | Safe Update | App-only | Runs `git pull --ff-only` when the worktree is clean |
| `codex_app_agy_overview` | AGY Accounts | App-only | Returns active desktop AGY account, sanitized quota pools, auto-switch, and offload advice |
| `codex_app_agy_refresh_quota` | AGY Accounts | App-only | Refreshes quota for a single saved AGY account respecting policy and backoff |
| `codex_app_agy_switch_account` | AGY Accounts | App-only | Switches desktop Antigravity credentials and schedules a detached restart after response delivery |
| `codex_app_agy_set_auto_switch` | AGY Accounts | App-only | Configures AGY quota-block auto-switch and proactive earliest-weekly-reset switching |

---

## Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `CODEX_BIN` | Auto-detected | Explicit path to the official `codex` / `codex.exe` binary |
| `CODEX_PRIMARY_MODEL` | `gpt-6.2-sol` | Default primary Codex model and baseline for the high-cost guard |
| `CODEX_QUOTA_WARN_PERCENT` | `80` | 5h quota usage warning threshold |
| `CODEX_ALLOW_API_KEY` | Disabled | Set `1` / `true` to use official `OPENAI_API_KEY` / `CODEX_API_KEY` billing |
| `CODEX_OPEN_WORLD_HINT` | Disabled (`False`) | Set `1` to restore `openWorldHint=True` on the 5 core execution tools |
| `CODEX_MCP_HANDOFF_SEC` | `140` | Soft timeout threshold (seconds) before handing off synchronous calls to background jobs |
| `CODEX_DEFAULT_TIMEOUT_SEC` | `ask=600` / `run=900` / `start=1800` | Global idle timeout override (seconds); auto-renews on active Codex events |
| `CODEX_TELEMETRY_FILE` | `~/.gemini/config/codex-mcp-telemetry.jsonl` | Custom local telemetry history file path |
| `CODEX_AGY_SWITCHER` | Auto-detected | Set `off` to disable optional AGY Node bridge; set `on` to require it |
| `CODEX_AGY_VIEWER_DIR` | Auto-detected | Explicit path to local `antigravity-context-viewer` directory |

---

## Development & Testing

```powershell
# 1. Run full Python unit tests (zero external deps, 250 tests)
python -m unittest discover -s tests -p "test_*.py"

# 2. Run AGY Node bridge & auto-switch tests (53 tests, requires Node 22.4+)
node --test tests/agy/viewer-adapter.test.cjs tests/agy/auto-switch.test.cjs tests/agy/stdio-protocol.test.cjs

# 3. Rebuild single-file UI bundles after editing ui/src/
npm --prefix ui ci
npm --prefix ui run build
```

See [CHANGELOG.md](./CHANGELOG.md) for the complete release history.

---

## Credits & License

- **Forked From**: [poliucode/antigravity-codex-mcp](https://github.com/poliucode/antigravity-codex-mcp) — huge thanks to the original author for the zero-dependency official-protocol MCP server and Frosted Graphite UI foundation.
- **Optional Ecosystem Integration**: [elviscjn-cjn/antigravity-context-viewer](https://github.com/elviscjn-cjn/antigravity-context-viewer) — provides local AGY account pool and shared quota integration.
- **License**: [MIT License](./LICENSE).
