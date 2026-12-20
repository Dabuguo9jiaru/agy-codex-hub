# AGY-Codex Hub Orchestration v3 Architecture Spec (Day-1 Redesign: L1 + L2 + L3)

- **Date**: 2026-12-20
- **Status**: Approved (`/goal` autonomous execution)
- **Scope**: Complete Day-1 replacement of legacy `v2` (`balanced` / `codex_first`) orchestration with a domain-agnostic, three-layer hybrid orchestration architecture (**L1 + L2 + L3**).

---

## 1. Architecture Overview & Module Boundaries

`agy-codex-hub` splits responsibilities strictly along deterministic vs. cognitive lines so neither LLM prompt drift nor server-side tool blindness limits quality, speed, or generality:

```text
[ Human Director ]  <-- High-leverage checkpoints only: Ambiguity Gate / Decision Diff Card / Final Acceptance
        |
[ Antigravity Host (Cognitive Orchestrator) ]
  - Intent understanding, multimodal/browser/agy-fast discovery, Objective Context Pack extraction
  - Independent Plan A, locked contract/assertions, AGY-native execution lane, cross-model critique
  - Thin deterministic MCP calls: codex-route -> codex-ask -> codex-dispatch-wave -> codex-review
        |
[ agy-codex-hub Kernel (Deterministic Python MCP Engine) ]
  - codex_mcp/profiles.py        (NEW) Built-in (6) + custom JSON Domain Profile registry & matcher
  - codex_mcp/routing.py         (v3)  Capability x Risk x Autonomy x Quota-Elasticity pure router
  - codex_mcp/prefs.py           (v4)  Schema v4 preferences (with safe on-read v1-v3 migration)
  - codex_mcp/context_pack.py    (NEW) Objective Context Pack validator, blind_plan v2, cross_exam builder
  - codex_mcp/waves.py           (NEW) Contract-first Wave DAG planner & concurrent executor over JobManager
  - codex_mcp/git_audit.py       (v3)  Priority-weighted smart diff budget + non-git artifact reader
  - codex_mcp/decision_cards.py  (NEW) Consensus-folding Decision Diff Card & ask_question generator
  - codex_mcp/playbook.py        (NEW) Per-project closed-loop Playbook & telemetry quality feedback
  - codex_mcp/telemetry.py       (v2)  Quality-aware JSONL telemetry (profile, wave, blockers, first-pass rate)
  - codex_mcp/client.py          (THIN) Glue connecting kernel modules to Codex app-server & quota guard
```

**Design invariants**:
1. `profiles.py`, `routing.py`, `context_pack.py`, `decision_cards.py`, and `playbook.py` are pure/local Python modules with **zero `codex.exe` dependency** and `<5ms` execution latency.
2. Existing infrastructure (`account_pool.py`, `quota_decisions.py`, `warmup.py`, `agy/`, `jobs.py`, `_write_scope_guard`, `handback_wrapup_owner`) remains intact and untouched in behavior.
3. No automatic `git push` or remote upload is ever allowed; human acceptance gate before push remains mandatory.

---

## 2. Day-1 `Schema v4` Preferences (`codex_mcp/prefs.py`)

Legacy `delegation_strategy` (`balanced` | `codex_first`) is removed from `Schema v4` runtime and update schemas, replaced by **4 orthogonal per-session-overridable controls**:

| Field | Schema / Enum | Default | Purpose |
| :--- | :--- | :--- | :--- |
| `default_profile` | `string` (`"auto"` or profile ID) | `"auto"` | Auto-match domain profile per task, or pin a built-in/custom profile. |
| `execution_bias` | `"capability_native" \| "codex_heavy" \| "agy_heavy"` | `"capability_native"` | Continuous collaboration tilt replacing hardcoded frontend/backend split. |
| `default_autonomy` | `"autopilot" \| "checkpoint" \| "copilot"` | `"checkpoint"` | Human intervention cadence across ambiguity, plan/contract, wave, and review gates. |
| `quota_elasticity` | `{"enabled": bool, "mode": "balanced" \| "conservative" \| "aggressive"}` | `{"enabled": true, "mode": "balanced"}` | Smoothly scales `auto_effort_by_stage` ceiling using live AGY+Codex quota watermarks and risk. |

**One-shot disk migration (`v1/v2/v3 -> v4`)**:
- `_load_prefs` supports `schema_version in {1, 2, 3, 4}`.
- Reading legacy `v1/v2/v3` files maps `delegation_strategy`:
  - `"codex_first"` -> `execution_bias = "codex_heavy"`
  - `"balanced"` (or omitted) -> `execution_bias = "capability_native"`
  - Preserves all accounts, warmup schedules, reset credit policies, wrapup settings, and session overrides.
- Writing always persists `"schema_version": 4` without `delegation_strategy`.
- Passing `delegation_strategy` to `set_prefs` raises `ValueError` (strict Day-1 v4 contract).

