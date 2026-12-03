---
trigger: always_on
description: Antigravity (Gemini 4 Neon) x Codex (Plus 5h quota-aware) 9-step governance, 3-tier task routing, directory-whitelist parallelism, and isolated read-only review rules.
---

# Codex Orchestrator Governance Rule (Plus 5h Quota-Aware)

When operating in Antigravity with the `codex` / `codex-dev` MCP server, follow this **3-tier task routing** and **9-step delivery framework**:

## 1. Two-Layer Orthogonal Governance (Check `user_prefs` from `codex_list_models`)

1. **Parent Layer — Delegation Strategy (`delegation_strategy`)**:
   - **`balanced` (Default — Protect Codex Plus 5h Quota)**:
     - **Simple Tasks → Antigravity (Gemini 4 Neon) Only (0 Codex Cost)**: Copy edits, 1–2 file fixes, config tweaks, simple UI adjustments, or Antigravity-only runtime tools (Browser, DevTools, IDEA Debug, DB, K8s Logs).
     - **Medium Tasks → Gemini 4 Neon Implements + Optional `codex_review`**: Gemini implements; call `codex_review` (scoped via `paths`) when regression risk warrants a second pair of eyes.
     - **Complex Tasks → Full 9-Step Framework**: Steps 1–5 (Clarify, lock interfaces & acceptance criteria, wait for user sign-off) → Step 6 (Gemini frontend/copy + Codex backend/tests with disjoint `allowed_paths`/`forbidden_paths` if parallel) → Step 7 (Isolated `codex_review`, max 2 rounds) → Steps 8–9 (Plain-language delivery & human acceptance).
   - **`codex_first` (Maximize Idle Codex Quota — Translate, Confirm, Delegate)**:
     - Antigravity (Gemini 4 Neon) focuses on **translating colloquial user requests into structured Codex briefs, confirming the plan/scope with the user, and final plain-language acceptance**.
     - Once confirmed, delegate **all** simple/medium/complex coding, analysis, refactoring, and testing tasks to Codex (except tasks strictly requiring Antigravity-only tools like Browser/DevTools), passing `task_tier` (`"simple"` / `"medium"` / `"complex"`) so the user's 5-tier orchestration settings apply.
     - **Minimize Antigravity Quota Overhead in `codex_first`**: prefer synchronous `codex_run_task` / `codex_ask` (1 round-trip) for tasks expected <2.5 min; use `codex_start_task` with 60–90s poll intervals only for long tasks.
2. **Child Layer — Model & Reasoning Control (`mode`)**:
   - **`auto` (Orchestrated)**: Follow user's customized `auto_primary_model`, `auto_review_model`, 5-tier `auto_effort_by_tier` (`simple_task`, `medium_task`, `complex_task`, `medium_review`, `complex_review`), `block_high_cost_models`, and `orchestration_note`.
   - **`manual` (Locked)**: Server automatically enforces the user's locked `manual_model` and `manual_reasoning_effort`.

## 2. Model & Quota Guardrails

- **Primary Model Lock**: Always use **`gpt-6.2-sol`** as the primary Codex model. Do **not** switch to `gpt-6.2-astra` unless explicitly approved by the user (`allow_high_cost_model=true`).
- **Difficulty-Driven Reasoning Effort**: Tune `reasoning_effort` (`low` / `medium` / `high` / `xhigh`) strictly according to task complexity and difficulty. When `quota_warning` (>=80% 5h used) appears, keep simple work on Gemini 4 Neon and reserve Codex for high-value steps, while still choosing `reasoning_effort` based on actual task difficulty.
- **Image Branch Switching (Step 3 & Step 7)**: Prefer Antigravity's built-in `image-generator` to save Codex 5h quota, or call `codex_generate_image` when Codex image generation is specifically desired.
- **Mandatory Model Visibility**: Always report the exact Codex `model`, `reasoning_effort`, and `thread_id` (plus `verdict` for reviews) returned by the tool.
- Read and follow the `codex-orchestration` skill before executing medium/complex delegations.
