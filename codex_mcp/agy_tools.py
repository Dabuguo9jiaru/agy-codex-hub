"""App-only AGY tool schemas and the MCP response boundary."""

from __future__ import annotations

import copy
from datetime import datetime
import json
import math
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlencode, urlparse

from .agy_bridge import AgyBridge, BridgeUnavailable, RestartRelease, switcher_disabled
from .tool_registry import TOOL_SPECS


METHODS = {spec.public_name: spec.agy_method for spec in TOOL_SPECS if spec.agy_method}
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
    tool_def: dict[str, Any] = {
        "name": name, "title": spec["title"], "description": spec["description"],
        "inputSchema": spec["inputSchema"], "outputSchema": output,
    }
    if spec.get("meta"):
        tool_def["_meta"] = spec["meta"]
    if spec.get("annotations"):
        tool_def["annotations"] = spec["annotations"]
    return tool_def


TOOLS = [_tool(name, method) for name, method in METHODS.items()]
_REASONS = frozenset("""
    active_account_missing_credential active_host_unavailable viewer_auto_switch_enabled
    low_quota_buffer only_tail_fallback candidate_quota_stale no_eligible_candidates no_mobile_ready_candidates
    generation_in_progress idle_required idle_unverified
    quota_block_unconfirmed quota_block_recovered source_account_changed target_not_eligible
    auto_switch_aborted auto_switch_persistence_failed concurrent_in_flight restart_pending
    switch_lock_busy desktop_executable_not_found worker_stage_failed switch_failed viewer_unavailable
    switch_wrong_account switch_verify_timeout cannot_remove_active
    language_server_unavailable deferred_codex_busy switch_aborted account_not_found account_suspended
    target_auth_invalid missing_target_refresh_token already_active invalid_confirmation_id
    weekly_exhausted_waiting_reset weekly_exhausted_unknown_reset cycle_cache_valid already_calibrated cooldown
    rate_limited_429 direct_query_disabled refresh_blocked stale_discarded auth_invalid refresh_failed
    oauth_client_unavailable oauth_server_bind_failed oauth_access_denied oauth_callback_error
    oauth_exchange_failed oauth_userinfo_failed oauth_enroll_failed oauth_timeout
""".split()) | frozenset(UNAVAILABLE)
_SUMMARIES = {
    "get_overview": "AGY account overview.",
    "refresh_quota": "AGY quota refresh result.",
    "switch_account": "AGY account switch result.",
    "set_auto_switch": "AGY auto-switch settings.",
    "remove_account": "AGY account removal result.",
    "oauth_login": "AGY OAuth login status.",
    "warmup": "AGY primary account daily warmup status.",
    "remote_status": "AGY remote accounts and quota status.",
    "remote_switch": "AGY remote account switch result.",
}
_UNSAFE_LABEL = re.compile(
    r"[\x00-\x1f\x7f/\\:=]|\b(?:oauth|access[_ -]?token|refresh[_ -]?token|bearer|token|secret|password|stack trace)\b"
    r"|\bya29\.|[\w-]{40}", re.I,
)
_EMAIL = re.compile(r"[\w.+%-]+@[\w.-]+\.[a-z\d-]{2,}", re.I | re.ASCII)
_ID = re.compile(r"[a-z\d_.@+-]{1,256}", re.I | re.ASCII)
_UUID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
_VIEWER_VERSION = re.compile(
    r"^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
    r"(?:-(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*)?$",
    re.ASCII,
)


