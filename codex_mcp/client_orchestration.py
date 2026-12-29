"""Orchestration, profiles, playbooks, review parsing, and lightweight session indexing helpers."""

from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
import threading
from typing import Any, Callable

from codex_mcp.agy.host_api import create_conversation_with_prompt
from codex_mcp.decision_cards import build_decision_card as _build_decision_card
from codex_mcp.engines.bindings import resolve_stage_binding
from codex_mcp.engines.cli_runner import check_capability
from codex_mcp.engines.providers import is_custom_provider_model, split_provider_model
from codex_mcp.profiles import resolve_profile_two_stage
from codex_mcp.prefs import _locked_prefs
from codex_mcp.routing import decide_route
from codex_mcp.sidebar_state import permanent_session_key as _permanent_session_key


_PREFS_KEYS_CACHE_LOCK = threading.Lock()
_PREFS_KEYS_CACHE: dict[str, tuple[tuple[int, int, int], tuple[str, ...]]] = {}


def _read_prefs_override_keys_cached(prefs_path: Path) -> tuple[str, ...]:
    """Read session_overrides keys from prefs.json using stat-signature caching."""
    try:
        info = prefs_path.stat()
    except OSError:
        return ()
    sig = (info.st_mtime_ns, info.st_size, getattr(info, "st_ino", 0))
    cache_key = str(prefs_path.resolve())
    with _PREFS_KEYS_CACHE_LOCK:
        cached = _PREFS_KEYS_CACHE.get(cache_key)
        if cached is not None and cached[0] == sig:
            return cached[1]
    try:
        with _locked_prefs(prefs_path):
            saved = json.loads(prefs_path.read_text(encoding="utf-8"))
        overrides = saved.get("session_overrides") if isinstance(saved, dict) else None
        keys: list[str] = []
        if isinstance(overrides, dict):
            for raw_key in overrides:
                if key := _permanent_session_key(raw_key):
                    keys.append(key)
        result = tuple(keys)
    except (OSError, ValueError):
        return ()
    with _PREFS_KEYS_CACHE_LOCK:
        _PREFS_KEYS_CACHE[cache_key] = (sig, result)
    return result


def parse_review_response(text: str) -> dict[str, Any]:
    stripped = (text or "").strip()
    candidates = [stripped]
    fence_start = stripped.find("```json")
    if fence_start != -1:
        body_start = fence_start + len("```json")
        fence_end = stripped.find("```", body_start)
        if fence_end != -1:
            candidates.append(stripped[body_start:fence_end].strip())
    elif not stripped.startswith(("{", "[")):
        first_brace = stripped.find("{")
        last_brace = stripped.rfind("}")
        if first_brace != -1 and last_brace > first_brace:
            candidates.append(stripped[first_brace : last_brace + 1])

    def reject_json_constant(value: str) -> Any:
        raise ValueError(f"Invalid JSON constant: {value}")

    for candidate in candidates:
        try:
            parsed = json.loads(candidate, parse_constant=reject_json_constant)
        except (ValueError, RecursionError):
            continue
        if not isinstance(parsed, dict):
            break
        verdict = parsed.get("verdict")
        blockers = parsed.get("blockers")
        suggestions = parsed.get("suggestions")
        summary = parsed.get("summary")
        if (
            verdict not in ("pass", "fail")
            or not isinstance(blockers, list)
            or not isinstance(suggestions, list)
            or not isinstance(summary, str)
            or not summary.strip()
        ):
            break
        raw_cats = parsed.get("blocker_categories")
        blocker_categories = (
            [str(c).strip() for c in raw_cats if isinstance(c, str) and c.strip()]
            if isinstance(raw_cats, list) else []
        )
        raw_missing = parsed.get("missing_evidence")
        missing_evidence = (
            [str(m).strip() for m in raw_missing if isinstance(m, str) and m.strip()]
            if isinstance(raw_missing, list) else []
        )
        return {
            "verdict": "fail" if blockers else verdict,
            "blockers": blockers,
            "suggestions": suggestions,
            "blocker_categories": blocker_categories,
            "missing_evidence": missing_evidence,
            "summary": summary.strip(),
            "structured": True,
        }

    return {
        "verdict": "fail",
        "blockers": [],
        "suggestions": [],
        "blocker_categories": [],
        "missing_evidence": [],
        "summary": stripped[:600],
        "structured": False,
    }


