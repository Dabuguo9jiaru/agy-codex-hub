<div align="center">

# AGY-Codex Hub

**Unified Google Antigravity × Local Official OpenAI Codex Orchestration Hub & Dual-Account Manager**

[简体中文](./README.md) · **English**

[![Release](https://img.shields.io/github/v/release/Dabuguo9jiaru/agy-codex-hub?style=flat-square&color=10b981)](https://github.com/Dabuguo9jiaru/agy-codex-hub/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/Dabuguo9jiaru/agy-codex-hub/ci.yml?style=flat-square&label=CI)](https://github.com/Dabuguo9jiaru/agy-codex-hub/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11%2B%20Zero%20Deps-3776ab?style=flat-square)](https://www.python.org/)
[![Protocol](https://img.shields.io/badge/Protocol-Official%20codex%20app--server-10b981?style=flat-square)](https://openai.com/codex/)
[![MCP](https://img.shields.io/badge/MCP-38%20Tools%20%2B%20SEP--1865%20Apps-6366f1?style=flat-square)](https://modelcontextprotocol.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-10b981?style=flat-square)](./LICENSE)

</div>

> Zero-dependency Python MCP server running 100% on OpenAI's official local `codex app-server --stdio` protocol (no reverse proxies, no cookie scraping), paired with a Frosted Graphite global dashboard (**AGY-Codex Hub**) and right auxiliary pane (**AGY-Codex Status**).

![AGY-Codex Hub Architecture](./docs/images/architecture.jpg)

---

## Highlights

- **Dual-Engine Orchestration & Isolated Review**: Server-enforced complexity triage (Track S vs. Track C) keeps simple edits local on Antigravity and escalates complex work through `codex-ask(blind_plan=True)` anti-anchoring dual-plan synthesis, path-locked execution, and brand-new read-only `codex-review` audits.
- **Independent AGY & Codex Account Pools**: Native Python management for both **AGY (Google / Gemini)** and **Codex (OpenAI)** accounts across desktop and mobile, featuring earliest-weekly-reset smart auto-switching with strict credential and toggle isolation.
- **Quota Resilience & Clean Task States**:
  - **Global No-Quota Boundary**: Automatically locks Codex activation and clears Codex model-context pills when all enabled Codex accounts have zero usable quota, unlocking once a funded account is added or reset arrives.
  - **Structured Handoff & Auto-Recovery**: Supports **Hand Back to AGY** (`Handed Back` state with configurable `Antigravity` summary or reserved `Codex` wrap-up) and **Wait for Reset** (`Awaiting Reset` state with automatic resume).
  - **Zero-Waste Polling**: Suppresses background/SWR quota refreshes while weekly (or 5h) quota is exhausted until the recorded reset timestamp arrives; includes official reset-credit redemption and Tibo reset alerts.
- **Per-Conversation Isolation & 0-Token UI**: Native MCP App `updateModelContext` binding decouples global defaults from per-chat overrides; includes 140s soft handoff to background jobs, unsaved-draft protection, auto Dark/Light theme, and instant `EN / 中文` switching.

---

## Collaboration Workflow & Routing

![Dual-Engine Collaboration & Quota Governance](./docs/images/workflow.jpg)

| Dimension | Options | Behavior |
| :--- | :--- | :--- |
| **Complexity Triage** | **Track S (Simple)** / **Track C (Complex)** | Single goal, ≤ 2 files, ≤ 80 changed lines, zero contract/arch changes, low risk → local Antigravity execution; any escalation trigger → blind dual-plan & isolated review |
| **Delegation Strategy** | **Efficiency-First (Default)** / **Codex-First** | **Efficiency-First**: frontend-only stays local, backend work splits cleanly (UI on Antigravity, backend/tests on Codex); **Codex-First**: delegates complex coding & testing to Codex |
| **Model & Effort** | **Tiered (Default)** / **Fixed Model** | Tiered mode maps reasoning effort across `plan`, `execute`, and `review` with a high-cost model guard; Fixed mode locks one model/effort globally |
| **Codex Exhausted** | **Hand Back** / **Wait for Reset** / **Ask in Chat** | Hands unfinished work back to Antigravity solo mode (with optional 5h Codex wrap-up reserve) or persists a waiting decision for automatic post-reset resume |

---

## Quick Start

### 1. Prerequisites
- **Python 3.11+** (zero external dependencies — no `pip install` required)
- Official **OpenAI Codex** installed and authenticated locally (`codex login`)

### 2. Clone & Register MCP Server

```powershell
git clone https://github.com/Dabuguo9jiaru/agy-codex-hub.git
```

Register `"agy-codex-hub"` in `~/.gemini/config/mcp_config.json` (copy the full tool approval list from [examples/mcp_config.json](./examples/mcp_config.json)):

```json
{
  "mcpServers": {
    "agy-codex-hub": {
      "command": "python",
      "args": ["C:/path/to/agy-codex-hub/run_server.py"],
      "env": {
        "CODEX_PRIMARY_MODEL": "gpt-6.2-sol"
      },
      "enabled": true
    }
  }
}
```

### 3. Install Orchestrator Rules & Verify (Recommended)
- **Rule**: Copy [examples/rules/codex-orchestrator.md](./examples/rules/codex-orchestrator.md) → `~/.gemini/config/rules/codex-orchestrator.md`
- **Skill**: Copy [examples/skills/codex-orchestration/SKILL.md](./examples/skills/codex-orchestration/SKILL.md) → `~/.gemini/config/skills/codex-orchestration/SKILL.md`
- **Hooks (Recommended)**: Merge [examples/hooks/hooks.json](./examples/hooks/hooks.json) into `~/.gemini/config/hooks.json` — `PreInvocation` (`track_conversation.py`) tracks the active conversation at 0 tokens so the sidebar follows reloads and chat switches automatically, and `PreToolUse` (`inject_session_key.py`) fills missing `session_key` arguments

```powershell
python run_server.py --doctor        # Environment & config diagnostics
python run_server.py --check-update  # Check upstream releases
python run_server.py --update        # Safe fast-forward update (includes prebuilt UI)
```

Restart Antigravity to load the server and rules.

---

## Tools & Configuration Reference

<details>
<summary><strong>MCP Tools (38 Total: 13 Model-Facing + 25 App-Only)</strong></summary>

#### Model-Facing Tools (13)
| Tool | Description |
| :--- | :--- |
| `codex-list-models` | Lists local models, reasoning efforts, prefs, routing policy & quota guard (`policy_only=true` avoids spawning Codex) |
| `codex-ask` | Read-only consultation, root-cause diagnosis & blind dual-plan (`blind_plan=True` anti-anchoring guardrail) |
| `codex-run-task` | Synchronous coding task with `allowed_paths`/`forbidden_paths` locks & 140s soft handoff |
| `codex-start-task` | Starts an async background task and returns `job_id` immediately |
| `codex-review` | Isolated brand-new read-only review returning `verdict`, `blockers`, and `suggestions` |
| `codex-generate-image` | Optional Codex image generation wrapper with quota-aware fallback |
| `codex-task-status` | Event-driven long-polling for async / handed-off job progress and results |
| `codex-cancel-task` | Cancels a running background job |
| `codex-manage-threads` | Lists active threads, prunes archived/deleted idle threads, or resets `app-server` |
| `codex-use-reset-credit` | Policy-gated official reset-credit redemption (`dry_run` supported) |
| `agy-codex-open-monitor` | Opens the global **AGY-Codex Hub** dashboard |
| `agy-codex-open-status` | Opens the right-pane **AGY-Codex Status** sidebar |
| `agy-codex-resolve-quota-decision` | Records a chat quota choice and syncs it to the sidebar |

#### App-Only UI Tools (25 · 0 LLM Tokens)
- **Telemetry, Health & Updates**: `agy-codex-app-get-telemetry`, `agy-codex-app-clear-telemetry`, `agy-codex-app-health`, `agy-codex-app-check-update`, `agy-codex-app-apply-update`
- **Prefs, Session & Decisions**: `agy-codex-app-get-prefs`, `agy-codex-app-set-prefs`, `agy-codex-app-adopt-session`, `agy-codex-app-quota-decisions`, `agy-codex-app-resolve-quota-decision`
- **Codex Quota, Models, Threads & Pool**: `codex-app-quota`, `codex-app-models`, `codex-app-threads`, `codex-app-consume-reset-credit`, `codex-app-tibo-status`, `codex-app-tibo-dismiss`, `codex-app-accounts-status`, `codex-app-accounts-import`, `codex-app-accounts-switch`, `codex-app-accounts-remove`
- **Native AGY Accounts**: `agy-app-overview`, `agy-app-refresh-quota`, `agy-app-switch-account`, `agy-app-set-auto-switch`, `agy-app-remove-account`

</details>

<details>
<summary><strong>Environment Variables</strong></summary>

| Variable | Default | Description |
| :--- | :--- | :--- |
| `CODEX_BIN` | Auto-detected | Explicit path to the official `codex` / `codex.exe` binary |
| `CODEX_PRIMARY_MODEL` | `gpt-6.2-sol` | Default primary Codex model and high-cost guard baseline |
| `CODEX_QUOTA_WARN_PERCENT` | `80` | 5h quota usage warning threshold |
| `CODEX_ALLOW_API_KEY` | Disabled | Set `1` to use official API key billing |
| `CODEX_OPEN_WORLD_HINT` | `False` | Set `1` to restore `openWorldHint=True` on the 5 execution tools |
| `CODEX_MCP_HANDOFF_SEC` | `140` | Soft timeout (seconds) before handing off sync calls to background jobs |
| `CODEX_DEFAULT_TIMEOUT_SEC` | `600/900/1800` | Override idle timeout (seconds) for `ask` / `run` / `start` |
| `CODEX_TELEMETRY_FILE` | `~/.gemini/config/codex-mcp-telemetry.jsonl` | Custom local telemetry history path |

</details>

---

## Development & Testing

```powershell
# Run full Python unit tests (zero dependencies, 435 tests)
python -m unittest discover -s tests -p "test_*.py"

# Typecheck, verify 4-way version sync, and rebuild single-file UI bundles
npm --prefix ui ci
npm --prefix ui run build
```

See [CHANGELOG.md](./CHANGELOG.md) for the complete release history.

---

## Credits & License

- Upstream Fork: [poliucode/antigravity-codex-mcp](https://github.com/poliucode/antigravity-codex-mcp)
- License: [MIT License](./LICENSE)
