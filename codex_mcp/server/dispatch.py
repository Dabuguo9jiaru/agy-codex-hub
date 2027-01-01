"""Dispatch table for MCP tool handlers (replaces monolithic if/elif chain)."""

from __future__ import annotations

from typing import Any, Callable

from codex_mcp.prefs import PREFS_UPDATE_SCHEMA
from codex_mcp.server.schemas import DEFAULT_IMAGE_VARIANTS, _TOOL_SCHEMAS
from codex_mcp.server.validation import (
    _optional_bool,
    _optional_session_key,
    _optional_str,
    _optional_str_list,
    _optional_timeout,
    _require_str,
)
from codex_mcp.tool_registry import (
    HANDOFF_INTERNAL_TOOLS as HANDOFF_TOOLS,
    public_name_for,
    require_public_tool_name,
)


def _record_sidebar_binding(client: Any, session_key: str | None) -> None:
    if session_key and not session_key.startswith("conv-"):
        client.record_last_bound_session(session_key)


def _sidebar_telemetry(
    client: Any,
    *,
    limit: int,
    session_key: str | None,
    session_only: bool,
    binding_mode: str,
    include_last_activation: bool = True,
    revision: str | None = None,
    extra_rev: Any = None,
    hooks: Any = None,
) -> dict[str, Any]:
    detect_latest = hooks.detect_latest_viewed_conversation
    resolve_titles = hooks.resolve_session_titles
    last_activation = client.get_last_sidebar_activation() if include_last_activation else None
    last_view = detect_latest() if include_last_activation else None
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
        title = (snap.get("session_titles") or {}).get(session_key) or resolve_titles([session_key]).get(session_key)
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


