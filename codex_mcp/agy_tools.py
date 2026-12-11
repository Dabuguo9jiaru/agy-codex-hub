"""App-only AGY tool schemas and the MCP response boundary."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlencode

from .agy_bridge import AgyBridge, BridgeUnavailable, RestartRelease, switcher_disabled


METHODS = {
    "codex_app_agy_overview": "get_overview",
    "codex_app_agy_refresh_quota": "refresh_quota",
    "codex_app_agy_switch_account": "switch_account",
    "codex_app_agy_set_auto_switch": "set_auto_switch",
}
UNAVAILABLE = (
    "disabled_by_env", "node_not_found", "node_version_unsupported", "viewer_not_found",
    "viewer_invalid", "bridge_unavailable", "duplicate_owner",
)
_CONTRACT = json.loads((Path(__file__).with_name("agy") / "contracts" / "v1.json").read_text(encoding="utf-8"))
_SPECS = _CONTRACT["tools"]
_DEFINITIONS = _CONTRACT["definitions"]


def _tool(name: str, method: str) -> dict[str, Any]:
    spec = _SPECS[method]
    output = copy.deepcopy(spec["outputSchema"])
    output["definitions"] = _DEFINITIONS
    if method == "get_overview":
        extra = {
            "available": {"type": "boolean"},
            "unavailableReason": {"enum": [None, *UNAVAILABLE]},
            "codexBusy": {"type": "boolean"},
        }
        output["properties"].update(extra)
        output["properties"]["viewerError"] = extra["unavailableReason"]
        output["required"].extend(extra)
    return {
        "name": name, "title": spec["title"], "description": spec["description"],
        "inputSchema": spec["inputSchema"], "outputSchema": output, "_meta": spec["meta"],
    }


TOOLS = [_tool(name, method) for name, method in METHODS.items()]
_REASONS = frozenset("""
    active_account_missing_credential active_host_unavailable viewer_auto_switch_enabled
    candidate_quota_stale no_eligible_candidates generation_in_progress idle_required idle_unverified
    quota_block_unconfirmed quota_block_recovered source_account_changed target_not_eligible
    auto_switch_aborted auto_switch_persistence_failed concurrent_in_flight restart_pending
    switch_lock_busy desktop_executable_not_found worker_stage_failed switch_failed viewer_unavailable
    language_server_unavailable deferred_codex_busy switch_aborted account_not_found account_suspended
    target_auth_invalid missing_target_refresh_token already_active invalid_confirmation_id
    rate_limited_429 direct_query_disabled refresh_blocked stale_discarded auth_invalid refresh_failed
