"""Orchestration v3 deterministic capability routing, quota elasticity, and scope enforcement."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path, PureWindowsPath
from typing import Any

from codex_mcp.context_pack import (
    validate_and_build_blind_plan_prompt,
    validate_and_build_cross_exam_prompt,
)
from codex_mcp.git_audit import _git_root, _has_glob, _path_for_comparison, normalize_rel_path
from codex_mcp.prefs import (
    AUTONOMY_LEVELS,
    COLLABORATION_INTENSITIES,
    DEFAULT_PREFS,
    ELASTICITY_MODES,
    PREFS_UPDATE_SCHEMA,
)
from codex_mcp.profiles import (
    BUILTIN_PROFILES,
    COLLABORATION_PATTERNS,
    PROFILE_ID_PATTERN,
    RISK_LEVELS,
    ProfileStore,
    parse_agy_recommendation,
    resolve_profile_two_stage,
)


ROUTING_POLICY_VERSION = "v3"
TRACK_S_MAX_FILES = 2
TRACK_S_MAX_CHANGED_LINES = 80
QUOTA_GUARD_5H_PAUSE_PERCENT = 5
EXECUTION_TRACKS = ("direct", "dual_plan", "wave")
EFFORT_LADDER = ("low", "medium", "high", "xhigh", "max", "ultra")
MAX_WAVE_SUBTASKS = 6

_ROUTING_POLICY: dict[str, Any] = {
    "policy_version": ROUTING_POLICY_VERSION,
    "schema_version": 4,
    "simple_owner": "antigravity",
    "collaboration_patterns": list(COLLABORATION_PATTERNS),
    "collaboration_intensities": list(COLLABORATION_INTENSITIES),
    "autonomy_levels": list(AUTONOMY_LEVELS),
    "agy_model_policy": "hybrid_hint_and_subagent",
    "builtin_profiles": [p["id"] for p in BUILTIN_PROFILES],
    "quota_elasticity": {
        "default_enabled": False,
        "default_mode": "balanced",
        "supported_modes": list(ELASTICITY_MODES),
        "zones": {
            "green": {"min_5h_remaining_exclusive": 50, "min_weekly_remaining_exclusive": 25},
            "amber": {"min_5h_remaining_exclusive": 20, "min_weekly_remaining_exclusive": 10},
            "red": {"max_5h_remaining_inclusive": 20, "max_weekly_remaining_inclusive": 10},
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
    "simple_gate": {
        "mode": "all_required",
        "max_files": TRACK_S_MAX_FILES,
        "max_changed_lines": TRACK_S_MAX_CHANGED_LINES,
        "single_goal": True,
        "low_risk_only": True,
        "allow_explicit_codex_direct": True,
    },
    "wave_dag": {
        "min_subtasks_auto": 2,
        "max_subtasks": MAX_WAVE_SUBTASKS,
        "require_contract_lock": True,
        "require_disjoint_write_scopes": True,
    },
    "verification": {
        "require_evidence_packet": True,
        "cross_model_preferred": True,
        "max_review_rounds": 2,
    },
}


def get_routing_policy() -> dict[str, Any]:
    return deepcopy(_ROUTING_POLICY)


def _step_effort(effort: str, delta: int) -> str:
    if effort == "persistent":
        return "persistent" if delta >= 0 else "xhigh"
    if effort not in EFFORT_LADDER:
        return effort
    idx = EFFORT_LADDER.index(effort)
    new_idx = max(0, min(len(EFFORT_LADDER) - 1, idx + delta))
    return EFFORT_LADDER[new_idx]


def _effort_min(a: str, b: str) -> str:
    if a == "persistent":
        return b
    if b == "persistent":
        return a
    if a in EFFORT_LADDER and b in EFFORT_LADDER:
        return a if EFFORT_LADDER.index(a) <= EFFORT_LADDER.index(b) else b
    return a


def _effort_max(a: str, b: str) -> str:
    if a == "persistent" or b == "persistent":
        return "persistent"
    if a in EFFORT_LADDER and b in EFFORT_LADDER:
        return a if EFFORT_LADDER.index(a) >= EFFORT_LADDER.index(b) else b
    return a


def _classify_quota_zone(
    codex_5h: float | int | None,
    codex_weekly: float | int | None,
) -> str:
    values = [v for v in (codex_5h, codex_weekly) if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if not values:
        return "unknown"
    c5 = float(codex_5h) if isinstance(codex_5h, (int, float)) and not isinstance(codex_5h, bool) else 100.0
    cw = float(codex_weekly) if isinstance(codex_weekly, (int, float)) and not isinstance(codex_weekly, bool) else 100.0
    if c5 <= 20.0 or cw <= 10.0:
        return "red"
    if c5 <= 50.0 or cw <= 25.0:
        return "amber"
    return "green"


def compute_elastic_effort(
    *,
    base_efforts: dict[str, str],
    profile_effort_curve: dict[str, dict[str, str]],
    risk_level: str,
    mode: str = "auto",
    manual_effort: str | None = None,
    quota_elasticity: dict[str, Any] | None = None,
    codex_5h_remaining: float | int | None = None,
    codex_weekly_remaining: float | int | None = None,
    agy_5h_remaining: float | int | None = None,
    playbook_hints: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute stage reasoning efforts tempered by profile risk, live quota watermarks, and playbook feedback."""
    if mode == "manual":
        fixed = manual_effort or "medium"
        return {
            "mode": "manual",
            "efforts": {"plan": fixed, "execute": fixed, "review": fixed},
            "quota_zone": _classify_quota_zone(codex_5h_remaining, codex_weekly_remaining),
            "elasticity_applied": False,
            "reasons": ["manual_mode_fixed_effort"],
            "workload_shift_hint": None,
        }

    elastic_cfg = quota_elasticity if isinstance(quota_elasticity, dict) else {"enabled": False, "mode": "balanced"}
    elastic_enabled = bool(elastic_cfg.get("enabled", False))
    elastic_mode = str(elastic_cfg.get("mode") or "balanced")
    if elastic_mode not in ELASTICITY_MODES:
        elastic_mode = "balanced"

    reasons: list[str] = []
    efforts = {stage: base_efforts.get(stage) or "medium" for stage in ("plan", "execute", "review")}
    if elastic_enabled and risk_level in ("low", "high"):
        curve = profile_effort_curve.get(risk_level) or profile_effort_curve.get("medium") or {
            "plan": "medium", "execute": "high", "review": "medium",
        }
        choose = _effort_min if risk_level == "low" else _effort_max
        for stage, user_base in efforts.items():
            efforts[stage] = choose(user_base, curve.get(stage) or user_base)

    if isinstance(playbook_hints, dict) and playbook_hints.get("elevate_review_effort"):
        efforts["review"] = _step_effort(efforts["review"], +1)
        reasons.append("playbook_elevated_review_effort")

    quota_zone = _classify_quota_zone(codex_5h_remaining, codex_weekly_remaining)
    elasticity_applied = False
    if elastic_enabled:
        if quota_zone == "amber":
            if elastic_mode == "conservative" and risk_level != "high":
                for st in ("plan", "execute", "review"):
                    efforts[st] = _step_effort(efforts[st], -1)
                elasticity_applied = True
                reasons.append("amber_quota_conservative_trim")
            elif elastic_mode == "balanced":
                if risk_level == "low":
                    for st in ("plan", "execute", "review"):
                        efforts[st] = _step_effort(efforts[st], -1)
                    elasticity_applied = True
                    reasons.append("amber_quota_low_risk_trim")
                elif risk_level == "medium":
                    efforts["plan"] = _step_effort(efforts["plan"], -1)
                    efforts["review"] = _step_effort(efforts["review"], -1)
                    elasticity_applied = True
                    reasons.append("amber_quota_medium_plan_review_trim")
        elif quota_zone == "red":
            if risk_level == "low":
                for st in ("plan", "execute", "review"):
                    efforts[st] = "low"
                elasticity_applied = True
                reasons.append("red_quota_low_risk_floor")
            elif risk_level == "medium":
                step = -2 if elastic_mode == "conservative" else -1
                for st in ("plan", "execute", "review"):
                    efforts[st] = _step_effort(efforts[st], step)
                elasticity_applied = True
                reasons.append("red_quota_medium_trim")
            elif risk_level == "high" and elastic_mode == "conservative":
                efforts["plan"] = _step_effort(efforts["plan"], -1)
                efforts["execute"] = _step_effort(efforts["execute"], -1)
                elasticity_applied = True
                reasons.append("red_quota_high_conservative_trim")

    workload_shift_hint: str | None = None
    if (
        isinstance(agy_5h_remaining, (int, float))
        and not isinstance(agy_5h_remaining, bool)
        and agy_5h_remaining <= 25
        and isinstance(codex_5h_remaining, (int, float))
        and not isinstance(codex_5h_remaining, bool)
        and codex_5h_remaining > 50
    ):
        workload_shift_hint = "agy_low_codex_healthy_prefer_codex_for_heavy_synthesis"
    elif quota_zone == "red":
        workload_shift_hint = "codex_red_zone_reserve_codex_for_critical_path_and_review"

    return {
        "mode": mode,
        "efforts": efforts,
        "quota_zone": quota_zone,
        "elasticity_applied": elasticity_applied,
        "reasons": reasons,
        "workload_shift_hint": workload_shift_hint,
    }


