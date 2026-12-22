"""Zero-dependency Python stdio MCP server bridging Antigravity to local Codex."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
from typing import Any, Callable

from codex_mcp import CodexAppServerClient, __version__
from codex_mcp.agy_bridge import AgyBridge, RestartRelease
from codex_mcp.agy_sessions import detect_latest_viewed_conversation, resolve_session_titles
from codex_mcp.agy_tools import TOOLS as AGY_TOOLS, call_tool as call_agy_tool
from codex_mcp.client import DEFAULT_IMAGE_VARIANTS
from codex_mcp.prefs import PREFS_UPDATE_SCHEMA, REASONING_EFFORTS, validate_session_key
from codex_mcp.profiles import COLLABORATION_PATTERNS, REVIEWER_ROLES, RISK_LEVELS
from codex_mcp.routing import EXECUTION_TRACKS, MAX_WAVE_SUBTASKS, get_routing_policy
from codex_mcp.tool_registry import (
    AGY_INTERNAL_TOOLS,
    FAST_INTERNAL_TOOLS as FAST_TOOLS,
    HANDOFF_INTERNAL_TOOLS as HANDOFF_TOOLS,
    INTERNAL_TO_PUBLIC,
    TOOL_SPECS,
    LegacyToolNameError,
    public_name_for,
    require_public_tool_name,
    resolve_public_tool_name,
)
from codex_mcp.updater import apply_update, check_for_updates


SERVER_INFO = {"name": "agy-codex-hub", "version": __version__}
REPO_ROOT = Path(__file__).resolve().parent

CARD_URI = "ui://codex/card.html"
SIDEBAR_URI = "ui://codex/sidebar.html"
DASHBOARD_URI = "ui://codex/dashboard.html"
MIME_MCP_APP = "text/html;profile=mcp-app"
UI_DIST_DIR = Path(__file__).resolve().parent / "ui" / "dist"
MAX_STRUCTURED_BYTES = 512 * 1024
AGY_QUOTA_ALERT_TOOLS = HANDOFF_TOOLS | {"codex_start_task", "codex_dispatch_wave"}
_AGY_PROVIDER_LOCK = threading.Lock()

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
                "credit_id": {"type": "string"},
                "idempotency_key": {"type": "string"},
                "expected_account_id": {"type": "string"},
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
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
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
        "description": "App-only tool: remove, enable/disable, or update priority of a Codex account profile in the rotation pool.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string"},
                "enabled": {"type": "boolean"},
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
        "description": "App-only tool to inspect, one-click install/configure, sync Codex OAuth auth, or uninstall managed Pi Agent runtime.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["status", "setup", "sync_auth", "remove_managed"], "default": "status"},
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
                "account_scope": {"type": "string", "enum": ["all", "selected"]},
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
        "description": "App-only tool: atomically commit a user's quota-interrupt choice (wait_for_reset, handback_local, offload_to_codex, switch_secondary_pool, cancel_task, or dismiss) from the sidebar.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "decision_id": {"type": "string", "minLength": 1},
                "action": {
                    "type": "string",
                    "enum": [
                        "wait_for_reset", "handback_local", "offload_to_codex",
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
                        "wait_for_reset", "handback_local", "offload_to_codex",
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
            "App-only tool: launch a new Antigravity conversation pre-filled with the /codex-profile skill command "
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


_STDOUT_LOCK = threading.Lock()


def _write_stdout(message: dict[str, Any]) -> None:
    payload = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")
    with _STDOUT_LOCK:
        output = sys.stdout.buffer
        remaining = memoryview(payload)
        while remaining:
            written = output.write(remaining)
            if not written:
                raise BrokenPipeError("MCP stdout write made no progress.")
            remaining = remaining[written:]
        output.flush()


def _bound_structured_content(data: dict[str, Any]) -> dict[str, Any]:
    def size(value: Any) -> int:
        return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))

    progress_caps = {"steps": 40, "plan": 24}
    if size(data) <= MAX_STRUCTURED_BYTES:
        for key, cap in progress_caps.items():
            items = data.get(key)
            if isinstance(items, list) and len(items) > cap:
                data = {**data, key: items[-cap:] if key == "steps" else items[:cap]}
        return data

    controls = {
        "job_id", "status", "tool", "result", "quota_disposition", "agy_quota_disposition",
        "decision", "decision_id", "revision", "state", "resumed_job_id", "action_required",
    }
    marker = "structured_content_truncated"
    suffix = "\n...[truncated for UI]"
    nested_list_caps = {"changed_files": 40, **progress_caps}

    def trim(value: Any, limit: int, key: str = "") -> Any:
        if isinstance(value, dict):
            return {k: trim(v, limit, k) for k, v in value.items()}
        if isinstance(value, list):
            cap_items = nested_list_caps.get(key)
            sliced = value
            if cap_items is not None and len(value) > cap_items:
                sliced = value[-cap_items:] if key == "steps" else value[:cap_items]
            return [trim(item, limit) for item in sliced]
        if isinstance(value, str):
            if not limit and key in controls:
                return value
            cap = min(limit, 2000) if key == "diff_stat" else limit
            if len(value) > cap:
                return value[:cap - len(suffix)] + suffix if cap else ""
        return value

    bounded = trim(data, 4000)
    bounded[marker] = True
    excess = size(bounded) - MAX_STRUCTURED_BYTES
    if excess <= 0:
        return bounded

    # A list always outweighs its descendants. If it cannot absorb the
    # excess, none of its items will remain for the next pass.
    lists: list[tuple[int, list[Any], bool]] = []

    def collect_lists(value: Any, key: str = "") -> None:
        if isinstance(value, list) and value:
            lists.append((size(value), value, key == "steps"))
        elif isinstance(value, dict):
            for name, child in value.items():
                collect_lists(child, name)

    collect_lists(bounded)
    for cost, items, keep_tail in sorted(lists, key=lambda pair: pair[0], reverse=True):
        budget = cost - excess
        if budget < 2:  # Even [] needs two bytes.
            items.clear()
            excess -= cost - 2
            continue
        # History is newest first, steps are newest last.
        lo, hi = 0, len(items)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if size(items[-mid:] if keep_tail else items[:mid]) <= budget:
                lo = mid
            else:
                hi = mid - 1
        if keep_tail:
            del items[:len(items) - lo]
        else:
            del items[lo:]
        return bounded

    for limit in (512, 0):
        bounded = trim(bounded, limit)
        if size(bounded) <= MAX_STRUCTURED_BYTES:
            return bounded

    # Keys and fixed-size metadata alone can overflow. Collapse payload
    # objects first, keeping control fields even inside a polled result.
    def compact(record: dict[str, Any], *, controls_only: bool) -> dict[str, Any]:
        out = {}
        for key, value in record.items():
            if controls_only and key not in controls:
                continue
            if isinstance(value, dict):
                value = compact(value, controls_only=controls_only) if key in controls else {}
            out[key] = value
        return out

    bounded = compact(bounded, controls_only=False)
    if size(bounded) <= MAX_STRUCTURED_BYTES:
        return bounded
    core = compact(bounded, controls_only=True)
    core[marker] = True
    if size(core) > MAX_STRUCTURED_BYTES:
        # Pathological nesting of control objects can itself exceed the cap.
        for key in sorted(core, key=lambda key: size(core[key]), reverse=True):
            if isinstance(core[key], dict):
                core[key] = {}
                if size(core) <= MAX_STRUCTURED_BYTES:
                    break
    return core


def _quota_choice_directive(disposition: dict[str, Any]) -> str:
    action = disposition.get("action_required")
    if action == "handback_local":
        wrapup = disposition.get("wrapup")
        if not isinstance(wrapup, dict):
            return ""
        owner = wrapup.get("owner") or "antigravity"
        summary = " ".join(str(wrapup.get("summary") or "").split())
        summary_note = f" Wrap-up summary ({owner}): {summary}" if summary else ""
        return (
            f"\nTask handed back to Antigravity.{summary_note} "
            "First inspect git status/diff and confirm wrap-up of Codex's completed work before continuing remaining tasks locally."
        )
    if action == "wait_for_reset":
        wait_sec = disposition.get("resume_wait_sec")
        resets_iso = disposition.get("resets_at_iso") or "unknown"
        return (
            f"\nAuto-wait policy active (resets_at={resets_iso}, resume_wait_sec={wait_sec}, includes +60s quota refresh buffer). "
            f"Call schedule(DurationSeconds={wait_sec}, Prompt=<self-contained resume brief>) and end your turn with no further tool calls "
            "so Reactive Wakeup automatically continues the task after quota resets without requiring the user to reply."
        )
    if action != "ask_user_choice":
        return ""
    source = str(disposition.get("source") or "codex").upper()
    choices = json.dumps(disposition["available_choices"], ensure_ascii=False, separators=(",", ":"))
    return f"\nCall ask_question (source={source}) with the listed available_choices {choices} instead of silently falling back or retrying."


def _format_quota_disposition(disposition: dict[str, Any]) -> str:
    header = (
        f"[Quota Disposition | Source: {disposition.get('source', 'codex')} | "
        f"Action: {disposition.get('action_required')} | Policy: {disposition.get('policy')}]"
    )
    payload = json.dumps(disposition, ensure_ascii=False, separators=(",", ":"))
    return f"{header}\n{payload}{_quota_choice_directive(disposition)}"


def _cached_agy_quota_provider(
    bridge: AgyBridge, *, ttl_sec: float = 15.0,
) -> Callable[[], dict[str, Any] | None]:
    lock = threading.Lock()
    cached: dict[str, Any] | None = None
    expires_at = 0.0
    refreshing = False

    def refresh() -> None:
        nonlocal cached, expires_at, refreshing
        updated = False
        advice = None
        try:
            result, _ = call_agy_tool(public_name_for("codex_app_agy_overview"), {}, busy=False, bridge=bridge)
            overview = result["structuredContent"]
            if overview.get("viewerAvailable") is True and isinstance(overview.get("offloadAdvice"), dict):
                advice = overview["offloadAdvice"]
                updated = True
        except Exception:
            pass
        finally:
            with lock:
                if updated:
                    cached = advice
                expires_at = time.monotonic() + ttl_sec
                refreshing = False

    def read() -> dict[str, Any] | None:
        nonlocal cached, expires_at, refreshing
        with lock:
            if time.monotonic() < expires_at:
                return dict(cached) if cached is not None else None
            # Expired availability cannot authorize handback while refresh is pending or fails.
            if cached is not None and cached.get("status") != "exhausted_no_standby":
                cached = {"status": "unknown"}
            snapshot = dict(cached) if cached is not None else None
            if not refreshing:
                refreshing = True
                try:
                    threading.Thread(target=refresh, name="agy-quota-cache", daemon=True).start()
                except RuntimeError:
                    expires_at = time.monotonic() + ttl_sec
                    refreshing = False
            return snapshot

    return read


def _quota_window_label(window_minutes: Any, fallback: str) -> str:
    if type(window_minutes) is int and window_minutes > 0:
        if window_minutes == 10080:
            return "Weekly"
        if window_minutes >= 1440 and window_minutes % 1440 == 0:
            return f"{window_minutes // 1440}d"
        if window_minutes >= 60 and window_minutes % 60 == 0:
            return f"{window_minutes // 60}h"
        return f"{window_minutes}m"
    return fallback


def _format_tool_output(tool_name: str, data: dict[str, Any]) -> str:
    quota = data.get("quota_disposition")
    agy_quota = data.get("agy_quota_disposition")
    if tool_name == "codex_task_status":
        job_tool = data.get("tool") or "unknown"
        header = (
            f"[Codex Job | Tool: {INTERNAL_TO_PUBLIC.get(job_tool, job_tool)} | Job: {data['job_id']} | "
            f"Status: {data['status']} | Progress: {data.get('progress_note') or 'pending'}]"
        )
        if quota:
            header = header[:-1] + f" | QuotaAction: {quota['action_required']} | Policy: {quota['policy']}]"
        if agy_quota:
            header = header[:-1] + f" | AGY Quota Alert: {agy_quota['status']} (action={agy_quota['action_required']})]"
    elif data.get("handed_off") and tool_name in HANDOFF_TOOLS:
        header = (
            f"[Codex Handoff | Tool: {public_name_for(tool_name)} | Job: {data['job_id']} | Status: running | "
            f"Model: {data.get('model') or 'pending'} | Thread: {data.get('thread_id') or 'pending'}]"
        )
    elif tool_name in {"codex_list_models", "codex_app_models"}:
        header = (
            f"[Codex Default Model: {data.get('configured_default_model') or 'unknown'} | "
            f"Default Reasoning: {data.get('configured_default_reasoning_effort') or 'unknown'} | "
            f"Binary: {data.get('codex_exe')}]"
        )
        if agy_quota:
            header = header[:-1] + f" | AGY Quota: {agy_quota['status']} (action={agy_quota['action_required']})]"
    elif tool_name in {"codex_manage_threads", "codex_app_threads"}:
        header = f"[Codex Threads Action: {data.get('action')}]"
    elif tool_name == "codex_open_status":
        stats = data.get("stats") or {}
        active = data.get("active_calls") or []
        prefs = data.get("prefs") or {}
        session_key = data.get("session_key") or "unbound"
        enabled = prefs.get("codex_enabled")
        enabled_str = str(enabled).lower() if isinstance(enabled, bool) else "unknown"
        mode = prefs.get("effective_mode") or prefs.get("mode") or "unknown"
        guard = (data.get("quota") or {}).get("quota_guard") or {}
        guard_suffix = ""
        if guard.get("paused"):
            guard_suffix = f" | QuotaGuard: PAUSED(5h<={guard.get('threshold_percent', 5)}%, resets_at={guard.get('resets_at_iso') or guard.get('resets_at')})"
        if agy_quota:
            guard_suffix += (
                f" | AGYQuota: {agy_quota['status']}(action={agy_quota['action_required']}, "
                f"resets_at={agy_quota['resets_at_iso'] or 'unknown'})"
            )
        header = (
            f"[AGY-Codex Status | Session: {session_key} | Enabled: {enabled_str} | Mode: {mode} | "
            f"Active: {len(active)} | Today: {stats.get('today_calls', 0)} | "
            f"Total: {stats.get('total_calls', 0)} | Tokens: {stats.get('total_tokens', 0)}{guard_suffix}]"
        )
        dispositions = (guard.get("disposition"), agy_quota)
        return "\n".join([header, *(_format_quota_disposition(item) for item in dispositions if item)])
    elif tool_name == "codex_open_monitor":
        stats = data.get("stats") or {}
        active = data.get("active_calls") or []
        return (
            f"[AGY-Codex Hub | Active: {len(active)} | "
            f"Today: {stats.get('today_calls', 0)} | Total: {stats.get('total_calls', 0)} | "
            f"Tokens: {stats.get('total_tokens', 0)}]"
        )
    elif tool_name == "codex_get_telemetry":
        if data.get("unchanged"):
            return f"[AGY-Codex Hub | Unchanged | rev={data.get('revision') or ''}]"
        stats = data.get("stats") or {}
        active = data.get("active_calls") or []
        header = (
            f"[AGY-Codex Hub | Active: {len(active)} | "
            f"Today: {stats.get('today_calls', 0)} | Total: {stats.get('total_calls', 0)} | "
            f"Tokens: {stats.get('total_tokens', 0)}]"
        )
    elif tool_name == "codex_clear_telemetry":
        header = "[Codex Telemetry Cleared]"
    elif tool_name == "codex_app_health":
        if data.get("ui_bundle"):
            return (
                f"[Codex UI Bundle: {data.get('ui_bundle')} | "
                f"hash={data.get('build_hash') or ''} | "
                f"chunk {data.get('chunk_index', 0) + 1}/{data.get('total_chunks', 1)}]"
            )
        status = "OK" if data.get("ok") else "DEGRADED"
        header = f"[Codex Health: {status} | Protocol: {data.get('protocol') or 'official'} | Auth: {data.get('auth_mode') or 'unknown'}]"
    elif tool_name == "codex_app_quota":
        parts: list[str] = []
        primary = data.get("primary")
        secondary = data.get("secondary")
        if isinstance(primary, dict) and primary.get("remaining_percent") is not None:
            p_lbl = _quota_window_label(primary.get("window_minutes"), "5h")
            parts.append(f"{p_lbl} Remaining: {primary.get('remaining_percent')}%")
        if isinstance(secondary, dict) and secondary.get("remaining_percent") is not None:
            s_lbl = _quota_window_label(secondary.get("window_minutes"), "Weekly")
            parts.append(f"{s_lbl} Remaining: {secondary.get('remaining_percent')}%")
        header = f"[Codex Quota | {' | '.join(parts)}]" if parts else "[Codex Quota | Unavailable]"
    elif tool_name in {"codex_use_reset_credit", "codex_app_consume_reset_credit"}:
        status = data.get("outcome") or ("eligible" if data.get("eligible") else "ineligible")
        header = f"[Codex Reset Credit: {status}]"
    elif tool_name in {"codex_app_tibo_status", "codex_app_tibo_dismiss"}:
        alert = "ALERT" if data.get("has_alert") else "CLEAR"
        header = f"[Tibo Reset Monitor: {alert} | Handle: @{data.get('handle') or 'thsottiaux'}]"
    elif tool_name in {"codex_app_accounts_status", "codex_app_accounts_import", "codex_app_accounts_switch", "codex_app_accounts_remove"}:
        pool = data.get("pool") if isinstance(data.get("pool"), dict) else data
        header = f"[Codex Accounts | Active: {pool.get('active_account_id') or 'default'} | Healthy: {pool.get('healthy_accounts', 0)}/{pool.get('total_accounts', 1)}]"
    elif tool_name == "codex_app_global_rules":
        header = (
            f"[Codex Global Rules | {data['action']} ({data['scope']}) | Status: {data['summary_status']} | "
            f"Changed: {data['counts']['changed']}/{data['counts']['total']}]"
        )
    elif tool_name == "codex_app_pi_agent":
        st = data.get("status") if isinstance(data.get("status"), dict) else data
        header = (
            f"[Pi Agent | Action: {data.get('action') or 'status'} | Ready: {bool(st.get('ready'))} | "
            f"Version: {st.get('version') or 'none'} | Engine: {st.get('execution_engine') or 'codex'}]"
        )
    elif tool_name == "codex_app_warmup":
        wu = data.get("warmup") if isinstance(data.get("warmup"), dict) else data
        cfg = wu.get("config") if isinstance(wu.get("config"), dict) else {}
        slots = ",".join(cfg.get("times") or []) or "08:00"
        state_lbl = "ON" if cfg.get("enabled") else "OFF"
        header = f"[Codex Daily Warmup: {state_lbl} | Slots: {slots}]"
    elif tool_name in {"codex_app_get_prefs", "codex_app_set_prefs", "codex_app_adopt_session"}:
        header = f"[Codex Preferences | Mode: {data.get('effective_mode')} | Model: {data.get('primary_model')}]"
    elif tool_name == "codex_app_quota_decisions":
        header = (
            f"[Quota Decisions | Active: {data.get('active_count', 0)} | "
            f"CodexHealthy: {data.get('codex_healthy')} | AGY: {data.get('agy_status') or 'unknown'}]"
        )
    elif tool_name in {"codex_app_resolve_quota_decision", "codex_resolve_quota_decision"}:
        dec = data.get("decision") or {}
        header = (
            f"[Quota Decision Resolve | Outcome: {data.get('outcome')} | "
            f"ID: {dec.get('decision_id') or 'none'} | State: {dec.get('state') or 'unknown'}]"
        )
    elif tool_name == "codex_route":
        prof = (data.get("profile") or {}).get("id") or "auto"
        pat = data.get("collaboration_pattern") or "solo_fast"
        risk = data.get("risk_level") or "low"
        eff = (data.get("effort_budget") or {}).get("efforts") or {}
        zone = (data.get("effort_budget") or {}).get("quota_zone") or "unknown"
        header = (
            f"[Codex Route v3 | Profile: {prof} | Pattern: {pat} | Risk: {risk} | "
            f"Owner: {data.get('owner') or 'antigravity'} | Efforts: {eff.get('plan','?')}/{eff.get('execute','?')}/{eff.get('review','?')} | "
            f"QuotaZone: {zone}]"
        )
    elif tool_name in {"codex_dispatch_wave", "codex_wave_status"}:
        agg = data.get("aggregated") or {}
        header = (
            f"[Codex Wave | ID: {data.get('wave_id')} | Status: {data.get('status')} | "
            f"Layer: {int(data.get('current_layer', 0)) + 1}/{data.get('layer_count', 1)} | "
            f"Done: {agg.get('completed_count', 0)}/{agg.get('total_count', 0)} | "
            f"Failed: {agg.get('failed_count', 0)}]"
        )
    elif tool_name == "codex_build_decision_card":
        header = (
            f"[Decision Diff Card | Profile: {data.get('profile_id')} | "
            f"Consensus: {data.get('consensus_count', 0)} | Forks: {data.get('fork_count', 0)} | "
            f"Irreversible: {data.get('irreversible_fork_count', 0)}]"
        )
    elif tool_name == "codex_app_launch_skill":
        header = (
            f"[Launch Skill | Launched: {bool(data.get('launched'))} | "
            f"Conversation: {data.get('conversation_id') or 'clipboard_fallback'}]"
        )
    elif tool_name == "codex_profiles":
        act = data.get("action") or "list"
        prof_obj = data.get("profile") if isinstance(data.get("profile"), dict) else None
        if prof_obj:
            header = f"[Domain Profiles:{act} | {prof_obj.get('name_zh') or prof_obj.get('name')} ({prof_obj.get('id')})]"
        else:
            header = (
                f"[Domain Profiles:{act} | Builtin: {data.get('builtin_count', 0)} | "
                f"Custom: {data.get('custom_count', 0)}]"
            )
    elif tool_name == "codex_app_playbook":
        qs = data.get("quality_summary") or {}
        header = (
            f"[Closed-Loop Playbook | Reviews: {qs.get('total_reviews', 0)} | "
            f"FirstPass: {qs.get('first_pass_rate')}%]"
        )
    elif tool_name == "codex_review":
        verdict = str(data.get("verdict") or "unknown").upper()
        rnd = data.get("review_round", 1)
        max_rnd = data.get("max_rounds", 2)
        blockers = len(data.get("blockers") or [])
        suggestions = len(data.get("suggestions") or [])
        model = data.get("model") or "unknown"
        effort = data.get("reasoning_effort") or "unknown"
        thread_id = data.get("thread_id") or "pending"
        header = (
            f"[Codex Review: {verdict} | Round: {rnd}/{max_rnd} | Blockers: {blockers} | "
            f"Suggestions: {suggestions} | Model: {model} | Reasoning: {effort} | Thread: {thread_id}]"
        )
    else:
        model = data.get("model") or "unknown"
        effort = data.get("reasoning_effort") or "unknown"
        sandbox = data.get("sandbox") or "unknown"
        thread_id = data.get("thread_id") or "pending"
        extras: list[str] = []
        violations = data.get("scope_violations") or []
        if violations:
            extras.append(f"Scope Violations: {len(violations)}")
        qw = data.get("quota_warning")
        if isinstance(qw, dict) and qw.get("used_percent") is not None:
            extras.append(f"5h Quota Warning: {qw['used_percent']}% used")
        suffix = f" | {' | '.join(extras)}" if extras else ""
        header = f"[Codex Model: {model} | Reasoning: {effort} | Sandbox: {sandbox} | Thread: {thread_id}{suffix}]"

    if tool_name == "codex_review":
        qw = data.get("quota_warning")
        if isinstance(qw, dict) and qw.get("used_percent") is not None:
            header = header[:-1] + f" | 5h Quota Warning: {qw['used_percent']}% used]"

    if agy_quota and tool_name in AGY_QUOTA_ALERT_TOOLS:
        header = header[:-1] + f" | AGY Quota Alert: {agy_quota['status']} (action={agy_quota['action_required']})]"
    compact = {k: v for k, v in data.items() if k not in ("steps", "plan") or not isinstance(v, list)}
    if isinstance(compact.get("tool"), str):
        compact["tool"] = INTERNAL_TO_PUBLIC.get(compact["tool"], compact["tool"])
    directives = [
        text for item in (quota, agy_quota)
        if isinstance(item, dict) and (text := _quota_choice_directive(item))
    ]
    return f"{header}\n{json.dumps(compact, ensure_ascii=False, separators=(',', ':'))}{''.join(directives)}"


_UI_SCRIPT_RE = re.compile(r"<script\b[^>]*>([\s\S]*?)</script>", re.IGNORECASE)
_UI_BUNDLE_CHUNK_CHARS = 180_000


def _read_ui_bundle_chunk(bundle_name: str, chunk_index: int = 0) -> dict[str, Any]:
    uri = SIDEBAR_URI if bundle_name == "sidebar" else DASHBOARD_URI if bundle_name == "dashboard" else ""
    if not uri:
        raise ValueError(f"Unknown ui_bundle: {bundle_name!r}")
    html = _read_ui_resource(uri)
    m = _UI_SCRIPT_RE.search(html)
    if not m:
        raise RuntimeError(f"UI bundle {bundle_name!r} contains no <script> block.")
    js_code = m.group(1).strip()
    build_hash = hashlib.sha256(js_code.encode("utf-8")).hexdigest()[:12]
    total_chunks = max(1, (len(js_code) + _UI_BUNDLE_CHUNK_CHARS - 1) // _UI_BUNDLE_CHUNK_CHARS)
    if chunk_index < 0 or chunk_index >= total_chunks:
        raise ValueError(f"chunk_index {chunk_index} out of range 0..{total_chunks - 1}")
    start = chunk_index * _UI_BUNDLE_CHUNK_CHARS
    return {
        "ok": True,
        "ui_bundle": bundle_name,
        "build_hash": build_hash,
        "chunk_index": chunk_index,
        "total_chunks": total_chunks,
        "chunk": js_code[start : start + _UI_BUNDLE_CHUNK_CHARS],
    }


def _read_ui_resource(uri: str) -> str:
    uri_map = {
        CARD_URI: UI_DIST_DIR / "card.html",
        SIDEBAR_URI: UI_DIST_DIR / "sidebar.html",
        DASHBOARD_URI: UI_DIST_DIR / "dashboard.html",
    }
    target = uri_map.get(uri)
    if target is None:
        raise LookupError(f"Unknown UI resource: {uri}")
    if not target.is_file():
        raise FileNotFoundError(
            f"UI bundle not found at {target}. Run `npm run build` in {UI_DIST_DIR.parent}."
        )
    return target.read_text(encoding="utf-8")


def _require_str(args: dict[str, Any], key: str) -> str:
    val = args.get(key)
    if not isinstance(val, str) or not val.strip():
        raise ValueError(f"Parameter '{key}' must be a non-empty string.")
    return val


def _optional_bool(args: dict[str, Any], key: str, default: bool = False) -> bool:
    value = args.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f"Parameter '{key}' must be a boolean.")
    return value


def _optional_str(args: dict[str, Any], key: str) -> str | None:
    return _require_str(args, key) if key in args else None


def _optional_session_key(args: dict[str, Any], key: str = "session_key") -> str | None:
    return validate_session_key(args[key]) if key in args else None


def _optional_timeout(args: dict[str, Any], maximum: float) -> float | None:
    raw = args.get("timeout_sec")
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError("Parameter 'timeout_sec' must be a number.")
    if raw < 10 or raw > maximum:
        raise ValueError(f"Parameter 'timeout_sec' must be between 10 and {int(maximum)}.")
    return float(raw)


def _optional_str_list(args: dict[str, Any], key: str, *, allow_blank: bool = False) -> list[str] | None:
    raw = args.get(key)
    if raw is None:
        return None
    if not isinstance(raw, list) or not all(isinstance(x, str) and (allow_blank or x.strip()) for x in raw):
        raise ValueError(f"Parameter '{key}' must be an array of non-empty strings.")
    return [x.strip() for x in raw]


def _record_sidebar_binding(client: CodexAppServerClient, session_key: str | None) -> None:
    if session_key and not session_key.startswith("conv-"):
        client.record_last_bound_session(session_key)


def _sidebar_telemetry(
    client: CodexAppServerClient,
    *,
    limit: int,
    session_key: str | None,
    session_only: bool,
    binding_mode: str,
    include_last_activation: bool = True,
    revision: str | None = None,
    extra_rev: Any = None,
) -> dict[str, Any]:
    last_activation = client.get_last_sidebar_activation() if include_last_activation else None
    last_view = detect_latest_viewed_conversation() if include_last_activation else None
    if include_last_activation or revision is not None or extra_rev is not None:
        try:
            pstat = client._prefs_path.stat()
            prefs_sig: tuple[int, int] | None = (pstat.st_mtime_ns, pstat.st_size)
        except OSError:
            prefs_sig = None
        combined_extra = {
            "sk": session_key,
            "bm": binding_mode,
            "act": last_activation,
            "lv": last_view,
            "lb": client._last_bound_session(),
            "ps": prefs_sig,
            "ext": extra_rev,
        }
        snap = client.get_telemetry(
            limit=limit,
            session_key=session_key,
            session_only=session_only,
            revision=revision,
            extra_rev=combined_extra,
        )
    else:
        snap = client.get_telemetry(limit=limit, session_key=session_key, session_only=session_only)
    if snap.get("unchanged"):
        return snap
    recent_sessions = client.list_recent_sidebar_sessions(limit=8, include_key=session_key)
    title = None
    if session_key:
        title = (snap.get("session_titles") or {}).get(session_key) or resolve_session_titles([session_key]).get(session_key)
    snapshot = {
        **snap,
        "resolved_session_key": session_key,
        "binding_mode": binding_mode,
        "session_title": title,
        "recent_sessions": recent_sessions,
    }
    if include_last_activation:
        snapshot["last_activation"] = last_activation
        snapshot["last_view"] = last_view
    return snapshot


def _call_tool(
    client: CodexAppServerClient, name: str, args: dict[str, Any], *, request_received_at: float | None = None,
) -> dict[str, Any]:
    name = require_public_tool_name(name)
    if name == "codex_route":
        session_key = _optional_session_key(args)
        for int_key in ("estimated_files", "estimated_lines", "subtask_count"):
            if int_key in args and (isinstance(args[int_key], bool) or not isinstance(args[int_key], int)):
                raise ValueError(f"Parameter '{int_key}' must be an integer.")
        return client.route_task(
            task_summary=str(args.get("task_summary") or ""),
            session_key=session_key,
            cwd=_optional_str(args, "cwd"),
            profile_hint=_optional_str(args, "profile_hint"),
            target_paths=_optional_str_list(args, "target_paths"),
            estimated_files=int(args.get("estimated_files", 0)),
            estimated_lines=int(args.get("estimated_lines", 0)),
            subtask_count=int(args.get("subtask_count", 1)),
            risk_level=str(args.get("risk_level") or "low"),
            risk_signals=_optional_str_list(args, "risk_signals"),
            needs_agy_capabilities=_optional_str_list(args, "needs_agy_capabilities"),
            needs_codex_capabilities=_optional_str_list(args, "needs_codex_capabilities"),
            explicit_pattern=_optional_str(args, "explicit_pattern"),
            explicit_codex_direct=_optional_bool(args, "explicit_codex_direct"),
        )
    if name in {"codex_list_models", "codex_app_models"}:
        policy_only = _optional_bool(args, "policy_only")
        session_key = _optional_session_key(args)
        if name == "codex_list_models" and not policy_only:
            _record_sidebar_binding(client, session_key)
        return client.list_models(session_key=session_key, policy_only=policy_only)
    if name in HANDOFF_TOOLS or name in {"codex_start_task", "codex_dispatch_wave", "codex_resolve_quota_decision"}:
        _record_sidebar_binding(client, _optional_session_key(args))
    if name == "codex_ask":
        blind = _optional_bool(args, "blind_plan")
        ask_mode = args.get("mode")
        if ask_mode is not None and not isinstance(ask_mode, str):
            raise ValueError("Parameter 'mode' must be a string.")
        effective_mode = (ask_mode or ("blind_plan" if blind else "normal")).strip().lower()
        if (blind or effective_mode == "blind_plan") and "prompt" in args:
            raise ValueError("BLIND_PLAN_VIOLATION: blind_plan forbids free-form prompt; pass verbatim user_request, context_paths, context_pack, and objective constraints.")
        if effective_mode == "blind_plan":
            mode_kwargs: dict[str, Any] = {
                "blind_plan": True,
                "mode": "blind_plan",
                "user_request": _optional_str(args, "user_request"),
                "context_paths": args.get("context_paths"),
                "constraints": args.get("constraints"),
                "context_pack": args.get("context_pack"),
                "profile_id": _optional_str(args, "profile_id"),
            }
        elif effective_mode == "cross_exam":
            mode_kwargs = {
                "mode": "cross_exam",
                "dispute_points": args.get("dispute_points"),
                "consensus_summary": args.get("consensus_summary"),
                "context_paths": args.get("context_paths"),
                "context_pack": args.get("context_pack"),
                "profile_id": _optional_str(args, "profile_id"),
            }
        else:
            mode_kwargs = {
                "mode": effective_mode,
                "prompt": _require_str(args, "prompt"),
                "context_pack": args.get("context_pack"),
                "profile_id": _optional_str(args, "profile_id"),
            }
        return client.ask(
            **mode_kwargs,
            model=args.get("model"),
            reasoning_effort=args.get("reasoning_effort"),
            thread_id=args.get("thread_id"),
            cwd=_optional_str(args, "cwd"),
            session_key=_optional_session_key(args),
            allow_high_cost_model=_optional_bool(args, "allow_high_cost_model"),
            timeout_sec=_optional_timeout(args, 3600),
        )
    if name in {"codex_run_task", "codex_start_task"}:
        start = name == "codex_start_task"
        task = client.start_task if start else client.run_task
        track = args.get("execution_track")
        sandbox = args.get("sandbox", "workspace-write")
        return task(
            prompt=_require_str(args, "prompt"),
            cwd=_require_str(args, "cwd"),
            session_key=_optional_session_key(args),
            model=args.get("model"),
            reasoning_effort=args.get("reasoning_effort"),
            sandbox=sandbox,
            thread_id=args.get("thread_id"),
            allowed_paths=_optional_str_list(
                args, "allowed_paths", allow_blank=track == "direct",
            ),
            execution_track=track,
            context_pack=args.get("context_pack"),
            profile_id=_optional_str(args, "profile_id"),
            wave_id=_optional_str(args, "wave_id"),
            forbidden_paths=_optional_str_list(args, "forbidden_paths"),
            task_tier=args.get("task_tier") or "complex",
            allow_high_cost_model=_optional_bool(args, "allow_high_cost_model"),
            timeout_sec=_optional_timeout(args, 7200 if start else 3600),
        )
    if name == "codex_dispatch_wave":
        raw_mp = args.get("max_parallel", 3)
        if isinstance(raw_mp, bool) or not isinstance(raw_mp, int):
            raise ValueError("Parameter 'max_parallel' must be an integer.")
        return client.dispatch_wave(
            cwd=_require_str(args, "cwd"),
            contract_lock=_require_str(args, "contract_lock"),
            subtasks=args.get("subtasks"),
            context_pack=args.get("context_pack"),
            profile_id=_optional_str(args, "profile_id"),
            session_key=_optional_session_key(args),
            failure_policy=str(args.get("failure_policy") or "best_effort"),
            max_parallel=raw_mp,
            allow_high_cost_model=_optional_bool(args, "allow_high_cost_model"),
            timeout_sec=_optional_timeout(args, 7200),
        )
    if name == "codex_wave_status":
        return client.wave_status(
            wave_id=_require_str(args, "wave_id"),
            wait_sec=args.get("wait_sec", 0),
            cancel=_optional_bool(args, "cancel"),
        )
    if name == "codex_review":
        raw_round = args.get("review_round", 1)
        if isinstance(raw_round, bool) or not isinstance(raw_round, int):
            raise ValueError("Parameter 'review_round' must be an integer (1 or 2).")
        return client.review(
            cwd=_require_str(args, "cwd"),
            acceptance_criteria=_require_str(args, "acceptance_criteria"),
            session_key=_optional_session_key(args),
            review_mode=str(args.get("review_mode") or "code_diff"),
            profile_id=_optional_str(args, "profile_id"),
            reviewer_role=_optional_str(args, "reviewer_role"),
            evidence=args.get("evidence"),
            artifact_paths=_optional_str_list(args, "artifact_paths"),
            artifact_text=args.get("artifact_text"),
            producer_model=_optional_str(args, "producer_model"),
            paths=_optional_str_list(args, "paths"),
            base_ref=args.get("base_ref"),
            model=args.get("model"),
            reasoning_effort=args.get("reasoning_effort"),
            allow_high_cost_model=_optional_bool(args, "allow_high_cost_model"),
            review_round=raw_round,
            timeout_sec=_optional_timeout(args, 3600),
        )
    if name == "codex_generate_image":
        raw_variants = args.get("variants", DEFAULT_IMAGE_VARIANTS)
        if isinstance(raw_variants, bool) or not isinstance(raw_variants, int):
            raise ValueError("Parameter 'variants' must be an integer between 1 and 4.")
        return client.generate_image(
            prompt=_require_str(args, "prompt"),
            cwd=_require_str(args, "cwd"),
            output_dir=args.get("output_dir") or "images",
            session_key=_optional_session_key(args),
            variants=raw_variants,
            purpose=args.get("purpose") or "illustration",
            model=args.get("model"),
            reasoning_effort=args.get("reasoning_effort"),
            allow_high_cost_model=_optional_bool(args, "allow_high_cost_model"),
            timeout_sec=_optional_timeout(args, 3600),
        )
    if name == "codex_task_status":
        return client.task_status(
            job_id=_require_str(args, "job_id"), wait_sec=args.get("wait_sec", 0),
            request_received_at=request_received_at,
        )
    if name == "codex_cancel_task":
        return client.cancel_task(job_id=_require_str(args, "job_id"))
    if name in {"codex_manage_threads", "codex_app_threads"}:
        return client.manage_threads(
            action=_require_str(args, "action"),
            thread_id=args.get("thread_id"),
        )
    if name in {"codex_open_monitor", "codex_open_status", "codex_get_telemetry"}:
        raw_limit = args.get("limit")
        if raw_limit is None:
            limit = 60
        elif isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or raw_limit < 1 or raw_limit > 200:
            raise ValueError("Parameter 'limit' must be an integer between 1 and 200.")
        else:
            limit = raw_limit
        if name == "codex_open_status":
            session_key = _optional_session_key(args)
            adopt_key = _optional_session_key(args, "adopt_session_key")
            has_enable_codex = "enable_codex" in args
            enable_codex = _optional_bool(args, "enable_codex") if has_enable_codex else None
            if session_key is not None:
                prefs = (
                    client.adopt_session_override(adopt_key, session_key)
                    if adopt_key else client.get_prefs(session_key=session_key)
                )
                quota_unavailable = client.is_codex_quota_known_unavailable(prefs)
                activation = enable_codex
                if enable_codex is True and quota_unavailable:
                    activation = False if prefs.get("codex_enabled") else None
                if activation is not None:
                    prefs, _ = client.apply_sidebar_codex_activation(session_key, activation)
                if has_enable_codex:
                    _record_sidebar_binding(client, session_key)
                else:
                    client.record_sidebar_sync(session_key)
                binding_mode = "explicit"
                session_only = True
            else:
                if adopt_key is not None:
                    raise ValueError("adopt_session_key requires session_key.")
                if has_enable_codex:
                    raise ValueError("enable_codex requires session_key.")
                prefs = client.get_prefs()
                quota_unavailable = client.is_codex_quota_known_unavailable(prefs)
                session_only = prefs.get("sidebar_default_view") != "all"
                binding_mode = "unbound"
            snapshot = _sidebar_telemetry(
                client,
                limit=limit,
                session_key=session_key,
                session_only=session_only,
                binding_mode=binding_mode,
                include_last_activation=False,
            )
            result = {
                **snapshot,
                "session_key": session_key,
                "prefs": {**prefs, "routing_policy": get_routing_policy()},
                "account_pool": client.get_accounts_status(),
            }
            if quota_unavailable:
                result["codex_quota_unavailable"] = True
            if enable_codex is True and not quota_unavailable:
                result["codex_activated"] = True
            guard = (snapshot.get("quota") or {}).get("quota_guard")
            disposition = client.agy_quota_disposition(session_key, prefs=prefs, guard=guard)
            if isinstance(disposition, dict):
                result["agy_quota_disposition"] = disposition
            return result
        if name == "codex_get_telemetry":
            session_key = _optional_session_key(args)
            session_only = _optional_bool(args, "session_only")
            auto_resolve = _optional_bool(args, "auto_resolve_session")
            select_session = _optional_bool(args, "select_session")
            revision = _optional_str(args, "revision")
            if select_session:
                _record_sidebar_binding(client, session_key)
            binding_mode = "explicit" if session_key else "unbound"
            if session_only and not session_key and auto_resolve:
                session_key, _ = client.resolve_sidebar_session()
                if session_key:
                    binding_mode = "auto_restored"
            last_sync = client.get_last_sidebar_sync()
            last_invocation = client.get_last_sidebar_invocation()
            snapshot = _sidebar_telemetry(
                client,
                limit=limit,
                session_key=session_key,
                session_only=session_only,
                binding_mode=binding_mode,
                revision=revision,
                extra_rev={"sync": last_sync, "inv": last_invocation},
            )
            if snapshot.get("unchanged"):
                return snapshot
            snapshot["last_sync"] = last_sync
            snapshot["last_invocation"] = last_invocation
            return snapshot
        return {**client.get_telemetry(limit=limit), "account_pool": client.get_accounts_status()}
    if name == "codex_clear_telemetry":
        return client.clear_telemetry()
    if name == "codex_app_health":
        ui_bundle = args.get("ui_bundle")
        if ui_bundle is not None:
            raw_idx = args.get("chunk_index", 0)
            if isinstance(raw_idx, bool) or not isinstance(raw_idx, int) or raw_idx < 0:
                raise ValueError("Parameter 'chunk_index' must be a non-negative integer.")
            return _read_ui_bundle_chunk(str(ui_bundle), raw_idx)
        return client.run_doctor()
    if name == "codex_app_quota":
        return client.get_rate_limits(
            force=_optional_bool(args, "force"),
            session_key=_optional_session_key(args),
        )
    if name == "codex_use_reset_credit":
        session_key = _optional_session_key(args)
        kwargs: dict[str, Any] = {"dry_run": _optional_bool(args, "dry_run"), "reason": args.get("reason")}
        if session_key is not None:
            kwargs["session_key"] = session_key
        return client.use_reset_credit(**kwargs)
    if name == "codex_app_consume_reset_credit":
        return client.consume_reset_credit(
            credit_id=args.get("credit_id"), idempotency_key=args.get("idempotency_key"),
            expected_account_id=args.get("expected_account_id"),
        )
    if name == "codex_app_tibo_status":
        return client.get_tibo_reset_status(force=_optional_bool(args, "force"))
    if name == "codex_app_tibo_dismiss":
        return client.dismiss_tibo_reset_alert(str(args.get("post_id") or ""))
    if name == "codex_app_adopt_session":
        session_key = _optional_session_key(args)
        adopt_key = _optional_session_key(args, "adopt_session_key")
        if session_key is None or adopt_key is None:
            raise ValueError(f"{public_name_for(name)} requires both session_key and adopt_session_key.")
        prefs = client.adopt_session_override(adopt_key, session_key)
        _record_sidebar_binding(client, session_key)
        return {**prefs, "routing_policy": get_routing_policy()}
    if name == "codex_app_accounts_status":
        return client.get_accounts_status()
    if name == "codex_app_accounts_import":
        if bool(_optional_bool(args, "cancel_login")):
            return client.cancel_browser_account_login()
        if bool(_optional_bool(args, "browser_login")):
            return client.start_browser_account_login(label=str(args.get("label") or "").strip() or None)
        return client.import_account(
            label=str(args.get("label") or ""),
            auth_json_path=args.get("auth_json_path"),
            codex_home=args.get("codex_home"),
            capture_current=bool(_optional_bool(args, "capture_current")),
        )
    if name == "codex_app_accounts_switch":
        acc_id = str(args.get("account_id") or "")
        force_flag = bool(_optional_bool(args, "force"))
        if acc_id == "__next__":
            return client.rotate_next_account(force=force_flag, require_auth=True, manual_pin=True)
        if acc_id == "__best__":
            return client.switch_to_best_account(force=force_flag, require_auth=True, manual_pin=True)
        return client.switch_account(acc_id, force=force_flag, require_auth=True, manual_pin=True)
    if name == "codex_app_accounts_remove":
        unknown = args.keys() - {"account_id", "enabled", "priority"}
        if unknown:
            raise ValueError(f"Unknown account parameters: {', '.join(sorted(unknown))}")
        acc_id = _require_str(args, "account_id")
        if args.keys() == {"account_id"}:
            return client.remove_account(acc_id)
        enabled = _optional_bool(args, "enabled") if "enabled" in args else None
        priority = args.get("priority")
        if "priority" in args and (type(priority) is not int or not 1 <= priority <= 99):
            raise ValueError("priority must be an integer between 1 and 99.")
        return client.update_account_config(acc_id, enabled=enabled, priority=priority)
    if name == "codex_app_global_rules":
        properties = _TOOL_SCHEMAS[name]["inputSchema"]["properties"]
        unknown = args.keys() - properties.keys()
        if unknown:
            raise ValueError(f"Unknown global rules parameter: {', '.join(sorted(unknown))}")
        for key, value in args.items():
            if value not in properties[key]["enum"]:
                raise ValueError(f"Invalid global rules {key}.")
        return client.manage_global_rules(action=args.get("action", "status"), scope=args.get("scope", "all"))
    if name == "codex_app_pi_agent":
        properties = _TOOL_SCHEMAS[name]["inputSchema"]["properties"]
        unknown = args.keys() - properties.keys()
        if unknown:
            raise ValueError(f"Unknown Pi Agent parameter: {', '.join(sorted(unknown))}")
        action = str(args.get("action") or "status").strip().lower()
        if action not in properties["action"]["enum"]:
            raise ValueError(f"Invalid Pi Agent action: {action!r}")
        raw_sk = args.get("session_key")
        if raw_sk is not None and not isinstance(raw_sk, str):
            raise ValueError("session_key must be a string or null.")
        session_key = raw_sk.strip() or None if isinstance(raw_sk, str) else None
        return client.manage_pi_agent(
            action=action,
            force_reinstall=_optional_bool(args, "force_reinstall", default=False),
            switch_to_pi=_optional_bool(args, "switch_to_pi", default=False),
            session_key=session_key,
        )
    if name == "codex_app_warmup":
        action = str(args.get("action") or "status").strip().lower()
        if action == "status":
            return {"ok": True, "warmup": client.get_warmup_status()}
        if action == "configure":
            cfg = {k: args[k] for k in ("enabled", "times", "account_scope", "account_ids") if k in args}
            return client.configure_daily_warmup(cfg)
        if action == "run_now":
            acc_ids = args.get("account_ids")
            if acc_ids is not None and not isinstance(acc_ids, list):
                raise ValueError("account_ids must be an array of strings.")
            slot = str(args["slot"]).strip() if args.get("slot") is not None else None
            return client.run_warmup_now(account_ids=acc_ids, slot=slot)
        raise ValueError(f"Unsupported warmup action: {action}")
    if name == "codex_app_get_prefs":
        return {**client.get_prefs(session_key=_optional_session_key(args)), "routing_policy": get_routing_policy()}
    if name == "codex_app_set_prefs":
        session_key = _optional_session_key(args)
        reset_session_override = _optional_bool(args, "reset_session_override")
        updates = {key: value for key, value in args.items() if key not in {"session_key", "reset_session_override"}}
        unknown = updates.keys() - PREFS_UPDATE_SCHEMA["properties"].keys()
        if unknown:
            raise ValueError(f"Unknown preference: {', '.join(sorted(unknown))}")
        if "codex_enabled" in updates:
            _optional_bool(updates, "codex_enabled")
        if reset_session_override and (session_key is None or updates):
            raise ValueError("reset_session_override requires session_key and no preference updates.")
        prefs = client.set_prefs(updates, session_key=session_key, reset_session_override=reset_session_override)
        return {**prefs, "routing_policy": get_routing_policy()}
    if name == "codex_app_check_update":
        fetch_flag = _optional_bool(args, "fetch")
        return check_for_updates(REPO_ROOT, fetch=True if fetch_flag is None else fetch_flag)
    if name == "codex_app_apply_update":
        return apply_update(REPO_ROOT)
    if name == "codex_app_quota_decisions":
        include_resolved = bool(_optional_bool(args, "include_resolved"))
        return client.list_quota_decisions(
            session_key=_optional_session_key(args), include_resolved=include_resolved,
        )
    if name in {"codex_app_resolve_quota_decision", "codex_resolve_quota_decision"}:
        decision_id = _require_str(args, "decision_id")
        action = _require_str(args, "action")
        raw_rev = args.get("expected_revision")
        if raw_rev is not None and (isinstance(raw_rev, bool) or not isinstance(raw_rev, int) or raw_rev < 1):
            raise ValueError("Parameter 'expected_revision' must be a positive integer.")
        resolved_by = "sidebar" if name == "codex_app_resolve_quota_decision" else "chat"
        return client.resolve_quota_decision(
            decision_id, action,
            expected_revision=raw_rev,
            resolved_by=resolved_by,
            session_key=_optional_session_key(args),
        )
    if name == "codex_build_decision_card":
        return client.build_decision_card(
            goal=_require_str(args, "goal"),
            profile_id=str(args.get("profile_id") or "general_auto"),
            consensus_points=_optional_str_list(args, "consensus_points"),
            forks=args.get("forks"),
            ambiguity_questions=args.get("ambiguity_questions"),
            cross_exam_result=args.get("cross_exam_result"),
            session_key=_optional_session_key(args),
        )
    if name == "codex_profiles":
        raw_enable = args.get("enable_codex", False)
        if not isinstance(raw_enable, bool):
            raise ValueError("Parameter 'enable_codex' must be a boolean.")
        return client.manage_profiles(
            action=str(args.get("action") or "list"),
            profile=args.get("profile"),
            profile_id=_optional_str(args, "profile_id"),
            query=_optional_str(args, "query"),
            scope=_optional_str(args, "scope"),
            enable_codex=raw_enable,
            session_key=_optional_session_key(args),
            cwd=_optional_str(args, "cwd"),
        )
    if name == "codex_app_launch_skill":
        return client.launch_profile_skill(
            name=_optional_str(args, "name"),
            source_text=_optional_str(args, "source_text"),
            template_mode=_optional_str(args, "template_mode"),
            base_profile_id=_optional_str(args, "base_profile_id"),
            skill_command=str(args.get("skill_command") or "/codex-profile"),
        )
    if name == "codex_app_playbook":
        action = str(args.get("action") or "overview").strip().lower()
        if action == "overview":
            return client.get_playbook_overview(
                cwd=_optional_str(args, "cwd"),
                profile_id=_optional_str(args, "profile_id"),
            )
        if action == "update":
            kwargs: dict[str, Any] = {
                "cwd": _require_str(args, "cwd"),
                "conventions": args.get("conventions"),
                "known_pitfalls": args.get("known_pitfalls"),
                "effort_floor_by_profile": args.get("effort_floor_by_profile"),
            }
            if "preferred_profile" in args:
                kwargs["preferred_profile"] = args["preferred_profile"]
            return client.update_playbook(**kwargs)
        raise ValueError(f"Unsupported playbook action: {action}")
    raise LookupError(f"Unknown tool: {public_name_for(name)}")


def handle_message(
    client: CodexAppServerClient, message: dict[str, Any], *, request_received_at: float | None = None,
    agy_bridge: AgyBridge | None = None, restart_releases: list[RestartRelease] | None = None,
) -> dict[str, Any]:
    method = message.get("method")
    params = message.get("params") or {}

    if method == "initialize":
        return {
            "protocolVersion": params.get("protocolVersion", "2025-03-26"),
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": SERVER_INFO,
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "resources/list":
        return {"resources": RESOURCES}
    if method == "resources/read":
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri:
            raise ValueError("Invalid resources/read uri.")
        html = _read_ui_resource(uri)
        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": MIME_MCP_APP,
                    "text": html,
                    "_meta": {"ui": {"prefersBorder": False}},
                }
            ]
        }
    if method == "tools/call":
        public_name = params.get("name") if isinstance(params, dict) else None
        if not isinstance(public_name, str):
            raise ValueError("Invalid tools/call parameters.")
        try:
            name = require_public_tool_name(public_name)
        except LegacyToolNameError as exc:
            return {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
        if name in AGY_INTERNAL_TOOLS:
            try:
                result, release = call_agy_tool(
                    public_name, params.get("arguments", {}), busy=client.has_active_codex_work(), bridge=agy_bridge,
                )
            except ValueError:
                return {"isError": True, "content": [{"type": "text", "text": "Invalid AGY tool arguments."}]}
            except Exception:
                return {"isError": True, "content": [{"type": "text", "text": "AGY tool unavailable."}]}
            if release is not None:
                if restart_releases is None:
                    agy_bridge.finish_restart(release, go=False)
                    return {"isError": True, "content": [{"type": "text", "text": "AGY restart could not be delivered."}]}
                restart_releases.append(release)
            if "structuredContent" in result:
                result["structuredContent"] = _bound_structured_content(result["structuredContent"])
            return result
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            raise ValueError("Invalid tools/call parameters.")
        if agy_bridge is not None and (
            name not in {"codex_list_models", "codex_app_models"} or args.get("policy_only", False) is False
        ):
            with _AGY_PROVIDER_LOCK:
                if client.agy_quota_provider is None:
                    client.agy_quota_provider = _cached_agy_quota_provider(agy_bridge)
        try:
            if name in HANDOFF_TOOLS:
                sandbox = "read-only"
                if name == "codex_run_task":
                    sandbox = args.get("sandbox", "workspace-write")
                elif name == "codex_generate_image":
                    sandbox = "workspace-write"
                data = client.run_with_handoff(
                    name, lambda: _call_tool(client, public_name, args),
                    request_received_at=request_received_at,
                    metadata={
                        **{key: args.get(key) for key in (
                            "cwd", "model", "reasoning_effort", "thread_id",
                            "allowed_paths", "forbidden_paths",
                        )},
                        "session_key": _optional_session_key(args),
                        "prompt": args.get("prompt") or args.get("user_request") or args.get("acceptance_criteria"),
                        "sandbox": sandbox,
                        "resume_spec": {"tool": name, "args": dict(args)},
                    },
                )
            else:
                data = _call_tool(client, public_name, args, request_received_at=request_received_at)
            if name in AGY_QUOTA_ALERT_TOOLS and "agy_quota_disposition" not in data:
                disposition = client.agy_quota_disposition(_optional_session_key(args))
                if isinstance(disposition, dict):
                    data = {**data, "agy_quota_disposition": disposition}
            elif (
                name == "codex_task_status"
                and "agy_quota_disposition" not in data
                and (data.get("quota_disposition") or data.get("status") in {"failed", "withdrawn_to_antigravity"})
            ):
                disposition = client.agy_quota_disposition(data.get("session_key"))
                if isinstance(disposition, dict):
                    data = {**data, "agy_quota_disposition": disposition}
            return {
                "content": [{"type": "text", "text": _format_tool_output(name, data)}],
                "structuredContent": _bound_structured_content(data),
            }
        except (RuntimeError, ValueError, FileNotFoundError) as exc:
            error = str(exc)
            result = {"isError": True, "content": [{"type": "text", "text": error}]}
            structured: dict[str, Any] = {}
            extra_sections: list[str] = []
            if (disposition := getattr(exc, "quota_disposition", None)) is not None:
                structured["error"] = error
                structured["quota_disposition"] = disposition
                extra_sections.append(_format_quota_disposition(disposition))
            if name in AGY_QUOTA_ALERT_TOOLS and (disposition is not None or isinstance(exc, RuntimeError)):
                try:
                    agy_disp = client.agy_quota_disposition(_optional_session_key(args))
                except Exception:
                    agy_disp = None
                if isinstance(agy_disp, dict):
                    structured.setdefault("error", error)
                    structured["agy_quota_disposition"] = agy_disp
                    extra_sections.append(_format_quota_disposition(agy_disp))
            if structured:
                result["structuredContent"] = _bound_structured_content(structured)
            if extra_sections:
                result["content"][0]["text"] += "\n\n" + "\n\n".join(extra_sections)
            return result

    raise LookupError(f"Unknown MCP method: {method}")


def _dispatch_request(
    client: CodexAppServerClient, message: dict[str, Any], request_received_at: float | None = None,
    agy_bridge: AgyBridge | None = None,
) -> None:
    reply: dict[str, Any] = {"jsonrpc": "2.0", "id": message["id"]}
    releases: list[RestartRelease] = []
    try:
        reply["result"] = handle_message(
            client, message, request_received_at=request_received_at,
            agy_bridge=agy_bridge, restart_releases=releases,
        )
    except LookupError as exc:
        reply["error"] = {"code": -32601, "message": str(exc)}
    except ValueError as exc:
        reply["error"] = {"code": -32602, "message": str(exc)}
    except Exception as exc:
        reply["error"] = {"code": -32603, "message": f"CodexMCP internal error: {exc}"}
    flushed = False
    try:
        _write_stdout(reply)
        flushed = "result" in reply
    finally:
        for release in releases:
            agy_bridge.finish_restart(release, go=flushed)


def _uses_fast_lane(message: dict[str, Any]) -> bool:
    params = message.get("params")
    if not isinstance(params, dict) or not isinstance(params.get("name"), str):
        return True
    name = resolve_public_tool_name(params["name"])
    if name in FAST_TOOLS:
        return True
    args = params.get("arguments")
    if not isinstance(args, dict):
        args = {}
    if name == "codex_task_status":
        wait_sec = args.get("wait_sec", 0)
        return isinstance(wait_sec, bool) or not isinstance(wait_sec, (int, float)) or not wait_sec > 0
    if name == "codex_wave_status":
        wait_sec = args.get("wait_sec", 0)
        cancel = args.get("cancel", False) is True
        return not cancel and (isinstance(wait_sec, bool) or not isinstance(wait_sec, (int, float)) or not wait_sec > 0)
    if name in {"codex_manage_threads", "codex_app_threads"}:
        return args.get("action") in ("list", "close")
    if name == "codex_app_health":
        return args.get("ui_bundle") is not None
    return False


def main(argv: list[str] | None = None) -> int:
    cli_args = sys.argv[1:] if argv is None else argv
    if "--check-update" in cli_args:
        report = check_for_updates(REPO_ROOT, fetch=True)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report.get("ok") else 1
    if "--update" in cli_args:
        report = apply_update(REPO_ROOT)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report.get("ok") else 1

    client = CodexAppServerClient()
    if "--doctor" in cli_args:
        report = client.run_doctor()
        print(json.dumps(report, indent=2))
        return 0 if report["ok"] else 1

    handoff_workers = 8
    handoff_slots = threading.BoundedSemaphore(handoff_workers)
    agy_workers = 2
    agy_slots = threading.BoundedSemaphore(agy_workers)
    agy_bridge = AgyBridge(
        client.has_active_codex_work,
        reserve_restart=client.reserve_agy_restart_window,
        release_restart=client.release_agy_restart_window,
    )
    agy_quota_provider = _cached_agy_quota_provider(agy_bridge)
    client.agy_quota_provider = agy_quota_provider
    with (
        ThreadPoolExecutor(max_workers=6, thread_name_prefix="mcp-fast") as fast_pool,
        ThreadPoolExecutor(max_workers=8, thread_name_prefix="mcp-work") as work_pool,
        ThreadPoolExecutor(max_workers=handoff_workers, thread_name_prefix="mcp-handoff") as handoff_pool,
        ThreadPoolExecutor(max_workers=agy_workers, thread_name_prefix="mcp-agy") as agy_pool,
    ):
        try:
            agy_bridge.start_background()
            agy_quota_provider()
            client.start_recovery_watcher_if_needed()
            for raw_line in sys.stdin.buffer:
                request_received_at = time.monotonic()
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    _write_stdout(
                        {
                            "jsonrpc": "2.0",
                            "id": None,
                            "error": {"code": -32700, "message": "Invalid JSON."},
                        }
                    )
                    continue

                if not isinstance(message, dict) or "id" not in message:
                    continue

                if message.get("method") == "tools/call":
                    params = message.get("params")
                    name = resolve_public_tool_name(params.get("name")) if isinstance(params, dict) else None
                    if name is None:
                        # Reject stale and unknown names even when execution lanes are saturated.
                        _dispatch_request(client, message, request_received_at)
                    elif name in AGY_INTERNAL_TOOLS:
                        if agy_slots.acquire(blocking=False):
                            future = agy_pool.submit(_dispatch_request, client, message, request_received_at, agy_bridge)
                            future.add_done_callback(lambda _: agy_slots.release())
                        else:
                            _write_stdout({
                                "jsonrpc": "2.0", "id": message["id"],
                                "result": {"isError": True, "content": [{
                                    "type": "text", "text": "AGY lane is full. Retry shortly.",
                                }]},
                            })
                    elif name in HANDOFF_TOOLS:
                        if not handoff_slots.acquire(blocking=False):
                            _write_stdout({
                                "jsonrpc": "2.0", "id": message["id"],
                                "result": {"isError": True, "content": [{
                                    "type": "text", "text": "Codex execution lane is full. Retry when a slot is available.",
                                }]},
                            })
                        else:
                            future = handoff_pool.submit(_dispatch_request, client, message, request_received_at)
                            future.add_done_callback(lambda _: handoff_slots.release())
                    else:
                        pool = fast_pool if _uses_fast_lane(message) else work_pool
                        pool.submit(_dispatch_request, client, message, request_received_at)
                else:
                    _dispatch_request(client, message, request_received_at)
        finally:
            try:
                agy_bridge.close()
            finally:
                client.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
