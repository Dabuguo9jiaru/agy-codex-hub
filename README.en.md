<div align="center">

# AGY-Codex Hub

**Unified Google Antigravity × Local Multi-Engine (OpenAI Codex / Pi Agent / Custom CLI) Orchestration Hub & Dual-Account Manager**

[简体中文](./README.md) · **English**

[![Release](https://img.shields.io/github/v/release/Dabuguo9jiaru/agy-codex-hub?style=flat-square&color=10b981)](https://github.com/Dabuguo9jiaru/agy-codex-hub/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/Dabuguo9jiaru/agy-codex-hub/ci.yml?style=flat-square&label=CI)](https://github.com/Dabuguo9jiaru/agy-codex-hub/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11%2B%20Zero%20Deps-3776ab?style=flat-square)](https://www.python.org/)
[![Engines](https://img.shields.io/badge/Engines-Codex%20%7C%20Pi%20%7C%20Claude%20%7C%20Gemini%20%7C%20OpenCode-10b981?style=flat-square)](https://openai.com/codex/)
[![MCP](https://img.shields.io/badge/MCP-53%20Tools%20%2B%20SEP--1865%20Apps-6366f1?style=flat-square)](https://modelcontextprotocol.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-10b981?style=flat-square)](./LICENSE)

</div>

> **Zero-dependency Python 3.11+ MCP server** connecting natively to OpenAI's official local `codex app-server --stdio`, **Pi Agent**, Claude Code, Gemini CLI, OpenCode, and custom CLI / API providers (no cloud proxies, no cookie scraping), paired with a Frosted Graphite global dashboard (**AGY-Codex Hub**) and right auxiliary pane (**AGY-Codex Status**) engineered for both **desktop hover and phone/tablet touch**.

![AGY-Codex Hub Architecture](./docs/images/architecture.jpg)

---

## Key Capabilities

### 1. Local HTTP/SSE Account-Pool Router & Isolated Per-Chat Concurrency
- **Built-In Local Account-Pool Router (`local_router.py`)**: Routes Pi Agent and official Codex CLI requests over local loopback (`127.0.0.1`), injecting live OAuth / API-key credentials, atomically refreshing expiring OAuth tokens, preserving prompt cache with sticky account affinity, switching preemptively before quota walls, and buffering pre-commit SSE streams to fail over **transparently mid-task** on 429 / usage-limit / 401 / 5xx / 529 errors (with cross-account payload sanitization).
- **Per-Chat Account Binding & True Parallel Execution**: Each conversation can either **`Follow Global` (smart auto-rotation)** or **strictly pin a specific Codex account** from the sidebar. The backend lazily initializes isolated per-account `AccountRuntime` instances so conversations bound to different accounts run concurrently without blocking.
- **Strict Isolation & Fail-Loud Semantics**: Pinned accounts never silently cross-rotate or leak global API keys (`CODEX_PINNED_ACCOUNT_UNAVAILABLE`). Thread ownership, async jobs, Wave DAG admission, quota guards, SQLite decisions, and reset credits are strictly scoped per account, while concurrent writes to the same repo are guarded by git-root-normalized write scopes.

### 2. Multi-Engine Execution & Custom API Provider Discovery
- **5 Built-In Engines + Custom CLI Agents**: Supports **Official Codex**, **Pi Agent**, **Claude Code**, **Gemini CLI**, **OpenCode**, and custom CLI agents. Curate discovered models, toggle sidebar visibility, run smoke tests, and import/export configs in the **Agents Hub** or via `/codex-agent`.
- **Custom API Provider Discovery**: Automatically detects custom providers and models from `~/.codex/config.toml` and `~/.pi/agent/models.json` (compatible with cc-switch), grouping them cleanly in 3-stage selectors while bypassing account-pool quota guards.

### 3. Orchestration v3 Capability Router & Three-Stage Domain Profiles
- **Deterministic `<5ms` Routing**: `codex-route` resolves Domain Profiles, Collaboration Patterns, Verification Depth, Autonomy Levels, Quota Elasticity, and closed-loop Project Playbooks locally without spawning `codex.exe`.
- **6 Built-In + Custom Profiles + Profile-Free Mode**: Aligned to Neon + Astra strengths (Stage 1 Design Lock + Read-Only Audit → Stage 2 Spec-Constrained Development → Stage 3 Dual-Track Verification). Use `/codex-profile` or click **`+ Profile`** to attach a draft pill, or pick **No Profile** for universal dual-model collaboration.
- **High-Leverage Collaboration Primitives**: Blind dual-plan (`blind_plan`), Red/Blue cross-examination (`cross_exam`), contract-locked parallel Wave DAG (`codex-dispatch-wave`), Decision Diff Cards (`agy-codex-build-decision-card`), and isolated read-only `codex-review`.

### 4. Dual AGY × Codex Account Pools, Three-Mode Resume & Standby Relay Warmup
- **Native Dual-Pool Management & Auto-Queue Controls**: Pure Python management for **AGY (Google / Gemini)** and **Codex (OpenAI)** accounts, browser OAuth login, earliest-weekly-reset / surplus-priority smart switching, and per-account **`✓ Auto Queue / Manual Only`** toggles with full credential/policy isolation. Pair with **`/agy-remote`** to check quotas and safely two-step switch AGY accounts from mobile/Web/CLI chats.
- **Three-Mode AGY Post-Switch Resume**: Choose between **`notify_in_place`** (no new chat; prompts in-place reply with intact context), **`structured_handoff`** (≤5KB redacted inline handoff packet v2 + automatic session override cloning), and **`off`**.
- **Scheduled Daily Warmup & Rank-1 Standby Relay Warmup**: Multi-slot low-token daily warmup for both AGY and Codex pools with active-vs-dormant 5h window detection and post-reset deferral. When the active Codex account drops to a configurable threshold (e.g., 30% / 50% / 70%), **Standby Relay Warmup** automatically pre-warms the Rank-1 eligible standby once per active 5h window so its timer is already running before failover.

### 5. Quota Resilience, Reset Credit Center & Tibo Reset Timeline Visualization
- **Full Exhaustion Lifecycle**: Supports `Hand Back to AGY` (`handed_back`, with optional reserved Codex 5h wrap-up), `Wait for Reset` (`waiting_reset`, calculating pool-earliest recoverable reset and rotating automatically onto whichever standby resets first), and **`Pause & Reply to Resume` (`manual_resume`)**. No-quota states surface clear badges without flipping off conversation toggles or breaking session sync.
- **Reset Credit Center & Tibo Reset Timeline**: Per-account reset credit inventory and auto-redemption rules, paired with multi-source `@thsottiaux` monitoring (Bluesky mirrors / FxEmbed), OpenAI Status incident advisory, **cross-account silent-reset wave clustering (earliest-detection lock)**, and a **proportional horizontal recent-reset timeline strip + history list**.

### 6. Cross-Platform Desktop + Mobile/Tablet UI & 0-Token Sidebar
- **Unified Touch & Hover Popover System (`popover-ui.ts`)**: All `?` help buttons and reset timeline nodes are semantic `<button>` controls with expanded touch hit targets—supporting desktop hover + click-to-pin and **mobile/tablet single-tap toggle with outside-tap, scroll, and Escape dismissal**, alongside touch-friendly copyable step popovers (`#sb-step-tip`), 7-day chart tooltips, and `@media (hover: hover)` guards against sticky mobile hover states.
- **Logo-Unified 0-Token Sidebar & Update Reminders**: Features a multi-turn switcher, chronological vertical activity timeline, Markdown Result card, cross-panel dismissible update reminders, 140s soft handoff, Light/Dark theme adaptation, and instant `EN / 中文` switching—bundled with Zod locale pruning, CSS minification, and strict `ui/csp-gate.mjs` verification.

---

## Collaboration Workflow & Routing Matrix

![Dual-Engine Collaboration & Quota Governance](./docs/images/workflow.jpg)

| Dimension | Options | Behavior |
| :--- | :--- | :--- |
| **Execution Engine** | **Codex** / **Pi Agent** / **Claude Code** / **Gemini CLI** / **OpenCode** / **Custom CLI** | Codex and Pi share the account pool, local HTTP/SSE failover router, and 5h/7d quota guards; other engines & custom API providers use independent auth and model catalogs |
| **Account Binding** | **Follow Global** / **Pinned Account** | Follow Global uses smart auto-rotation & transparent mid-task router failover; Pinned Account runs in an isolated runtime with strict fail-loud semantics |
| **Complexity Triage** | **Track S (Simple)** / **Track C (Complex)** | Single goal, low risk, zero contract changes → local Antigravity execution; complex/high-risk tasks → blind dual-plan, Wave DAG & isolated review |
| **Domain Profiles** | **Auto-Match** / 6 Built-In / Custom / **None** | Automatically matches 3-stage model tiers and blocker rubrics by task signals & file patterns, with per-stage UI overrides |
| **Codex Exhausted** | **Hand Back** / **Wait for Reset** / **Ask in Chat** / **Manual Resume** | Hands unfinished work back to Antigravity, waits for the pool-earliest recoverable reset to rotate and resume, or pauses cleanly for manual reply |

---

## Quick Start

### 1. Prerequisites
- **Python 3.11+** (zero external dependencies — no `pip install` required)
- Official **OpenAI Codex** installed and authenticated locally (`codex login`); optional **Pi Agent** or managed Codex CLI can be set up in one click from the UI (requires Node.js)

### 2. Installation (Choose One)

#### Option A: Install as a Native Antigravity Plugin (Recommended)
Clone (or symlink) this repository directly into `~/.gemini/config/plugins/agy-codex-hub/` (`plugin.json`, `hooks.json`, `rules/`, and `skills/` are bundled at the repo root), then restart Antigravity:

```powershell
git clone https://github.com/Dabuguo9jiaru/agy-codex-hub.git ~/.gemini/config/plugins/agy-codex-hub
```

> Use `git clone` (rather than Download ZIP or copying files without the hidden `.git` folder) so one-click fast-forward updates work in the dashboard and sidebar (non-git installs still check GitHub Releases automatically).

#### Option B: Register Manually in `mcp_config.json`
```powershell
git clone https://github.com/Dabuguo9jiaru/agy-codex-hub.git
```

Register `"agy-codex-hub"` in `~/.gemini/config/mcp_config.json` (see [examples/mcp_config.json](./examples/mcp_config.json) for the full auto-approve tool list):

```json
{
  "mcpServers": {
    "agy-codex-hub": {
      "command": "python",
      "args": ["C:/path/to/agy-codex-hub/run_server.py"],
      "env": {
        "CODEX_PRIMARY_MODEL": "gpt-6.3-astra"
      },
      "enabled": true
    }
  }
}
```

### 3. Install Rules, Skills & Zero-Token Hooks (for Manual Option B)
- **Rule**: Copy [examples/rules/codex-orchestrator.md](./examples/rules/codex-orchestrator.md) → `~/.gemini/config/rules/codex-orchestrator.md`
- **Skills**: Copy all 5 skills (`codex`, `codex-orchestration`, `codex-profile`, `codex-agent`, `agy-remote`) from `examples/skills/` → `~/.gemini/config/skills/`
- **Hooks (Recommended)**: Merge [examples/hooks/hooks.json](./examples/hooks/hooks.json) into `~/.gemini/config/hooks.json`:
  - `PreInvocation` (`track_conversation.py`): tracks the active conversation at 0 tokens and idempotently syncs effective session prefs on changes
  - `PreToolUse` (`inject_session_key.py`): automatically injects missing `session_key` parameters and inherits parent context for read/execution subagents

### 4. Diagnostics & Self-Update CLI
```powershell
python run_server.py --doctor        # Environment, auth & config diagnostics
python run_server.py --check-update  # Check upstream GitHub releases
python run_server.py --update        # Safe fast-forward update (includes prebuilt UI)
```

Restart Antigravity to activate the server and rules.

---

## Reference

<details>
<summary><strong>MCP Tools (53 Total: 21 Model-Facing + 32 App-Only)</strong></summary>

#### Model-Facing Tools (21)
| Tool | Description |
| :--- | :--- |
| `codex-route` | `<5ms` deterministic v3 router (Domain Profile, Collaboration Pattern, Quota Elasticity & Playbook hints; never starts `codex.exe`) |
| `codex-list-models` | Lists local models, reasoning efforts, prefs, account binding & quota guard (`policy_only=true` avoids spawning Codex) |
| `codex-ask` | Read-only consultation, root-cause diagnosis, blind dual-plan (`mode="blind_plan"`) & Red/Blue cross-exam (`mode="cross_exam"`) |
| `codex-run-task` | Synchronous coding task with `allowed_paths`/`forbidden_paths` locks, per-session account binding & 140s soft handoff |
| `codex-start-task` | Starts an async background task and returns `job_id` immediately (freezes account binding at launch) |
| `codex-dispatch-wave` | Dispatches 1–6 contract-locked, disjoint-path subtasks as parallel Wave DAG layers |
| `codex-wave-status` | Polls, waits for, or cancels an active Wave DAG |
| `codex-review` | Isolated brand-new read-only evidence-backed review (`code_diff` / `artifact_rubric`) returning `verdict` & `blockers` |
| `codex-generate-image` | Optional Codex image generation wrapper with quota-aware fallback |
| `codex-task-status` | Event-driven long-polling for async / handed-off job progress and results |
| `codex-cancel-task` | Cancels a running background job |
| `codex-manage-threads` | Lists active threads, prunes archived/deleted idle threads, closes a thread, or resets an account runtime |
| `codex-use-reset-credit` | Policy-gated official reset-credit redemption (`dry_run` supported, account-scoped) |
| `agy-codex-open-monitor` | Opens the global **AGY-Codex Hub** dashboard |
| `agy-codex-open-status` | Opens the right-pane **AGY-Codex Status** sidebar |
| `agy-codex-resolve-quota-decision` | Atomically records a chat quota choice (incl. `manual_resume`) and syncs it to the sidebar |
| `agy-codex-build-decision-card` | Folds dual-model consensus into a Decision Diff Card + `ask_question` payload (`<5ms`, 0 Codex quota) |
| `agy-codex-agents` | Manages built-in & custom CLI agents, model discovery, curated model catalogs & sidebar visibility (used by `/codex-agent`) |
| `agy-codex-profiles` | Manages 6 built-in + custom Domain Profiles (`list` / `get` / `save` / `delete` / `activate`) |
| `agy-remote-status` | Read-only AGY Desktop account quota & switch recommendation check from mobile, Web Remote Control, or CLI chats (`/agy-remote`) |
| `agy-remote-switch` | Two-step safe AGY Desktop account switch from mobile, Web, or CLI chats (`confirm=false` preview → `confirm=true` commit) |

#### App-Only UI Tools (32 · 0 LLM Tokens)
- **Telemetry, Health, Playbook & Updates**: `agy-codex-app-get-telemetry`, `agy-codex-app-clear-telemetry`, `agy-codex-app-health`, `agy-codex-app-playbook`, `agy-codex-app-launch-skill`, `agy-codex-app-check-update`, `agy-codex-app-apply-update`
- **Prefs, Session & Decisions**: `agy-codex-app-get-prefs`, `agy-codex-app-set-prefs`, `agy-codex-app-adopt-session`, `agy-codex-app-quota-decisions`, `agy-codex-app-resolve-quota-decision`
- **Codex Quota, Models, Threads, Pool, Rules, Pi & Warmup**: `codex-app-quota`, `codex-app-models`, `codex-app-threads`, `codex-app-consume-reset-credit`, `codex-app-tibo-status`, `codex-app-tibo-dismiss`, `codex-app-accounts-status`, `codex-app-accounts-import`, `codex-app-accounts-switch`, `codex-app-accounts-remove`, `codex-app-global-rules`, `codex-app-pi-agent`, `codex-app-warmup`
- **Native AGY Accounts, OAuth & Warmup**: `agy-app-overview`, `agy-app-refresh-quota`, `agy-app-switch-account`, `agy-app-set-auto-switch`, `agy-app-remove-account`, `agy-app-oauth-login`, `agy-app-warmup`

</details>

<details>
<summary><strong>Environment Variables</strong></summary>

| Variable | Default | Description |
| :--- | :--- | :--- |
| `CODEX_BIN` | Auto-detected | Explicit path to the official `codex` / `codex.exe` binary |
| `CODEX_PRIMARY_MODEL` | `gpt-6.2-sol` (fallback only when `auto_primary_model` is empty) | Primary model env fallback; switch to `gpt-6.3-astra` via Hub preferences |
| `CODEX_QUOTA_WARN_PERCENT` | `80` | 5h quota usage warning threshold |
| `CODEX_ALLOW_API_KEY` | Disabled | Set `1` to allow official API key billing on unpinned sessions (never leaks onto pinned subscription accounts) |
| `CODEX_AGY_SWITCHER` | Enabled | Set `off` to disable the native AGY account-switching bridge |
| `CODEX_OPEN_WORLD_HINT` | `False` | Set `1` to restore `openWorldHint=True` on the 5 execution tools |
| `CODEX_MCP_HANDOFF_SEC` | `140` | Soft timeout (seconds) before handing off sync calls to background jobs |
| `CODEX_DEFAULT_TIMEOUT_SEC` | `600/900/1800` | Override idle timeout (seconds) for `ask` / `run` / `start` |
| `CODEX_TELEMETRY_FILE` | `~/.gemini/config/codex-mcp-telemetry.jsonl` | Custom local telemetry history path |

</details>

<details>
<summary><strong>Project Architecture Map</strong></summary>

```text
agy-codex-hub/
├── run_server.py                 # MCP server entrypoint & CLI (--doctor / --check-update / --update)
├── plugin.json / hooks.json      # Native Antigravity plugin manifest & zero-token Hook definitions
├── rules/ & skills/              # Bundled orchestration rules & 5 slash-command skills
├── codex_mcp/
│   ├── client.py                 # Global orchestration coordinator (multi-engine, write-scope locks)
│   ├── local_router.py           # Built-in local HTTP/SSE account-pool router (mid-task failover & OAuth refresh)
│   ├── account_routing.py        # Per-session account binding resolution & strict pin policy
│   ├── account_runtime.py        # Per-account isolated runtime & bounded lazy registry
│   ├── account_pool.py           # Codex account pool, rotation, auto-queue & earliest-reset logic
│   ├── warmup*.py                # Shared warmup scheduler, probes, common primitives & Rank-1 standby relay
│   ├── tibo_monitor.py           # Multi-source Tibo reset monitor, OpenAI incident advisory & wave clustering
│   ├── engines/ & pi_runner.py   # Multi-engine registry, custom API provider discovery & Pi Agent adapter
│   ├── profiles.py / router.py   # Orchestration v3 deterministic router & 3-stage Domain Profiles
│   ├── server/                   # Modular MCP protocol layer (schemas / dispatch / formatting / resources)
│   ├── agy/                      # Pure Python native AGY accounts, OAuth, smart switch & handoff v2
│   └── fs_utils.py               # Atomic file persistence & cross-platform locking helpers
├── ui/
│   ├── src/                      # TypeScript UI source (sidebar / dashboard / card / popover-ui / warmup-ui / agents-ui / reset-credit-center)
│   ├── dist/                     # Prebuilt strict-CSP single-file HTML bundles (no Node.js at runtime)
│   ├── build.mjs                 # esbuild bundler + Zod locale pruning + CSS minifier + 5-way version sync
│   └── csp-gate.mjs              # Standalone strict CSP & bundle integrity gate
├── examples/                     # Reference mcp_config, Rules, Skills & zero-token Hooks for manual setup
└── tests/                        # 910+ regression & cross-platform interaction unit tests
```

</details>

---

## Development & Testing

```powershell
# Run full Python unit test suite (zero dependencies, 910+ tests)
python -m unittest discover -s tests -p "test_*.py"
# or with pytest
python -m pytest -q

# After editing ui/src/: typecheck, 5-way version sync (incl. plugin.json), CSP gate & bundle rebuild
npm --prefix ui ci
npm --prefix ui run build && node ui/csp-gate.mjs
```

See [CHANGELOG.md](./CHANGELOG.md) for the complete release history.

---

## Credits & License

- Upstream Fork: [poliucode/antigravity-codex-mcp](https://github.com/poliucode/antigravity-codex-mcp)
- License: [MIT License](./LICENSE)