def _human_checkpoints_for(autonomy_level: str, *, needs_ambiguity_gate: bool, pattern: str) -> list[str]:
    points: list[str] = []
    if needs_ambiguity_gate:
        points.append("ambiguity_gate")
    if pattern == "solo_fast":
        points.append("final_acceptance_before_push")
        return points
    if autonomy_level == "autopilot":
        points.append("final_acceptance_before_push")
    elif autonomy_level == "checkpoint":
        points.extend(["plan_or_contract_signoff", "final_acceptance_before_push"])
    else:  # copilot
        points.append("plan_signoff")
        if pattern == "wave_dag":
            points.append("wave_split_signoff")
        points.extend(["review_signoff", "final_acceptance_before_push"])
    return points


def decide_route(
    *,
    task_summary: str = "",
    codex_enabled: bool = True,
    profile_hint: str | None = None,
    default_profile: str = "auto",
    collaboration_intensity: str = "standard",
    autonomy_level: str = "checkpoint",
    mode: str = "auto",
    manual_effort: str | None = None,
    auto_effort_by_stage: dict[str, str] | None = None,
    quota_elasticity: dict[str, Any] | None = None,
    profile_model_overrides: dict[str, dict[str, str]] | None = None,
    target_paths: list[str] | None = None,
    estimated_files: int = 0,
    estimated_lines: int = 0,
    subtask_count: int = 1,
    risk_level: str = "low",
    risk_signals: list[str] | None = None,
    needs_agy_capabilities: list[str] | None = None,
    needs_codex_capabilities: list[str] | None = None,
    explicit_pattern: str | None = None,
    explicit_codex_direct: bool = False,
    codex_5h_remaining: float | int | None = None,
    codex_weekly_remaining: float | int | None = None,
    agy_5h_remaining: float | int | None = None,
    playbook_hints: dict[str, Any] | None = None,
    cwd: str | None = None,
    has_git_repo: bool | None = None,
    profile_store: ProfileStore | None = None,
) -> dict[str, Any]:
    """Deterministic v3 router: resolves Domain Profile, two-stage workflow, intensity, elasticity, and checkpoints."""
    if not isinstance(codex_enabled, bool):
        raise ValueError("codex_enabled must be a boolean")
    if collaboration_intensity not in COLLABORATION_INTENSITIES:
        raise ValueError(f"Invalid collaboration_intensity: {collaboration_intensity!r}")
    if autonomy_level not in AUTONOMY_LEVELS:
        raise ValueError(f"Invalid autonomy_level: {autonomy_level!r}")
    if risk_level not in RISK_LEVELS:
        raise ValueError(f"Invalid risk_level: {risk_level!r}")
    if explicit_pattern is not None and explicit_pattern not in COLLABORATION_PATTERNS:
        raise ValueError(f"Invalid explicit_pattern: {explicit_pattern!r}")
    if not isinstance(explicit_codex_direct, bool):
        raise ValueError("explicit_codex_direct must be a boolean")
    for name, val in (
        ("estimated_files", estimated_files),
        ("estimated_lines", estimated_lines),
        ("subtask_count", subtask_count),
    ):
        if not isinstance(val, int) or isinstance(val, bool) or val < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    if subtask_count == 0:
        subtask_count = 1
    if default_profile not in ("auto", "none") and (
        not isinstance(default_profile, str) or not PROFILE_ID_PATTERN.fullmatch(default_profile.strip())
    ):
        raise ValueError(f"Invalid default_profile: {default_profile!r}")

    store = profile_store or ProfileStore()
    if has_git_repo is None and cwd:
        has_git_repo = _git_root(cwd) is not None
    profile, match_meta = store.resolve_profile(
        task_summary=task_summary,
        profile_hint=profile_hint,
        default_profile=default_profile,
        target_paths=target_paths,
        cwd=cwd,
        has_git_repo=has_git_repo,
    )

    signals = [s.strip().lower() for s in (risk_signals or []) if isinstance(s, str) and s.strip()]
    agy_caps = [s.strip().lower() for s in (needs_agy_capabilities or []) if isinstance(s, str) and s.strip()]
    codex_caps = [s.strip().lower() for s in (needs_codex_capabilities or []) if isinstance(s, str) and s.strip()]
    profile_risk = profile.get("risk_rules") or {}
    always_escalate = {s.lower() for s in (profile_risk.get("always_escalate_signals") or [])}

    triggers: list[str] = []
    effective_risk = risk_level
    risk_rank = {"low": 0, "medium": 1, "high": 2}
    if risk_rank[profile.get("risk_floor", "low")] > risk_rank[effective_risk]:
        effective_risk = profile["risk_floor"]
        triggers.append(f"profile_risk_floor:{effective_risk}")

    hit_escalate = [s for s in signals if s in always_escalate]
    if hit_escalate:
        effective_risk = "high"
        triggers.append("high_risk_signal:" + ",".join(hit_escalate))
    if "ambiguous_requirements" in signals:
        triggers.append("ambiguous_requirements")
    if "multi_option_tradeoff" in signals:
        triggers.append("multi_option_tradeoff")
        if effective_risk == "low":
            effective_risk = "medium"
    if "public_contract" in signals or "contract_or_arch_change" in signals:
        triggers.append("contract_or_arch_change")
        if effective_risk == "low":
            effective_risk = "medium"

    simple_max_files = int(profile_risk.get("simple_max_files", TRACK_S_MAX_FILES))
    simple_max_lines = int(profile_risk.get("simple_max_lines", TRACK_S_MAX_CHANGED_LINES))
    if subtask_count >= 2:
        triggers.append("multi_subtask_dag_eligible")
    if estimated_files > simple_max_files or estimated_lines > simple_max_lines:
        triggers.append("exceeds_simple_budget")

    profile_ov = (profile_model_overrides or {}).get(profile["id"]) if isinstance(profile_model_overrides, dict) else None
    two_stage = resolve_profile_two_stage(profile, profile_ov)
    profile_stage_efforts = {
        "plan": two_stage["design"].get("codex_effort"),
        "execute": two_stage["delivery"].get("codex_effort"),
        "review": two_stage["delivery"].get("review_codex_effort"),
    }
    base_efforts = dict(auto_effort_by_stage or {})
    base_efforts.update({stage: effort for stage, effort in profile_stage_efforts.items() if effort})
    effort_budget = compute_elastic_effort(
        base_efforts=base_efforts,
        profile_effort_curve=profile.get("effort_curve") or {},
        risk_level=effective_risk,
        mode=mode,
        manual_effort=manual_effort,
        quota_elasticity=quota_elasticity,
        codex_5h_remaining=codex_5h_remaining,
        codex_weekly_remaining=codex_weekly_remaining,
        agy_5h_remaining=agy_5h_remaining,
        playbook_hints=playbook_hints,
    )

    efforts = effort_budget["efforts"]
    verification = profile.get("verification") or {}
    base_ver_mode = verification.get("mode", "code_diff")
    ver_mode = "artifact_rubric" if (base_ver_mode == "code_diff" and has_git_repo is False) else base_ver_mode

    needs_ambiguity_gate = (
        "ambiguous_requirements" in signals
        or (subtask_count >= 3 and autonomy_level != "autopilot" and effective_risk != "low")
    )

    # Gate 1: Codex disabled -> always solo_fast local
    if not codex_enabled:
        pattern = "solo_fast"
        owner = "antigravity"
        track = "local"
        require_codex = False
        reason = "codex_disabled_local"
    elif explicit_pattern is not None:
        pattern = explicit_pattern
        if pattern == "solo_fast":
            owner = "codex" if explicit_codex_direct else "antigravity"
            track = "direct" if explicit_codex_direct else "local"
            require_codex = explicit_codex_direct
        elif pattern == "wave_dag":
            owner = "collaborative"
            track = "wave"
            require_codex = True
        else:
            owner = "collaborative"
            track = "dual_plan"
            require_codex = True
        reason = f"explicit_pattern:{pattern}"
    else:
        is_simple = (
            effective_risk == "low"
            and subtask_count <= 1
            and estimated_files <= simple_max_files
            and estimated_lines <= simple_max_lines
            and not triggers
            and not codex_caps
        )
        if is_simple:
            if explicit_codex_direct:
                pattern = "solo_fast"
                owner = "codex"
                track = "direct"
                require_codex = True
                reason = "explicit_codex_direct"
            else:
                pattern = "solo_fast"
                owner = "antigravity"
                track = "local"
                require_codex = False
                reason = "simple_low_risk_local"
        elif subtask_count >= 2:
            pattern = "wave_dag"
            owner = "collaborative"
            track = "wave"
            require_codex = True
            reason = "multi_subtask_parallel_wave"
        elif (
            effective_risk == "high"
            or "multi_option_tradeoff" in signals
            or "contract_or_arch_change" in triggers
        ):
            pattern = "adversarial_codesign"
            owner = "collaborative"
            track = "dual_plan"
            require_codex = True
            reason = "high_risk_or_tradeoff_codesign"
        elif agy_caps and not codex_caps and effective_risk == "low" and not triggers and estimated_files <= 3 and collaboration_intensity != "strict":
            pattern = "solo_fast"
            owner = "antigravity"
            track = "local"
            require_codex = False
            reason = "agy_native_only_local"
        else:
            pattern = profile.get("default_pattern", "spec_split_parallel")
            owner = "collaborative"
            track = "wave" if pattern == "wave_dag" else "dual_plan"
            require_codex = True
            reason = f"profile_default:{profile['id']}:{pattern}"

    design_audit_required = require_codex and pattern != "solo_fast" and (
        collaboration_intensity == "strict"
        or (collaboration_intensity == "standard" and (effective_risk in {"medium", "high"} or estimated_files >= 3 or "contract_or_arch_change" in triggers or "multi_option_tradeoff" in signals))
        or (collaboration_intensity == "light" and effective_risk == "high")
    )
    require_blind_plan = require_codex and (
        pattern == "adversarial_codesign"
        or (pattern == "wave_dag" and (effective_risk == "high" or "multi_option_tradeoff" in signals))
    )
    enable_cross_exam = require_blind_plan and (
        effective_risk == "high" or "multi_option_tradeoff" in signals or "contract_or_arch_change" in triggers
    )
    require_contract_lock = require_codex and pattern in {"spec_split_parallel", "wave_dag", "adversarial_codesign"}
    require_verifier_tests = bool((playbook_hints or {}).get("require_verifier_tests")) or (
        base_ver_mode in {"code_diff", "repro_test", "threat_model"} and effective_risk in {"medium", "high"}
    )
    if not require_codex or pattern == "solo_fast":
        review_required = False
        dual_track_review = False
    elif collaboration_intensity == "light":
        # Light intensity: AGY verifies locally, skipping second-track Codex xhigh review (except high-risk security floor)
        review_required = effective_risk == "high" and profile["id"] == "security_audit"
        dual_track_review = review_required
    elif collaboration_intensity == "strict":
        review_required = True
        dual_track_review = True
    else:  # standard
        review_required = True
        dual_track_review = True
    human_checkpoints = _human_checkpoints_for(
        autonomy_level, needs_ambiguity_gate=needs_ambiguity_gate, pattern=pattern,
    )

    next_steps: list[str] = []
    if needs_ambiguity_gate:
        next_steps.append("Resolve 1-3 irreversible requirement ambiguities with the user before dispatching models.")
    if not require_codex:
        next_steps.append("Execute directly and locally on Antigravity; verify and report locally before push.")
    else:
        d_cfg = two_stage["design"]
        dl_cfg = two_stage["delivery"]
        next_steps.append(
            f"Stage 1 (Design): AGY [{d_cfg['agy_model']}] drafts focused spec ({d_cfg['draft_task_en']})."
        )
        if design_audit_required:
            next_steps.append(
                f"Stage 1 (Audit): Run read-only codex-ask(profile_id='{profile['id']}', model='{d_cfg['codex_model']}', reasoning_effort='{efforts['plan']}') for {d_cfg['audit_task_en']}, then AGY locks final spec."
            )
        if pattern == "wave_dag":
            next_steps.append(
                f"Stage 2 (Develop): Fan out disjoint subtasks via codex-dispatch-wave(profile_id='{profile['id']}') with reasoning_effort='{efforts['execute']}' per subtask under the locked spec."
            )
        elif dl_cfg.get("execute_owner") == "antigravity":
            next_steps.append(
                f"Stage 2 (Develop): {dl_cfg['execute_task_en']} — AGY [{d_cfg['agy_model']}] leads primary output; dispatch bounded work-order execution/verification to Codex [{dl_cfg['codex_model']}/{efforts['execute']}] as needed."
            )
        else:
            next_steps.append(
                f"Stage 2 (Develop): Delegate core implementation to Codex [{dl_cfg['codex_model']}/{efforts['execute']}] constrained by locked spec while AGY handles UI/integration."
            )
        if review_required:
            next_steps.append(
                f"Stage 3 (Verify): Run dual-track verification ({dl_cfg['review_task_en']}) — AGY [{dl_cfg['review_agy_model']}] ∥ codex-review(review_mode='{ver_mode}', profile_id='{profile['id']}', model='{dl_cfg['review_codex_model']}', reasoning_effort='{efforts['review']}')."
            )
        else:
            next_steps.append(
                f"Stage 3 (Verify): Light intensity — AGY [{dl_cfg['review_agy_model']}] completes local verification and reports before push."
            )

    agy_rec = parse_agy_recommendation(two_stage["design"].get("agy_model"))
    result: dict[str, Any] = {
        "policy_version": ROUTING_POLICY_VERSION,
        "codex_enabled": codex_enabled,
        "profile": {
            "id": profile["id"],
            "name": profile["name"],
            "name_zh": profile["name_zh"],
            "source": profile["source"],
            "capability_split": deepcopy(profile["capability_split"]),
            "verification_mode": ver_mode,
            "reviewer_role": verification.get("reviewer_role", "skeptic"),
            "blocker_rubric": list(verification.get("blocker_rubric") or []),
            "two_stage_workflow": two_stage,
        },
        "profile_match": match_meta,
        "collaboration_pattern": pattern,
        "execution_track": track,
        "owner": owner,
        "require_codex": require_codex,
        "risk_level": effective_risk,
        "triggers": triggers,
        "autonomy_level": autonomy_level,
        "collaboration_intensity": collaboration_intensity,
        "agy_model_policy": "hybrid_hint_and_subagent",
        "agy_recommendation": {
            **agy_rec,
            "role_zh": two_stage["design"]["draft_task_zh"],
            "role_en": two_stage["design"]["draft_task_en"],
        },
        "three_stage_plan": {
            "design_audit_required": design_audit_required,
            "dual_track_review": dual_track_review,
            "design": {
                "title_zh": two_stage["design"]["title_zh"],
                "title_en": two_stage["design"]["title_en"],
                "task_zh": two_stage["design"]["audit_task_zh"],
                "task_en": two_stage["design"]["audit_task_en"],
                "codex_model": two_stage["design"]["codex_model"],
                "codex_effort": efforts["plan"],
            },
            "develop": {
                "title_zh": two_stage["delivery"].get("develop_title_zh") or "核心开发",
                "title_en": two_stage["delivery"].get("develop_title_en") or "Core Development",
                "task_zh": two_stage["delivery"]["execute_task_zh"],
                "task_en": two_stage["delivery"]["execute_task_en"],
                "owner": two_stage["delivery"]["execute_owner"],
                "codex_model": two_stage["delivery"]["codex_model"],
                "codex_effort": efforts["execute"],
            },
            "verify": {
                "title_zh": two_stage["delivery"].get("verify_title_zh") or "验收与审查",
                "title_en": two_stage["delivery"].get("verify_title_en") or "Verification & Review",
                "task_zh": two_stage["delivery"]["review_task_zh"],
                "task_en": two_stage["delivery"]["review_task_en"],
                "codex_model": two_stage["delivery"]["review_codex_model"],
                "codex_effort": efforts["review"],
                "dual_track": dual_track_review,
                "non_blocking_pass": bool(two_stage["delivery"].get("non_blocking_pass", True)),
            },
            "anti_bloat_directive": two_stage["anti_bloat_directive"],
            "review_gate_directive": two_stage["review_gate_directive"],
        },
        "two_stage_plan": {
            "design_audit_required": design_audit_required,
            "dual_track_review": dual_track_review,
            "design": two_stage["design"],
            "delivery": two_stage["delivery"],
            "anti_bloat_directive": two_stage["anti_bloat_directive"],
            "review_gate_directive": two_stage["review_gate_directive"],
        },
        "needs_ambiguity_gate": needs_ambiguity_gate,
        "require_blind_plan": require_blind_plan,
        "enable_cross_exam": enable_cross_exam,
        "require_contract_lock": require_contract_lock,
        "require_verifier_tests": require_verifier_tests,
        "review_strategy": {
            "required": review_required,
            "dual_track": dual_track_review,
            "mode": ver_mode,
            "reviewer_role": verification.get("reviewer_role", "skeptic"),
            "cross_model_preferred": bool(verification.get("cross_model_preferred", True)),
            "required_evidence": list(verification.get("required_evidence") or []),
            "non_blocking_pass": bool(two_stage["delivery"].get("non_blocking_pass", True)),
            "max_rounds": 2,
        },
        "human_checkpoints": human_checkpoints,
        "effort_budget": effort_budget,
        "playbook_hints": deepcopy(playbook_hints) if isinstance(playbook_hints, dict) else None,
        "next_steps": next_steps,
        "reason": reason,
    }
    return result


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
    reasons: list[str] = []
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
    elif declared_track == "wave" and git_delta.get("is_git_repo"):
        if git_delta.get("scope_violations"):
            reasons.append("SCOPE_VIOLATION")
    return {
        "policy_version": ROUTING_POLICY_VERSION,
        "declared_track": declared_track,
        "effective_track": "escalated" if reasons else declared_track,
        "status": "escalated" if reasons else "ok",
        "exceeded": bool(reasons),
        "requires_review": bool(reasons) or (declared_track in {"dual_plan", "wave"} and files > 0),
        "changed_files_count": files,
        "changed_lines_count": lines,
        "reason_codes": reasons,
    }


__all__ = [
    "AUTONOMY_LEVELS",
    "COLLABORATION_INTENSITIES",
    "COLLABORATION_PATTERNS",
    "EFFORT_LADDER",
    "EXECUTION_TRACKS",
    "MAX_WAVE_SUBTASKS",
    "QUOTA_GUARD_5H_PAUSE_PERCENT",
    "ROUTING_POLICY_VERSION",
    "TRACK_S_MAX_CHANGED_LINES",
    "TRACK_S_MAX_FILES",
    "audit_track_compliance",
    "compute_elastic_effort",
    "decide_route",
    "get_routing_policy",
    "validate_and_build_blind_plan_prompt",
    "validate_and_build_cross_exam_prompt",
    "validate_direct_scope",
]
