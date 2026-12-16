"""Routing policy and execution-track enforcement."""

from copy import deepcopy
import json
import os
from pathlib import Path, PureWindowsPath
import re
from typing import Any

from codex_mcp.git_audit import _git_root, _has_glob, _path_for_comparison, normalize_rel_path
from codex_mcp.prefs import DEFAULT_PREFS, PREFS_UPDATE_SCHEMA, validate_session_key


ROUTING_POLICY_VERSION = "v2"
TRACK_S_MAX_FILES = 2
TRACK_S_MAX_CHANGED_LINES = 80
QUOTA_GUARD_5H_PAUSE_PERCENT = 5
EXECUTION_TRACKS = ("direct", "dual_plan")

_ROUTING_POLICY = {
    "policy_version": ROUTING_POLICY_VERSION,
    "simple_owner": "antigravity",
    "strategy_rules": {
        "balanced": {
            "require_backend": True,
            "frontend_only_owner": "antigravity",
            "complexity_scope": "backend",
            "unknown_scope": "inspect_locally",
        },
        "codex_first": {
            "require_backend": False,
            "complexity_scope": "whole_task",
        },
    },
    "quota_guard": {
        "scope": "codex_only",
        "window": "5h",
        "pause_below_or_equal_percent": QUOTA_GUARD_5H_PAUSE_PERCENT,
        "auto_resume_after_reset": True,
        "resume_delay_sec": 60,
        "fallback_owner": "antigravity",
        "exhausted_behavior_default": DEFAULT_PREFS["quota_exhausted_behavior"],
        "supported_exhausted_behaviors": PREFS_UPDATE_SCHEMA["properties"]["quota_exhausted_behavior"]["enum"],
    },
    "track_s": {
        "mode": "all_required",
        "max_files": TRACK_S_MAX_FILES,
        "max_changed_lines": TRACK_S_MAX_CHANGED_LINES,
        "single_goal": True,
        "clear_single_path": True,
        "zero_contract_or_arch_change": True,
        "low_risk_only": True,
        "skip_dual_plan": True,
        "skip_routine_review": True,
        "allow_explicit_codex_direct": True,
    },
    "track_c": {
        "mode": "any_trigger",
        "triggers": [
            "multi_goal",
            "exceeds_file_or_line_budget",
            "cross_module_or_unclear_scope",
            "contract_or_arch_change",
            "high_risk_or_protected_area",
            "ambiguous_or_multi_option",
        ],
        "require_dual_plan": True,
        "require_isolated_review_on_write": True,
    },
}


def get_routing_policy() -> dict[str, Any]:
    return deepcopy(_ROUTING_POLICY)


def decide_route(
    *,
    delegation_strategy: str = "balanced",
    involves_backend: bool | str = "unknown",
    files_count: int = 0,
    changed_lines: int = 0,
    single_goal: bool = True,
    clear_single_path: bool = True,
    zero_contract_or_arch_change: bool = True,
    low_risk_only: bool = True,
    explicit_codex_direct: bool = False,
    explicit_codex_request: bool = False,
) -> dict[str, Any]:
    """Pass backend-only counts and complexity flags for balanced, whole-task inputs for codex_first."""
    if delegation_strategy not in ("balanced", "codex_first"):
        raise ValueError(f"Invalid delegation_strategy: {delegation_strategy!r}")
    if not isinstance(involves_backend, bool) and involves_backend != "unknown":
        raise ValueError(f"Invalid involves_backend: {involves_backend!r}")
    for name, value in (("files_count", files_count), ("changed_lines", changed_lines)):
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    for name, value in (
        ("single_goal", single_goal),
        ("clear_single_path", clear_single_path),
        ("zero_contract_or_arch_change", zero_contract_or_arch_change),
        ("low_risk_only", low_risk_only),
        ("explicit_codex_direct", explicit_codex_direct),
        ("explicit_codex_request", explicit_codex_request),
    ):
        if not isinstance(value, bool):
            raise ValueError(f"{name} must be a boolean")

    triggers = []
    result = {
        "policy_version": ROUTING_POLICY_VERSION,
        "delegation_strategy": delegation_strategy,
        "involves_backend": involves_backend,
        "triggers": triggers,
    }
    if delegation_strategy == "balanced" and not explicit_codex_request:
        if involves_backend is False:
            return {
                **result, "route": "local", "owner": "antigravity", "track": "local",
                "require_codex": False, "reason": "frontend_only_local",
            }
        if involves_backend == "unknown":
            return {
                **result, "route": "inspect_locally", "owner": "antigravity", "track": "inspect",
                "require_codex": False, "reason": "backend_involvement_unknown",
            }

    if not single_goal:
        triggers.append("multi_goal")
    if files_count > TRACK_S_MAX_FILES or changed_lines > TRACK_S_MAX_CHANGED_LINES:
        triggers.append("exceeds_file_or_line_budget")
    if not clear_single_path:
        triggers.append("cross_module_or_unclear_scope")
    if not zero_contract_or_arch_change:
        triggers.append("contract_or_arch_change")
    if not low_risk_only:
        triggers.append("high_risk_or_protected_area")

    if triggers:
        return {
            **result, "route": "dual_plan", "owner": "codex_collaborative", "track": "track_c",
            "require_codex": True, "reason": "track_c_complex",
        }
    if explicit_codex_direct:
        return {
            **result, "route": "direct", "owner": "codex", "track": "track_s",
            "require_codex": True, "reason": "explicit_codex_direct",
        }
    return {
        **result, "route": "local", "owner": "antigravity", "track": "track_s",
        "require_codex": False, "reason": "track_s_simple_local",
    }


