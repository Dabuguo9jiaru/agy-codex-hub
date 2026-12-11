<div align="center">

# Antigravity Codex MCP (`antigravity-codex-mcp`)

**Seamlessly delegate coding, refactoring, testing, and isolated code review from Google Antigravity to your local official OpenAI Codex — featuring 9-step collaboration governance, 2-layer orthogonal orchestration controls, official 5h/weekly quota & reset-credit management, and a Frosted Graphite MCP App UI.**

[简体中文](./README.md) · **English**

[![Forked From](https://img.shields.io/badge/Forked%20From-poliucode%2Fantigravity--codex--mcp-1f6feb?style=flat-square&logo=github)](https://github.com/poliucode/antigravity-codex-mcp)
[![CI](https://github.com/Dabuguo9jiaru/antigravity-codex-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/Dabuguo9jiaru/antigravity-codex-mcp/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11%2B%20(Zero%20Deps)-3776ab?style=flat-square)](https://www.python.org/)
[![Protocol](https://img.shields.io/badge/Protocol-Official%20codex%20app--server-10b981?style=flat-square)](https://openai.com/codex/)
[![MCP Apps](https://img.shields.io/badge/MCP-Tools%20%2B%20SEP--1865%20Apps-6366f1?style=flat-square)](https://modelcontextprotocol.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-10b981?style=flat-square)](./LICENSE)

</div>

> [!NOTE]
> **Fork Attribution**
> This repository is forked from and built upon **[poliucode/antigravity-codex-mcp](https://github.com/poliucode/antigravity-codex-mcp)** (MIT License). Building on the upstream official-protocol server and Frosted Graphite UI, this fork adds **9-step Antigravity × Codex governance, 2-layer orthogonal orchestration controls, isolated read-only code review, directory-whitelist parallel write isolation, and official reset-credit management**.

---

## Key Enhancements in This Fork (v2.3 Governance & Orchestration Edition)

### 1. Per-Conversation Native Isolation, Codex Switch & Two-Layer Orchestration

Cleanly separates **Global Defaults (AGY-Codex Hub)** from **Per-Conversation Overrides (AGY-Codex Status sidebar)** using Antigravity's native MCP App `updateModelContext` bridge — no manual project selection or path pasting required, even when multiple conversations run inside the same repo:

- **New Conversations Inherit Global Defaults**: Fresh and following conversations stay synced with **AGY-Codex Hub** global defaults;
- **One-Click Conversation Override (Independent-First)**: Applying changes in the right **AGY-Codex Status** pane snapshots an isolated server-side profile (`session_overrides[session_key]`) and attaches it natively to that conversation via `updateModelContext`; click **Follow Global** anytime to revert;
- **Enable / Disable Codex Switch (3-Level Guard)**: Toggle Codex on/off globally or per conversation (backend hard-blocks all 5 execution tools with `CODEX_DISABLED` and skips spawning `codex.exe`); when enabled, Antigravity Low-tier sessions automatically short-circuit without calling Codex.

| Control Layer | Mode | Behavior & Use Case |
| :--- | :--- | :--- |
| **Codex Model Switch** | **Enable / Disable Codex** | Hard-disables all Codex execution when off; when on, follows the boundary & strategy below (auto-skipped on Antigravity Low tier) |
| **Task Complexity Boundary (Server Policy `v1`)** | **Track S (Simple)** / **Track C (Large · Multi · Complex)** | **ALL required for Simple** (single goal · ≤ 2 concrete files · ≤ 80 changed lines · clear single path · zero contract/arch change · low risk) → runs locally on Antigravity under both strategies, skipping dual-plan & translation overhead. **ANY trigger escalates to Complex** (multi-goal / ≥ 3 files / > 80 lines / cross-module or schema/API change / multi-option design / high-risk auth·billing·migration·deploy) → dual-plan synthesis first, backed by server `execution_track` pre-checks & unfiltered `git_audit` post-execution escalation |
| **Task Routing Strategy** | **Efficiency-First** (Default) | Simple tasks run locally on Antigravity; large/multi/complex tasks run Antigravity + `codex_ask` dual-plan synthesis & approval → Antigravity writes UI/copy, Codex executes backend/logic/tests → Antigravity runs tests & `codex_review` runs isolated review |
| **Task Routing Strategy** | **Codex-First** | Simple tasks run locally on Antigravity to avoid translation overhead (explicit requests can route direct to Codex); large/multi/complex tasks run dual-plan synthesis & approval, then all coding/refactoring/testing goes to Codex with Antigravity verification & isolated `codex_review` |
| **Model & Reasoning Configuration** | **Tiered Orchestration** (Default · v3) | Maps reasoning effort to 3 clear workflow stages — **Plan (`codex_ask`)**, **Execute (`codex_run_task`/`start_task`)**, **Review (`codex_review`)** — with custom review model, high-cost guard & planner note |
| **Model & Reasoning Configuration** | **Fixed Model** | Always uses a single fixed Codex model and reasoning effort across every call, without stage switching |

### 2. Isolated Read-Only Code Review (`codex_review`)
- Always spawns a brand-new isolated `read-only` thread (never reuses coding thread history), capped at 2 review rounds by default.
- Captures both staged and unstaged diffs (preserving `MM` dual-modified states and untracked file previews while skipping symlinks) and parses structured `verdict` / `blockers` / `suggestions` fail-closed.

### 3. Directory-Whitelist Parallel Write Isolation
- `codex_run_task` and `codex_start_task` support `allowed_paths` and `forbidden_paths` with git-root normalized, Windows case-insensitive write locks.
- Enables safe parallel edits between Antigravity and Codex on disjoint directories while automatically rejecting overlapping write scopes.

### 4. Official Free Reset-Credit Management (Native RPC)
- Uses OpenAI's official `account/rateLimitResetCredit/consume` RPC directly:
  - **Manual Redeem (`codex_app_consume_reset_credit`)**: Inline 2-step confirmation in both AGY-Codex Status and AGY-Codex Hub with persisted UUID idempotency key protection.
  - **Policy-Gated Auto Redeem (`codex_use_reset_credit`)**: Fail-closed 4-condition validation (feature toggle, 5h remaining threshold, weekly remaining threshold, hours until weekly reset) plus `dry_run` preview.

### 5. Upgraded AGY-Codex Status & AGY-Codex Hub UI
- **AGY-Codex Status (Right Pane)**: Compact header pills for 5h/7d quota, reset credits, and active strategy; inline drawers for Quota/Reset-Credit and Model/Orchestration controls; full narrow-pane text wrapping and Current Session / All Projects / per-project (`cwd`) scope filter.
- **AGY-Codex Hub (Global Dashboard)**: Adds a dedicated **Orchestration & Policy** 4th tab synced to the same backend preferences and reset-credit RPC, plus a **Plugin Version & Updates** card in **System & Threads** for manual update checks, safe `git pull --ff-only` one-click updates (with dirty-worktree protection), and an opt-in auto-check toggle (off by default).

---

## Official Protocol Guarantee · Zero Unofficial Ban Risk

> [!IMPORTANT]
> **`antigravity-codex-mcp` runs 100% on OpenAI's official local `codex app-server --stdio` protocol.**
> It is **NOT** a reverse-engineered web wrapper, cookie harvester, OAuth hijacker, or third-party proxy pool.

| Security Dimension | `antigravity-codex-mcp` (This Project) | Unofficial Reverse Proxies / Cookie Wrappers |
| :--- | :--- | :--- |
| **Underlying Protocol** | Official OpenAI `codex app-server --stdio` | Reverse-engineered web endpoints / private APIs |
| **Credential Handling** | Never touches tokens or cookies (managed by official CLI) | Extracts & forwards ChatGPT cookies / OAuth tokens |
| **Network Path** | Local official `codex` binary → OpenAI directly | Routed through third-party proxies / shared pools |
| **Telemetry & Prefs** | Local JSONL / JSON files only, zero upload | Often logged on remote relay servers |
| **Account Safety** | **Safe · Official OpenAI client behavior** | High risk of fraud detection or account suspension |

---

## Architecture & 9-Step Collaboration Workflow

Building on the upstream fork, this repository optimizes the end-to-end **Human × Antigravity (Gemini 4 Neon) × Codex (GPT)** model scheduling and delivery loop: the user defines goals, approves the plan, and verifies delivery; Antigravity handles requirement translation, architecture framing, and frontend/copy work; Codex focuses on backend logic and isolated read-only final review (capped at 2 rounds), governed dynamically by the 2-layer Task Routing Strategy & Model/Reasoning Configuration:

![Antigravity x Codex 9-Step Workflow](./docs/images/antigravity-codex-workflow.jpg)

```mermaid
flowchart LR
    subgraph AGY["Google Antigravity"]
        P["Planner / Orchestrator<br/>Reads codex-orchestrator Rule & Skill"]
        SB["Right Sidebar (AGY-Codex Status)<br/>7-State Orb · Quota/Policy Pills · Inline Drawers"]
        DB["Global Dashboard (AGY-Codex Hub)<br/>Overview · History · System · Orchestration"]
    end

    subgraph MCP["antigravity-codex-mcp (Zero-Dep Python)"]
        SRV["run_server.py<br/>21 MCP Tools + SEP-1865 Apps"]
        PKG["codex_mcp/ Package<br/>client · prefs · git_audit · discovery · telemetry"]
    end

    CODEX["Local Official OpenAI Codex<br/>codex app-server --stdio<br/>(rateLimits / resetCredit / turns)"]

    P -->|"Routes coding & isolated review"| SRV
    SB <-->|"App-only polling & prefs (0 LLM Tokens)"| SRV
    DB <-->|"App-only polling & reset-credit (0 LLM Tokens)"| SRV
    SRV <--> PKG
    PKG <-->|"Official Local JSON-RPC"| CODEX
```

---

## Interface Preview (v2.3 Frosted Graphite UI)

Clean separation of concerns with automatic Dark/Light host theme sync and instant **`EN / 中文`** switching.

### Right Auxiliary Pane (`codex_open_status` · Quota/Policy Pills, Inline Orchestration Drawer & Project Filter)
![AGY-Codex Status Orchestration Drawer](./docs/images/sidebar-orchestration-drawer.png)

### Global Dashboard — Orchestration & Policy (2-Layer Controls & Official Reset-Credit Management)
![AGY-Codex Hub Orchestration and Policy](./docs/images/monitor-orchestration-policy.png)

### Global Dashboard — Overview (Official 5h/Weekly Quota, KPIs, 7-Day Trend & Health)
![AGY-Codex Hub Overview](./docs/images/monitor-overview.png)

### Global Dashboard — Dark Theme
![AGY-Codex Hub Dark](./docs/images/dashboard-dark.png)

---

## Quick Start

### 1. Prerequisites
- Python **3.11+** (zero external dependencies — no `pip install` needed)
- Official **OpenAI Codex** installed and authenticated locally (`codex login`)

### 2. Clone & Register MCP Server

```powershell
git clone https://github.com/Dabuguo9jiaru/antigravity-codex-mcp.git
```

Add the `"codex"` server to `~/.gemini/config/mcp_config.json` (see [examples/mcp_config.json](./examples/mcp_config.json) for the full 21-tool approval list), then run the built-in self-check:

```powershell
# Self-check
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
- PreToolUse Hook (optional, automatic `session_key` fallback): Merge the `codex-session-key` group from [examples/hooks/hooks.json](./examples/hooks/hooks.json) into `~/.gemini/config/hooks.json` using the absolute path to `examples/hooks/inject_session_key.py` (injects a valid host `conversationId` matching `^[A-Za-z0-9][A-Za-z0-9._:-]{2,63}$` only when `session_key` is missing, `null`, or blank on the 7 session-scoped tools of `codex` / `codex-dev` / `codex-mcp`; passes all other MCP calls through untouched).

Restart Antigravity to load the server and rules.

---

## MCP Tools Overview (23 Tools)

| Tool | Category | Visibility | Description |
| :--- | :--- | :--- | :--- |
| `codex_list_models` | Query | Model | Lists local official Codex models, reasoning efforts, defaults, and active `user_prefs` |
| `codex_ask` | Read-only | Model | Read-only architecture advice, root-cause analysis, and second opinions |
| `codex_run_task` | Sync Task | Model | Runs a coding task in `cwd` with `task_tier` and `allowed_paths`/`forbidden_paths` write isolation |
| `codex_start_task` | Async Task | Model | Starts a long-running background task and returns `job_id` immediately |
| `codex_review` | Review | Model | Runs an isolated brand-new read-only review returning structured `verdict`, `blockers`, `suggestions` |
| `codex_generate_image` | Image | Model | Optional Codex image generation wrapper with quota-aware fallback hint |
| `codex_task_status` | Status | Model | Polls async job progress, model, elapsed time, and final result |
| `codex_cancel_task` | Control | Model + App | Cancels a running background job |
| `codex_manage_threads` | Threads | Model | Lists active threads, closes a thread, or resets `app-server` |
| `codex_open_monitor` | Dashboard | Model + Global | Opens full **AGY-Codex Hub** (Quota, KPIs, 7-day trend, History, Threads, Orchestration & Policy) |
| `codex_open_status` | Sidebar | Model + Right | Opens right-pane **AGY-Codex Status** (7-state orb, quota/policy pills, inline drawers, project filter) |
| `codex_use_reset_credit` | Reset Credit | Model | Policy-gated reset-credit consumption via official RPC (`dry_run` supported) |
| `codex_get_telemetry` | Telemetry | App-only | Polls live active calls, 7-day stats, and call history (zero LLM tokens) |
| `codex_clear_telemetry` | Telemetry | App-only | Clears persisted local telemetry history |
| `codex_app_health` | Health | App-only | Reports official transport, auth mode, binary path, and UI bundle status |
| `codex_app_quota` | Quota | App-only | Reads official 5h/7d rate limits via `account/rateLimits/read` (60s + SWR disk cache) |
| `codex_app_models` | Models | App-only | Feeds local model matrix to AGY-Codex Hub & AGY-Codex Status dropdowns |
| `codex_app_threads` | Threads | App-only | Lists, closes, or resets threads from the UI |
| `codex_app_get_prefs` | Prefs | App-only | Loads persisted routing strategy, 5-tier reasoning profile, and reset-credit policy |
| `codex_app_set_prefs` | Prefs | App-only | Saves updated orchestration and reset-credit preferences from the UI |
| `codex_app_consume_reset_credit` | Reset Credit | App-only | Manual UI-confirmed reset-credit redemption with idempotency key |
| `codex_app_check_update` | Update Check | App-only | Compares local git HEAD with upstream commits (manual by default) |
| `codex_app_apply_update` | Safe Update | App-only | Runs `git pull --ff-only` when the worktree is clean and reports restart requirements |

---

## Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `CODEX_BIN` | Auto-detected | Explicit path to the official `codex` / `codex.exe` binary |
| `CODEX_PRIMARY_MODEL` | `gpt-6.2-sol` | Default primary Codex model and baseline for the high-cost guard |
| `CODEX_QUOTA_WARN_PERCENT` | `80` | 5h quota usage warning threshold (adds advisory warning without downgrading reasoning effort) |
| `CODEX_ALLOW_API_KEY` | Disabled | Set `1` / `true` to use official `OPENAI_API_KEY` / `CODEX_API_KEY` billing |
| `CODEX_TELEMETRY_FILE` | `~/.gemini/config/codex-mcp-telemetry.jsonl` | Custom local telemetry history file path |
| `CODEX_DEFAULT_TIMEOUT_SEC` | `ask=600` / `run=900` / `start=1800` | Global idle timeout override (seconds); auto-renews on active Codex events |

---

## Development & Testing

```powershell
# Run Python unit tests (zero deps, 49 tests; reset-credit tests are 100% mocked)
python -m unittest discover -s tests -v

# Rebuild single-file UI bundles after editing ui/src/
cd ui && npm install && npm run build
```

See [CHANGELOG.md](./CHANGELOG.md) for full release history.

---

## Credits & License

- **Forked From**: [poliucode/antigravity-codex-mcp](https://github.com/poliucode/antigravity-codex-mcp) — huge thanks to the original author for the zero-dependency official-protocol MCP server and Frosted Graphite UI.
- **License**: [MIT License](./LICENSE).
