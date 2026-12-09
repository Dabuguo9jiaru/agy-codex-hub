"""Routing policy and execution-track enforcement."""

from copy import deepcopy
from pathlib import Path, PureWindowsPath
from typing import Any

from codex_mcp.git_audit import _git_root, _has_glob, _path_for_comparison, normalize_rel_path


ROUTING_POLICY_VERSION = "v1"
TRACK_S_MAX_FILES = 2
TRACK_S_MAX_CHANGED_LINES = 80
QUOTA_GUARD_5H_PAUSE_PERCENT = 5
EXECUTION_TRACKS = ("direct", "dual_plan")

_ROUTING_POLICY = {
    "policy_version": ROUTING_POLICY_VERSION,
    "simple_owner": "antigravity",
    "quota_guard": {
        "window": "5h",
        "pause_below_or_equal_percent": QUOTA_GUARD_5H_PAUSE_PERCENT,
        "auto_resume_after_reset": True,
        "fallback_owner": "antigravity",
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
