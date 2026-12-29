<div align="center">

# AGY-Codex Hub

**Unified Google Antigravity × Local OpenAI Codex / Pi Agent Orchestration Hub & Dual-Account Manager**

[简体中文](./README.md) · **English**

[![Release](https://img.shields.io/github/v/release/Dabuguo9jiaru/agy-codex-hub?style=flat-square&color=10b981)](https://github.com/Dabuguo9jiaru/agy-codex-hub/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/Dabuguo9jiaru/agy-codex-hub/ci.yml?style=flat-square&label=CI)](https://github.com/Dabuguo9jiaru/agy-codex-hub/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11%2B%20Zero%20Deps-3776ab?style=flat-square)](https://www.python.org/)
[![Engines](https://img.shields.io/badge/Engines-Codex%20%2B%20Pi%20Agent-10b981?style=flat-square)](https://openai.com/codex/)
[![MCP](https://img.shields.io/badge/MCP-50%20Tools%20%2B%20SEP--1865%20Apps-6366f1?style=flat-square)](https://modelcontextprotocol.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-10b981?style=flat-square)](./LICENSE)

</div>

> **Zero-dependency Python 3.11+ MCP server** connecting natively to OpenAI's official local `codex app-server --stdio` and **Pi Agent** dual execution engines (no reverse proxies, no cookie scraping), paired with a Frosted Graphite global dashboard (**AGY-Codex Hub**) and right auxiliary pane (**AGY-Codex Status**).

![AGY-Codex Hub Architecture](./docs/images/architecture.jpg)

---

## Key Capabilities

### 1. Per-Conversation Codex Account Binding & Isolated Parallel Execution (v2.7.0)
- **Independent Per-Chat Account Selection**: Each conversation can either **`Follow Global` (smart auto-rotation)** or **strictly pin a specific Codex account** directly from the sidebar.
- **True Dual-Engine Concurrency**: Backend manages lazy per-account `AccountRuntime` instances via a bounded `AccountRuntimeRegistry` across both **Pi Agent** and **Official Codex `app-server`**, allowing concurrent execution across conversations bound to different Codex accounts.
- **Strict Isolation & Fail-Loud Semantics**: Pinned accounts never silently fall back, cross-rotate, or leak global API keys (`CODEX_PINNED_ACCOUNT_UNAVAILABLE`). Thread ownership (`codex-mcp-thread-owners.json`), async jobs, Wave DAG admission, quota guards, SQLite decisions, and reset-credit redemption are strictly scoped per account, while concurrent writes to the same repository are guarded via git-root-normalized write scopes.

### 2. Orchestration v3 Capability Router & Three-Stage Domain Profiles
- **Deterministic `<5ms` Routing**: `codex-route` resolves Domain Profiles, Collaboration Patterns, Quota Elasticity, and closed-loop Project Playbooks locally without spawning `codex.exe`.
- **6 Built-In + Custom 3-Stage Profiles**: Aligned to Neon + Astra strengths (Stage 1 Design Lock + Read-Only Audit → Stage 2 Spec-Constrained Development → Stage 3 Dual-Track Verification). Use `/codex-profile` or click **`+ Profile`** in the sidebar to attach a minimal `/codex-profile` draft pill (without auto-sending) so you can add requirements or screenshots in the native chat composer before submitting.
- **High-Leverage Collaboration Primitives**: Blind dual-plan (`blind_plan`), Red/Blue cross-examination (`cross_exam`), contract-locked parallel Wave DAG (`codex-dispatch-wave`), Decision Diff Cards (`agy-codex-build-decision-card`), and isolated read-only `codex-review`.

### 3. Independent AGY × Codex Account Pools, Smart Switching & Daily Warmup
- **Native Dual-Pool Control**: Pure Python management for both **AGY (Google / Gemini)** and **Codex (OpenAI)** accounts, browser OAuth login, desktop/mobile switching, and earliest-weekly-reset smart auto-switching with complete credential and policy isolation.
- **Scheduled Low-Token Warmup**: Configurable multi-slot daily warmup for both the active AGY primary account and Codex pool accounts to activate 5h reset windows proactively.

### 4. Quota Resilience & Clean Task Lifecycle
- **Non-Blocking No-Quota Hints**: When all enabled Codex accounts have zero usable quota, clear status badges, banners, and runtime quota guards surface the condition and apply the configured exhaustion policy **without turning off the conversation Codex toggle or suppressing session config sync** (leaving AGY auto-switching untouched).
- **First-Class Handoff & Recovery States**: Unified `Handed Back` (`handed_back`, with configurable `Antigravity` summary or reserved `Codex` 5h wrap-up) and `Awaiting Reset` (`waiting_reset`, auto-resuming after reset), exhausted-quota polling suppression, official reset-credit redemption, and Tibo reset alerts.

### 5. Zero-Dependency Modular Core & 0-Token Sidebar UI
- **Clean Modular Server & Strict CSP Bundles**: Modularized `codex_mcp/server/`, `account_runtime.py`, `account_routing.py`, and `fs_utils.py`; single-file HTML bundles pass Zod locale pruning, build-time CSS minification, and standalone `ui/csp-gate.mjs` checks.
- **0-Token Active-Chat Following**: Paired with the `PreInvocation` hook to track chat switches and reloads at zero tokens; includes 140s soft handoff to background jobs, newest-first progress steps, auto Light/Dark theme, and instant `EN / 中文` switching.

---

## Collaboration Workflow & Routing Matrix

![Dual-Engine Collaboration & Quota Governance](./docs/images/workflow.jpg)

| Dimension | Options | Behavior |
| :--- | :--- | :--- |
| **Execution Engine** | **Pi Agent** / **Official Codex** | Both engines share the Codex account pool, per-chat account pinning, and 5h/7d quota guard (image generation always uses Official Codex) |
| **Account Binding** | **Follow Global** / **Pinned Account** | Follow Global uses smart auto-rotation; Pinned Account runs in an isolated runtime with strict fail-loud semantics |
| **Complexity Triage** | **Track S (Simple)** / **Track C (Complex)** | Single goal, ≤ 2 files, ≤ 80 changed lines, zero contract/arch changes, low risk → local Antigravity execution; any escalation trigger → blind dual-plan & isolated review |
| **Domain Profiles** | **Auto-Match** / 6 Built-In / Custom | Automatically matches 3-stage model tiers and blocker rubrics by task signals & file patterns, with per-stage UI overrides |
| **Codex Exhausted** | **Hand Back** / **Wait for Reset** / **Ask in Chat** | Hands unfinished work back to Antigravity solo mode (with optional 5h Codex wrap-up reserve) or persists a waiting decision for automatic post-reset resume |

---

## Quick Start

### 1. Prerequisites
- **Python 3.11+** (zero external dependencies — no `pip install` required)
- Official **OpenAI Codex** installed and authenticated locally (`codex login`); optional **Pi Agent** engine can be set up in one click from the UI (requires Node.js)

### 2. Installation (Choose One)

#### Option A: Install as a Native Antigravity Plugin (Recommended)
Clone (or symlink) this repository directly into `~/.gemini/config/plugins/agy-codex-hub/` (`plugin.json` is included at the repository root), then restart Antigravity:

```powershell
git clone https://github.com/Dabuguo9jiaru/agy-codex-hub.git ~/.gemini/config/plugins/agy-codex-hub
```

> Use `git clone` (rather than Download ZIP or copying files without the hidden `.git` folder) so one-click fast-forward updates work in the dashboard.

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

### 3. Install Rules, Skills & Zero-Token Hooks (Recommended)
- **Rule**: Copy [examples/rules/codex-orchestrator.md](./examples/rules/codex-orchestrator.md) → `~/.gemini/config/rules/codex-orchestrator.md`
- **Skills**: Copy `codex`, `codex-orchestration`, and `codex-profile` from `examples/skills/` → `~/.gemini/config/skills/`
- **Hooks (Recommended)**: Merge [examples/hooks/hooks.json](./examples/hooks/hooks.json) into `~/.gemini/config/hooks.json`:
  - `PreInvocation` (`track_conversation.py`): tracks the active conversation at 0 tokens so the sidebar follows reloads and tab switches automatically
  - `PreToolUse` (`inject_session_key.py`): automatically injects missing `session_key` parameters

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
<summary><strong>MCP Tools (50 Total: 18 Model-Facing + 32 App-Only)</strong></summary>

#### Model-Facing Tools (18)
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
| `agy-codex-resolve-quota-decision` | Atomically records a chat quota choice and syncs it to the sidebar |
| `agy-codex-build-decision-card` | Folds dual-model consensus into a Decision Diff Card + `ask_question` payload (`<5ms`, 0 Codex quota) |
| `agy-codex-profiles` | Manages 6 built-in + custom Domain Profiles (`list` / `get` / `save` / `delete` / `activate`) |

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
├── plugin.json                   # Native Antigravity plugin manifest
├── codex_mcp/
│   ├── client.py                 # Global orchestration coordinator (dual engines, write-scope locks)
│   ├── account_routing.py        # Per-session account binding resolution & strict pin policy
│   ├── account_runtime.py        # Per-account isolated runtime & bounded lazy registry
│   ├── account_pool.py           # Codex account pool, rotation & retired-ID persistence
│   ├── pi_runner.py              # Native Pi Agent execution engine adapter
│   ├── profiles.py / router.py   # Orchestration v3 deterministic router & 3-stage Domain Profiles
│   ├── server/                   # Modular MCP protocol layer (schemas / dispatch / formatting / resources)
│   ├── agy/                      # Pure Python native AGY accounts, OAuth & smart switching
│   └── fs_utils.py               # Atomic file persistence & cross-platform locking helpers
├── ui/
│   ├── src/                      # TypeScript UI source (sidebar / dashboard / card / context-sync)
│   ├── dist/                     # Prebuilt strict-CSP single-file HTML bundles (no Node.js at runtime)
│   ├── build.mjs                 # esbuild bundler + Zod locale pruning + CSS minifier + 5-way version sync
│   └── csp-gate.mjs              # Standalone strict CSP & bundle integrity gate
├── examples/                     # Reference mcp_config, Rules, Skills & zero-token Hooks
└── tests/                        # 660+ regression & performance unit tests
```

</details>

---

## Development & Testing

```powershell
# Run full Python unit test suite (zero dependencies, 660+ tests)
python -m pytest -q
# or with stdlib unittest
python -m unittest discover -s tests -p "test_*.py"

# After editing ui/src/: typecheck, 5-way version sync (incl. plugin.json), CSP gate & bundle rebuild
npm --prefix ui ci
npm --prefix ui run build && node ui/csp-gate.mjs
```

See [CHANGELOG.md](./CHANGELOG.md) for the complete release history.

---

## Credits & License

- Upstream Fork: [poliucode/antigravity-codex-mcp](https://github.com/poliucode/antigravity-codex-mcp)
- License: [MIT License](./LICENSE)
