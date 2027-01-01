"""Declarative MCP tool schemas, resource manifests, and default annotations."""

from __future__ import annotations

import os
from typing import Any

from codex_mcp.agy_tools import TOOLS as AGY_TOOLS
from codex_mcp.prefs import PREFS_UPDATE_SCHEMA, REASONING_EFFORTS
from codex_mcp.profiles import COLLABORATION_PATTERNS, REVIEWER_ROLES, RISK_LEVELS
from codex_mcp.routing import EXECUTION_TRACKS, MAX_WAVE_SUBTASKS
from codex_mcp.server.resources import DASHBOARD_URI, MIME_MCP_APP, SIDEBAR_URI
from codex_mcp.tool_registry import (
    HANDOFF_INTERNAL_TOOLS as HANDOFF_TOOLS,
    TOOL_SPECS,
    public_name_for,
    resolve_public_tool_name,
)

DEFAULT_IMAGE_VARIANTS = 2


RESOURCES: list[dict[str, Any]] = [
    {
        "uri": SIDEBAR_URI,
        "name": "AGY-Codex Status",
        "description": "Minimalist right-pane execution monitor showing live 4-state morphing particle orb, progress, and step checklist.",
        "mimeType": MIME_MCP_APP,
        "_meta": {"ui": {"prefersBorder": False}},
    },
    {
        "uri": DASHBOARD_URI,
        "name": "AGY-Codex Hub",
        "description": "Full global dashboard for local official Codex quota (5h/weekly), token telemetry, 7-day trends, history, and threads.",
        "mimeType": MIME_MCP_APP,
        "_meta": {"ui": {"prefersBorder": False}},
    },
]

_CONTEXT_PACK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": "Pre-verified neutral factual context bundle (zero solution proposals) to eliminate Codex cold-start discovery.",
    "properties": {
        "repo_topology": {"type": "string"},
        "symbol_signatures": {"type": "array", "items": {"type": "string"}, "maxItems": 40},
        "failing_logs": {"type": "string"},
        "existing_contracts": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
        "non_code_sources": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
        "measured_metrics": {"type": "object"},
    },
    "additionalProperties": False,
}

_ENGINE_PROPERTIES = {
    "engine_id": {"type": "string", "pattern": r"^[a-z0-9][a-z0-9_-]{0,47}$"},
    "engine": {"type": "object", "description": "Custom CLI configuration with name, executable and optional id, args, models_args and env_names. Never include credentials."},
    "expected_revision": {"type": "integer", "minimum": 0},
    "create_only": {"type": "boolean", "default": False},
    "refresh": {"type": "boolean", "default": False},
    "models": {"type": "array", "items": {"type": "string"}, "maxItems": 120},
    "default_model": {"type": "string"},
    "model_selection_mode": {"type": "string", "enum": ["auto", "selected"]},
    "selected_models": {"type": "array", "items": {"type": "string"}, "maxItems": 120},
    "cwd": {"type": "string"},
}

_TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    "codex_route": {
        "description": (
            "Deterministic v3 orchestration router (<5ms, never starts codex.exe). Resolves the Domain Profile "
            "(6 built-in + custom profiles), Collaboration Pattern (solo_fast, spec_split_parallel, adversarial_codesign, "
            "producer_critic, wave_dag), Autonomy checkpoints, Quota-Elastic effort budget, and Closed-Loop Playbook hints."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_summary": {"type": "string", "description": "Concise 1-2 line task description for profile matching."},
                "session_key": {"type": "string"},
                "cwd": {"type": "string", "description": "Optional workspace directory for repo-local profiles and project playbook lookup."},
                "profile_hint": {"type": "string", "description": "Optional profile ID or 'auto'."},
                "target_paths": {"type": "array", "items": {"type": "string"}, "maxItems": 64},
                "estimated_files": {"type": "integer", "minimum": 0, "default": 0},
                "estimated_lines": {"type": "integer", "minimum": 0, "default": 0},
                "subtask_count": {"type": "integer", "minimum": 1, "maximum": 32, "default": 1},
                "risk_level": {"type": "string", "enum": list(RISK_LEVELS), "default": "low"},
                "risk_signals": {"type": "array", "items": {"type": "string"}, "maxItems": 24},
                "needs_agy_capabilities": {"type": "array", "items": {"type": "string"}, "maxItems": 16},
                "needs_codex_capabilities": {"type": "array", "items": {"type": "string"}, "maxItems": 16},
                "explicit_pattern": {"type": "string", "enum": list(COLLABORATION_PATTERNS)},
                "explicit_codex_direct": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
        },
    },
    "codex_list_models": {
        "description": (
            "List locally available OpenAI Codex models, supported reasoning efforts, "
            "configured default model/effort, user orchestration preferences, and detected codex.exe path."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_key": {"type": "string"},
                "policy_only": {
                    "type": "boolean",
                    "default": False,
                    "description": "Return preferences and routing policy without starting Codex or fetching live quota or models.",
                },
            },
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
        },
    },
    "codex_ask": {
        "description": (
            "Ask local Codex a read-only question, architectural second opinion, "
            "root-cause diagnosis, or code review. Always returns the exact Codex model "
            "and reasoning effort used, plus thread_id for follow-up turns."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "minLength": 1},
                "mode": {
                    "type": "string",
                    "enum": ["normal", "blind_plan", "cross_exam"],
                    "default": "normal",
                    "description": "Ask mode: normal, server-enforced blind_plan, or concise Red/Blue cross_exam on dispute forks.",
                },
                "blind_plan": {"type": "boolean", "default": False, "description": "Shorthand for mode='blind_plan' (server-enforced blind Plan B without Plan A leakage or thread reuse)."},
                "user_request": {"type": "string", "minLength": 1, "description": "Verbatim user request for blind_plan mode."},
                "context_paths": {"type": "array", "items": {"type": "string"}, "maxItems": 32, "description": "Read-only repo-relative paths/files for Codex to inspect."},
                "constraints": {"type": "array", "items": {"type": "string"}, "maxItems": 20, "description": "Objective external hard constraints (no solution proposals or recommendations)."},
                "context_pack": _CONTEXT_PACK_SCHEMA,
                "profile_id": {"type": "string", "description": "Optional Domain Profile ID for domain-framed planning or cross-examination."},
                "dispute_points": {
                    "type": "array",
                    "maxItems": 6,
                    "description": "1-6 focused fork objects for mode='cross_exam'.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "dimension": {"type": "string"},
                            "option_a": {"type": "string"},
                            "option_b": {"type": "string"},
                            "question": {"type": "string"},
                        },
                        "required": ["dimension", "option_a", "option_b"],
                        "additionalProperties": False,
                    },
                },
                "consensus_summary": {"type": "string", "description": "Brief summary of agreed items so cross_exam focuses strictly on dispute_points."},
                "session_key": {"type": "string"},
                "model": {"type": "string", "description": "Optional Codex model id (e.g. gpt-6.2-sol, gpt-6.2-astra)."},
                "reasoning_effort": {
                    "type": "string",
                    "enum": list(REASONING_EFFORTS),
                    "description": "Optional reasoning effort level.",
                },
                "thread_id": {"type": "string", "description": "Optional existing thread_id for multi-turn follow-up."},
                "cwd": {"type": "string", "description": "Optional working directory for read-only inspection."},
                "allow_high_cost_model": {"type": "boolean", "default": False, "description": "Allow a high-cost model for this call if the user preference guard would block it."},
                "timeout_sec": {"type": "number", "minimum": 10, "maximum": 3600, "default": 600, "description": "Idle timeout in seconds (auto-extends while Codex emits progress events)."},
            },
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
        },
    },
    "codex_run_task": {
        "description": (
            "Delegate a coding task to local Codex sequentially in the given workspace cwd "
            "(defaults to sandbox='workspace-write'). Returns the exact Codex model and "
            "reasoning effort used, thread_id, summary text, changed_files, and diff_stat."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "minLength": 1},
                "cwd": {"type": "string", "minLength": 1, "description": "Target workspace directory path."},
                "session_key": {"type": "string"},
                "model": {"type": "string", "description": "Optional Codex model id."},
                "reasoning_effort": {
                    "type": "string",
                    "enum": list(REASONING_EFFORTS),
                    "description": "Optional reasoning effort level.",
                },
                "sandbox": {
                    "type": "string",
                    "enum": ["workspace-write", "read-only"],
                    "default": "workspace-write",
                },
                "thread_id": {"type": "string", "description": "Optional existing thread_id for rework/follow-up."},
                "execution_track": {"type": "string", "enum": list(EXECUTION_TRACKS)},
                "context_pack": _CONTEXT_PACK_SCHEMA,
                "profile_id": {"type": "string", "description": "Optional Domain Profile ID for telemetry and closed-loop tracking."},
                "wave_id": {"type": "string", "description": "Optional Wave ID when executed as part of a parallel wave."},
                "allowed_paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional repo-relative directory/glob whitelist enabling disjoint parallel writes and scoped git_audit filtering.",
                },
                "forbidden_paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional repo-relative paths/globs that must never be modified (flagged as scope_violations).",
                },
                "task_tier": {
                    "type": "string",
                    "enum": ["simple", "medium", "complex"],
                    "default": "complex",
                    "description": "Legacy task complexity tier. All values use the execute stage preferences.",
                },
                "allow_high_cost_model": {"type": "boolean", "default": False, "description": "Allow a high-cost model for this call if the user preference guard would block it."},
                "timeout_sec": {"type": "number", "minimum": 10, "maximum": 3600, "default": 900, "description": "Idle timeout in seconds (auto-extends while Codex emits progress events)."},
            },
            "required": ["prompt", "cwd"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
        },
    },
    "codex_start_task": {
        "description": (
            "Start a long-running local Codex coding task asynchronously in the background. "
            f"Returns job_id immediately so progress can be polled via {public_name_for('codex_task_status')}."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "minLength": 1},
                "cwd": {"type": "string", "minLength": 1},
                "session_key": {"type": "string"},
                "model": {"type": "string"},
                "reasoning_effort": {
                    "type": "string",
                    "enum": list(REASONING_EFFORTS),
                },
                "sandbox": {
                    "type": "string",
                    "enum": ["workspace-write", "read-only"],
                    "default": "workspace-write",
                },
                "thread_id": {"type": "string"},
                "execution_track": {"type": "string", "enum": list(EXECUTION_TRACKS)},
                "context_pack": _CONTEXT_PACK_SCHEMA,
                "profile_id": {"type": "string"},
                "wave_id": {"type": "string"},
                "allowed_paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional repo-relative directory/glob whitelist enabling disjoint parallel writes and scoped git_audit filtering.",
                },
                "forbidden_paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional repo-relative paths/globs that must never be modified.",
                },
                "task_tier": {
                    "type": "string",
                    "enum": ["simple", "medium", "complex"],
                    "default": "complex",
                    "description": "Legacy task complexity tier. All values use the execute stage preferences.",
                },
                "allow_high_cost_model": {"type": "boolean", "default": False},
                "timeout_sec": {"type": "number", "minimum": 10, "maximum": 7200, "default": 1800, "description": "Idle timeout in seconds (auto-extends while Codex emits progress events)."},
            },
            "required": ["prompt", "cwd"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
        },
    },
    "codex_dispatch_wave": {
        "description": (
            "Dispatch 1-6 contract-locked subtasks as acyclic parallel waves with server-enforced disjoint allowed_paths. "
            f"Returns wave_id immediately for single-call tracking via {public_name_for('codex_wave_status')}."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "cwd": {"type": "string", "minLength": 1},
                "contract_lock": {"type": "string", "minLength": 1, "description": "Frozen interface signatures, schemas, and acceptance assertions shared by all subtasks."},
                "subtasks": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": MAX_WAVE_SUBTASKS,
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string", "minLength": 1},
                            "title": {"type": "string", "minLength": 1},
                            "prompt": {"type": "string", "minLength": 1},
                            "allowed_paths": {"type": "array", "items": {"type": "string"}},
                            "forbidden_paths": {"type": "array", "items": {"type": "string"}},
                            "depends_on": {"type": "array", "items": {"type": "string"}},
                            "sandbox": {"type": "string", "enum": ["workspace-write", "read-only"], "default": "workspace-write"},
                            "model": {"type": "string"},
                            "reasoning_effort": {"type": "string", "enum": list(REASONING_EFFORTS)},
                        },
                        "required": ["id", "title", "prompt"],
                        "additionalProperties": False,
                    },
                },
                "context_pack": _CONTEXT_PACK_SCHEMA,
                "profile_id": {"type": "string"},
                "session_key": {"type": "string"},
                "failure_policy": {"type": "string", "enum": ["best_effort", "fail_fast"], "default": "best_effort"},
                "max_parallel": {"type": "integer", "minimum": 1, "maximum": MAX_WAVE_SUBTASKS, "default": 3},
                "allow_high_cost_model": {"type": "boolean", "default": False},
                "timeout_sec": {"type": "number", "minimum": 10, "maximum": 7200, "default": 1800},
            },
            "required": ["cwd", "contract_lock", "subtasks"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
        },
    },
    "codex_wave_status": {
        "description": "Check aggregated status, per-subtask git audits, wait for completion, or cancel an active Wave DAG.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "wave_id": {"type": "string", "minLength": 1},
                "wait_sec": {"type": "number", "minimum": 0, "maximum": 140, "default": 0},
                "cancel": {"type": "boolean", "default": False},
            },
            "required": ["wave_id"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
        },
    },
    "codex_review": {
        "description": (
            "Run an isolated read-only evidence-backed review in a brand-new thread against acceptance criteria and domain rubrics. "
            "Supports both 'code_diff' (smart priority-budgeted git diff) and 'artifact_rubric' (non-git papers/RFCs/reports/data). "
            "Returns structured verdict (pass/fail), blockers, suggestions, blocker_categories, and missing_evidence. Max 2 rounds."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "cwd": {"type": "string", "minLength": 1, "description": "Target workspace directory path."},
                "acceptance_criteria": {"type": "string", "minLength": 1, "description": "Explicit checklist of acceptance criteria to verify."},
                "session_key": {"type": "string"},
                "review_mode": {"type": "string", "enum": ["code_diff", "artifact_rubric"], "default": "code_diff"},
                "profile_id": {"type": "string", "description": "Domain Profile ID supplying blocker rubrics and default reviewer role."},
                "reviewer_role": {"type": "string", "enum": list(REVIEWER_ROLES)},
                "evidence": {
                    "type": "object",
                    "description": "Execution/verification evidence packet (tests_run, test_output, typecheck, repro_log, metrics_summary, threat_checks, sources_or_citations).",
                },
                "artifact_paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Relative file paths inside cwd to review in artifact_rubric mode.",
                },
                "artifact_text": {
                    "type": "string",
                    "description": "Optional inline text/markdown artifact to review in artifact_rubric mode.",
                },
                "producer_model": {
                    "type": "string",
                    "description": "Model that produced the artifact/code (e.g. 'antigravity' vs 'codex') to track cross-model verification.",
                },
                "paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional repo-relative paths/globs to narrow review scope (omit to review all workspace changes).",
                },
                "base_ref": {"type": "string", "description": "Optional git base ref for diff (e.g. HEAD~1 or main)."},
                "model": {"type": "string", "description": "Optional Codex model id. Defaults to the user's review model or primary model."},
                "reasoning_effort": {
                    "type": "string",
                    "enum": list(REASONING_EFFORTS),
                    "description": "Reasoning effort tuned to task difficulty (e.g. low/medium for medium tasks, medium/high for complex tasks).",
                },
                "review_round": {"type": "integer", "minimum": 1, "maximum": 2, "default": 1, "description": "Review round number (1 or 2; max 2 rounds)."},
                "allow_high_cost_model": {"type": "boolean", "default": False},
                "timeout_sec": {"type": "number", "minimum": 10, "maximum": 3600, "default": 600},
            },
            "required": ["cwd", "acceptance_criteria"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
        },
    },
    "codex_generate_image": {
        "description": (
            "Optional Codex image generation wrapper for workflow Step 3 (reference image) or Step 7 (illustration). "
            "Writes generated variants into <cwd>/<output_dir> and reports created files or fallback hint to Antigravity image-generator."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "minLength": 1, "description": "Visual requirements for the image."},
                "cwd": {"type": "string", "minLength": 1, "description": "Target workspace directory path."},
                "output_dir": {"type": "string", "default": "images", "description": "Relative output directory inside cwd."},
                "session_key": {"type": "string"},
                "variants": {"type": "integer", "minimum": 1, "maximum": 4, "default": DEFAULT_IMAGE_VARIANTS},
                "purpose": {"type": "string", "enum": ["reference", "illustration"], "default": "illustration"},
                "model": {"type": "string"},
                "reasoning_effort": {
                    "type": "string",
                    "enum": list(REASONING_EFFORTS),
                },
                "allow_high_cost_model": {"type": "boolean", "default": False},
                "timeout_sec": {"type": "number", "minimum": 10, "maximum": 3600, "default": 600},
            },
            "required": ["prompt", "cwd"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
        },
    },
    "codex_task_status": {
        "description": "Check a Codex job or optionally wait for its final result.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "minLength": 1},
                "wait_sec": {"type": "number", "minimum": 0, "maximum": 140, "default": 0},
            },
            "required": ["job_id"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
        },
    },
    "codex_cancel_task": {
        "description": "Cancel a running async Codex background job.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "minLength": 1},
            },
            "required": ["job_id"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": True,
        },
    },
    "codex_manage_threads": {
        "description": "List tracked Codex threads, prune idle threads from archived or deleted conversations, close a tracked thread, or reset the persistent app-server process.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "close", "reset", "prune_archived"]},
                "thread_id": {"type": "string"},
                "session_key": {"type": "string"},
                "account_id": {"type": "string"},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
        },
    },
    "codex_open_monitor": {
        "description": "Open the full global AGY-Codex Hub dashboard showing 5h/weekly quota, model usage, tokens, 7-day trends, and call history.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 60},
            },
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
        },
        "_meta": {
            "ui": {"resourceUri": DASHBOARD_URI},
            "com.google.antigravity/ui": {
                "entrypoints": [
                    {"type": "global", "title": "AGY-Codex Hub"},
                ]
            },
        },
    },
    "codex_open_status": {
        "description": "Open the minimalist right-pane Codex execution status monitor showing only live task progress and steps. Pass enable_codex=true with session_key to opt this conversation into Codex execution and follow its records.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_key": {"type": "string"},
                "adopt_session_key": {"type": "string"},
                "enable_codex": {"type": "boolean"},
            },
            "dependentRequired": {
                "adopt_session_key": ["session_key"],
                "enable_codex": ["session_key"],
            },
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
        },
        "_meta": {
            "ui": {"resourceUri": SIDEBAR_URI},
            "com.google.antigravity/ui": {
                "entrypoints": [
                    {"type": "aux_pane", "title": "AGY-Codex Status"},
                ]
            },
        },
    },
    "codex_get_telemetry": {
        "description": "App-only tool: fetch current Codex active calls, summary stats, and call history.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 60},
                "session_key": {"type": "string"},
                "session_only": {"type": "boolean", "default": False},
                "auto_resolve_session": {"type": "boolean", "default": False},
                "select_session": {"type": "boolean", "default": False},
                "revision": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
        },
    },
    "codex_clear_telemetry": {
        "description": "App-only tool: clear persisted Codex call telemetry history.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": True,
        },
    },
    "codex_app_health": {
        "description": "App-only tool: inspect official local Codex protocol health, auth mode, binary path, and UI bundle status (or read chunked UI script for live hot-reload).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ui_bundle": {"type": "string", "enum": ["sidebar", "dashboard"]},
                "chunk_index": {"type": "integer", "minimum": 0, "maximum": 64},
            },
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
        },
    },
    "codex_app_quota": {
        "description": "App-only tool: fetch official 5-hour and weekly Codex subscription rate limits via account/rateLimits/read.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "force": {"type": "boolean", "default": False},
                "session_key": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
        },
    },
    "codex_use_reset_credit": {
        "description": (
            "Use an official Codex reset credit if the user's automatic-use policy allows it. "
            "Set dry_run to check eligibility without spending a credit."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string"},
                "expected_account_id": {"type": "string"},
                "expected_account_fingerprint": {"type": "string"},
                "dry_run": {"type": "boolean", "default": False},
                "reason": {"type": "string"},
                "session_key": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "annotations": {"destructiveHint": True, "idempotentHint": False},
    },
    "codex_app_consume_reset_credit": {
        "description": "Redeem an official Codex reset credit on the user's request.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string"},
                "credit_id": {"type": "string"},
                "idempotency_key": {"type": "string"},
                "expected_account_id": {"type": "string"},
                "expected_account_fingerprint": {"type": "string"},
                "session_key": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "annotations": {"destructiveHint": True},
    },
    "codex_app_get_prefs": {
        "description": "Read the user's Codex model, orchestration and reset-credit preferences.",
        "inputSchema": {
            "type": "object",
            "properties": {"session_key": {"type": "string"}},
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True},
    },
    "codex_app_set_prefs": {
        "description": "Update the user's Codex model, orchestration and reset-credit preferences.",
        "inputSchema": {
            **PREFS_UPDATE_SCHEMA,
            "properties": {
                **PREFS_UPDATE_SCHEMA["properties"],
                "codex_account_id": {"type": ["string", "null"]},
                "session_key": {"type": "string"},
                "reset_session_override": {"type": "boolean"},
            },
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
    "codex_app_check_update": {
        "description": "Check whether the agy-codex-hub git repository has newer commits upstream.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "fetch": {"type": "boolean"},
                "force": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True},
    },
    "codex_app_apply_update": {
        "description": "Safely fast-forward update agy-codex-hub when the local git worktree is clean.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"destructiveHint": False, "idempotentHint": True},
    },
    "codex_app_tibo_status": {
        "description": "App-only tool: check Tibo (@thsottiaux) X posts for Codex rate-limit reset announcements.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "force": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    "codex_app_tibo_dismiss": {
        "description": "App-only tool: dismiss a specific Tibo (@thsottiaux) reset announcement alert.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "post_id": {"type": "string"},
            },
            "required": ["post_id"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
    "codex_app_adopt_session": {
        "description": "App-only tool: migrate a temporary conv-* sidebar session override onto a permanent conversation key.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_key": {"type": "string"},
                "adopt_session_key": {"type": "string"},
            },
            "required": ["session_key", "adopt_session_key"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
    "codex_app_accounts_status": {
        "description": "App-only tool: inspect multi-account Codex rotation pool status and per-account 5h reset timers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_key": {"type": "string"},
                "refresh_account_id": {"type": "string"},
                "refresh_all": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    "codex_app_accounts_import": {
        "description": "App-only tool: add a Codex account via browser OAuth (`codex login`), or import from CODEX_HOME, auth.json, or current login.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "label": {"type": "string"},
                "auth_json_path": {"type": "string"},
                "codex_home": {"type": "string"},
                "capture_current": {"type": "boolean", "default": False},
                "browser_login": {"type": "boolean", "default": False},
                "cancel_login": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
    "codex_app_accounts_switch": {
        "description": "App-only tool: switch the active Codex account profile or rotate to next healthy account (pass account_id='__next__').",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string"},
                "force": {"type": "boolean", "default": False},
            },
            "required": ["account_id"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
    "codex_app_accounts_remove": {
        "description": "App-only tool: remove, enable/disable, toggle smart-switch queue membership, or update priority of a Codex account profile in the rotation pool.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string"},
                "enabled": {"type": "boolean"},
                "auto_switch_enabled": {"type": "boolean"},
                "priority": {"type": "integer", "minimum": 1, "maximum": 99},
            },
            "required": ["account_id"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": True},
    },
    "codex_app_global_rules": {
        "description": "App-only tool to inspect, apply, adopt a manual section, or remove global Anti-Defensive Coding rules in AGENTS.md.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["status", "apply", "adopt_manual", "remove"], "default": "status"},
                "scope": {"type": "string", "enum": ["all", "active"], "default": "all"},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "idempotentHint": True, "destructiveHint": True},
    },
    "codex_app_pi_agent": {
        "description": "App-only tool to inspect and manage execution engines, install or remove managed Codex CLI and Pi Agent runtimes, and sync Codex OAuth to Pi Agent. Codex CLI setup requires no account.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["status", "setup", "sync_auth", "remove_managed",
                    "setup_codex", "remove_managed_codex",
                    "engine_list", "engine_probe", "engine_save", "engine_delete", "engine_test",
                    "engine_select", "engine_reset", "engine_models", "engine_import", "engine_export"], "default": "status"},
                **_ENGINE_PROPERTIES,
                "run_smoke_prompt": {"type": "boolean", "default": False},
                "test_model": {"type": "string"},
                "bundle": {"type": "object"},
                "conflict_policy": {"type": "string", "enum": ["skip", "overwrite"], "default": "skip"},
                "dry_run": {"type": "boolean", "default": False},
                "force_probe": {"type": "boolean", "default": False},
                "force_reinstall": {"type": "boolean", "default": False},
                "switch_to_pi": {"type": "boolean", "default": False},
                "session_key": {"type": ["string", "null"]},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "idempotentHint": True, "destructiveHint": True},
    },
    "codex_app_warmup": {
        "description": "App-only tool: inspect, configure (multi-slot times, accounts, enable/disable + OS task sync), or manually trigger minimal-token daily Codex warmup.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["status", "configure", "run_now"]},
                "enabled": {"type": "boolean"},
                "times": {
                    "type": "array",
                    "maxItems": 6,
                    "items": {"type": "string"},
                },
                "account_scope": {"type": "string", "enum": ["all", "selected", "active_only"]},
                "relay_enabled": {"type": "boolean", "default": True},
                "relay_threshold_percent": {"type": "integer", "minimum": 15, "maximum": 85, "default": 50},
                "account_ids": {
                    "type": "array",
                    "maxItems": 32,
                    "items": {"type": "string"},
                },
                "slot": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
    "codex_app_quota_decisions": {
        "description": "App-only tool: list persisted pending/waiting/recovered quota-interrupt decisions and live availability for the sidebar offline decision card.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_key": {"type": "string"},
                "include_resolved": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True},
    },
    "codex_app_resolve_quota_decision": {
        "description": "App-only tool: atomically commit a user's quota-interrupt choice (wait_for_reset, handback_local, manual_resume, offload_to_codex, switch_secondary_pool, cancel_task, or dismiss) from the sidebar.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "decision_id": {"type": "string", "minLength": 1},
                "action": {
                    "type": "string",
                    "enum": [
                        "wait_for_reset", "handback_local", "manual_resume", "offload_to_codex",
                        "switch_secondary_pool", "cancel_task", "dismiss",
                    ],
                },
                "expected_revision": {"type": "integer", "minimum": 1},
                "session_key": {"type": "string"},
            },
            "required": ["decision_id", "action"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "idempotentHint": True, "destructiveHint": False},
    },
    "codex_resolve_quota_decision": {
        "description": "Atomically commit the user's quota-interrupt choice from chat so the server and AGY-Codex Status sidebar share a single source of truth (each interrupt applies once).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "decision_id": {"type": "string", "minLength": 1},
                "action": {
                    "type": "string",
                    "enum": [
                        "wait_for_reset", "handback_local", "manual_resume", "offload_to_codex",
                        "switch_secondary_pool", "cancel_task", "dismiss",
                    ],
                },
                "expected_revision": {"type": "integer", "minimum": 1},
                "session_key": {"type": "string"},
            },
            "required": ["decision_id", "action"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "idempotentHint": True, "destructiveHint": False},
    },
    "codex_build_decision_card": {
        "description": (
            "Fold dual-model consensus and synthesize a high-leverage Decision Diff Card + ask_question payload "
            "(pure local deterministic formatter, <5ms, zero Codex quota)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "goal": {"type": "string", "minLength": 1},
                "profile_id": {"type": "string", "default": "general_auto"},
                "session_key": {"type": "string"},
                "consensus_points": {"type": "array", "items": {"type": "string"}, "maxItems": 12},
                "forks": {
                    "type": "array",
                    "maxItems": 8,
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "dimension": {"type": "string"},
                            "option_a": {"type": "string"},
                            "option_b": {"type": "string"},
                            "hybrid_proposal": {"type": "string"},
                            "trade_offs": {"type": "string"},
                            "recommendation": {"type": "string", "enum": ["option_a", "option_b", "hybrid"]},
                            "reversible": {"type": "boolean"},
                            "strongest_counterargument": {"type": "string"},
                            "failure_mode_if_wrong": {"type": "string"},
                        },
                        "required": ["dimension", "option_a", "option_b"],
                        "additionalProperties": False,
                    },
                },
                "ambiguity_questions": {"type": "array", "maxItems": 4},
                "cross_exam_result": {"type": "object"},
            },
            "required": ["goal"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    "codex_agents": {
        "description": (
            "List execution agents, discover models on an enabled agent, save a custom CLI agent, set its model "
            "catalog, or change global sidebar visibility. In selected mode only selected_models are recognized. "
            "Codex and Pi always follow the live account pool. Used by /codex-agent."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "default": "list", "enum": [
                    "list", "discover_models", "save_agent", "set_models", "set_sidebar_visibility",
                ]},
                **_ENGINE_PROPERTIES,
                "sidebar_engine_visibility": PREFS_UPDATE_SCHEMA["properties"]["sidebar_engine_visibility"],
                "session_key": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
    "codex_profiles": {
        "description": (
            "Manage built-in and custom Domain Profiles (two-stage Neon + Astra workflows, model presets, "
            "capability splits, and blocker rubrics). Supports list, get, save, delete, and activate "
            "(for global or per-session scope). Used by both the /codex-profile skill and the AGY-Codex UI."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "get", "save", "delete", "activate"],
                    "default": "list",
                },
                "cwd": {"type": "string"},
                "profile": {"type": "object", "description": "Full Domain Profile object for action='save'."},
                "profile_id": {"type": "string", "description": "Profile ID slug (or 'auto' for activate)."},
                "query": {"type": "string", "description": "Fuzzy ID or display name lookup for get/activate/delete."},
                "scope": {"type": "string", "enum": ["session", "global"], "description": "Override scope for activate."},
                "enable_codex": {"type": "boolean", "default": False, "description": "When activating for a session, also enable Codex for that session."},
                "session_key": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
    "codex_app_launch_skill": {
        "description": (
            "App-only tool: launch a new Antigravity conversation pre-filled with /codex-profile or /codex-agent "
            "(and optional name/template/reference text) via local ConversationService, returning fallback prompt text if offline."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "source_text": {"type": "string"},
                "template_mode": {
                    "type": "string",
                    "enum": ["template_edit", "distill_custom"],
                    "description": "Optional creation style: template_edit (adapt a built-in two-stage profile) or distill_custom (extract from methodology/notes).",
                },
                "base_profile_id": {
                    "type": "string",
                    "description": "Optional reference profile ID when template_mode is 'template_edit'.",
                },
                "skill_command": {"type": "string", "default": "/codex-profile"},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
    "codex_app_playbook": {
        "description": "App-only tool: inspect closed-loop quality telemetry and read/update per-project Playbook conventions.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["overview", "update"], "default": "overview"},
                "cwd": {"type": "string"},
                "profile_id": {"type": "string"},
                "preferred_profile": {"type": ["string", "null"]},
                "conventions": {"type": "array", "items": {"type": "string"}, "maxItems": 16},
                "known_pitfalls": {"type": "array", "items": {"type": "string"}, "maxItems": 16},
                "effort_floor_by_profile": {"type": "object"},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
}
_TOOL_SCHEMAS["codex_app_models"] = _TOOL_SCHEMAS["codex_list_models"]
_TOOL_SCHEMAS["codex_app_threads"] = _TOOL_SCHEMAS["codex_manage_threads"]


def _build_tools() -> list[dict[str, Any]]:
    app_only = {spec.internal_id for spec in TOOL_SPECS if spec.app_only}
    tools = []
    for internal_id, schema in _TOOL_SCHEMAS.items():
        tool = {"name": public_name_for(internal_id), **schema}
        if internal_id in app_only:
            tool["_meta"] = {"ui": {"visibility": ["app"]}}
        tools.append(tool)
    tools.extend(AGY_TOOLS)
    return tools


TOOLS = _build_tools()


def _default_open_world_hint() -> bool:
    return os.environ.get("CODEX_OPEN_WORLD_HINT", "").strip().lower() in {"1", "true", "yes", "on"}


def _apply_default_tool_annotations(tools: list[dict[str, Any]]) -> None:
    execution_tools = HANDOFF_TOOLS | {"codex_start_task"}
    open_world = _default_open_world_hint()
    for tool in tools:
        tool["annotations"] = {
            **tool.get("annotations", {}),
            "openWorldHint": open_world and resolve_public_tool_name(tool["name"]) in execution_tools,
        }


_apply_default_tool_annotations(TOOLS)