def _handle_route(client: Any, name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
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


def _handle_list_models(client: Any, name: str, args: dict[str, Any], _req_at: float | None, hooks: Any) -> dict[str, Any]:
    policy_only = _optional_bool(args, "policy_only")
    session_key = _optional_session_key(args)
    if name == "codex_list_models" and not policy_only:
        hooks._record_sidebar_binding(client, session_key)
    return client.list_models(session_key=session_key, policy_only=policy_only)


def _handle_ask(client: Any, _name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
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


def _handle_run_or_start_task(client: Any, name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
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
        allowed_paths=_optional_str_list(args, "allowed_paths", allow_blank=track == "direct"),
        execution_track=track,
        context_pack=args.get("context_pack"),
        profile_id=_optional_str(args, "profile_id"),
        wave_id=_optional_str(args, "wave_id"),
        forbidden_paths=_optional_str_list(args, "forbidden_paths"),
        task_tier=args.get("task_tier") or "complex",
        allow_high_cost_model=_optional_bool(args, "allow_high_cost_model"),
        timeout_sec=_optional_timeout(args, 7200 if start else 3600),
    )


def _handle_dispatch_wave(client: Any, _name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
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


def _handle_review(client: Any, _name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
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


def _handle_generate_image(client: Any, _name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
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


def _handle_telemetry_views(client: Any, name: str, args: dict[str, Any], _req_at: float | None, hooks: Any) -> dict[str, Any]:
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
            if enable_codex is not None:
                prefs, _ = client.apply_sidebar_codex_activation(session_key, enable_codex)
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
        snapshot = hooks._sidebar_telemetry(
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
            "prefs": {**prefs, "routing_policy": hooks.get_routing_policy()},
            "account_pool": client.get_accounts_status(),
        }
        if quota_unavailable:
            result["codex_quota_unavailable"] = True
        if enable_codex is True:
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
            hooks._record_sidebar_binding(client, session_key)
        binding_mode = "explicit" if session_key else "unbound"
        if session_only and not session_key and auto_resolve:
            session_key, _ = client.resolve_sidebar_session()
            if session_key:
                binding_mode = "auto_restored"
        last_sync = client.get_last_sidebar_sync()
        last_invocation = client.get_last_sidebar_invocation()
        snapshot = hooks._sidebar_telemetry(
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


def _handle_health(client: Any, _name: str, args: dict[str, Any], _req_at: float | None, hooks: Any) -> dict[str, Any]:
    ui_bundle = args.get("ui_bundle")
    if ui_bundle is not None:
        raw_idx = args.get("chunk_index", 0)
        if isinstance(raw_idx, bool) or not isinstance(raw_idx, int) or raw_idx < 0:
            raise ValueError("Parameter 'chunk_index' must be a non-negative integer.")
        return hooks._read_ui_bundle_chunk(str(ui_bundle), raw_idx)
    return client.run_doctor()


def _handle_use_reset_credit(client: Any, _name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
    session_key = _optional_session_key(args)
    kwargs: dict[str, Any] = {"dry_run": _optional_bool(args, "dry_run"), "reason": args.get("reason")}
    if session_key is not None:
        kwargs["session_key"] = session_key
    for key in ("account_id", "expected_account_id", "expected_account_fingerprint"):
        if key in args:
            kwargs[key] = _optional_str(args, key)
    return client.use_reset_credit(**kwargs)


def _handle_adopt_session(client: Any, name: str, args: dict[str, Any], _req_at: float | None, hooks: Any) -> dict[str, Any]:
    session_key = _optional_session_key(args)
    adopt_key = _optional_session_key(args, "adopt_session_key")
    if session_key is None or adopt_key is None:
        raise ValueError(f"{public_name_for(name)} requires both session_key and adopt_session_key.")
    prefs = client.adopt_session_override(adopt_key, session_key)
    hooks._record_sidebar_binding(client, session_key)
    return {**prefs, "routing_policy": hooks.get_routing_policy()}


def _handle_accounts_import(client: Any, _name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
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


def _handle_accounts_switch(client: Any, _name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
    acc_id = str(args.get("account_id") or "")
    force_flag = bool(_optional_bool(args, "force"))
    if acc_id == "__next__":
        return client.rotate_next_account(force=force_flag, require_auth=True, manual_pin=True)
    if acc_id == "__best__":
        return client.switch_to_best_account(force=force_flag, require_auth=True, manual_pin=True)
    return client.switch_account(acc_id, force=force_flag, require_auth=True, manual_pin=True)


def _handle_accounts_remove(client: Any, _name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
    unknown = args.keys() - {"account_id", "enabled", "priority", "auto_switch_enabled"}
    if unknown:
        raise ValueError(f"Unknown account parameters: {', '.join(sorted(unknown))}")
    acc_id = _require_str(args, "account_id")
    if args.keys() == {"account_id"}:
        return client.remove_account(acc_id)
    enabled = _optional_bool(args, "enabled") if "enabled" in args else None
    priority = args.get("priority")
    if "priority" in args and (type(priority) is not int or not 1 <= priority <= 99):
        raise ValueError("priority must be an integer between 1 and 99.")
    kwargs: dict[str, Any] = {"enabled": enabled, "priority": priority}
    if "auto_switch_enabled" in args:
        kwargs["auto_switch_enabled"] = _optional_bool(args, "auto_switch_enabled")
    return client.update_account_config(acc_id, **kwargs)


def _handle_global_rules(client: Any, name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
    properties = _TOOL_SCHEMAS[name]["inputSchema"]["properties"]
    unknown = args.keys() - properties.keys()
    if unknown:
        raise ValueError(f"Unknown global rules parameter: {', '.join(sorted(unknown))}")
    for key, value in args.items():
        if value not in properties[key]["enum"]:
            raise ValueError(f"Invalid global rules {key}.")
    return client.manage_global_rules(action=args.get("action", "status"), scope=args.get("scope", "all"))


def _engine_options(name: str, args: dict[str, Any]) -> dict[str, Any]:
    properties = _TOOL_SCHEMAS[name]["inputSchema"]["properties"]
    unknown = args.keys() - properties.keys()
    if unknown:
        label = "Pi Agent" if name == "codex_app_pi_agent" else "agent"
        raise ValueError(f"Unknown {label} parameter: {', '.join(sorted(unknown))}")
    options = {}
    for key in ("engine_id", "cwd"):
        if key in args:
            options[key] = _optional_str(args, key)
    for key in ("force_probe", "run_smoke_prompt", "create_only", "refresh", "dry_run"):
        if key in args:
            options[key] = _optional_bool(args, key)
    for key in ("engine", "bundle", "sidebar_engine_visibility"):
        if key in args:
            if not isinstance(args[key], dict):
                raise ValueError(f"{key} must be an object")
            options[key] = args[key]
    for key in ("default_model", "model_selection_mode", "test_model", "conflict_policy"):
        if key in args:
            if not isinstance(args[key], str):
                raise ValueError(f"{key} must be a string")
            options[key] = args[key]
    for key in ("models", "selected_models"):
        if key in args:
            options[key] = _optional_str_list(args, key, allow_blank=key == "models")
    if "expected_revision" in args:
        revision = args["expected_revision"]
        if type(revision) is not int or revision < 0:
            raise ValueError("expected_revision must be a non-negative integer")
        options["expected_revision"] = revision
    return options


def _handle_agents(client: Any, name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
    return client.manage_agents(action=args.get("action", "list"), session_key=_optional_session_key(args),
                                **_engine_options(name, args))


def _handle_pi_agent(client: Any, name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
    action = str(args.get("action") or "status").strip().lower()
    if action not in _TOOL_SCHEMAS[name]["inputSchema"]["properties"]["action"]["enum"]:
        raise ValueError(f"Invalid Pi Agent action: {action!r}")
    raw_sk = args.get("session_key")
    if raw_sk is not None and not isinstance(raw_sk, str):
        raise ValueError("session_key must be a string or null.")
    session_key = raw_sk.strip() or None if isinstance(raw_sk, str) else None
    return client.manage_pi_agent(
        **_engine_options(name, args),
        action=action,
        force_reinstall=_optional_bool(args, "force_reinstall", default=False),
        switch_to_pi=_optional_bool(args, "switch_to_pi", default=False),
        session_key=session_key,
    )


def _handle_warmup(client: Any, _name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
    action = str(args.get("action") or "status").strip().lower()
    if action == "status":
        return {"ok": True, "warmup": client.get_warmup_status()}
    if action == "configure":
        keys = ("enabled", "times", "account_scope", "account_ids", "relay_enabled", "relay_threshold_percent")
        cfg = {k: args[k] for k in keys if k in args}
        return client.configure_daily_warmup(cfg)
    if action == "run_now":
        acc_ids = args.get("account_ids")
        if acc_ids is not None and not isinstance(acc_ids, list):
            raise ValueError("account_ids must be an array of strings.")
        slot = str(args["slot"]).strip() if args.get("slot") is not None else None
        raw_scope = args.get("account_scope")
        account_scope = str(raw_scope).strip() if isinstance(raw_scope, str) and raw_scope.strip() else None
        return client.run_warmup_now(account_ids=acc_ids, slot=slot, account_scope=account_scope)
    raise ValueError(f"Unsupported warmup action: {action}")


def _handle_get_prefs(client: Any, _name: str, args: dict[str, Any], _req_at: float | None, hooks: Any) -> dict[str, Any]:
    session_key = _optional_session_key(args)
    prefs = client.get_prefs(session_key=session_key)
    return {**prefs, "routing_policy": hooks.get_routing_policy()}


def _handle_set_prefs(client: Any, _name: str, args: dict[str, Any], _req_at: float | None, hooks: Any) -> dict[str, Any]:
    session_key = _optional_session_key(args)
    reset_session_override = _optional_bool(args, "reset_session_override")
    updates = {key: value for key, value in args.items() if key not in {"session_key", "reset_session_override"}}
    allowed_keys = set(PREFS_UPDATE_SCHEMA["properties"].keys()) | {"codex_account_id"}
    unknown = updates.keys() - allowed_keys
    if unknown:
        raise ValueError(f"Unknown preference: {', '.join(sorted(unknown))}")
    if "codex_enabled" in updates:
        _optional_bool(updates, "codex_enabled")
    if reset_session_override and (session_key is None or updates):
        raise ValueError("reset_session_override requires session_key and no preference updates.")
    prefs = client.set_prefs(updates, session_key=session_key, reset_session_override=reset_session_override)
    return {**prefs, "routing_policy": hooks.get_routing_policy()}


def _handle_manage_threads(client: Any, _name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "action": _require_str(args, "action"),
        "thread_id": args.get("thread_id"),
    }
    sk = _optional_session_key(args)
    if sk is not None:
        kwargs["session_key"] = sk
    acc = _optional_str(args, "account_id")
    if acc is not None:
        kwargs["account_id"] = acc
    return client.manage_threads(**kwargs)


def _handle_consume_reset_credit(client: Any, _name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "credit_id": args.get("credit_id"),
        "idempotency_key": args.get("idempotency_key"),
        "expected_account_id": args.get("expected_account_id"),
    }
    if "expected_account_fingerprint" in args:
        kwargs["expected_account_fingerprint"] = _optional_str(args, "expected_account_fingerprint")
    sk = _optional_session_key(args)
    if sk is not None:
        kwargs["session_key"] = sk
    if "account_id" in args:
        kwargs["account_id"] = _optional_str(args, "account_id")
    return client.consume_reset_credit(**kwargs)


def _handle_accounts_status(client: Any, _name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
    sk = _optional_session_key(args)
    refresh_all_provided = "refresh_all" in args and args.get("refresh_all") is not None
    refresh_all = _optional_bool(args, "refresh_all")
    refresh_id = _optional_str(args, "refresh_account_id")
    if refresh_all_provided and refresh_id is not None:
        raise ValueError("refresh_all and refresh_account_id are mutually exclusive.")
    if refresh_all:
        return client.refresh_all_accounts_quota(session_key=sk)
    if refresh_id is not None:
        return client.refresh_account_quota(refresh_id, session_key=sk)
    if sk is not None:
        return client.get_accounts_status(session_key=sk)
    return client.get_accounts_status()


def _handle_resolve_quota_decision(client: Any, name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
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


def _handle_profiles(client: Any, _name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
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


def _handle_playbook(client: Any, _name: str, args: dict[str, Any], _req_at: float | None, _hooks: Any) -> dict[str, Any]:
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


_TOOL_HANDLERS: dict[str, Callable[[Any, str, dict[str, Any], float | None, Any], dict[str, Any]]] = {
    "codex_route": _handle_route,
    "codex_list_models": _handle_list_models,
    "codex_app_models": _handle_list_models,
    "codex_ask": _handle_ask,
    "codex_run_task": _handle_run_or_start_task,
    "codex_start_task": _handle_run_or_start_task,
    "codex_dispatch_wave": _handle_dispatch_wave,
    "codex_wave_status": lambda c, _n, a, _r, _h: c.wave_status(
        wave_id=_require_str(a, "wave_id"),
        wait_sec=a.get("wait_sec", 0),
        cancel=_optional_bool(a, "cancel"),
    ),
    "codex_review": _handle_review,
    "codex_generate_image": _handle_generate_image,
    "codex_task_status": lambda c, _n, a, r, _h: c.task_status(
        job_id=_require_str(a, "job_id"),
        wait_sec=a.get("wait_sec", 0),
        request_received_at=r,
    ),
    "codex_cancel_task": lambda c, _n, a, _r, _h: c.cancel_task(job_id=_require_str(a, "job_id")),
    "codex_manage_threads": _handle_manage_threads,
    "codex_app_threads": _handle_manage_threads,
    "codex_open_monitor": _handle_telemetry_views,
    "codex_open_status": _handle_telemetry_views,
    "codex_get_telemetry": _handle_telemetry_views,
    "codex_clear_telemetry": lambda c, _n, _a, _r, _h: c.clear_telemetry(),
    "codex_app_health": _handle_health,
    "codex_app_quota": lambda c, _n, a, _r, _h: c.get_rate_limits(
        force=_optional_bool(a, "force"),
        session_key=_optional_session_key(a),
    ),
    "codex_use_reset_credit": _handle_use_reset_credit,
    "codex_app_consume_reset_credit": _handle_consume_reset_credit,
    "codex_app_tibo_status": lambda c, _n, a, _r, _h: c.get_tibo_reset_status(force=_optional_bool(a, "force")),
    "codex_app_tibo_dismiss": lambda c, _n, a, _r, _h: c.dismiss_tibo_reset_alert(str(a.get("post_id") or "")),
    "codex_app_adopt_session": _handle_adopt_session,
    "codex_app_accounts_status": _handle_accounts_status,
    "codex_app_accounts_import": _handle_accounts_import,
    "codex_app_accounts_switch": _handle_accounts_switch,
    "codex_app_accounts_remove": _handle_accounts_remove,
    "codex_app_global_rules": _handle_global_rules,
    "codex_app_pi_agent": _handle_pi_agent,
    "codex_app_warmup": _handle_warmup,
    "codex_app_get_prefs": _handle_get_prefs,
    "codex_app_set_prefs": _handle_set_prefs,
    "codex_app_check_update": lambda _c, _n, a, _r, h: h.check_for_updates(
        h.REPO_ROOT,
        fetch=_optional_bool(a, "fetch", True),
        force=_optional_bool(a, "force", True),
    ),
    "codex_app_apply_update": lambda _c, _n, _a, _r, h: h.apply_update(h.REPO_ROOT),
    "codex_app_quota_decisions": lambda c, _n, a, _r, _h: c.list_quota_decisions(
        session_key=_optional_session_key(a),
        include_resolved=bool(_optional_bool(a, "include_resolved")),
    ),
    "codex_app_resolve_quota_decision": _handle_resolve_quota_decision,
    "codex_resolve_quota_decision": _handle_resolve_quota_decision,
    "codex_build_decision_card": lambda c, _n, a, _r, _h: c.build_decision_card(
        goal=_require_str(a, "goal"),
        profile_id=str(a.get("profile_id") or "general_auto"),
        consensus_points=_optional_str_list(a, "consensus_points"),
        forks=a.get("forks"),
        ambiguity_questions=a.get("ambiguity_questions"),
        cross_exam_result=a.get("cross_exam_result"),
        session_key=_optional_session_key(a),
    ),
    "codex_profiles": _handle_profiles,
    "codex_agents": _handle_agents,
    "codex_app_launch_skill": lambda c, _n, a, _r, _h: c.launch_profile_skill(
        name=_optional_str(a, "name"),
        source_text=_optional_str(a, "source_text"),
        template_mode=_optional_str(a, "template_mode"),
        base_profile_id=_optional_str(a, "base_profile_id"),
        skill_command=str(a.get("skill_command") or "/codex-profile"),
    ),
    "codex_app_playbook": _handle_playbook,
}

_BINDING_TRIGGER_TOOLS = HANDOFF_TOOLS | {"codex_start_task", "codex_dispatch_wave", "codex_resolve_quota_decision"}


def dispatch_tool_call(
    client: Any,
    public_name: str,
    args: dict[str, Any],
    *,
    request_received_at: float | None = None,
    hooks: Any,
) -> dict[str, Any]:
    name = require_public_tool_name(public_name)
    if name in _BINDING_TRIGGER_TOOLS:
        hooks._record_sidebar_binding(client, _optional_session_key(args))
    handler = _TOOL_HANDLERS.get(name)
    if handler is None:
        raise LookupError(f"Unknown tool: {public_name_for(name)}")
    return handler(client, name, args, request_received_at, hooks)