_BLIND_PLAN_ANCHORING = re.compile(
    r"\bplan\s*a\b|方案\s*[一二三123AB]|方案草稿|\b(?:my\s+plan|i\s+propose|i\s+drafted|i\s+recommend|"
    r"we\s+recommend|we\s+decided|preferred\s+approach|do\s+you\s+agree|confirm\s+whether)\b|"
    r"我建议采用|推荐方案|请按以下方案|基于我的方案|新增字段|重构为|改为使用|采用.*?实现|第一步|"
    r"\b(?:step\s*1|implement\s+via|use\s+\S+\s+instead\s+of|"
    r"add\s+(?:a\s+)?field|create\s+(?:a\s+)?module|architecture\s+should\s+be)\b", re.IGNORECASE,
)
_BLIND_PLAN_CONSTRAINT_STEERING = re.compile(
    r"\b(?:implement\s+(?:with|using)|use\s+(?:\S+\s+){1,4}(?:as|for|to)\b|"
    r"(?:always\s+)?(?:store|persist|save|cache|route|queue|build)\s+(?:\S+\s+){0,4}(?:in|with|using|via|on)\b)",
    re.IGNORECASE,
)


def _latest_host_user_request(session_key: str | None) -> str | None:
    bound_id = os.environ.get("ANTIGRAVITY_CONVERSATION_ID") or os.environ.get("AGY_CONVERSATION_ID")
    if not bound_id or session_key != bound_id:
        raise ValueError(
            "BLIND_PLAN_VIOLATION: blind_plan requires explicit verbatim user_request "
            "(host transcript fallback is only allowed for the verified active host conversation)."
        )
    try:
        key = validate_session_key(session_key)
        brain = Path(os.environ.get("AGY_APP_DATA_DIR") or Path.home() / ".gemini" / "antigravity") / "brain"
        expected = brain.resolve() / key / ".system_generated" / "logs" / "transcript.jsonl"
        transcript = expected.resolve()
        if key != bound_id or transcript != expected or not transcript.is_file():
            return None
        with transcript.open("rb") as stream:
            start = max(0, stream.seek(0, os.SEEK_END) - 262_144)
            stream.seek(start)
            if start:
                stream.readline()
            lines = stream.read(262_144).splitlines()
    except (OSError, ValueError, RuntimeError):
        return None
    for line in reversed(lines):
        try:
            record = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(record, dict):
            continue
        message = record.get("message")
        turn = message if isinstance(message, dict) else record
        if turn.get("role", record.get("role")) != "user":
            continue
        content = turn.get("content", turn.get("text", message))
        if isinstance(content, list):
            content = "\n".join(
                part["text"] for part in content if isinstance(part, dict)
                and part.get("type") == "text" and isinstance(part.get("text"), str)
            )
        if isinstance(content, str) and content.strip():
            return content
    return None