def route_task(
    client: Any,
    *,
    task_summary: str = "",
    session_key: str | None = None,
    cwd: str | None = None,
    profile_hint: str | None = None,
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
    decide_route_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Deterministic v3 router (zero codex.exe startup, <5ms) with live quota elasticity and playbook feedback."""
    prefs = client.get_prefs(session_key=session_key)
    effective_default_profile = prefs.get("default_profile") or "auto"
    if effective_default_profile == "auto" and cwd:
        try:
            stored_pb = client.playbook_store.get_playbook(cwd)
            if stored_pb.get("preferred_profile") and not profile_hint:
                effective_default_profile = stored_pb["preferred_profile"]
        except ValueError:
            pass
    prelim_profile, _ = client.profile_store.resolve_profile(
        task_summary=task_summary,
        profile_hint=profile_hint,
        default_profile=effective_default_profile,
        target_paths=target_paths,
        cwd=cwd,
    )

    overrides_map = prefs.get("profile_model_overrides") if isinstance(prefs.get("profile_model_overrides"), dict) else {}
    two_stage_eff = resolve_profile_two_stage(prelim_profile, overrides_map.get(prelim_profile["id"]))
    profile_stage_models = {
        "plan": two_stage_eff["design"]["codex_model"],
        "execute": two_stage_eff["delivery"]["codex_model"],
        "review": two_stage_eff["delivery"]["review_codex_model"],
    }
    bindings = {}
    for stage in ("plan", "execute", "review"):
        b = resolve_stage_binding(client.engine_registry, prefs, stage)
        if b.account_policy == "codex_pool" and b.spec.id in ("codex", "pi"):
            auto_fallback = (
                (prefs.get("auto_review_model") or "").strip() or prefs["primary_model"]
                if stage == "review"
                else prefs["primary_model"]
            )
            candidate_model = b.model or profile_stage_models.get(stage) or auto_fallback
            if is_custom_provider_model(candidate_model):
                prov, bare = split_provider_model(candidate_model)
                if prov and bare:
                    b = replace(
                        b,
                        model=f"{prov}/{bare}",
                        account_policy="independent",
                        model_provider=prov,
                    )
        bindings[stage] = b

    is_independent = all(b.account_policy == "independent" for b in bindings.values())
    cached_quota = None if is_independent else client.get_cached_rate_limits(session_key=session_key)
    codex_5h = None
    codex_weekly = None
    if isinstance(cached_quota, dict) and cached_quota.get("available"):
        p = cached_quota.get("primary") or {}
        s = cached_quota.get("secondary") or {}
        if isinstance(p, dict):
            codex_5h = p.get("remaining_percent")
        if isinstance(s, dict):
            codex_weekly = s.get("remaining_percent")
    agy_advice = client._agy_offload_advice()
    agy_5h = agy_advice.get("geminiFiveHourPct") if isinstance(agy_advice, dict) else None

    recent_records = client.telemetry.read_recent_records(limit=400)
    playbook_hints = client.playbook_store.compute_closed_loop_hints(
        cwd=cwd,
        profile_id=prelim_profile["id"],
        telemetry_records=recent_records,
    )
    router = decide_route_fn or decide_route
    result = router(
        task_summary=task_summary,
        codex_enabled=bool(prefs["codex_enabled"]),
        profile_hint=profile_hint,
        default_profile=effective_default_profile,
        collaboration_intensity=str(prefs.get("collaboration_intensity") or "standard"),
        autonomy_level=str(prefs["default_autonomy"]),
        mode=prefs["mode"],
        manual_effort=prefs.get("manual_reasoning_effort"),
        auto_effort_by_stage=prefs["auto_effort_by_stage"],
        quota_elasticity={"enabled": False, "mode": "balanced"} if is_independent else prefs.get("quota_elasticity"),
        profile_model_overrides=prefs.get("profile_model_overrides"),
        target_paths=target_paths,
        estimated_files=estimated_files,
        estimated_lines=estimated_lines,
        subtask_count=subtask_count,
        risk_level=risk_level,
        risk_signals=risk_signals,
        needs_agy_capabilities=needs_agy_capabilities,
        needs_codex_capabilities=needs_codex_capabilities,
        explicit_pattern=explicit_pattern,
        explicit_codex_direct=explicit_codex_direct,
        codex_5h_remaining=codex_5h,
        codex_weekly_remaining=codex_weekly,
        agy_5h_remaining=agy_5h,
        playbook_hints=playbook_hints,
        cwd=cwd,
        profile_store=client.profile_store,
    )
    result["session_key"] = prefs["session_key"]
    execution = bindings["execute"]
    result["execution_engine"] = execution.engine_id
    result["account_policy"] = execution.account_policy
    result["primary_model"] = execution.model if execution.account_policy == "independent" else execution.model or prefs["primary_model"]
    result["stage_bindings"] = {}
    for stage, key in (("plan", "design"), ("execute", "develop"), ("review", "verify")):
        binding = bindings[stage]
        target = result["three_stage_plan"][key]
        old_model, old_effort = target["codex_model"], target["codex_effort"]
        model, effort = binding.model, binding.reasoning_effort
        if binding.account_policy == "codex_pool" or binding.model_provider:
            model, effort = model or old_model, effort or old_effort
        result["stage_bindings"][stage] = dict(engine_id=binding.engine_id, account_policy=binding.account_policy,
                                               model=model, reasoning_effort=effort)
        fields = dict(engine_id=binding.engine_id, account_policy=binding.account_policy,
                      codex_model=model or "", codex_effort=effort or "")
        target.update(fields)
        result["effort_budget"]["efforts"][stage] = effort
        for workflow in (result["two_stage_plan"], result["profile"]["two_stage_workflow"]):
            section = workflow["design" if stage == "plan" else "delivery"]
            prefix = "review_" if stage == "review" else ""
            section.update({prefix + k: v for k, v in fields.items()})

        label = f"{binding.spec.name} [{model or 'default'}" + (f"/{effort}" if effort else "") + "]"
        options = (f", model={model!r}" if model else "") + (f", reasoning_effort={effort!r}" if effort else "")
        for index, step in enumerate(result["next_steps"]):
            if stage == "execute" and step.startswith("Stage 2 "):
                step = step.replace(f"Codex [{old_model}/{old_effort}]", label)
                if "codex-dispatch-wave(" in step:
                    step = step.replace(f"with reasoning_effort='{old_effort}'", f"using {label}")
            elif (stage == "plan" and "codex-ask(" in step) or (stage == "review" and "codex-review(" in step):
                step = step.replace(f", model='{old_model}', reasoning_effort='{old_effort}'", options)
                if binding.engine_id != "codex":
                    tool = "codex-ask" if stage == "plan" else "codex-review"
                    step = step.replace(tool + "(", f"{binding.spec.name} via {tool}(")
            result["next_steps"][index] = step
    result["quota_snapshot"] = {
        "codex_5h_remaining": codex_5h,
        "codex_weekly_remaining": codex_weekly,
        "agy_5h_remaining": agy_5h,
    }
    return result


def list_profiles(client: Any, *, cwd: str | None = None) -> dict[str, Any]:
    profiles = client.profile_store.list_profiles(cwd=cwd)
    return {
        "profiles": profiles,
        "builtin_count": sum(1 for p in profiles if p.get("builtin")),
        "custom_count": sum(1 for p in profiles if not p.get("builtin")),
        "profiles_dir": str(client.profile_store.user_dir),
    }


def save_custom_profile(client: Any, profile: dict[str, Any]) -> dict[str, Any]:
    saved = client.profile_store.save_profile(profile)
    return {"ok": True, "profile": saved, **client.list_profiles()}


def delete_custom_profile(client: Any, profile_id: str, *, session_key: str | None = None) -> dict[str, Any]:
    res = client.profile_store.delete_profile(profile_id)
    pid = res["profile_id"]
    g_prefs = client.get_prefs(session_key=None)
    g_updates: dict[str, Any] = {}
    if g_prefs.get("default_profile") == pid:
        g_updates["default_profile"] = "auto"
    if isinstance(g_prefs.get("profile_model_overrides"), dict) and pid in g_prefs["profile_model_overrides"]:
        g_updates["profile_model_overrides"] = {pid: None}
    if g_updates:
        client.set_prefs(g_updates, session_key=None)
    if session_key:
        s_prefs = client.get_prefs(session_key=session_key)
        if s_prefs.get("has_session_override"):
            s_updates: dict[str, Any] = {}
            if s_prefs.get("default_profile") == pid:
                s_updates["default_profile"] = "auto"
            if isinstance(s_prefs.get("profile_model_overrides"), dict) and pid in s_prefs["profile_model_overrides"]:
                s_updates["profile_model_overrides"] = {pid: None}
            if s_updates:
                client.set_prefs(s_updates, session_key=session_key)
    return {"ok": True, **res, **client.list_profiles()}


def find_profile(
    client: Any,
    *,
    profile_id: str | None = None,
    query: str | None = None,
    cwd: str | None = None,
    allow_ambiguous: bool = True,
) -> dict[str, Any] | None:
    if profile_id and profile_id.strip():
        return client.profile_store.get_profile(profile_id.strip(), cwd=cwd)
    if not query or not query.strip():
        return None
    ql = query.strip().lower()
    profiles = client.profile_store.list_profiles(cwd=cwd)
    exact = [
        p for p in profiles
        if p["id"].lower() == ql or p.get("name", "").lower() == ql or p.get("name_zh", "").lower() == ql
    ]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        if not allow_ambiguous:
            ids = ", ".join(p["id"] for p in exact)
            raise ValueError(f"Ambiguous profile query {query!r} matched multiple profiles: {ids}. Specify exact profile_id.")
        return exact[0]
    partial = [
        p for p in profiles
        if ql in p["id"].lower() or ql in p.get("name", "").lower() or ql in p.get("name_zh", "").lower()
    ]
    if len(partial) == 1:
        return partial[0]
    if len(partial) > 1:
        if not allow_ambiguous:
            ids = ", ".join(p["id"] for p in partial)
            raise ValueError(f"Ambiguous profile query {query!r} matched multiple profiles: {ids}. Specify exact profile_id.")
        return partial[0]
    return None


def manage_profiles(
    client: Any,
    *,
    action: str = "list",
    profile: dict[str, Any] | None = None,
    profile_id: str | None = None,
    query: str | None = None,
    scope: str | None = None,
    enable_codex: bool = False,
    session_key: str | None = None,
    cwd: str | None = None,
) -> dict[str, Any]:
    act = (action or "list").strip().lower()
    norm_scope = scope.strip().lower() if isinstance(scope, str) and scope.strip() else None
    if norm_scope not in (None, "global", "session"):
        raise ValueError(f"Unsupported scope: {scope!r}. Expected 'global' or 'session'.")
    if norm_scope == "session" and not (isinstance(session_key, str) and session_key.strip()):
        raise ValueError("session_key is required when scope='session'.")
    target_session = None if norm_scope == "global" else session_key
    if act == "list":
        prefs = client.get_prefs(session_key=session_key)
        return {"ok": True, "action": "list", "default_profile": prefs.get("default_profile") or "auto", **client.list_profiles(cwd=cwd)}
    if act == "get":
        found = client._find_profile(profile_id=profile_id, query=query, cwd=cwd)
        if found is None:
            raise ValueError(f"Domain profile not found: {profile_id or query!r}.")
        return {"ok": True, "action": "get", "profile": found}
    if act == "save":
        return {"action": "save", **client.save_custom_profile(profile)}  # type: ignore[arg-type]
    if act == "delete":
        pid = (profile_id or "").strip()
        if not pid and query:
            found = client._find_profile(query=query, cwd=cwd, allow_ambiguous=False)
            if found:
                pid = found["id"]
        return {"action": "delete", **client.delete_custom_profile(pid, session_key=session_key)}
    if act == "activate":
        requested_special = (profile_id or query or "").strip().lower()
        if requested_special in ("auto", "none"):
            updates: dict[str, Any] = {"default_profile": requested_special}
            if enable_codex and target_session is not None:
                updates["codex_enabled"] = True
            updated = client.set_prefs(updates, session_key=target_session)
            return {
                "ok": True,
                "action": "activate",
                "profile": None,
                "default_profile": requested_special,
                "prefs": updated,
                "scope": "global" if target_session is None else "session",
            }
        found = client._find_profile(profile_id=profile_id, query=query, cwd=cwd)
        if found is None:
            raise ValueError(f"Domain profile not found: {profile_id or query!r}.")
        updates: dict[str, Any] = {"default_profile": found["id"]}
        if enable_codex and target_session is not None:
            updates["codex_enabled"] = True
        updated = client.set_prefs(updates, session_key=target_session)
        return {
            "ok": True,
            "action": "activate",
            "profile": found,
            "default_profile": found["id"],
            "prefs": updated,
            "scope": "global" if target_session is None else "session",
        }
    raise ValueError(f"Unsupported profiles action: {action!r}")


def launch_profile_skill(
    client: Any,
    *,
    name: str | None = None,
    source_text: str | None = None,
    template_mode: str | None = None,
    base_profile_id: str | None = None,
    skill_command: str = "/codex-profile",
    create_conv_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    cmd = (skill_command or "/codex-profile").strip()
    if not cmd.startswith("/"):
        cmd = f"/{cmd}"
    clean_name = (name or "").strip()[:60]
    clean_src = (source_text or "").strip()[:12000]
    creator = create_conv_fn or create_conversation_with_prompt
    if cmd == "/codex-agent":
        parts = ["/codex-agent"]
        if clean_name or clean_src:
            parts.append("请帮我接入或配置执行智能体，并自动识别已接入的模型：")
            if clean_name:
                parts.append(f"目标智能体：{clean_name}")
            if clean_src:
                parts.append(f"\n补充描述与需求：\n{clean_src}")
        title = f"接入智能体：{clean_name}" if clean_name else "接入执行智能体 (/codex-agent)"
        return {"ok": True, **creator("\n".join(parts), title=title, tags=["codex-agent"])}

    clean_tpl = (template_mode or "").strip().lower()
    if clean_tpl not in {"template_edit", "distill_custom"}:
        clean_tpl = ""
    clean_base_id = (base_profile_id or "").strip()[:48]
    base_label = clean_base_id
    if clean_base_id:
        ref_prof = client.profile_store.get_profile(clean_base_id)
        if ref_prof:
            base_label = f"{ref_prof.get('name_zh') or ref_prof['name']} ({ref_prof['id']})"
    tpl_labels = {
        "template_edit": "方式 1 · 基于标准两阶段领域画像模板微调（Neon 初稿定稿 + Astra 审核/实施/验收）",
        "distill_custom": "方式 2 · 从参考方法论 / 场景描述自动提炼并对齐两阶段领域画像契约",
    }
    parts = [cmd]
    if clean_tpl or clean_name or clean_src or clean_base_id:
        parts.append("请帮我创建一个新的自定义领域协同画像：")
        if clean_tpl:
            parts.append(f"生成方式：{tpl_labels[clean_tpl]}")
        if clean_tpl == "template_edit" and base_label:
            parts.append(f"参考基准画像：{base_label}")
        if clean_name:
            parts.append(f"期望画像名称：{clean_name}")
        if clean_src:
            parts.append(f"\n参考场景 / 方法论 / 定制要求：\n{clean_src}")
    prompt = "\n".join(parts)
    title = f"创建自定义领域画像：{clean_name}" if clean_name else "创建自定义领域画像 (/codex-profile)"
    res = creator(prompt, title=title, tags=["codex-profile"])
    return {"ok": True, **res}


def get_playbook_overview(client: Any, *, cwd: str | None = None, profile_id: str | None = None) -> dict[str, Any]:
    snap = client.telemetry.get_snapshot(limit=50)
    recent = client.telemetry.read_recent_records(limit=400)
    active_pb = client.playbook_store.get_playbook(cwd) if cwd else None
    hints = (
        client.playbook_store.compute_closed_loop_hints(
            cwd=cwd,
            profile_id=profile_id or (active_pb or {}).get("preferred_profile") or "software_engineering",
            telemetry_records=recent,
        )
        if (cwd or profile_id)
        else None
    )
    return {
        "playbook": active_pb,
        "playbooks": client.playbook_store.list_playbooks(),
        "closed_loop_hints": hints,
        "quality_summary": snap["stats"].get("quality_summary"),
        "by_profile": snap["stats"].get("by_profile"),
    }


def update_playbook(
    client: Any,
    *,
    cwd: str,
    preferred_profile: str | None = ...,  # type: ignore[assignment]
    conventions: list[str] | None = None,
    known_pitfalls: list[str] | None = None,
    effort_floor_by_profile: dict[str, str] | None = None,
) -> dict[str, Any]:
    updated = client.playbook_store.update_playbook(
        cwd,
        preferred_profile=preferred_profile,
        conventions=conventions,
        known_pitfalls=known_pitfalls,
        effort_floor_by_profile=effort_floor_by_profile,
    )
    return {"ok": True, "playbook": updated, **client.get_playbook_overview(cwd=cwd)}


def build_decision_card(
    *,
    goal: str,
    profile_id: str = "general_auto",
    consensus_points: list[str] | None = None,
    forks: list[dict[str, Any]] | None = None,
    ambiguity_questions: list[dict[str, Any] | str] | None = None,
    cross_exam_result: dict[str, Any] | None = None,
    session_key: str | None = None,
    build_decision_card_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    builder = build_decision_card_fn or _build_decision_card
    card = builder(
        goal=goal,
        profile_id=profile_id,
        consensus_points=consensus_points,
        forks=forks,
        ambiguity_questions=ambiguity_questions,
        cross_exam_result=cross_exam_result,
    )
    card["session_key"] = session_key
    return card


def dispatch_wave(
    client: Any,
    *,
    cwd: str,
    contract_lock: str,
    subtasks: list[dict[str, Any]],
    context_pack: dict[str, Any] | None = None,
    profile_id: str | None = None,
    session_key: str | None = None,
    failure_policy: str = "best_effort",
    max_parallel: int = 3,
    allow_high_cost_model: bool = False,
    timeout_sec: float | None = None,
) -> dict[str, Any]:
    prefs = client.get_prefs(session_key=session_key)
    frozen = client._stage_binding(prefs, "execute", profile_id=profile_id, cwd=cwd,
                                   allow_high_cost_model=allow_high_cost_model)
    policy = frozen.account_policy
    prefs = {**prefs, "execution_engine": frozen.engine_id}
    frozen_account_id = None
    if policy == "codex_pool":
        client._ensure_codex_enabled(prefs, session_key, stage="execute")
        binding, target_acc, _ = client._resolve_session_account(
            prefs, session_key=session_key, require_usable=True,
        )
        frozen_account_id = str(target_acc["id"]) if target_acc is not None else None
    elif prefs["codex_enabled"] is False:
        raise RuntimeError("CODEX_DISABLED: Codex is disabled for this session/global configuration.")
    if not os.path.isdir(cwd):
        raise ValueError(f"Working directory does not exist: {cwd}")

    def _start_wave_task(**kwargs: Any) -> dict[str, Any]:
        check_capability(frozen.spec, kwargs["sandbox"])
        model, effort = kwargs["model"], kwargs["reasoning_effort"]
        if policy == "independent":
            if not frozen.spec.capabilities.model_selection:
                model = None
            if not frozen.spec.capabilities.reasoning_effort:
                effort = None
        elif prefs["mode"] == "manual":
            model = effort = None
        else:
            if frozen.model_locked:
                model = None
            elif model:
                model = client._guard_auto_model(model, prefs, allow_high_cost_model, profile_model=frozen.model)
            if prefs["stage_bindings"].get("execute", {}).get("reasoning_effort"):
                effort = None
        eff_model = model or frozen.model
        eff_effort = effort or frozen.reasoning_effort
        eff_policy = frozen.account_policy
        eff_provider = frozen.model_provider
        if frozen.spec.id in ("codex", "pi"):
            if is_custom_provider_model(eff_model):
                prov, bare = split_provider_model(eff_model)
                if prov and bare:
                    eff_model = f"{prov}/{bare}"
                    eff_provider = prov
                    eff_policy = "independent"
            else:
                eff_provider = None
                eff_policy = "codex_pool"
        if eff_policy == "codex_pool" and frozen_account_id:
            kwargs["_account_id"] = frozen_account_id
        task_binding = replace(
            frozen,
            model=eff_model,
            reasoning_effort=eff_effort,
            account_policy=eff_policy,
            model_provider=eff_provider,
        )
        return client.start_task(**kwargs, _stage_binding=task_binding)

    wave_res = client.wave_manager.dispatch_wave(
        start_task_fn=_start_wave_task,
        task_status_fn=client.task_status,
        cancel_task_fn=client.cancel_task,
        cwd=cwd,
        contract_lock=contract_lock,
        subtasks=subtasks,
        context_pack=context_pack,
        profile_id=profile_id,
        session_key=prefs["session_key"],
        failure_policy=failure_policy,
        max_parallel=max_parallel,
        allow_high_cost_model=allow_high_cost_model,
        timeout_sec=timeout_sec,
        execution_engine=frozen.engine_id,
    )
    if frozen_account_id:
        wave_res["account_id"] = frozen_account_id
        wave_res["binding_mode"] = binding.get("mode")
    wave_res.update(account_policy=policy, engine=frozen.engine_id, engine_revision=frozen.engine_revision)
    return wave_res


def list_recent_sidebar_sessions(
    client: Any,
    *,
    limit: int = 8,
    include_key: str | None = None,
    inspect_states_fn: Callable[[Any], dict[str, dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Return recent active/non-archived sidebar sessions without recomputing full telemetry stats."""
    if limit <= 0:
        return []
    raw_active, recent_activity = client.telemetry.get_recent_session_activity(limit=200)
    candidates: dict[str, None] = {}
    latest_ts_by_key: dict[str, str] = {}
    active_keys: set[str] = set()

    for raw_key, ts in recent_activity:
        if key := _permanent_session_key(raw_key):
            if raw_key in raw_active:
                active_keys.add(key)
                candidates[key] = None
            if isinstance(ts, str) and ts > latest_ts_by_key.get(key, ""):
                latest_ts_by_key[key] = ts

    for key in (_permanent_session_key(include_key), client._last_bound_session()):
        if key:
            candidates[key] = None

    for raw_key, _ts in recent_activity:
        if key := _permanent_session_key(raw_key):
            candidates[key] = None

    for key in _read_prefs_override_keys_cached(client._prefs_path):
        candidates[key] = None

    states = inspect_states_fn(candidates)
    recent: list[dict[str, Any]] = []
    for key in candidates:
        state = states.get(key, {})
        if key not in active_keys and state.get("state") in {"deleted", "archived"}:
            continue
        recent.append({
            "session_key": key,
            "title": state.get("title"),
            "has_active": key in active_keys,
            "last_call_at": latest_ts_by_key.get(key),
        })
        if len(recent) >= limit:
            break
    return recent