def _object(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _enum(value: Any, allowed, fallback=None):
    return value if isinstance(value, str) and value in allowed else fallback


def _number(value: Any):
    return value if type(value) in (int, float) and abs(value) <= 1.7976931348623157e308 and math.isfinite(value) else None


def _email(value: Any) -> str | None:
    return value if isinstance(value, str) and len(value) <= 254 and _EMAIL.fullmatch(value) else None


def _viewer_version(value: Any) -> str | None:
    return value if isinstance(value, str) and len(value) <= 32 and _VIEWER_VERSION.fullmatch(value) else None


def _account_id(value: Any) -> str | None:
    return value if (
        isinstance(value, str) and _ID.fullmatch(value)
        and not value.lower().startswith(("1//", "sk-", "ya29.", "eyj"))
        and (len(value) <= 64 or "@" in value)
    ) else None


def _label(value: Any) -> str | None:
    return value if isinstance(value, str) and 0 < len(value) <= 120 and not _UNSAFE_LABEL.search(value) else None


def _oauth_auth_url(value: Any) -> str | None:
    if not isinstance(value, str) or not (40 <= len(value) <= 2048):
        return None
    if any(ch.isspace() or ord(ch) < 32 for ch in value):
        return None
    parsed = urlparse(value)
    if parsed.scheme != "https" or parsed.netloc != "accounts.google.com" or parsed.path != "/o/oauth2/v2/auth":
        return None
    return value


_LOCAL_PANEL_URL = re.compile(r"^http://localhost:\d{1,5}/\?token=[A-Za-z0-9_-]{16,128}$")


def _panel_url(value: Any) -> str | None:
    return value if isinstance(value, str) and _LOCAL_PANEL_URL.fullmatch(value) else None


def _epoch_ms(value: Any) -> int | None:
    ms = _number(value)
    return int(ms) if ms is not None and 0 <= ms <= _MAX_EPOCH_MS else None


def _window(value: Any) -> dict | None:
    if not isinstance(value, dict):
        return None
    pct = _number(value.get("remainingPct"))
    out = {
        "remainingPct": min(100, max(0, pct)) if pct is not None else None,
        "resetAtMs": _epoch_ms(value.get("resetAtMs")), "isResetPassed": value.get("isResetPassed") is True,
    }
    for key in ("projectedNextResetAtMs", "lastPassedResetAtMs"):
        if key in value:
            out[key] = _epoch_ms(value[key])
    cycles = value.get("cyclesAdvanced")
    if type(cycles) is int and cycles >= 0:
        out["cyclesAdvanced"] = cycles
    for key in ("isProjected", "needsCalibration"):
        if isinstance(value.get(key), bool):
            out[key] = value[key]
    return out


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
    out = {
        "accountId": account_id, "email": email, "name": _label(value.get("name")),
        "tierLabel": _label(value.get("tierLabel")), "isActive": value.get("isActive") is True,
        "switchable": value.get("switchable") is True, "switchBlockReason": _enum(
            value.get("switchBlockReason"), _DEFINITIONS["account"]["properties"]["switchBlockReason"]["enum"],
        ),
        "quotaUpdatedAtMs": _number(value.get("quotaUpdatedAtMs")),
        "mobileReady": value.get("mobileReady") is True,
        "autoSwitchEnabled": value.get("autoSwitchEnabled") is not False,
        "remoteSupported": value.get("remoteSupported") is not False,
        "pools": pools,
    }

    fields = _DEFINITIONS["account"]["properties"]
    rank = value.get("switchRank")
    if type(rank) is int and rank >= 0:
        out["switchRank"] = rank
    group = _enum(value.get("switchGroup"), fields.get("switchGroup", {}).get("enum", ()))
    if group:
        out["switchGroup"] = group
    policy = _object(value.get("directRefreshPolicy"))
    if policy and "directRefreshPolicy" in fields:
        reason = _enum(policy.get("reason"), fields["directRefreshPolicy"]["properties"]["reason"]["enum"])
        if reason and isinstance(policy.get("eligible"), bool):
            out["directRefreshPolicy"] = {
                "eligible": policy["eligible"], "reason": reason,
                "nextEligibleAtMs": _epoch_ms(policy.get("nextEligibleAtMs")),
            }
    return out


def _field_enum(definition: str, field: str, value: Any, fallback=None):
    return _enum(value, _DEFINITIONS[definition]["properties"][field]["enum"], fallback)


_ISO_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$")
_MAX_EPOCH_MS = 8_640_000_000_000_000
_MAX_WAIT_SEC = 365 * 24 * 3600


def _valid_iso_timestamp(raw: Any) -> str | None:
    if not isinstance(raw, str) or not _ISO_UTC.fullmatch(raw):
        return None
    try:
        datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
    except ValueError:
        return None
    return raw


def _offload_advice(value: dict, fields: dict) -> dict:
    status = _enum(value.get("status"), fields["status"]["enum"], "unknown")
    advice = {
        "status": status,
        "hasEligibleStandby": value.get("hasEligibleStandby") is True,
        "secondaryPoolUsable": value.get("secondaryPoolUsable") is True,
        "recommendedStrategy": None,
    }
    for key in ("geminiFiveHourPct", "geminiWeeklyPct"):
        pct = _number(value.get(key))
        advice[key] = min(100, max(0, pct)) if pct is not None else None
    for key in ("thresholdPct", "secondaryFiveHourPct", "secondaryWeeklyPct"):
        if key in value:
            pct = _number(value.get(key))
            advice[key] = min(100, max(0, pct)) if pct is not None else None
    for key in ("limitingPool", "limitingWindow"):
        if key in value:
            advice[key] = _enum(value.get(key), fields[key]["enum"])
    if "resetsAtMs" in value:
        raw_ms = _number(value.get("resetsAtMs"))
        advice["resetsAtMs"] = int(raw_ms) if raw_ms is not None and 0 <= raw_ms <= _MAX_EPOCH_MS else None
    if "resetsAtIso" in value:
        advice["resetsAtIso"] = _valid_iso_timestamp(value.get("resetsAtIso"))
    if "secondsUntilReset" in value:
        raw_sec = _number(value.get("secondsUntilReset"))
        advice["secondsUntilReset"] = int(raw_sec) if raw_sec is not None and 0 <= raw_sec <= _MAX_WAIT_SEC else None
    if "resumeWaitSec" in value:
        raw_wait = _number(value.get("resumeWaitSec"))
        advice["resumeWaitSec"] = int(raw_wait) if raw_wait is not None and 30 <= raw_wait <= _MAX_WAIT_SEC + 30 else None
    return advice


def _candidate(value: Any, *, tail: bool = False) -> dict | None:
    candidate = _object(value)
    account_id, email = _account_id(candidate.get("accountId")), _email(candidate.get("email"))
    selection = _field_enum("autoSwitchCandidate", "selectionReason", candidate.get("selectionReason"))
    if not account_id or not email or not selection:
        return None
    result = {
        "accountId": account_id, "email": email, "selectionReason": selection,
        "weeklyResetAtMs": _number(candidate.get("weeklyResetAtMs")),
        "fiveHourResetAtMs": _number(candidate.get("fiveHourResetAtMs")),
    }
    if tail:
        weekly = _number(candidate.get("weeklyRemainingPct"))
        if weekly is None or not 0 < weekly < 5:
            return None
        result["weeklyRemainingPct"] = weekly
    return result


def _auto(value: Any, unavailable: str | None = None) -> dict:
    value = _object(value)
    threshold = _number(value.get("lowQuotaThresholdPct"))
    upcoming = _object(value.get("upcomingReset"))
    account_id, email = _account_id(upcoming.get("accountId")), _email(upcoming.get("email"))
    reset = _number(upcoming.get("weeklyResetAtMs"))
    event = _object(value.get("lastEvent"))
    trigger = _field_enum("autoSwitchLastEvent", "trigger", event.get("trigger"))
    outcome = _field_enum("autoSwitchLastEvent", "outcome", event.get("outcome"))
    at = _number(event.get("atMs"))
    resume = _object(value.get("lastAutoResume"))
    resume_status = _field_enum("autoSwitchLastAutoResume", "status", resume.get("status"))
    resume_at = _epoch_ms(resume.get("atMs"))
    resume_mode = _field_enum("autoSwitchState", "autoResumeMode", value.get("autoResumeMode"))
    if resume_mode is None:
        resume_mode = "structured_handoff" if value.get("autoResumeAfterSwitch") is not False else "off"
    return {
        "enabled": value.get("enabled") is True,
        "proactiveEarliestReset": value.get("proactiveEarliestReset") is True,
        "autoResumeMode": resume_mode,
        "autoResumeAfterSwitch": resume_mode == "structured_handoff",
        "lowQuotaThresholdPct": threshold if threshold is not None and 0 <= threshold <= 50 else 10,
        "status": _field_enum("autoSwitchState", "status", value.get("status"), "error" if unavailable else "disabled"),
        "reasonCode": unavailable or _enum(value.get("reasonCode"), _REASONS),
        "cooldownUntilMs": _number(value.get("cooldownUntilMs")),
        "nextCandidate": _candidate(value.get("nextCandidate")),
        "fallbackCandidate": _candidate(value.get("fallbackCandidate"), tail=True),
        "upcomingReset": {
            "accountId": account_id, "email": email, "weeklyResetAtMs": reset,
        } if account_id and email and reset is not None and 0 < reset <= _MAX_EPOCH_MS else None,
        "lastEvent": {
            "trigger": trigger, "outcome": outcome, "atMs": at, "targetEmail": _email(event.get("targetEmail")),
            "reasonCode": _enum(event.get("reasonCode"), _REASONS),
        } if trigger and outcome and at is not None else None,
        "lastAutoResume": {
            "status": resume_status,
            "sourceConversationId": _account_id(resume.get("sourceConversationId")),
            "resumedConversationId": _account_id(resume.get("resumedConversationId")),
            "targetEmail": _email(resume.get("targetEmail")),
            "atMs": resume_at,
            "reason": _enum(resume.get("reason"), (
                "notify_in_place", "disabled", "expired", "ttl_expired", "switch_failed", "switch_aborted",
                "host_unavailable", "target_account_mismatch", "already_resumed_or_changed", "dispatch_failed",
                "source_unavailable", "source_running", "source_changed", "create_conversation_failed",
            )),
        } if resume_status and resume_at is not None else None,
    }


def _warmup_state(value: Any) -> dict:
    raw = _object(value)
    cfg = _object(raw.get("config"))
    raw_times = cfg.get("times") if isinstance(cfg.get("times"), list) else ["08:00"]
    times = [str(t)[:5] for t in raw_times[:6] if isinstance(t, str) and len(t) == 5] or ["08:00"]
    os_sync_raw = _object(raw.get("os_sync")) if isinstance(raw.get("os_sync"), dict) else None
    os_sync = (
        {
            "ok": bool(os_sync_raw.get("ok")),
            "mode": str(os_sync_raw.get("mode") or "in_process_only")[:32],
            "synced_at": _number(os_sync_raw.get("synced_at")),
            "tasks": [str(t)[:80] for t in (os_sync_raw.get("tasks") or [])[:12] if isinstance(t, str)],
            "error": str(os_sync_raw["error"])[:200] if isinstance(os_sync_raw.get("error"), str) else None,
        }
        if os_sync_raw is not None
        else None
    )
    last_raw = _object(raw.get("last_run")) if isinstance(raw.get("last_run"), dict) else None
    last_run = (
        {
            "date": str(last_raw.get("date") or "")[:16],
            "slot": str(last_raw.get("slot") or "")[:16],
            "status": str(last_raw.get("status") or "error")[:32],
            "account_email": _email(last_raw.get("account_email")),
            "duration_ms": int(_number(last_raw.get("duration_ms")) or 0),
            "ran_at": _number(last_raw.get("ran_at")),
            "manual": bool(last_raw.get("manual")),
            "deferred_from": str(last_raw["deferred_from"])[:8] if isinstance(last_raw.get("deferred_from"), str) else None,
            "resets_at": _number(last_raw.get("resets_at")),
            "deferred_until": _number(last_raw.get("deferred_until")),
            "reason": str(last_raw["reason"])[:64] if isinstance(last_raw.get("reason"), str) else None,
            "error": str(last_raw["error"])[:200] if isinstance(last_raw.get("error"), str) else None,
        }
        if last_raw is not None
        else None
    )
    pending_raw = _object(raw.get("pending_post_reset")) if isinstance(raw.get("pending_post_reset"), dict) else None
    pending_post_reset = (
        {
            "date": str(pending_raw.get("date") or "")[:16],
            "source_slot": str(pending_raw.get("source_slot") or "")[:16],
            "account_email": _email(pending_raw.get("account_email")),
            "resets_at": _number(pending_raw.get("resets_at")),
            "run_at": _number(pending_raw.get("run_at")),
            "target_hhmm": str(pending_raw.get("target_hhmm") or "")[:8],
            "status": str(pending_raw.get("status") or "pending")[:24],
        }
        if pending_raw is not None and _number(pending_raw.get("run_at")) is not None
        else None
    )
    ext_raw = _object(raw.get("external_schedules")) if isinstance(raw.get("external_schedules"), dict) else None
    ext_tasks = []
    if ext_raw is not None and isinstance(ext_raw.get("tasks"), list):
        for item in ext_raw["tasks"][:10]:
            if not isinstance(item, dict):
                continue
            ext_tasks.append({
                "id": str(item.get("id") or "")[:80],
                "name": str(item.get("name") or item.get("id") or "")[:80],
                "source": str(item.get("source") or "antigravity_automation")[:32],
                "enabled": item.get("enabled") if isinstance(item.get("enabled"), bool) else None,
                "running": bool(item.get("running")),
                "schedule_label": str(item.get("schedule_label") or "")[:48],
                "covers_daily": bool(item.get("covers_daily")),
            })
    external_schedules = (
        {
            "checked_at": _number(ext_raw.get("checked_at")),
            "source": str(ext_raw.get("source") or "none")[:32],
            "total_count": int(_number(ext_raw.get("total_count")) or 0),
            "active_count": int(_number(ext_raw.get("active_count")) or 0),
            "daily_active_count": int(_number(ext_raw.get("daily_active_count")) or 0),
            "warmup_redundant": bool(ext_raw.get("warmup_redundant")),
            "tasks": ext_tasks,
        }
        if ext_raw is not None
        else None
    )
    return {
        "config": {"enabled": bool(cfg.get("enabled")), "times": times},
        "running": bool(raw.get("running")),
        "today": str(raw.get("today") or "")[:16],
        "next_slot": str(raw["next_slot"])[:8] if isinstance(raw.get("next_slot"), str) else None,
        "os_sync": os_sync,
        "last_run": last_run,
        "pending_post_reset": pending_post_reset,
        "external_schedules": external_schedules,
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
            viewerVersion=_viewer_version(view.get("viewerVersion")),
            engineMode="native",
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
                "messageCode": _enum(state.get("messageCode"), fields["switchState"]["properties"]["messageCode"]["enum"]),
            },
        )
        if isinstance(view.get("seamlessReloadEnabled"), bool):
            result["seamlessReloadEnabled"] = view["seamlessReloadEnabled"]
        remote_mode = _enum(view.get("remoteClientMode"), ("desktop_only", "web", "mobile_app"))
        if remote_mode:
            result["remoteClientMode"] = remote_mode
        if isinstance(view.get("mobileRemoteGuardEnabled"), bool):
            result["mobileRemoteGuardEnabled"] = view["mobileRemoteGuardEnabled"]
        if isinstance(view.get("remotePreferFullRestart"), bool):
            result["remotePreferFullRestart"] = view["remotePreferFullRestart"]
        for key in ("switchMode", "fallbackReason"):
            if key in state:
                result["switchState"][key] = _enum(state[key], fields["switchState"]["properties"][key]["enum"])
        if args.get("includeAutoSwitch") is True:
            result["autoSwitch"] = _auto(view.get("autoSwitch"), reason)
        if isinstance(view.get("warmup"), dict):
            result["warmup"] = _warmup_state(view.get("warmup"))
        if isinstance(data.get("offloadAdvice"), dict):
            result["offloadAdvice"] = _offload_advice(
                _object(view.get("offloadAdvice")), fields["offloadAdvice"]["properties"],
            )
        return result
    if method == "set_auto_switch":
        result["autoSwitch"] = _auto(data.get("autoSwitch"), unavailable)
        resume_mode = _enum(data.get("autoResumeMode"), ("notify_in_place", "structured_handoff", "off"))
        if resume_mode:
            result["autoResumeMode"] = resume_mode
        for key in (
            "directBackupQueryEnabled", "seamlessReloadEnabled", "mobileRemoteGuardEnabled", "remotePreferFullRestart",
            "autoResumeAfterSwitch",
        ):
            if isinstance(data.get(key), bool):
                result[key] = data[key]
        remote_mode = _enum(data.get("remoteClientMode"), ("desktop_only", "web", "mobile_app"))
        if remote_mode:
            result["remoteClientMode"] = remote_mode
        upd_mr = _object(data.get("updatedAccountMobileReady"))
        if upd_mr:
            mr_id, mr_email = _account_id(upd_mr.get("accountId")), _email(upd_mr.get("email"))
            if mr_id and mr_email and isinstance(upd_mr.get("mobileReady"), bool):
                result["updatedAccountMobileReady"] = {
                    "accountId": mr_id, "email": mr_email, "mobileReady": upd_mr["mobileReady"],
                }
        upd_as = _object(data.get("updatedAccountAutoSwitch"))
        if upd_as:
            as_id, as_email = _account_id(upd_as.get("accountId")), _email(upd_as.get("email"))
            if as_id and as_email and isinstance(upd_as.get("autoSwitchEnabled"), bool):
                result["updatedAccountAutoSwitch"] = {
                    "accountId": as_id, "email": as_email, "autoSwitchEnabled": upd_as["autoSwitchEnabled"],
                }
        return result
    if method == "remote_status":
        available = unavailable is None and data.get("available") is True
        reason = None if available else unavailable or _enum(data.get("unavailableReason"), UNAVAILABLE, "bridge_unavailable")
        view = data if available else {}
        active, state = _object(view.get("active")), _object(view.get("switchState"))
        email = _email(active.get("email"))
        accounts = view.get("accounts")
        rec_raw = _object(view.get("recommendedTarget"))
        rec_target = None
        if rec_raw:
            r_id, r_email = _account_id(rec_raw.get("accountId")), _email(rec_raw.get("email"))
            if r_id and r_email:
                rec_target = {
                    "accountId": r_id,
                    "email": r_email,
                    "mobileReady": rec_raw.get("mobileReady") is True,
                    "remoteSupported": rec_raw.get("remoteSupported") is not False,
                }
        out_rs: dict[str, Any] = {
            **result,
            "available": available,
            "unavailableReason": reason,
            "remoteClientMode": _enum(view.get("remoteClientMode"), ("desktop_only", "web", "mobile_app"), "mobile_app"),
            "mobileRemoteGuardEnabled": view.get("mobileRemoteGuardEnabled") is True,
            "remotePreferFullRestart": view.get("remotePreferFullRestart") is True,
            "seamlessReloadEnabled": view.get("seamlessReloadEnabled") is not False,
            "codexBusy": busy,
            "active": {
                "email": email,
                "source": _enum(active.get("source"), fields["active"]["properties"]["source"]["enum"], "none") if email else "none",
            },
            "accounts": [acc for item in accounts if (acc := _account(item)) is not None] if isinstance(accounts, list) else [],
            "switchState": {
                "status": _enum(state.get("status"), fields["switchState"]["properties"]["status"]["enum"], "idle"),
                "targetEmail": _email(state.get("targetEmail")),
                "rollback": _enum(state.get("rollback"), fields["switchState"]["properties"]["rollback"]["enum"], "not_needed"),
                "messageCode": _enum(state.get("messageCode"), _SPECS["get_overview"]["outputSchema"]["properties"]["switchState"]["properties"]["messageCode"]["enum"]),
                **({"switchMode": _enum(state.get("switchMode"), ("service_reload", "full_restart"))} if "switchMode" in state else {}),
                **({"fallbackReason": _enum(state.get("fallbackReason"), _SPECS["get_overview"]["outputSchema"]["properties"]["switchState"]["properties"]["fallbackReason"]["enum"])} if "fallbackReason" in state else {}),
            },
            "recommendedTarget": rec_target,
            "panelUrl": _panel_url(view.get("panelUrl")),
            "panelExpiresAtMs": _epoch_ms(view.get("panelExpiresAtMs")),
        }
        if isinstance(view.get("autoSwitch"), dict):
            out_rs["autoSwitch"] = _auto(view.get("autoSwitch"), reason)
        return out_rs
    if method == "remote_switch":
        status = "failed" if unavailable else _enum(data.get("status"), fields["status"]["enum"], "failed")
        reason = unavailable or _enum(data.get("reason"), _REASONS)
        email = _email(data.get("targetEmail"))
        t_id = _account_id(data.get("targetAccountId"))
        confirmation = data.get("confirmationId")
        url = None
        if email and status in {"preview", "already_active", "restart_scheduled"}:
            expected = "https://accounts.google.com/AccountChooser?" + urlencode({
                "Email": email, "continue": "https://antigravity.google.com/",
            })
            if data.get("handoffUrl") == expected:
                url = expected
        out_rsw: dict[str, Any] = {
            **result,
            "status": status,
            "reason": reason,
            "targetEmail": email,
            "targetAccountId": t_id,
            "targetMobileReady": data.get("targetMobileReady") if isinstance(data.get("targetMobileReady"), bool) else None,
            "targetRemoteSupported": data.get("targetRemoteSupported") if isinstance(data.get("targetRemoteSupported"), bool) else None,
            "remoteClientMode": _enum(data.get("remoteClientMode"), ("desktop_only", "web", "mobile_app"), "mobile_app"),
            "mobileRemoteGuardEnabled": data.get("mobileRemoteGuardEnabled") is True,
            "expectedSwitchMode": _enum(data.get("expectedSwitchMode"), ("service_reload", "full_restart")),
            "handoffUrl": url,
            "confirmationId": confirmation if status == "confirmation_required" and isinstance(confirmation, str)
            and _UUID.fullmatch(confirmation) else None,
            "rollback": _enum(data.get("rollback"), fields["rollback"]["enum"], "not_needed"),
        }
        for key in ("switchMode", "fallbackReason"):
            if key in data:
                allowed = ("service_reload", "full_restart") if key == "switchMode" else _SPECS["switch_account"]["outputSchema"]["properties"]["fallbackReason"]["enum"]
                out_rsw[key] = _enum(data[key], allowed)
        return out_rsw
    if method == "remove_account":
        status = _enum(data.get("status"), fields["status"]["enum"], "failed")
        reason = unavailable or _enum(data.get("reason"), _REASONS)
        return {
            **result,
            "status": status,
            "reason": reason,
            "removedEmail": _email(data.get("removedEmail")),
        }
    if method == "oauth_login":
        status = "failed" if unavailable else _enum(data.get("status"), fields["status"]["enum"], "failed")
        reason = unavailable or _enum(data.get("reason"), _REASONS)
        return {
            **result,
            "status": status,
            "reason": reason,
            "authUrl": _oauth_auth_url(data.get("authUrl")) if status == "pending" else None,
            "email": _email(data.get("email")) if status == "completed" else None,
            "existed": bool(data.get("existed") is True) if status == "completed" else False,
            "expiresAtMs": _epoch_ms(data.get("expiresAtMs")) if status == "pending" else None,
        }
    if method == "warmup":
        warmup_proj = _warmup_state(data.get("warmup"))
        run_raw = _object(data.get("run")) if isinstance(data.get("run"), dict) else None
        run_proj = (
            {
                "date": str(run_raw.get("date") or "")[:16],
                "slot": str(run_raw.get("slot") or "")[:8],
                "status": str(run_raw.get("status") or "error")[:32],
                "account_email": _email(run_raw.get("account_email")),
                "duration_ms": int(_number(run_raw.get("duration_ms")) or 0),
                "ran_at": _number(run_raw.get("ran_at")),
                "manual": bool(run_raw.get("manual")),
                "error": str(run_raw["error"])[:200] if isinstance(run_raw.get("error"), str) else None,
            }
            if run_raw is not None
            else None
        )
        return {
            **result,
            "ok": False if unavailable else bool(data.get("ok")),
            "warmup": warmup_proj,
            "run": run_proj,
            "reason": unavailable,
        }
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
    for key in ("switchMode", "fallbackReason"):
        if key in data:
            result[key] = _enum(data[key], fields[key]["enum"])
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
        if field["type"] == "number" and (
            _number(value) is None or value < field.get("minimum", -math.inf) or value > field.get("maximum", math.inf)
        ):
            raise ValueError("Invalid AGY tool arguments.")
        if field["type"] == "boolean" and type(value) is not bool:
            raise ValueError("Invalid AGY tool arguments.")
        if field["type"] == "string" and (
            not isinstance(value, str)
            or not field["minLength"] <= len(value) <= field["maxLength"]
            or ("enum" in field and value not in field["enum"])
        ):
            raise ValueError("Invalid AGY tool arguments.")
        if field["type"] == "array":
            if not isinstance(value, list) or len(value) > field.get("maxItems", 64):
                raise ValueError("Invalid AGY tool arguments.")
            item_spec = field.get("items") or {}
            if item_spec.get("type") == "string":
                for elem in value:
                    if not isinstance(elem, str) or not item_spec.get("minLength", 0) <= len(elem) <= item_spec.get("maxLength", 256):
                        raise ValueError("Invalid AGY tool arguments.")
    if (
        method == "set_auto_switch"
        and "autoResumeMode" in args
        and "autoResumeAfterSwitch" in args
        and (args["autoResumeMode"] == "structured_handoff") != args["autoResumeAfterSwitch"]
    ):
        raise ValueError("Invalid AGY tool arguments: conflicting autoResumeMode and autoResumeAfterSwitch.")
    raw, release = None, None
    unavailable = None
    bridge_args = {**args, "_codexBusy": busy} if method == "remote_switch" else args
    try:
        if bridge is None:
            raise BridgeUnavailable("disabled_by_env" if switcher_disabled() else "bridge_unavailable")
        raw, release = bridge.call(method, bridge_args)
    except BridgeUnavailable as exc:
        unavailable = _enum(str(exc), UNAVAILABLE, "bridge_unavailable")
    if release is not None:
        # The handle is only valid for a staged restart and must stay on the private channel.
        if _object(raw).get("status") != "restart_scheduled" or release.release_id in json.dumps(raw):
            bridge.finish_restart(release, go=False)
            raw, release, unavailable = None, None, "bridge_unavailable"
    elif method in {"switch_account", "remote_switch"} and _object(raw).get("status") == "restart_scheduled":
        raw, unavailable = None, "bridge_unavailable"
    data = _project(method, raw, args, busy, unavailable)
    text = _format_summary_text(method, data)
    return {"content": [{"type": "text", "text": text}], "structuredContent": data}, release