""".split()) | frozenset(UNAVAILABLE)
_SUMMARIES = {
    "get_overview": "AGY account overview.",
    "refresh_quota": "AGY quota refresh result.",
    "switch_account": "AGY account switch result.",
    "set_auto_switch": "AGY auto-switch settings.",
}
_UNSAFE_LABEL = re.compile(
    r"[\x00-\x1f\x7f/\\:=]|\b(?:oauth|access[_ -]?token|refresh[_ -]?token|bearer|token|secret|password|stack trace)\b"
    r"|\bya29\.|[\w-]{40}", re.I,
)
_EMAIL = re.compile(r"[\w.+%-]+@[\w.-]+\.[a-z\d-]{2,}", re.I | re.ASCII)
_ID = re.compile(r"[a-z\d_.@+-]{1,256}", re.I | re.ASCII)
_UUID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")


def _object(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _enum(value: Any, allowed, fallback=None):
    return value if isinstance(value, str) and value in allowed else fallback


def _number(value: Any):
    return value if type(value) in (int, float) and abs(value) <= 1.7976931348623157e308 and math.isfinite(value) else None


def _email(value: Any) -> str | None:
    return value if isinstance(value, str) and len(value) <= 254 and _EMAIL.fullmatch(value) else None


def _account_id(value: Any) -> str | None:
    return value if (
        isinstance(value, str) and _ID.fullmatch(value)
        and not value.lower().startswith(("1//", "sk-", "ya29.", "eyj"))
        and (len(value) <= 64 or "@" in value)
    ) else None


def _label(value: Any) -> str | None:
    return value if isinstance(value, str) and 0 < len(value) <= 120 and not _UNSAFE_LABEL.search(value) else None


def _window(value: Any) -> dict | None:
    if not isinstance(value, dict):
        return None
    pct = _number(value.get("remainingPct"))
    return {
        "remainingPct": min(100, max(0, pct)) if pct is not None else None,
        "resetAtMs": _number(value.get("resetAtMs")), "isResetPassed": value.get("isResetPassed") is True,
    }


def _account(value: Any) -> dict | None:
    value = _object(value)
    account_id, email = _account_id(value.get("accountId")), _email(value.get("email"))
    if not account_id or not email:
        return None
    pools = []
    raw_pools = value.get("pools")
    if isinstance(raw_pools, list):
        for pool_key, label in (("shared_gemini_main", "Gemini"), ("shared_3p_pool", "Claude / GPT")):
            pool = next((item for item in raw_pools if _object(item).get("poolKey") == pool_key), None)
            if pool is not None:
                pools.append({
                    "poolKey": pool_key, "label": label,
                    "fiveHour": _window(pool.get("fiveHour")), "weekly": _window(pool.get("weekly")),
                })
    return {
        "accountId": account_id, "email": email, "name": _label(value.get("name")),
        "tierLabel": _label(value.get("tierLabel")), "isActive": value.get("isActive") is True,
        "switchable": value.get("switchable") is True, "switchBlockReason": _enum(
            value.get("switchBlockReason"), _DEFINITIONS["account"]["properties"]["switchBlockReason"]["enum"],
        ),
        "quotaUpdatedAtMs": _number(value.get("quotaUpdatedAtMs")), "pools": pools,
    }


def _field_enum(definition: str, field: str, value: Any, fallback=None):
    return _enum(value, _DEFINITIONS[definition]["properties"][field]["enum"], fallback)


def _offload_advice(value: dict, fields: dict) -> dict:
    status = _enum(value.get("status"), fields["status"]["enum"], "unknown")
    advice = {
        "status": status,
        "hasEligibleStandby": value.get("hasEligibleStandby") is True,
        "secondaryPoolUsable": value.get("secondaryPoolUsable") is True,
        "recommendedStrategy": _enum(value.get("recommendedStrategy"), fields["recommendedStrategy"]["enum"])
        if status in {"low_no_standby", "exhausted_no_standby"} else None,
    }
    for key in ("geminiFiveHourPct", "geminiWeeklyPct"):
        pct = _number(value.get(key))
        advice[key] = min(100, max(0, pct)) if pct is not None else None
    return advice


def _auto(value: Any, unavailable: str | None = None) -> dict:
    value = _object(value)
    candidate = _object(value.get("nextCandidate"))
    account_id, email = _account_id(candidate.get("accountId")), _email(candidate.get("email"))
    selection = _field_enum("autoSwitchCandidate", "selectionReason", candidate.get("selectionReason"))
    event = _object(value.get("lastEvent"))
    trigger = _field_enum("autoSwitchLastEvent", "trigger", event.get("trigger"))
    outcome = _field_enum("autoSwitchLastEvent", "outcome", event.get("outcome"))
    at = _number(event.get("atMs"))
    return {
        "enabled": value.get("enabled") is True,
        "proactiveEarliestReset": value.get("proactiveEarliestReset") is True,
        "status": _field_enum("autoSwitchState", "status", value.get("status"), "error" if unavailable else "disabled"),
        "reasonCode": unavailable or _enum(value.get("reasonCode"), _REASONS),
        "cooldownUntilMs": _number(value.get("cooldownUntilMs")),
        "nextCandidate": {
            "accountId": account_id, "email": email, "selectionReason": selection,
            "weeklyResetAtMs": _number(candidate.get("weeklyResetAtMs")),
            "fiveHourResetAtMs": _number(candidate.get("fiveHourResetAtMs")),
        } if account_id and email and selection else None,
        "lastEvent": {
            "trigger": trigger, "outcome": outcome, "atMs": at, "targetEmail": _email(event.get("targetEmail")),
            "reasonCode": _enum(event.get("reasonCode"), _REASONS),
        } if trigger and outcome and at is not None else None,
    }


def _project(method: str, value: Any, args: dict, busy: bool, unavailable: str | None) -> dict:
    data = _object(value)
    result = {"schemaVersion": 1}
    fields = _SPECS[method]["outputSchema"]["properties"]
    if method == "get_overview":
        available = unavailable is None and data.get("viewerAvailable") is True
        reason = None if available else unavailable or _enum(data.get("viewerError"), UNAVAILABLE, "bridge_unavailable")
        view = data if available else {}
        active, state = _object(view.get("active")), _object(view.get("switchState"))
        reported = _object(data.get("switchState"))
        if not available and reported.get("status") == "failed" and reported.get("messageCode") == "switch_aborted":
            state = reported
        email = _email(active.get("email"))
        accounts = view.get("accounts")
        result.update(
            available=available, unavailableReason=reason, viewerAvailable=available, viewerError=reason,
            directBackupQueryEnabled=view.get("directBackupQueryEnabled") is True, codexBusy=busy,
            active={"email": email, "source": _enum(
                active.get("source"), fields["active"]["properties"]["source"]["enum"], "none",
            ) if email else "none"},
            accounts=[account for item in accounts if (account := _account(item)) is not None]
            if isinstance(accounts, list) else [],
            switchState={
                "status": _enum(state.get("status"), fields["switchState"]["properties"]["status"]["enum"], "idle"),
                "targetEmail": _email(state.get("targetEmail")),
                "rollback": _enum(state.get("rollback"), fields["switchState"]["properties"]["rollback"]["enum"], "not_needed"),
                "messageCode": _enum(state.get("messageCode"), _REASONS),
            },
        )
        if args.get("includeAutoSwitch") is True:
            result["autoSwitch"] = _auto(view.get("autoSwitch"), reason)
        if isinstance(data.get("offloadAdvice"), dict):
            result["offloadAdvice"] = _offload_advice(
                _object(view.get("offloadAdvice")), fields["offloadAdvice"]["properties"],
            )
        return result
    if method == "set_auto_switch":
        return {**result, "autoSwitch": _auto(data.get("autoSwitch"), unavailable)}
    status = _enum(data.get("status"), fields["status"]["enum"], "failed")
    reason = unavailable or _enum(data.get("reason"), _REASONS)
    if method == "refresh_quota":
        account = None if reason in {"account_not_found", "viewer_unavailable", *UNAVAILABLE} else _account(data.get("account"))
        if account and account["accountId"] != _account_id(args.get("accountId")):
            account = None
        return {
            **result, "accountId": account["accountId"] if account else "", "status": status, "reason": reason,
            "retryAtMs": _number(data.get("retryAtMs")),
            "account": account,
        }
    email = _email(data.get("targetEmail"))
    confirmation = data.get("confirmationId")
    url = None
    if email and status in {"already_active", "restart_scheduled"}:
        expected = "https://accounts.google.com/AccountChooser?" + urlencode({
            "Email": email, "continue": "https://antigravity.google.com/",
        })
        if data.get("handoffUrl") == expected:
            url = expected
    return {
        **result, "status": status, "reason": reason, "targetEmail": email, "handoffUrl": url,
        "confirmationId": confirmation if status == "confirmation_required" and isinstance(confirmation, str)
        and _UUID.fullmatch(confirmation) else None,
        "rollback": _enum(data.get("rollback"), fields["rollback"]["enum"], "not_needed"),
    }


def call_tool(name: str, args: Any, *, busy: bool, bridge: AgyBridge | None
              ) -> tuple[dict, RestartRelease | None]:
    method = METHODS[name]
    schema = _SPECS[method]["inputSchema"]
    if (not isinstance(args, dict) or len(args) < schema.get("minProperties", 0)
            or not set(schema.get("required", ())) <= args.keys()
            or any(key not in schema["properties"] for key in args)):
        raise ValueError("Invalid AGY tool arguments.")
    for key, value in args.items():
        field = schema["properties"][key]
        if field["type"] == "boolean" and type(value) is not bool:
            raise ValueError("Invalid AGY tool arguments.")
        if field["type"] == "string" and (
            not isinstance(value, str) or not field["minLength"] <= len(value) <= field["maxLength"]
        ):
            raise ValueError("Invalid AGY tool arguments.")
    raw, release = None, None
    unavailable = None
    try:
        if bridge is None:
            raise BridgeUnavailable("disabled_by_env" if switcher_disabled() else "bridge_unavailable")
        raw, release = bridge.call(method, args)
    except BridgeUnavailable as exc:
        unavailable = _enum(str(exc), UNAVAILABLE, "bridge_unavailable")
    if release is not None:
        # The handle is only valid for a staged restart and must stay on the private channel.
        if _object(raw).get("status") != "restart_scheduled" or release.release_id in json.dumps(raw):
            bridge.finish_restart(release, go=False)
            raw, release, unavailable = None, None, "bridge_unavailable"
    elif method == "switch_account" and _object(raw).get("status") == "restart_scheduled":
        raw, unavailable = None, "bridge_unavailable"
    data = _project(method, raw, args, busy, unavailable)
    return {"content": [{"type": "text", "text": _SUMMARIES[method]}], "structuredContent": data}, release
