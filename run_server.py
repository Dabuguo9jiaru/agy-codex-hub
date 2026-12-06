"""Zero-dependency Python stdio MCP server bridging Antigravity to local Codex."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import threading
from typing import Any

from codex_mcp import CodexAppServerClient, __version__
from codex_mcp.prefs import PREFS_UPDATE_SCHEMA, validate_session_key
from codex_mcp.routing import EXECUTION_TRACKS, get_routing_policy
from codex_mcp.updater import apply_update, check_for_updates


SERVER_INFO = {"name": "codex-mcp", "version": __version__}
REPO_ROOT = Path(__file__).resolve().parent

CARD_URI = "ui://codex/card.html"
SIDEBAR_URI = "ui://codex/sidebar.html"
DASHBOARD_URI = "ui://codex/dashboard.html"
MIME_MCP_APP = "text/html;profile=mcp-app"
UI_DIST_DIR = Path(__file__).resolve().parent / "ui" / "dist"
MAX_STRUCTURED_BYTES = 512 * 1024

RESOURCES: list[dict[str, Any]] = [
    {
        "uri": SIDEBAR_URI,
        "name": "Codex Execution Status",
        "description": "Minimalist right-pane execution monitor showing live 4-state morphing particle orb, progress, and step checklist.",
        "mimeType": MIME_MCP_APP,
        "_meta": {"ui": {"prefersBorder": False}},
    },
    {
        "uri": DASHBOARD_URI,
        "name": "Codex Monitor",
        "description": "Full global dashboard for local official Codex quota (5h/weekly), token telemetry, 7-day trends, history, and threads.",
        "mimeType": MIME_MCP_APP,
        "_meta": {"ui": {"prefersBorder": False}},
    },
]

TOOLS: list[dict[str, Any]] = [
    {
        "name": "codex_list_models",
        "description": (
            "List locally available OpenAI Codex models, supported reasoning efforts, "
            "configured default model/effort, user orchestration preferences, and detected codex.exe path."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"session_key": {"type": "string"}},
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "openWorldHint": False,
        },
    },
    {
        "name": "codex_ask",
        "description": (
            "Ask local Codex a read-only question, architectural second opinion, "
            "root-cause diagnosis, or code review. Always returns the exact Codex model "
            "and reasoning effort used, plus thread_id for follow-up turns."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "minLength": 1},
                "session_key": {"type": "string"},
                "model": {"type": "string", "description": "Optional Codex model id (e.g. gpt-6.2-sol, gpt-6.2-astra)."},
                "reasoning_effort": {
                    "type": "string",
                    "enum": ["low", "medium", "high", "xhigh", "max", "ultra"],
                    "description": "Optional reasoning effort level.",
                },
                "thread_id": {"type": "string", "description": "Optional existing thread_id for multi-turn follow-up."},
                "cwd": {"type": "string", "description": "Optional working directory for read-only inspection."},
                "allow_high_cost_model": {"type": "boolean", "default": False, "description": "Allow a high-cost model for this call if the user preference guard would block it."},
                "timeout_sec": {"type": "number", "minimum": 10, "maximum": 3600, "default": 600, "description": "Idle timeout in seconds (auto-extends while Codex emits progress events)."},
            },
            "required": ["prompt"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "openWorldHint": True,
        },
    },
    {
        "name": "codex_run_task",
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
                    "enum": ["low", "medium", "high", "xhigh", "max", "ultra"],
                    "description": "Optional reasoning effort level.",
                },
                "sandbox": {
                    "type": "string",
                    "enum": ["workspace-write", "read-only"],
                    "default": "workspace-write",
                },
                "thread_id": {"type": "string", "description": "Optional existing thread_id for rework/follow-up."},
                "execution_track": {"type": "string", "enum": list(EXECUTION_TRACKS)},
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
            "openWorldHint": True,
        },
    },
    {
        "name": "codex_start_task",
        "description": (
            "Start a long-running local Codex coding task asynchronously in the background. "
            "Returns job_id immediately so progress can be polled via codex_task_status."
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
                    "enum": ["low", "medium", "high", "xhigh", "max", "ultra"],
                },
                "sandbox": {
                    "type": "string",
                    "enum": ["workspace-write", "read-only"],
                    "default": "workspace-write",
                },
                "thread_id": {"type": "string"},
                "execution_track": {"type": "string", "enum": list(EXECUTION_TRACKS)},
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
            "openWorldHint": True,
        },
    },
    {
        "name": "codex_review",
        "description": (
            "Run an isolated read-only final review in a brand-new thread against explicit acceptance criteria. "
            "Automatically collects git status, git diff, and untracked file previews, and returns structured "
            "verdict (pass/fail), blockers (【挡上线】), and suggestions (【建议】). Max 2 rounds."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "cwd": {"type": "string", "minLength": 1, "description": "Target workspace directory path."},
                "acceptance_criteria": {"type": "string", "minLength": 1, "description": "Explicit checklist of acceptance criteria to verify."},
                "session_key": {"type": "string"},
                "paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional repo-relative paths/globs to narrow review scope (omit to review all workspace changes).",
                },
                "base_ref": {"type": "string", "description": "Optional git base ref for diff (e.g. HEAD~1 or main)."},
                "model": {"type": "string", "description": "Optional Codex model id. Defaults to the user's review model or primary model."},
                "reasoning_effort": {
                    "type": "string",
                    "enum": ["low", "medium", "high", "xhigh", "max", "ultra"],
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
            "openWorldHint": True,
        },
    },
    {
        "name": "codex_generate_image",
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
                "variants": {"type": "integer", "minimum": 1, "maximum": 4, "default": 2},
                "purpose": {"type": "string", "enum": ["reference", "illustration"], "default": "illustration"},
                "model": {"type": "string"},
                "reasoning_effort": {
                    "type": "string",
                    "enum": ["low", "medium", "high", "xhigh", "max", "ultra"],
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
            "openWorldHint": True,
        },
    },
    {
        "name": "codex_task_status",
        "description": "Check the status, active Codex model/effort, progress, or final result of an async job.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "minLength": 1},
            },
            "required": ["job_id"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "openWorldHint": False,
        },
    },
    {
        "name": "codex_cancel_task",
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
            "openWorldHint": False,
        },
    },
    {
        "name": "codex_manage_threads",
        "description": "List active Codex threads, close a tracked thread, or reset the persistent app-server process.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "close", "reset"]},
                "thread_id": {"type": "string"},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "openWorldHint": False,
        },
    },
    {
        "name": "codex_open_monitor",
        "description": "Open the full global Codex Monitor dashboard showing 5h/weekly quota, model usage, tokens, 7-day trends, and call history.",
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
            "openWorldHint": False,
        },
        "_meta": {
            "ui": {"resourceUri": DASHBOARD_URI},
            "com.google.antigravity/ui": {
                "entrypoints": [
                    {"type": "global", "title": "Codex Monitor"},
                ]
            },
        },
    },
    {
        "name": "codex_open_status",
        "description": "Open the minimalist right-pane Codex execution status monitor showing only live task progress and steps.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_key": {"type": "string"},
                "adopt_session_key": {"type": "string"},
            },
            "dependentRequired": {"adopt_session_key": ["session_key"]},
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "openWorldHint": False,
        },
        "_meta": {
            "ui": {"resourceUri": SIDEBAR_URI},
            "com.google.antigravity/ui": {
                "entrypoints": [
                    {"type": "aux_pane", "title": "Codex Status"},
                ]
            },
        },
    },
    {
        "name": "codex_get_telemetry",
        "description": "App-only tool: fetch current Codex active calls, summary stats, and call history.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 60},
                "session_key": {"type": "string"},
                "session_only": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "openWorldHint": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "codex_clear_telemetry",
        "description": "App-only tool: clear persisted Codex call telemetry history.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": True,
            "openWorldHint": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "codex_app_health",
        "description": "App-only tool: inspect official local Codex protocol health, auth mode, binary path, and UI bundle status.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "openWorldHint": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "codex_app_quota",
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
            "openWorldHint": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "codex_use_reset_credit",
        "description": (
            "Use an official Codex reset credit if the user's automatic-use policy allows it. "
            "Set dry_run to check eligibility without spending a credit."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "dry_run": {"type": "boolean", "default": False},
                "reason": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "annotations": {"destructiveHint": True, "idempotentHint": False},
    },
    {
        "name": "codex_app_consume_reset_credit",
        "description": "Redeem an official Codex reset credit on the user's request.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "credit_id": {"type": "string"},
                "idempotency_key": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "annotations": {"destructiveHint": True},
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "codex_app_get_prefs",
        "description": "Read the user's Codex model, orchestration and reset-credit preferences.",
        "inputSchema": {
            "type": "object",
            "properties": {"session_key": {"type": "string"}},
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True},
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "codex_app_set_prefs",
        "description": "Update the user's Codex model, orchestration and reset-credit preferences.",
        "inputSchema": {
            **PREFS_UPDATE_SCHEMA,
            "properties": {
                **PREFS_UPDATE_SCHEMA["properties"],
                "session_key": {"type": "string"},
                "reset_session_override": {"type": "boolean"},
            },
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "codex_app_check_update",
        "description": "Check whether the antigravity-codex-mcp git repository has newer commits upstream.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "fetch": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True},
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "codex_app_apply_update",
        "description": "Safely fast-forward update antigravity-codex-mcp when the local git worktree is clean.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"destructiveHint": False, "idempotentHint": True},
        "_meta": {"ui": {"visibility": ["app"]}},
    },
]

for public_name, app_name in (("codex_list_models", "codex_app_models"), ("codex_manage_threads", "codex_app_threads")):
    public_tool = next(tool for tool in TOOLS if tool["name"] == public_name)
    TOOLS.append({**public_tool, "name": app_name, "_meta": {"ui": {"visibility": ["app"]}}})


_STDOUT_LOCK = threading.Lock()


def _write_stdout(message: dict[str, Any]) -> None:
    payload = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")
    with _STDOUT_LOCK:
        sys.stdout.buffer.write(payload)
        sys.stdout.buffer.flush()


def _bound_structured_content(data: dict[str, Any]) -> dict[str, Any]:
    encoded = json.dumps(data, ensure_ascii=False).encode("utf-8")
    if len(encoded) <= MAX_STRUCTURED_BYTES:
        return data
    bounded = dict(data)
    if isinstance(bounded.get("text"), str) and len(bounded["text"]) > 8000:
        bounded["text"] = bounded["text"][:8000] + "\n...[truncated for UI]"
    if isinstance(bounded.get("diff_stat"), str) and len(bounded["diff_stat"]) > 4000:
        bounded["diff_stat"] = bounded["diff_stat"][:4000] + "\n...[truncated]"
    return bounded


def _format_tool_output(tool_name: str, data: dict[str, Any]) -> str:
    if tool_name in {"codex_list_models", "codex_app_models"}:
        header = (
            f"[Codex Default Model: {data.get('configured_default_model') or 'unknown'} | "
            f"Default Reasoning: {data.get('configured_default_reasoning_effort') or 'unknown'} | "
            f"Binary: {data.get('codex_exe')}]"
        )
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
        return (
            f"[Codex Status | Session: {session_key} | Enabled: {enabled_str} | Mode: {mode} | "
            f"Active: {len(active)} | Today: {stats.get('today_calls', 0)} | "
            f"Total: {stats.get('total_calls', 0)} | Tokens: {stats.get('total_tokens', 0)}]"
        )
    elif tool_name == "codex_open_monitor":
        stats = data.get("stats") or {}
        active = data.get("active_calls") or []
        return (
            f"[Codex Monitor | Active: {len(active)} | "
            f"Today: {stats.get('today_calls', 0)} | Total: {stats.get('total_calls', 0)} | "
            f"Tokens: {stats.get('total_tokens', 0)}]"
        )
    elif tool_name == "codex_get_telemetry":
        stats = data.get("stats") or {}
        active = data.get("active_calls") or []
        header = (
            f"[Codex Monitor | Active: {len(active)} | "
            f"Today: {stats.get('today_calls', 0)} | Total: {stats.get('total_calls', 0)} | "
            f"Tokens: {stats.get('total_tokens', 0)}]"
        )
    elif tool_name == "codex_clear_telemetry":
        header = "[Codex Telemetry Cleared]"
    elif tool_name == "codex_app_health":
        status = "OK" if data.get("ok") else "DEGRADED"
        header = f"[Codex Health: {status} | Protocol: {data.get('protocol') or 'official'} | Auth: {data.get('auth_mode') or 'unknown'}]"
    elif tool_name == "codex_app_quota":
        p = (data.get("primary") or {}).get("remaining_percent")
        s = (data.get("secondary") or {}).get("remaining_percent")
        header = f"[Codex Quota | 5h Remaining: {p}% | Weekly Remaining: {s}%]"
    elif tool_name in {"codex_use_reset_credit", "codex_app_consume_reset_credit"}:
        status = data.get("outcome") or ("eligible" if data.get("eligible") else "ineligible")
        header = f"[Codex Reset Credit: {status}]"
    elif tool_name in {"codex_app_get_prefs", "codex_app_set_prefs"}:
        header = f"[Codex Preferences | Mode: {data.get('effective_mode')} | Model: {data.get('primary_model')}]"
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

    compact = {k: v for k, v in data.items() if k != "steps"}
    return f"{header}\n{json.dumps(compact, ensure_ascii=False, separators=(',', ':'))}"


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


def _call_tool(client: CodexAppServerClient, name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name in {"codex_list_models", "codex_app_models"}:
        return client.list_models(session_key=_optional_session_key(args))
    if name == "codex_ask":
        return client.ask(
            prompt=_require_str(args, "prompt"),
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
            forbidden_paths=_optional_str_list(args, "forbidden_paths"),
            task_tier=args.get("task_tier") or "complex",
            allow_high_cost_model=_optional_bool(args, "allow_high_cost_model"),
            timeout_sec=_optional_timeout(args, 7200 if start else 3600),
        )
    if name == "codex_review":
        raw_round = args.get("review_round", 1)
        if isinstance(raw_round, bool) or not isinstance(raw_round, int):
            raise ValueError("Parameter 'review_round' must be an integer (1 or 2).")
        return client.review(
            cwd=_require_str(args, "cwd"),
            acceptance_criteria=_require_str(args, "acceptance_criteria"),
            session_key=_optional_session_key(args),
            paths=_optional_str_list(args, "paths"),
            base_ref=args.get("base_ref"),
            model=args.get("model"),
            reasoning_effort=args.get("reasoning_effort"),
            allow_high_cost_model=_optional_bool(args, "allow_high_cost_model"),
            review_round=raw_round,
            timeout_sec=_optional_timeout(args, 3600),
        )
    if name == "codex_generate_image":
        raw_variants = args.get("variants", 2)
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
        return client.task_status(job_id=_require_str(args, "job_id"))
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
            if adopt_key is not None:
                if session_key is None:
                    raise ValueError("adopt_session_key requires session_key.")
                prefs = client.adopt_session_override(adopt_key, session_key)
            else:
                prefs = client.get_prefs(session_key=session_key)
            snapshot = client.get_telemetry(limit=limit, session_key=session_key, session_only=True)
            return {**snapshot, "session_key": session_key, "prefs": {**prefs, "routing_policy": get_routing_policy()}}
        if name == "codex_get_telemetry":
            return client.get_telemetry(
                limit=limit, session_key=_optional_session_key(args), session_only=_optional_bool(args, "session_only")
            )
        return client.get_telemetry(limit=limit)
    if name == "codex_clear_telemetry":
        return client.clear_telemetry()
    if name == "codex_app_health":
        return client.run_doctor()
    if name == "codex_app_quota":
        return client.get_rate_limits(
            force=_optional_bool(args, "force"),
            session_key=_optional_session_key(args),
        )
    if name == "codex_use_reset_credit":
        return client.use_reset_credit(dry_run=_optional_bool(args, "dry_run"), reason=args.get("reason"))
    if name == "codex_app_consume_reset_credit":
        return client.consume_reset_credit(
            credit_id=args.get("credit_id"), idempotency_key=args.get("idempotency_key")
        )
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
    raise LookupError(f"Unknown tool: {name}")


def handle_message(client: CodexAppServerClient, message: dict[str, Any]) -> dict[str, Any]:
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
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(name, str) or not isinstance(args, dict):
            raise ValueError("Invalid tools/call parameters.")
        try:
            data = _call_tool(client, name, args)
            return {
                "content": [{"type": "text", "text": _format_tool_output(name, data)}],
                "structuredContent": _bound_structured_content(data),
            }
        except (RuntimeError, ValueError, FileNotFoundError) as exc:
            return {"isError": True, "content": [{"type": "text", "text": str(exc)}]}

    raise LookupError(f"Unknown MCP method: {method}")


def _dispatch_request(client: CodexAppServerClient, message: dict[str, Any]) -> None:
    reply: dict[str, Any] = {"jsonrpc": "2.0", "id": message["id"]}
    try:
        reply["result"] = handle_message(client, message)
    except LookupError as exc:
        reply["error"] = {"code": -32601, "message": str(exc)}
    except ValueError as exc:
        reply["error"] = {"code": -32602, "message": str(exc)}
    except Exception as exc:
        reply["error"] = {"code": -32603, "message": f"CodexMCP internal error: {exc}"}
    _write_stdout(reply)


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

    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="mcp-worker") as pool:
        for raw_line in sys.stdin.buffer:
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
                pool.submit(_dispatch_request, client, message)
            else:
                _dispatch_request(client, message)
    return 0


if __name__ == "__main__":
    sys.exit(main())