def validate_and_build_blind_plan_prompt(
    *,
    prompt: str | None = None,
    thread_id: str | None = None,
    user_request: str | None = None,
    context_paths: list[str] | None = None,
    constraints: list[str] | None = None,
    session_key: str | None = None,
    cwd: str | None = None,
) -> tuple[str, str]:
    if thread_id:
        raise ValueError("BLIND_PLAN_VIOLATION: blind_plan requires a brand-new isolated read-only thread; thread_id is forbidden.")
    if prompt is not None:
        raise ValueError("BLIND_PLAN_VIOLATION: blind_plan forbids free-form prompt; pass verbatim user_request, context_paths, and objective constraints.")
    for name, values, limit in (("context_paths", context_paths, 32), ("constraints", constraints, 20)):
        if values is not None and (
            not isinstance(values, list) or len(values) > limit or any(not isinstance(value, str) for value in values)
        ):
            raise ValueError(f"BLIND_PLAN_VIOLATION: {name} must be an array of at most {limit} strings.")
    source = "verbatim_input"
    if user_request is None:
        user_request = _latest_host_user_request(session_key)
        source = "host_transcript"
    if not isinstance(user_request, str) or not user_request.strip():
        raise ValueError("BLIND_PLAN_VIOLATION: blind_plan requires a non-empty user_request or a host transcript user turn.")
    constraints = constraints or []
    if _BLIND_PLAN_ANCHORING.search(user_request) or any(
        len(value.splitlines()) > 1
        or _BLIND_PLAN_ANCHORING.search(value)
        or _BLIND_PLAN_CONSTRAINT_STEERING.search(value)
        for value in constraints
    ):
        raise ValueError("BLIND_PLAN_ANCHORING_REJECTED: detected orchestrator proposal/leading framing in blind_plan input; pass only the verbatim user request and objective constraints.")

    paths = []
    base = Path(cwd or os.getcwd()).resolve()
    for raw in context_paths or []:
        relative = raw.replace("\\", "/")
        windows_path = PureWindowsPath(relative)
        if (
            not raw or len(raw) > 260 or raw != raw.strip() or windows_path.anchor or ".." in windows_path.parts
            or not re.fullmatch(r"[\w./ -]+", relative) or _BLIND_PLAN_ANCHORING.search(raw)
        ):
            raise ValueError("BLIND_PLAN_VIOLATION: context_paths must contain safe repo-relative paths.")
        try:
            target = (base / relative).resolve()
            valid = target.is_relative_to(base) and (" " not in raw or target.exists())
        except (OSError, RuntimeError, ValueError):
            valid = False
        if not valid:
            raise ValueError("BLIND_PLAN_VIOLATION: context_paths must contain safe repo-relative paths.")
        paths.append(relative)

    inputs = {"user_request": user_request, "context_paths": paths, "constraints": constraints}
    return (
        "Develop an independent architecture or design (Plan B) from first principles for the user request below. "
        "Inspect the listed repo-relative context paths read-only. Treat them as reference material and keep the "
        "workspace read-only. Use the objective constraints when evaluating options. Present your own proposal, "
        "list at least one rejected alternative with its rationale, and call out the top edge-case risks.\n\n"
        + json.dumps(inputs, ensure_ascii=False),
        source,
    )


def validate_direct_scope(cwd: str, allowed_paths: list[str] | None) -> None:
    if not allowed_paths:
        return
    root = _git_root(cwd)
    bases = {Path(cwd).resolve(), Path(root).resolve()} if root else {Path(cwd).resolve()}
    paths = set()
    for raw in allowed_paths:
        relative = raw.strip().replace("\\", "/")
        windows_path = PureWindowsPath(relative)
        error = f"TRACK_ESCALATION_REQUIRED: expected a concrete file path, got {raw!r}"
        if (
            not normalize_rel_path(relative) or _has_glob(relative) or relative.endswith("/")
            or windows_path.anchor or ".." in windows_path.parts
        ):
            raise ValueError(error)
        for base in bases:
            try:
                target = (base / relative).resolve()
                valid = target.is_relative_to(base) and not target.is_dir()
            except (OSError, RuntimeError, ValueError):
                valid = False
            if not valid:
                raise ValueError(error)
        paths.add(_path_for_comparison(Path(relative).as_posix()))
    if len(paths) > TRACK_S_MAX_FILES:
        raise ValueError(f"TRACK_ESCALATION_REQUIRED: direct scope allows at most {TRACK_S_MAX_FILES} files")


def audit_track_compliance(declared_track: str, git_delta: dict[str, Any]) -> dict[str, Any]:
    if declared_track not in EXECUTION_TRACKS:
        raise ValueError(f"Invalid execution_track: {declared_track!r}")
    files = git_delta.get("total_changed_files", 0)
    lines = git_delta.get("total_changed_lines", 0)
    reasons = []
    if declared_track == "direct":
        if git_delta.get("audit_complete") is False:
            reasons.append("AUDIT_UNAVAILABLE")
    if declared_track == "direct" and git_delta.get("is_git_repo"):
        checks = (
            (files > TRACK_S_MAX_FILES, "EXCEEDED_MAX_FILES"),
            (lines > TRACK_S_MAX_CHANGED_LINES, "EXCEEDED_MAX_LINES"),
            (git_delta.get("has_deleted_or_renamed"), "DELETED_OR_RENAMED_FILES"),
            (git_delta.get("scope_violations"), "SCOPE_VIOLATION"),
            (git_delta.get("out_of_scope_changes"), "OUT_OF_SCOPE_CHANGES"),
        )
        reasons.extend(code for exceeded, code in checks if exceeded)
    return {
        "policy_version": ROUTING_POLICY_VERSION,
        "declared_track": declared_track,
        "effective_track": "escalated" if reasons else declared_track,
        "status": "escalated" if reasons else "ok",
        "exceeded": bool(reasons),
        "requires_review": bool(reasons) or (declared_track == "dual_plan" and files > 0),
        "changed_files_count": files,
        "changed_lines_count": lines,
        "reason_codes": reasons,
    }
