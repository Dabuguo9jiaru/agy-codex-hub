"""Reset-credit eligibility evaluation and official RPC redemption service."""

from __future__ import annotations

import math
from typing import Any, Callable
import uuid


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


def consume_reset_credit(
    client: Any,
    *,
    credit_id: str | None = None,
    idempotency_key: str | None = None,
    expected_account_id: str | None = None,
    session_key: str | None = None,
) -> dict[str, Any]:
    """Redeem a credit using the official Codex app-server RPC."""
    key = str(uuid.uuid4()) if idempotency_key is None else idempotency_key
    params: dict[str, Any] = {"idempotencyKey": key}
    if credit_id is not None:
        params["creditId"] = credit_id
    with client._lifecycle_lock:
        prefs = client.get_prefs(session_key=session_key)
        binding, target_acc, target_home = client._resolve_session_account(
            prefs, session_key=session_key, require_usable=True,
        )
        assert target_acc is not None
        target_id = str(target_acc["id"])
        rt = client._runtime_for(target_id)
        with client._reset_credit_transaction(runtime=rt):
            if expected_account_id is not None and target_id != expected_account_id:
                raise ValueError("Active Codex account changed before reset credit redemption. Refresh and retry.")
            client._ensure_runtime_started(rt, codex_home=target_home, is_pinned=(binding["mode"] == "pinned"))
            result = client._call_request("account/rateLimitResetCredit/consume", params, timeout_sec=15.0, runtime=rt)
            if not isinstance(result, dict) or not isinstance(result.get("outcome"), str):
                raise RuntimeError(
                    f"Codex account/rateLimitResetCredit/consume returned unexpected payload: {result!r}"
                )
            outcome = result["outcome"]
            rt.reset_credit_redeemed_refresh = outcome in ("reset", "alreadyRedeemed")
            try:
                quota = (
                    client.get_rate_limits(
                        force=True,
                        session_key=session_key,
                        account_id=target_id if binding["mode"] == "pinned" else None,
                    )
                    if session_key is not None
                    else client.get_rate_limits(force=True)
                )
            finally:
                rt.reset_credit_redeemed_refresh = False
    return {
        "ok": outcome in ("reset", "alreadyRedeemed"),
        "outcome": outcome,
        "idempotency_key": key,
        "quota": quota,
    }


def use_reset_credit(
    client: Any,
    *,
    dry_run: bool = False,
    reason: str | None = None,
    session_key: str | None = None,
    now_fn: Callable[[], float],
) -> dict[str, Any]:
    """Check the user's policy (multi-scenario OR / multi-condition AND, or legacy flat) before redemption."""
    if type(dry_run) is not bool:
        raise ValueError("dry_run must be a boolean.")
    if reason is not None and not isinstance(reason, str):
        raise ValueError("reason must be a string.")

    with client._lifecycle_lock:
        prefs = client.get_prefs(session_key=session_key)
        binding, target_acc, _ = client._resolve_session_account(
            prefs, session_key=session_key, require_usable=True,
        )
        assert target_acc is not None
        target_id = str(target_acc["id"])
        rt = client._runtime_for(target_id)
        with client._reset_credit_transaction(runtime=rt):
            policy = prefs["reset_credit_policy"]
            quota = (
                client.get_rate_limits(force=True)
                if session_key is None
                else client.get_rate_limits(
                    force=True,
                    session_key=session_key,
                    account_id=target_id if binding["mode"] == "pinned" else None,
                )
            )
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
                consume_res = (
                    client.consume_reset_credit(session_key=session_key, expected_account_id=target_id)
                    if session_key is not None
                    else client.consume_reset_credit()
                )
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
