"""Reset-credit eligibility evaluation and official RPC redemption service."""

from __future__ import annotations

import math
from pathlib import Path
import time
from typing import Any, Callable
import uuid

from codex_mcp.account_pool import _has_auth_file
from codex_mcp.account_routing import resolve_account_by_id


def parse_rate_limit_reset_credits(
    raw: dict[str, Any], *, primary_used: int | float | None = None, secondary_used: int | float | None = None,
) -> dict[str, Any]:
    limits = raw.get("rateLimits") or {}
    ordinary = limits.get("ordinaryUsageAllowed", raw.get("ordinaryUsageAllowed"))
    if primary_used is None and isinstance(limits.get("primary"), dict):
        primary_used = limits["primary"].get("usedPercent")
    if secondary_used is None and isinstance(limits.get("secondary"), dict):
        secondary_used = limits["secondary"].get("usedPercent")
    credits = raw.get("rateLimitResetCredits") or {}
    count = credits.get("availableCount")
    rows = credits.get("credits")
    if not isinstance(rows, list):
        rows = []
    return {
        "ordinary_usage_allowed": True if ordinary is None else bool(ordinary),
        "reset_eligible_hint": ordinary is False or any(
            type(used) in (int, float) and math.isfinite(used) and used >= 100
            for used in (primary_used, secondary_used)
        ),
        "reset_credits_available": count if type(count) is int and count >= 0 else None,
        "reset_credits": [
            {
                "id": str(item["id"]),
                "status": str(item.get("status") or "unknown"),
                "reset_type": str(item.get("resetType") or "unknown"),
                "granted_at": item.get("grantedAt"),
                "expires_at": item.get("expiresAt"),
                "title": item.get("title"),
                "description": item.get("description"),
            }
            for item in rows if isinstance(item, dict) and item.get("id")
        ],
    }


def eval_reset_condition(
    cond: dict[str, Any],
    quota: dict[str, Any],
    now: float,
    *,
    parse_reset_ts: Callable[[Any], float | None],
) -> tuple[bool, str]:
    metric = cond["metric"]
    op = cond["op"]
    target = cond["value"]

    actual: float | None = None
    if metric == "primary_remaining_percent":
        val = (quota.get("primary") or {}).get("remaining_percent")
        if type(val) in (int, float) and math.isfinite(val):
            actual = float(val)
    elif metric == "secondary_remaining_percent":
        val = (quota.get("secondary") or {}).get("remaining_percent")
        if type(val) in (int, float) and math.isfinite(val):
            actual = float(val)
    elif metric == "hours_to_5h_reset":
        ts = parse_reset_ts((quota.get("primary") or {}).get("resets_at"))
        if ts is not None:
            actual = max(0.0, (ts - now) / 3600.0)
    elif metric == "hours_to_weekly_reset":
        ts = parse_reset_ts((quota.get("secondary") or {}).get("resets_at"))
        if ts is not None:
            actual = max(0.0, (ts - now) / 3600.0)
    elif metric == "reset_credits_available":
        val = quota.get("reset_credits_available")
        if type(val) is int:
            actual = float(val)
    elif metric == "ordinary_usage_blocked":
        allowed = quota.get("ordinary_usage_allowed")
        if type(allowed) is bool:
            actual = 1.0 if allowed is False else 0.0

    if actual is None:
        return False, f"{metric}:unavailable"

    if op == "lte":
        passed = actual <= target
    elif op == "lt":
        passed = actual < target
    elif op == "gte":
        passed = actual >= target
    elif op == "gt":
        passed = actual > target
    elif op == "eq":
        passed = actual == target
    else:
        passed = False
    return passed, f"{metric}({actual:g} {op} {target:g})"