---

## 3. L1 — Domain Profiles, Capability Router & Quota Elasticity

### 3.1 Declarative Domain Profiles (`codex_mcp/profiles.py`)

Built-in profiles (6) + hot-loaded user custom profiles (`<prefs_dir>/profiles/*.json`) + optional read-only repo profiles (`<repo_root>/.agy-codex/profiles/*.json`):

1. `software_engineering`: Full-stack, backend, frontend state machines, MCP/plugins, refactors (`default_pattern="spec_split_parallel"`, `verification.mode="code_diff"`, `reviewer_role="skeptic"`).
2. `deep_debugging`: Complex bugs, race conditions, performance regressions, environment diagnostics (`default_pattern="adversarial_codesign"`, `verification.mode="repro_test"`, `reviewer_role="verifier_test_author"`).
3. `research_writing`: Academic papers, reviews, RFCs, surveys, technical docs (`default_pattern="producer_critic"`, `verification.mode="artifact_rubric"`, `requires_git=false`, `reviewer_role="peer_reviewer"`).
4. `data_ai_automation`: Data pipelines, ML/AI evals, benchmarks, automation & media scripts (`default_pattern="spec_split_parallel"`, `verification.mode="code_diff"`, `reviewer_role="verifier_test_author"`).
5. `security_audit`: Threat modeling, permission/auth boundaries, billing/quota invariants, pre-release red-team (`default_pattern="adversarial_codesign"`, `risk_floor="high"`, `verification.mode="threat_model"`, `reviewer_role="security_redteam"`).
6. `general_auto`: Open-ended planning, decision analysis, cross-domain tasks (`default_pattern="producer_critic"`, `verification.mode="artifact_rubric"`, `requires_git=false`, `reviewer_role="skeptic"`).

Custom profiles use the exact same validated schema (`id`: `^[a-z0-9][a-z0-9_-]{1,47}$`), cannot overwrite built-in IDs, and are atomically persisted via `ProfileStore`.

### 3.2 Capability & Risk Routing Engine (`codex_mcp/routing.py` v3)

Five collaboration patterns:
- `solo_fast`: Fast single-model execution (AGY default; Codex only on explicit direct request).
- `spec_split_parallel`: Lock contracts first, then run AGY & Codex in parallel along capability strengths.
- `adversarial_codesign`: Blind Plan A || Blind Plan B + optional 1-round `cross_exam` on real forks + Decision Diff Card + execution + cross-model review.
- `producer_critic`: Heterogeneous Producer -> Critic verification loop (ideal for research, writing, medium tasks, `agy_heavy`).
- `wave_dag`: Contract-first multi-subtask parallel DAG dispatched via `codex-dispatch-wave` || AGY lane + aggregated evidence review.