def _fmt_pct(win: Any) -> str:
    if not isinstance(win, dict):
        return "—"
    if win.get("isResetPassed") is True:
        return "已重置"
    pct = win.get("remainingPct")
    if isinstance(pct, (int, float)):
        return f"{pct:.0f}%" if abs(pct - round(pct)) < 0.05 else f"{pct:.1f}%"
    return "—"


def _format_summary_text(method: str, data: dict[str, Any]) -> str:
    if method == "remote_status":
        if not data.get("available"):
            return f"AGY 账号服务暂不可用（原因：{data.get('unavailableReason') or 'bridge_unavailable'}）。"
        active_email = (data.get("active") or {}).get("email") or "未检测到"
        mode_labels = {"mobile_app": "原生手机 App", "web": "手机浏览器 Web", "desktop_only": "仅桌面端"}
        mode_label = mode_labels.get(str(data.get("remoteClientMode") or "mobile_app"), "原生手机 App")
        guard_label = "已开启（仅在耗尽时切换手机可用号）" if data.get("mobileRemoteGuardEnabled") else "未开启"
        lines = [
            f"AGY 桌面端当前活跃账号：{active_email}",
            f"远程模式：{mode_label} | 手机远程保护：{guard_label} | Codex 任务中：{'是' if data.get('codexBusy') else '否'}",
        ]
        accounts = data.get("accounts") or []
        if accounts:
            lines.append("号池状态：")
            for idx, acc in enumerate(accounts, 1):
                pools = acc.get("pools") or []
                gem = next((p for p in pools if p.get("poolKey") == "shared_gemini_main"), None) or {}
                sec = next((p for p in pools if p.get("poolKey") == "shared_3p_pool"), None) or {}
                tags: list[str] = []
                if acc.get("isActive"):
                    tags.append("当前活跃")
                if acc.get("mobileReady"):
                    tags.append("手机可用")
                if acc.get("remoteSupported") is False:
                    tags.append("Enterprise·不支持手机")
                if not acc.get("isActive") and not acc.get("switchable"):
                    tags.append(f"不可切:{acc.get('switchBlockReason') or 'blocked'}")
                tag_str = f" [{' · '.join(tags)}]" if tags else ""
                sec_str = f" | Claude/GPT 5h:{_fmt_pct(sec.get('fiveHour'))} 7d:{_fmt_pct(sec.get('weekly'))}" if sec else ""
                lines.append(
                    f"{idx}. {acc['email']}{tag_str} — Gemini 5h:{_fmt_pct(gem.get('fiveHour'))} 7d:{_fmt_pct(gem.get('weekly'))}{sec_str}"
                )
        rec = data.get("recommendedTarget")
        if isinstance(rec, dict) and rec.get("email"):
            lines.append(f"推荐下一个切换账号：{rec['email']}（手机可用：{'是' if rec.get('mobileReady') else '否'}）")
        if data.get("panelUrl"):
            lines.append(f"可视化移动切号面板（点击在手机 App 内预览，15 分钟闲置自动关闭）：{data['panelUrl']}")
        return "\n".join(lines)

    if method == "remote_switch":
        status = data.get("status")
        email = data.get("targetEmail") or ""
        mode = data.get("remoteClientMode") or "mobile_app"
        if status == "preview":
            warns: list[str] = []
            if data.get("targetRemoteSupported") is False:
                warns.append("⚠️ 该账号为 Gemini Enterprise，官方不支持手机端与 Remote Control，切换后手机端将无法重连！")
            elif not data.get("targetMobileReady"):
                warns.append("⚠️ 该账号尚未标记为「手机可用」，若手机端未登录此账号或地区受限，切换后手机 Remote Control 会断开。")
            sw_mode = "整窗重启（重建远程隧道，约 10–30 秒）" if data.get("expectedSwitchMode") == "full_restart" else "无感热重载（约 2–4 秒）"
            lines = [
                f"[切号预览] 目标账号：{email}",
                f"预计切换方式：{sw_mode}",
                *warns,
                "请向用户确认后再使用 confirm=true 执行切换。",
            ]
            return "\n".join(lines)
        if status == "restart_scheduled":
            sw_mode = "无感热重载（约 2–4 秒）" if data.get("switchMode") == "service_reload" else "整窗重启（约 10–30 秒）"
            lines = [f"已触发电脑端切换至：{email}（方式：{sw_mode}）。"]
            if mode == "mobile_app":
                lines.append(f"手机原生 App 重连步骤：复制邮箱 {email} → 在 Antigravity 手机 App 切换至同一 Google 账号 → 通过面容/指纹解锁主机后重新选择电脑。")
                if data.get("handoffUrl"):
                    lines.append(f"若改用手机浏览器 Web 远程，也可打开：{data['handoffUrl']}")
            elif mode == "web":
                lines.append(f"请在手机浏览器切换至同一 Google 账号：{data.get('handoffUrl') or 'https://antigravity.google.com/'}")
            return "\n".join(lines)
        if status == "already_active":
            return f"桌面端当前已经是目标账号：{email}，无需切换。"
        if status == "confirmation_required":
            return f"当前活跃账号缺少本地备份凭证，需用户明确二次确认后携带 confirmationId={data.get('confirmationId')} 重试切换至 {email}。"
        return f"远程切号未执行（状态：{status}，原因：{data.get('reason') or 'unknown'}）。"

    return _SUMMARIES[method]