def _reset_target(
    client: Any, prefs: dict[str, Any], session_key: str | None, account_id: str | None,
    expected_account_id: str | None, expected_account_fingerprint: str | None = None,
) -> tuple[dict[str, Any], Path | None, bool]:
    from codex_mcp.account_routing import compute_profile_fingerprint
    if account_id is None:
        binding, target, home = client._resolve_session_account(
            prefs, session_key=session_key, require_usable=True,
        )
        assert target is not None
        pinned = binding["mode"] == "pinned"
    else:
        target, home = resolve_account_by_id(prefs, client.account_pool, account_id)
        if not target["enabled"]:
            raise ValueError(f"Codex account is disabled: {account_id!r}")
        if not _has_auth_file(target["codex_home"]):
            raise ValueError(f"Codex account is not signed in: {account_id!r}")
        pinned = True
    if expected_account_id is not None and target["id"] != expected_account_id:
        raise ValueError("Active Codex account changed before reset credit redemption. Refresh and retry.")
    if expected_account_fingerprint is not None:
        actual_fp = compute_profile_fingerprint(target)
        if actual_fp != expected_account_fingerprint:
            raise ValueError(
                "RESET_CREDIT_IDENTITY_MISMATCH: Target Codex account identity changed before reset credit redemption. Refresh and retry."
            )
    return target, home, pinned


def _refresh_quota(client: Any, session_key: str | None, account_id: str | None) -> dict[str, Any]:
    if session_key is None and account_id is None:
        return client.get_rate_limits(force=True)
    return client.get_rate_limits(force=True, session_key=session_key, account_id=account_id)


def consume_reset_credit(
    client: Any,
    *,
    account_id: str | None = None,
    credit_id: str | None = None,
    idempotency_key: str | None = None,
    expected_account_id: str | None = None,
    expected_account_fingerprint: str | None = None,
    session_key: str | None = None,
    allow_active_turn: bool = False,
) -> dict[str, Any]:
    """Redeem a credit using the official Codex app-server RPC."""
    key = str(uuid.uuid4()) if idempotency_key is None else idempotency_key
    params: dict[str, Any] = {"idempotencyKey": key}
    if credit_id is not None:
        params["creditId"] = credit_id
    with client._lifecycle_lock:
        prefs = client.get_prefs(session_key=session_key)
        target_acc, target_home, pinned = _reset_target(
            client, prefs, session_key, account_id, expected_account_id, expected_account_fingerprint,
        )
        target_id = target_acc["id"]
        rt = client._runtime_for(target_id)
        # Policy redemption is nested inside use_reset_credit's transaction.
        trigger = "model" if rt.reset_credit_in_progress else "manual"
        with client._reset_credit_transaction(runtime=rt):
            if account_id is not None and not allow_active_turn:
                with rt.state_lock:
                    if rt.in_flight_turns:
                        raise RuntimeError(f"Codex account {target_id!r} has running turns.")
            client._ensure_runtime_started(rt, codex_home=target_home, is_pinned=pinned)
            result = client._call_request("account/rateLimitResetCredit/consume", params, timeout_sec=15.0, runtime=rt)
            if not isinstance(result, dict) or not isinstance(result.get("outcome"), str):
                raise RuntimeError(
                    f"Codex account/rateLimitResetCredit/consume returned unexpected payload: {result!r}"
                )
            outcome = result["outcome"]
            client.account_pool.record_reset_credit_event(
                account_id=target_id, account_label=target_acc["label"], credit_id=credit_id or result.get("creditId"),
                outcome=outcome, trigger=trigger,
            )
            ok = outcome in ("reset", "alreadyRedeemed")
            rt.reset_credit_redeemed_refresh = ok
            try:
                quota = _refresh_quota(client, session_key, target_id if pinned else None)
                if ok:
                    pool_patch: dict[str, Any] = {"last_reset_credit_redeemed_at": time.time()}
                    if quota.get("available"):
                        primary_rem = (quota.get("primary") or {}).get("remaining_percent")
                        if isinstance(primary_rem, (int, float)) and primary_rem > 0:
                            pool_patch.update({
                                "paused": False,
                                "reason": None,
                                "primary_remaining_percent": primary_rem,
                                "resets_at": (quota.get("primary") or {}).get("resets_at"),
                            })
                            with rt.state_lock:
                                if isinstance(rt.quota_guard_state, dict) and rt.quota_guard_state.get("paused"):
                                    rt.quota_guard_state = {**rt.quota_guard_state, "paused": False, "reason": None}
                        pool_patch.update({
                            "reset_credits_available": quota.get("reset_credits_available"),
                            "reset_credits": [dict(card) for card in quota.get("reset_credits", [])],
                            "reset_eligible_hint": quota.get("reset_eligible_hint"),
                            "credits_checked_at": quota.get("fetched_at"),
                        })
                    client.account_pool.update_runtime(target_id, pool_patch)
                elif account_id is not None and quota.get("available"):
                    client.account_pool.update_runtime(target_id, {
                        "reset_credits_available": quota.get("reset_credits_available"),
                        "reset_credits": [dict(card) for card in quota.get("reset_credits", [])],
                        "reset_eligible_hint": quota.get("reset_eligible_hint"),
                        "credits_checked_at": quota.get("fetched_at"),
                    })
            finally:
                rt.reset_credit_redeemed_refresh = False
                if ok:
                    wake = getattr(client, "_recovery_wake", None)
                    if wake is not None:
                        wake.set()
                    wake_if_waiting = getattr(client, "wake_recovery_watcher_if_waiting", None)
                    if callable(wake_if_waiting):
                        wake_if_waiting()
    return {
        "ok": ok,
        "outcome": outcome,
        "idempotency_key": key,
        "quota": quota,
    }