**Quota-Elastic Effort Algorithm (`compute_elastic_effort`)**:
- Effort ladder: `["low", "medium", "high", "xhigh", "max", "ultra"]` (preserving `"persistent"` when configured).
- Starts from stage ceiling (`auto_effort_by_stage[stage]`) tempered by `profile.effort_curve[risk_level]` (never exceeding user's stage ceiling unless `risk_level == "high"` and playbook flags low pass rate).
- Live quota watermark adjustment (when `mode == "auto"` and `quota_elasticity.enabled`):
  - **Green** (`codex_5h > 50%` and `codex_weekly > 25%`): 0 step reduction.
  - **Amber** (`20% < codex_5h <= 50%` or `10% < codex_weekly <= 25%`): `balanced` trims 1 notch on low-risk tasks & low/medium plan/review; `conservative` trims 1 notch on low/medium all stages; `aggressive` keeps full effort.
  - **Red** (`codex_5h <= 20%` or `codex_weekly <= 10%`): trims 1-2 notches on low/medium risk (floor `"low"`), preserves high-risk execution/review in `balanced`/`aggressive`, and emits `elasticity_note`.
- Also surfaces `workload_shift_hint` if AGY 5h remaining `<= 25%` while Codex 5h remaining `> 50%`.

---

## 4. L2 — Context Pack, Blind Plan v2, Cross-Exam, Wave DAG & Smart Evidence Review

### 4.1 `codex_mcp/context_pack.py`
- **Objective Context Pack**: Structured neutral factual bundle (`repo_topology`, `symbol_signatures`, `failing_logs`, `existing_contracts`, `non_code_sources`, `measured_metrics`, bounded <= 16 KB).
- **Blind Plan v2 Anti-Anchoring**:
  - `user_request` (user verbatim): ONLY blocks explicit orchestrator meta-leakage (`Plan A`, `方案 A`, `方案草稿`, `my plan`, `I propose`, `I drafted`, `I recommend`, `we recommend`, `we decided`, `preferred approach`, `do you agree`, `confirm whether`, `我建议采用`, `推荐方案`, `请按以下方案`, `基于我的方案`). Legitimate user engineering phrases (`新增字段`, `第一步`, `重构为`, `use SQLite instead of Redis`) are **no longer falsely rejected**.
  - `constraints` & `context_pack`: strictly scanned against orchestrator proposals and prescriptive solution steering.
- **Cross-Exam (`codex-ask(mode="cross_exam")`)**:
  - Accepts `dispute_points` (1..6 focused fork objects `{id, dimension, option_a, option_b, question?}`), optional `consensus_summary`, `context_pack`, `context_paths`, `profile_id`.
  - Returns parsed structured JSON `{fork_verdicts: [{id, chosen, strongest_counterargument, failure_mode_if_wrong, hybrid_proposal, reversible}], hidden_risks: [...]}`.

### 4.2 `codex_mcp/waves.py`
- **Contract-First Wave DAG (`WaveManager`)**:
  - Validates 1..6 subtasks, unique IDs, acyclic `depends_on` (Kahn topological layers), and strict `allowed_paths` disjointness (`paths_overlap`) for all `workspace-write` subtasks within the same concurrent layer.
  - Prepends locked contract + context pack to every subtask prompt.
  - Dispatches wave layers concurrently via `client.start_task(...)` (bounded by `max_parallel`, default 3), handles `fail_fast` vs `best_effort`, cancels downstream dependents on upstream failure, supports `cancel=True`, and aggregates final `changed_files`, `total_changed_lines`, and `scope_violations`.
  - Exposes live active waves in telemetry snapshots for real-time Sidebar visualization.

### 4.3 Priority Smart Diff & Full-Domain Evidence Review (`git_audit.py` v3 + `codex-review` v3)
- **Smart Diff Collector**: Splits git diff per file into Priority Tier 1 (source/config), Tier 2 (tests/docs), Tier 3 (lockfiles, `dist/`, minified/generated assets -> `--stat` summary unless explicitly targeted in `paths`), allocating a 32 KB default budget fairly so generated bundles never crowd out real logic.
- **Non-Git Artifact Collector (`collect_artifact_context`)**: Reads bounded previews of `artifact_paths` safely within `cwd` plus optional `artifact_text` so `review_mode="artifact_rubric"` works outside git repos (research papers, RFCs, reports, data scripts).
- **Evidence-Backed `codex-review`**: Accepts `review_mode`, `profile_id`, `reviewer_role`, `evidence` (tests/typecheck/repro/metrics/threats/sources), `artifact_paths`, `artifact_text`, `producer_model`. Injects domain blocker rubrics and parses structured `{verdict, summary, blockers, suggestions, blocker_categories, missing_evidence}` plus `cross_model_verified`.

---

## 5. L3 — Decision Diff Card & Closed-Loop Playbook

### 5.1 `codex_mcp/decision_cards.py`
- Deterministic formatter (`agy-codex-build-decision-card`) folding `consensus_points`, merging optional `cross_exam_result` verdicts into `forks`, sorting irreversible/high-impact forks first, and returning both a crisp Markdown Decision Card and ready-to-call `ask_question_payload`.

### 5.2 `codex_mcp/playbook.py` + `codex_mcp/telemetry.py` v2
- Telemetry records `profile_id`, `collaboration_pattern`, `autonomy_level`, `wave_id`, `review_verdict`, `blocker_count`, `blocker_categories`, `review_round`, `cross_model_verified`, and aggregates `stats.quality_summary` + `stats.quality_by_profile`.
- `PlaybookStore` persists per-project conventions & learned pitfalls (`<prefs_dir>/codex-mcp-playbooks.json`) and computes closed-loop `playbook_hints` consumed automatically by `codex-route` (e.g., auto-escalating review effort and verifier-test requirement when a project's first-pass review rate falls below 60%).

---

## 6. MCP Tool Registry (46 Tools), UI & Governance

- **6 New MCP Tools** (total `40 -> 46`):
  - Model-facing (4): `codex-route`, `codex-dispatch-wave`, `codex-wave-status`, `agy-codex-build-decision-card`
  - App-only UI (2): `agy-codex-app-profiles`, `agy-codex-app-playbook`
- **Session-key injection tools** (`8 -> 11`): adds `codex-route`, `codex-dispatch-wave`, `agy-codex-build-decision-card` across `tool_registry.py` and `examples/hooks/inject_session_key.py`.
- **UI**: Dashboard & Sidebar replace legacy `balanced`/`codex_first` controls with Profile selector, Execution Bias, Autonomy Level, Quota Elasticity, Custom Profile manager, Closed-Loop Quality KPI card, and Live Wave Progress panel.
- **Rules & Skills**: `examples/rules/codex-orchestrator.md` and `examples/skills/codex-orchestration/SKILL.md` upgraded cleanly to Orchestration v3.