def use_reset_credit(
    client: Any,
    *,
    account_id: str | None = None,
    expected_account_id: str | None = None,
    expected_account_fingerprint: str | None = None,
    dry_run: bool = False,
    reason: str | None = None,
    session_key: str | None = None,
    now_fn: Callable[[], float],
    allow_active_turn: bool = False,
) -> dict[str, Any]:
    """Check the user's policy (multi-scenario OR / multi-condition AND, or legacy flat) before redemption."""
    if type(dry_run) is not bool:
        raise ValueError("dry_run must be a boolean.")
    if reason is not None and not isinstance(reason, str):
        raise ValueError("reason must be a string.")

    with client._lifecycle_lock:
        prefs = client.get_prefs(session_key=session_key)
        target_acc, _, pinned = _reset_target(
            client, prefs, session_key, account_id, expected_account_id, expected_account_fingerprint,
        )
        target_id = target_acc["id"]
        rt = client._runtime_for(target_id)
        with client._reset_credit_transaction(runtime=rt):
            policy = prefs["reset_credit_policy"]
            quota = _refresh_quota(client, session_key, target_id if pinned else None)
            failed_checks: list[str] = []
            if not policy["allow_model_auto_use"]:
                failed_checks.append("allow_model_auto_use")
            if quota.get("available") is not True:
                failed_checks.append("quota.available")
            credits = quota.get("reset_credits_available")
            if type(credits) is not int or credits <= policy["min_reset_credits_reserve"]:
                failed_checks.append("reset_credits_available")

            scenarios = policy.get("scenarios") or []
            matched_scenario: dict[str, Any] | None = None
            scenario_results: list[dict[str, Any]] | None = None

            if scenarios:
                now = now_fn()
                scenario_results = []
                indexed = sorted(
                    enumerate(scenarios),
                    key=lambda pair: (
                        int(pair[1].get("priority", 1))
                        if isinstance(pair[1].get("priority", 1), int) and not isinstance(pair[1].get("priority", 1), bool)
                        else 1,
                        pair[0],
                    ),
                )
                for idx, sc in indexed:
                    sc_id = sc.get("id") or f"scenario-{idx + 1}"
                    sc_name = sc.get("name") or f"Scenario {idx + 1}"
                    sc_priority = (
                        int(sc.get("priority", 1))
                        if isinstance(sc.get("priority", 1), int) and not isinstance(sc.get("priority", 1), bool)
                        else 1
                    )
                    enabled = sc.get("enabled", True) is not False
                    conditions = sc.get("conditions") or []
                    if not enabled:
                        scenario_results.append(
                            {
                                "id": sc_id,
                                "name": sc_name,
                                "priority": sc_priority,
                                "enabled": False,
                                "matched": False,
                                "failed_conditions": ["disabled"],
                            }
                        )
                        continue
                    if not conditions:
                        scenario_results.append(
                            {
                                "id": sc_id,
                                "name": sc_name,
                                "priority": sc_priority,
                                "enabled": True,
                                "matched": False,
                                "failed_conditions": ["empty_conditions"],
                            }
                        )
                        continue
                    groups_map: dict[int, list[dict[str, Any]]] = {}
                    for cond in conditions:
                        c_pri = (
                            int(cond.get("priority", 1))
                            if isinstance(cond.get("priority", 1), int) and not isinstance(cond.get("priority", 1), bool)
                            else 1
                        )
                        groups_map.setdefault(c_pri, []).append(cond)
                    sc_failed: list[str] = []
                    priority_groups: list[dict[str, Any]] = []
                    blocking_priority: int | None = None
                    for pri_level in sorted(groups_map):
                        grp_failed: list[str] = []
                        for cond in groups_map[pri_level]:
                            ok_cond, desc = client._eval_reset_condition(cond, quota, now)
                            if not ok_cond:
                                grp_failed.append(f"P{pri_level}:{desc}")
                                sc_failed.append(f"P{pri_level}:{desc}")
                        grp_passed = not grp_failed
                        if not grp_passed and blocking_priority is None:
                            blocking_priority = pri_level
                        priority_groups.append(
                            {
                                "priority": pri_level,
                                "condition_count": len(groups_map[pri_level]),
                                "passed": grp_passed,
                                "failed_conditions": grp_failed,
                            }
                        )
                    sc_matched = not sc_failed
                    entry = {
                        "id": sc_id,
                        "name": sc_name,
                        "priority": sc_priority,
                        "enabled": True,
                        "matched": sc_matched,
                        "blocking_priority": blocking_priority,
                        "priority_groups": priority_groups,
                        "failed_conditions": sc_failed,
                    }
                    scenario_results.append(entry)
                    if sc_matched and matched_scenario is None:
                        matched_scenario = entry
                if matched_scenario is None:
                    failed_checks.append("no_matching_scenario")
            else:
                primary = quota.get("primary")
                secondary = quota.get("secondary")
                for name, window, limit in (
                    ("primary", primary, policy["min_5h_remaining_percent"]),
                    ("secondary", secondary, policy["min_weekly_remaining_percent"]),
                ):
                    remaining = (window or {}).get("remaining_percent")
                    if type(remaining) not in (int, float) or not 0 <= remaining <= limit:
                        failed_checks.append(f"{name}.remaining_percent")

                max_hours = policy["max_hours_to_weekly_reset"]
                resets_at = (secondary or {}).get("resets_at")
                if max_hours > 0:
                    parsed_resets = client._parse_reset_timestamp(resets_at)
                    if (
                        parsed_resets is None
                        or max(0, (parsed_resets - now_fn()) / 3600) > max_hours
                    ):
                        failed_checks.append("max_hours_to_weekly_reset")

            eligible = not failed_checks
            extra: dict[str, Any] = {}
            if scenario_results is not None:
                extra["scenario_results"] = scenario_results
                extra["matched_scenario"] = matched_scenario
            if eligible and not dry_run:
                fp_kwargs: dict[str, Any] = {}
                if expected_account_fingerprint is not None:
                    fp_kwargs["expected_account_fingerprint"] = expected_account_fingerprint
                if account_id is not None:
                    consume_res = consume_reset_credit(
                        client, account_id=target_id, session_key=session_key, expected_account_id=target_id,
                        allow_active_turn=allow_active_turn,
                        **fp_kwargs,
                    )
                elif session_key is not None:
                    consume_res = client.consume_reset_credit(
                        session_key=session_key, expected_account_id=target_id, **fp_kwargs,
                    )
                else:
                    consume_res = client.consume_reset_credit(**fp_kwargs)
                return {**consume_res, "eligible": True, "policy": policy, **extra}
            return {
                "ok": False,
                "eligible": eligible,
                "dry_run": dry_run,
                "failed_checks": failed_checks,
                "policy": policy,
                "quota": quota,
                **extra,
            }
