"""Native Python AGY smart auto-switch ranking, safe reset-passed promotion, and controller."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable, Iterator

from .credentials import atomic_write_json, normalize_email
from .host_api import detect_quota_block, trajectory_activity

DEFAULT_LOW_QUOTA_THRESHOLD_PCT = 10.0
TAIL_WEEKLY_THRESHOLD_PCT = 5.0
LOW_WEEKLY_WARNING_PCT = 15.0
ABUNDANT_WEEKLY_PCT = 50.0
ABUNDANT_SURPLUS_MIN_COUNT = 2
PROACTIVE_MIN_EARLIER_MS = 3600 * 1000
WEEKLY_CYCLE_MS = 7 * 24 * 3600 * 1000
RESET_CALIBRATION_GRACE_MS = 60_000
GEMINI_POOL = "shared_gemini_main"
AUTO_RESUME_MODES = ("notify_in_place", "structured_handoff", "off")
DEFAULT_AUTO_RESUME_MODE = "structured_handoff"

_TRIGGERS = frozenset({"quota_blocked", "low_quota_buffer", "proactive_earliest_reset"})
_OUTCOMES = frozenset({"restart_scheduled", "verified", "blocked", "failed"})
_REASON_CODES = frozenset({
    "low_quota_buffer", "only_tail_fallback",
    "active_account_missing_credential", "active_host_unavailable",
    "candidate_quota_stale", "no_eligible_candidates", "no_mobile_ready_candidates",
    "generation_in_progress", "idle_required", "idle_unverified",
    "quota_block_unconfirmed", "quota_block_recovered", "source_account_changed", "target_not_eligible",
    "auto_switch_aborted", "auto_switch_persistence_failed", "concurrent_in_flight",
    "restart_pending", "switch_lock_busy", "desktop_executable_not_found", "worker_stage_failed",
    "switch_failed", "switch_wrong_account", "switch_verify_timeout",
    "language_server_unavailable", "deferred_codex_busy",
})
_RANKING_REASONS = (
    "earliest_weekly_reset",
    "earliest_five_hour_reset",
    "highest_weekly_balance",
    "highest_five_hour_balance",
)


def _finite(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
        return float(val)
    return None


def normalize_threshold(value: Any) -> float:
    num = _finite(value)
    if num is None:
        return DEFAULT_LOW_QUOTA_THRESHOLD_PCT
    return max(0.0, min(50.0, num))


def normalize_auto_resume_mode(
    raw_mode: Any,
    legacy_bool: Any = None,
    *,
    default: str = DEFAULT_AUTO_RESUME_MODE,
) -> str:
    if isinstance(raw_mode, str) and raw_mode in AUTO_RESUME_MODES:
        return raw_mode
    if isinstance(legacy_bool, bool):
        return "structured_handoff" if legacy_bool else "off"
    return default


def resolve_auto_resume_patch(patch: dict[str, Any]) -> str | None:
    """Validate and resolve autoResumeMode / legacy autoResumeAfterSwitch patch fields.

    Raises ValueError on invalid types or conflicting dual fields (fail-loud).
    """
    has_mode = "autoResumeMode" in patch and patch["autoResumeMode"] is not None
    has_bool = "autoResumeAfterSwitch" in patch and patch["autoResumeAfterSwitch"] is not None
    if not has_mode and not has_bool:
        return None
    mode: str | None = None
    if has_mode:
        raw_mode = patch["autoResumeMode"]
        if not isinstance(raw_mode, str) or raw_mode not in AUTO_RESUME_MODES:
            raise ValueError(f"Invalid autoResumeMode: {raw_mode!r}")
        mode = raw_mode
    bool_val: bool | None = None
    if has_bool:
        raw_bool = patch["autoResumeAfterSwitch"]
        if type(raw_bool) is not bool:
            raise ValueError(f"Invalid autoResumeAfterSwitch: {raw_bool!r}")
        bool_val = raw_bool
    if mode is not None and bool_val is not None:
        if (mode == "structured_handoff") != bool_val:
            raise ValueError(
                f"Conflicting autoResumeMode ({mode!r}) and autoResumeAfterSwitch ({bool_val!r})."
            )
        return mode
    if mode is not None:
        return mode
    return "structured_handoff" if bool_val else "off"


def _reset_passed(window: dict[str, Any] | None, now_ms: float) -> bool:
    if not isinstance(window, dict):
        return False
    reset = _finite(window.get("resetAtMs"))
    if reset is not None:
        return reset <= now_ms
    return window.get("isResetPassed") is True


def _future_reset(window: dict[str, Any] | None, now_ms: float) -> float | None:
    if not isinstance(window, dict):
        return None
    reset = _finite(window.get("resetAtMs"))
    return reset if (reset is not None and reset > now_ms) else None


def project_weekly_window(
    window: dict[str, Any] | None,
    now_ms: float,
    *,
    last_calibrated_reset_at_ms: float | None = None,
    confirmed_weekly: bool = False,
) -> dict[str, Any]:
    """Container B: pure deterministic 7-day rolling projection derived from Container A's observed anchor.

    Never mutates or overwrites the observed anchor. Only rolls confirmed 7-day weekly windows.
    """
    if not isinstance(window, dict):
        return {
            "projectedNextResetAtMs": None,
            "lastPassedResetAtMs": None,
            "cyclesAdvanced": 0,
            "isProjected": False,
            "needsCalibration": False,
        }
    observed_reset = _finite(window.get("resetAtMs"))
    raw_dur = _finite(window.get("windowDurationMs"))
    win_key = str(window.get("windowKey") or "").lower()
    win_short = str(window.get("windowShort") or "").lower()
    if raw_dur is not None:
        is_confirmed_weekly = int(round(raw_dur)) == WEEKLY_CYCLE_MS
    elif win_key or win_short:
        is_confirmed_weekly = win_key == "weekly" or win_short == "7d"
    else:
        is_confirmed_weekly = bool(confirmed_weekly)

    if observed_reset is None or not is_confirmed_weekly:
        return {
            "projectedNextResetAtMs": int(round(observed_reset)) if observed_reset is not None else None,
            "lastPassedResetAtMs": None,
            "cyclesAdvanced": 0,
            "isProjected": False,
            "needsCalibration": False,
        }

    if now_ms < observed_reset:
        return {
            "projectedNextResetAtMs": int(round(observed_reset)),
            "lastPassedResetAtMs": None,
            "cyclesAdvanced": 0,
            "isProjected": False,
            "needsCalibration": False,
        }

    k = int((now_ms - observed_reset) // WEEKLY_CYCLE_MS)
    last_passed = int(round(observed_reset + k * WEEKLY_CYCLE_MS))
    next_reset = int(round(last_passed + WEEKLY_CYCLE_MS))
    calibrated = _finite(last_calibrated_reset_at_ms)
    needs_cal = (now_ms >= last_passed + RESET_CALIBRATION_GRACE_MS) and (
        calibrated is None or calibrated < last_passed
    )
    return {
        "projectedNextResetAtMs": next_reset,
        "lastPassedResetAtMs": last_passed,
        "cyclesAdvanced": k + 1,
        "isProjected": True,
        "needsCalibration": needs_cal,
    }


def _projected_or_future_weekly_reset(weekly: dict[str, Any] | None, now_ms: float) -> float:
    if not isinstance(weekly, dict):
        return math.inf
    # If already projected by _project_window (has explicit isProjected bool), trust it and NEVER force-roll non-7d windows!
    if "isProjected" in weekly:
        if weekly.get("isProjected") is True:
            proj = _finite(weekly.get("projectedNextResetAtMs"))
            return proj if (proj is not None and proj > now_ms) else math.inf
        fut = _future_reset(weekly, now_ms)
        return fut if fut is not None else math.inf
    proj = _finite(weekly.get("projectedNextResetAtMs"))
    if proj is not None and proj > now_ms:
        return proj
    # Only roll confirmed 7d windows (confirmed_weekly=False unless windowKey=="weekly"/windowShort=="7d"/7d duration).
    calc = project_weekly_window(weekly, now_ms, confirmed_weekly=False)
    if calc.get("isProjected") is True:
        p2 = _finite(calc.get("projectedNextResetAtMs"))
        if p2 is not None and p2 > now_ms:
            return p2
    fut = _future_reset(weekly, now_ms)
    return fut if fut is not None else math.inf


def _effective_five_hour_pct(five_hour: dict[str, Any] | None, now_ms: float, weekly_passed: bool) -> float | None:
    window = five_hour if isinstance(five_hour, dict) else {}
    pct = _finite(window.get("remainingPct"))
    if _reset_passed(window, now_ms):
        return 100.0
    if weekly_passed and (pct is None or _finite(window.get("resetAtMs")) is None):
        return 100.0
    return pct


def sort_accounts_by_switch_order(
    accounts: list[dict[str, Any]],
    active_email: str | None,
    now_ms: float,
    *,
    low_quota_threshold_pct: float = DEFAULT_LOW_QUOTA_THRESHOLD_PCT,
    require_mobile_ready: bool = False,
) -> list[dict[str, Any]]:
    """Return accounts in canonical switch order with `switchRank` and `switchGroup`."""
    surplus = is_surplus_abundant_pool(
        accounts, active_email, now_ms,
        low_quota_threshold_pct=low_quota_threshold_pct, require_mobile_ready=require_mobile_ready,
    )
    active_norm = normalize_email(active_email)
    annotated: list[tuple[tuple[Any, ...], str, dict[str, Any]]] = []

    for acc in accounts:
        if not isinstance(acc, dict):
            continue
        acc_id = str(acc.get("accountId") or "")
        is_active = acc.get("isActive") is True or (bool(active_norm) and normalize_email(acc.get("email")) == active_norm)
        if is_active:
            annotated.append(((0, acc_id), "active", acc))
            continue

        if acc.get("switchable") is not True:
            annotated.append(((8, acc_id), "unavailable", acc))
            continue

        if not _is_auto_switch_included(acc):
            annotated.append(((7, normalize_email(acc.get("email")), acc_id), "manual_only", acc))
            continue

        pool = _gemini_pool(acc)
        weekly = (pool or {}).get("weekly") if isinstance(pool, dict) else None
        five_hour = (pool or {}).get("fiveHour") if isinstance(pool, dict) else None
        w_pct = _finite(weekly.get("remainingPct") if isinstance(weekly, dict) else None)
        weekly_passed = _reset_passed(weekly, now_ms)
        eff_5h = _effective_five_hour_pct(five_hour, now_ms, weekly_passed)
        if eff_5h is None or (not weekly_passed and w_pct is None):
            annotated.append(((8, acc_id), "unavailable", acc))
            continue
        h_reset = _future_reset(five_hour, now_ms)
        h_key = h_reset if h_reset is not None else math.inf

        if weekly_passed:
            proj_next = _projected_or_future_weekly_reset(weekly, now_ms)
            w_old = _finite(weekly.get("resetAtMs") if isinstance(weekly, dict) else None)
            w_old_key = w_old if w_old is not None else math.inf
            if eff_5h <= low_quota_threshold_pct:
                annotated.append(((5, h_key, proj_next, -eff_5h, acc_id), "five_hour_limited", acc))
            else:
                key = (2, proj_next, w_old_key, h_key, -eff_5h, acc_id)
                annotated.append((key, "assumed_reset", acc))
            continue

        w_reset = _future_reset(weekly, now_ms)
        w_key = w_reset if w_reset is not None else math.inf

        if w_pct <= 0:
            annotated.append(((6, w_key, acc_id), "weekly_exhausted", acc))
        elif eff_5h <= low_quota_threshold_pct:
            annotated.append(((5, h_key, w_key, -eff_5h, acc_id), "five_hour_limited", acc))
        elif w_pct < TAIL_WEEKLY_THRESHOLD_PCT:
            annotated.append(((4, w_key, h_key, -w_pct, -eff_5h, acc_id), "tail_fallback", acc))
        elif surplus and w_pct < LOW_WEEKLY_WARNING_PCT:
            annotated.append(((3, w_key, h_key, -w_pct, -eff_5h, acc_id), "low_weekly_warning", acc))
        else:
            annotated.append(((1, w_key, h_key, -w_pct, -eff_5h, acc_id), "ready", acc))

    annotated.sort(key=lambda item: item[0])
    result: list[dict[str, Any]] = []
    for idx, (_, group, acc) in enumerate(annotated):
        copy_acc = dict(acc)
        copy_acc["switchRank"] = idx
        copy_acc["switchGroup"] = group
        result.append(copy_acc)
    return result


def _gemini_pool(account: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(account, dict):
        return None
    for pool in account.get("pools") or ():
        if isinstance(pool, dict) and pool.get("poolKey") == GEMINI_POOL:
            return pool
    return None


def _is_standby(account: dict[str, Any], active_email: str | None) -> bool:
    return (
        account.get("switchable") is True
        and account.get("isActive") is not True
        and normalize_email(account.get("email")) != normalize_email(active_email)
    )


def _is_auto_switch_included(account: dict[str, Any] | None) -> bool:
    return isinstance(account, dict) and account.get("autoSwitchEnabled", True) is not False


def evaluate_gemini_eligibility(account: dict[str, Any] | None, now_ms: float) -> dict[str, Any]:
    pool = _gemini_pool(account) or {}
    weekly = pool.get("weekly") or {}
    five_hour = pool.get("fiveHour") or {}
    w_pct = _finite(weekly.get("remainingPct"))
    h_pct = _finite(five_hour.get("remainingPct"))
    if w_pct is None or h_pct is None:
        return {"eligible": False, "reasonCode": "missing_gemini_quota", "needsRefresh": False}
    if w_pct <= 0:
        if _reset_passed(weekly, now_ms):
            return {"eligible": False, "reasonCode": "weekly_reset_needs_refresh", "needsRefresh": True}
        return {"eligible": False, "reasonCode": "gemini_weekly_exhausted", "needsRefresh": False}
    w_reset = _finite(weekly.get("resetAtMs"))
    if w_reset is not None and w_reset <= now_ms:
        return {"eligible": False, "reasonCode": "weekly_cycle_expired", "needsRefresh": True}
    if h_pct <= 0 and not _reset_passed(five_hour, now_ms):
        return {"eligible": False, "reasonCode": "gemini_five_hour_exhausted", "needsRefresh": False}
    return {"eligible": True, "reasonCode": None, "needsRefresh": False}


def upcoming_weekly_reset(accounts: list[dict[str, Any]], active_email: str | None, now_ms: float) -> dict[str, Any] | None:
    upcoming: dict[str, Any] | None = None
    for account in accounts:
        if not _is_standby(account, active_email) or not _is_auto_switch_included(account):
            continue
        weekly = (_gemini_pool(account) or {}).get("weekly")
        w_pct = _finite(weekly.get("remainingPct") if isinstance(weekly, dict) else None)
        if w_pct is None or w_pct > 0:
            continue
        reset_at = _future_reset(weekly, now_ms)
        if reset_at is not None and (upcoming is None or reset_at < upcoming["weeklyResetAtMs"]):
            upcoming = {
                "accountId": account["accountId"],
                "email": account["email"],
                "weeklyResetAtMs": reset_at,
            }
    return upcoming


def _is_mobile_eligible(account: dict[str, Any]) -> bool:
    return account.get("mobileReady") is True and account.get("remoteSupported", True) is not False


def _eligible_standbys(
    accounts: list[dict[str, Any]], active_email: str | None, now_ms: float, require_mobile_ready: bool,
) -> Iterator[dict[str, Any]]:
    for account in accounts:
        if not _is_auto_switch_included(account) or not _is_standby(account, active_email):
            continue
        if require_mobile_ready and not _is_mobile_eligible(account):
            continue
        captured = _finite(account.get("quotaUpdatedAtMs"))
        if captured is None or captured <= now_ms:
            yield account


def is_surplus_abundant_pool(
    accounts: list[dict[str, Any]],
    active_email: str | None,
    now_ms: float,
    *,
    low_quota_threshold_pct: float = DEFAULT_LOW_QUOTA_THRESHOLD_PCT,
    require_mobile_ready: bool = False,
    include_assumed_weekly_reset: bool = True,
) -> bool:
    count = 0
    for account in _eligible_standbys(accounts, active_email, now_ms, require_mobile_ready):
        pool = _gemini_pool(account) or {}
        weekly = pool.get("weekly")
        passed = _reset_passed(weekly, now_ms)
        if passed:
            if not include_assumed_weekly_reset:
                continue
        else:
            pct = _finite(weekly.get("remainingPct") if isinstance(weekly, dict) else None)
            if pct is None or pct < ABUNDANT_WEEKLY_PCT:
                continue
        eff_5h = _effective_five_hour_pct(pool.get("fiveHour"), now_ms, passed)
        if eff_5h is not None and eff_5h > low_quota_threshold_pct:
            count += 1
            if count >= ABUNDANT_SURPLUS_MIN_COUNT:
                return True
    return False


def rank_auto_switch_candidates(
    accounts: list[dict[str, Any]],
    active_email: str | None,
    now_ms: float,
    *,
    tail_only: bool = False,
    low_quota_threshold_pct: float = DEFAULT_LOW_QUOTA_THRESHOLD_PCT,
    allow_assumed_weekly_reset: bool = True,
    allow_assumed_five_hour_reset: bool = True,
    require_mobile_ready: bool = False,
) -> list[dict[str, Any]]:
    """Rank ready, assumed-reset, then surplus warning standbys; tails are a separate pass."""
    surplus = not tail_only and is_surplus_abundant_pool(
        accounts, active_email, now_ms,
        low_quota_threshold_pct=low_quota_threshold_pct, require_mobile_ready=require_mobile_ready,
    )
    eligible: list[dict[str, Any]] = []
    for account in _eligible_standbys(accounts, active_email, now_ms, require_mobile_ready):
        pool = _gemini_pool(account) or {}
        weekly = pool.get("weekly")
        five_hour = pool.get("fiveHour")
        w_pct = _finite(weekly.get("remainingPct") if isinstance(weekly, dict) else None)
        weekly_passed = _reset_passed(weekly, now_ms)
        effective_5h = (
            _effective_five_hour_pct(five_hour, now_ms, weekly_passed)
            if allow_assumed_five_hour_reset
            else _finite(five_hour.get("remainingPct") if isinstance(five_hour, dict) else None)
        )
        if effective_5h is None or effective_5h <= low_quota_threshold_pct:
            continue

        if weekly_passed:
            if not allow_assumed_weekly_reset or tail_only:
                continue
            proj_next = _projected_or_future_weekly_reset(weekly, now_ms)
            w_reset_old = _finite(weekly.get("resetAtMs") if isinstance(weekly, dict) else None) or math.inf
            h_reset_at = _future_reset(five_hour, now_ms)
            eligible.append({
                "accountId": account["accountId"],
                "email": account["email"],
                "weeklyResetAtMs": int(round(proj_next)) if math.isfinite(proj_next) else None,
                "fiveHourResetAtMs": h_reset_at,
                "tier": 1,
                "sortKey": (1, proj_next, w_reset_old, h_reset_at if h_reset_at is not None else math.inf, -effective_5h, account["accountId"]),
                "scores": (proj_next, h_reset_at if h_reset_at is not None else math.inf, -100.0, -effective_5h),
            })
            continue

        if w_pct is None or w_pct <= 0 or (w_pct < TAIL_WEEKLY_THRESHOLD_PCT) != tail_only:
            continue
        tier = 2 if surplus and w_pct < LOW_WEEKLY_WARNING_PCT else 0
        # Confirmed-only selection (proactive or checking calibration need) wants tier 0 only.
        if tier and not allow_assumed_weekly_reset:
            continue

        w_reset_at = _future_reset(weekly, now_ms)
        h_reset_at = _future_reset(five_hour, now_ms)
        scores = (
            w_reset_at if w_reset_at is not None else math.inf,
            h_reset_at if h_reset_at is not None else math.inf,
            -w_pct,
            -effective_5h,
        )
        item: dict[str, Any] = {
            "accountId": account["accountId"],
            "email": account["email"],
            "weeklyResetAtMs": w_reset_at,
            "fiveHourResetAtMs": h_reset_at,
            "tier": tier,
            "sortKey": (tier, *scores, account["accountId"]),
            "scores": scores,
        }
        if tail_only:
            item["weeklyRemainingPct"] = w_pct
        eligible.append(item)

    eligible.sort(key=lambda entry: entry["sortKey"])

    def _diff_idx(a: dict[str, Any], b: dict[str, Any]) -> int:
        for i, (sa, sb) in enumerate(zip(a["scores"], b["scores"])):
            if sa != sb:
                return i
        return -1

    ranked: list[dict[str, Any]] = []
    for idx, entry in enumerate(eligible):
        neighbor = None
        if idx + 1 < len(eligible) and eligible[idx + 1]["tier"] == entry["tier"]:
            neighbor = eligible[idx + 1]
        elif idx - 1 >= 0 and eligible[idx - 1]["tier"] == entry["tier"]:
            neighbor = eligible[idx - 1]
        criterion = _diff_idx(entry, neighbor) if neighbor is not None else -1
        reason = _RANKING_REASONS[criterion] if 0 <= criterion < len(_RANKING_REASONS) else "only_candidate"
        out = {
            "accountId": entry["accountId"],
            "email": entry["email"],
            "weeklyResetAtMs": entry["weeklyResetAtMs"],
            "fiveHourResetAtMs": entry["fiveHourResetAtMs"],
            "selectionReason": reason,
        }
        if "weeklyRemainingPct" in entry:
            out["weeklyRemainingPct"] = entry["weeklyRemainingPct"]
        ranked.append(out)
    return ranked


def is_fresh_account(account: dict[str, Any] | None, now_ms: float, max_candidate_age_ms: float = 300_000) -> bool:
    captured = _finite(account.get("quotaUpdatedAtMs") if isinstance(account, dict) else None)
    return (
        captured is not None
        and captured <= now_ms
        and (not math.isfinite(max_candidate_age_ms) or (now_ms - captured) <= max_candidate_age_ms)
    )


def select_auto_switch_candidate(
    accounts: list[dict[str, Any]] | None,
    active_email: str | None,
    now_ms: float,
    *,
    direct_backup_query_enabled: bool | None = None,
    for_proactive: bool = False,
    tail_only: bool = False,
    low_quota_threshold_pct: float = DEFAULT_LOW_QUOTA_THRESHOLD_PCT,
    max_candidate_age_ms: float = 300_000,
    require_mobile_ready: bool = False,
) -> dict[str, Any] | None:
    ranked = rank_auto_switch_candidates(
        accounts or [],
        active_email,
        now_ms,
        tail_only=tail_only,
        low_quota_threshold_pct=low_quota_threshold_pct,
        allow_assumed_weekly_reset=not for_proactive and not tail_only,
        allow_assumed_five_hour_reset=not for_proactive,
        require_mobile_ready=require_mobile_ready,
    )
    return ranked[0] if ranked else None


def has_exhausted_gemini_window(account: dict[str, Any] | None, now_ms: float) -> bool:
    pool = _gemini_pool(account) or {}
    for window in (pool.get("weekly"), pool.get("fiveHour")):
        pct = _finite(window.get("remainingPct") if isinstance(window, dict) else None)
        if pct is not None and pct <= 0 and not _reset_passed(window, now_ms):
            return True
    return False


def exhausted_window_event_key(account: dict[str, Any] | None, now_ms: float) -> str | None:
    if not isinstance(account, dict) or not account.get("accountId"):
        return None
    pool = _gemini_pool(account)
    if not pool:
        return None
    weekly = pool.get("weekly")
    w_pct = _finite(weekly.get("remainingPct") if isinstance(weekly, dict) else None)
    if w_pct is not None and w_pct <= 0 and not _reset_passed(weekly, now_ms):
        reset_part = int(_future_reset(weekly, now_ms)) if _future_reset(weekly, now_ms) is not None else "unknown_reset"
        return f"active_quota_exhausted:{account['accountId']}:weekly:{reset_part}"
    five_hour = pool.get("fiveHour")
    h_pct = _finite(five_hour.get("remainingPct") if isinstance(five_hour, dict) else None)
    if h_pct is not None and h_pct <= 0 and not _reset_passed(five_hour, now_ms):
        reset_part = int(_future_reset(five_hour, now_ms)) if _future_reset(five_hour, now_ms) is not None else "unknown_reset"
        return f"active_quota_exhausted:{account['accountId']}:5h:{reset_part}"
    return None


def _project_last_event(event: Any) -> dict[str, Any] | None:
    if not isinstance(event, dict):
        return None
    trigger = event.get("trigger")
    outcome = event.get("outcome")
    at_ms = _finite(event.get("atMs"))
    if trigger not in _TRIGGERS or outcome not in _OUTCOMES or at_ms is None:
        return None
    reason = event.get("reasonCode")
    return {
        "trigger": trigger,
        "atMs": at_ms,
        "targetEmail": normalize_email(event.get("targetEmail")) or None,
        "outcome": outcome,
        "reasonCode": reason if reason in _REASON_CODES else None,
    }


def _resume_text(value: Any) -> str | None:
    return (value.strip() or None) if isinstance(value, str) else None


def _project_pending_resume(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    source = _resume_text(raw.get("sourceConversationId"))
    updated = _resume_text(raw.get("sourceUpdateTime"))
    target = normalize_email(raw.get("targetEmail"))
    created = _finite(raw.get("createdAtMs"))
    expires = _finite(raw.get("expiresAtMs"))
    if not source or not updated or not target or created is None or expires is None:
        return None
    projected: dict[str, Any] = {
        "sourceConversationId": source,
        "sourceUpdateTime": updated,
        "projectId": _resume_text(raw.get("projectId")),
        "environmentId": _resume_text(raw.get("environmentId")),
        "title": (_resume_text(raw.get("title")) or "")[:120] or None,
        "model": _resume_text(raw.get("model")),
        "lastUserPrompt": (_resume_text(raw.get("lastUserPrompt")) or "")[:400] or None,
        "targetEmail": target,
        "txId": _resume_text(raw.get("txId")),
        "createdAtMs": created,
        "expiresAtMs": expires,
    }
    exact_model = _resume_text(raw.get("exactModel"))
    if exact_model:
        projected["exactModel"] = exact_model[:64]
    return projected


def _project_last_resume(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or raw.get("status") not in (
        "dispatched", "notified", "skipped", "failed", "expired", "cancelled",
    ):
        return None
    at_ms = _finite(raw.get("atMs"))
    if at_ms is None:
        return None
    return {
        "status": raw["status"],
        "sourceConversationId": _resume_text(raw.get("sourceConversationId")),
        "resumedConversationId": _resume_text(raw.get("resumedConversationId")),
        "targetEmail": normalize_email(raw.get("targetEmail")) or None,
        "atMs": at_ms,
        "reason": _resume_text(raw.get("reason")),
    }


class AutoSwitchStore:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "switcher-config.json"
        self._lock = threading.RLock()

    def _default_config(self) -> dict[str, Any]:
        return self._clean({})

    def load(self) -> tuple[dict[str, Any], bool]:
        with self._lock:
            if not self.path.is_file():
                return self._default_config(), False
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    return self._default_config(), True
                return self._clean(raw), False
            except (OSError, ValueError):
                return self._default_config(), True

    def _clean(self, raw: dict[str, Any]) -> dict[str, Any]:
        explicit = raw.get("proactiveEarliestResetExplicit") is True
        resume_mode = normalize_auto_resume_mode(
            raw.get("autoResumeMode"),
            raw.get("autoResumeAfterSwitch"),
        )
        return {
            "schemaVersion": 1,
            "enabled": raw.get("enabled") is True,
            "proactiveEarliestReset": explicit and raw.get("proactiveEarliestReset") is True,
            "proactiveEarliestResetExplicit": explicit,
            "autoResumeMode": resume_mode,
            "autoResumeAfterSwitch": resume_mode == "structured_handoff",
            "pendingAutoResume": _project_pending_resume(raw.get("pendingAutoResume")),
            "lastAutoResume": _project_last_resume(raw.get("lastAutoResume")),
            "manualPinnedEmail": normalize_email(raw.get("manualPinnedEmail")) or None,
            "lowQuotaThresholdPct": normalize_threshold(raw.get("lowQuotaThresholdPct")),
            "cooldownUntilMs": _finite(raw.get("cooldownUntilMs")),
            "handledEvents": [x for x in (raw.get("handledEvents") or ()) if isinstance(x, str)][-100:],
            "lastEvent": _project_last_event(raw.get("lastEvent")),
        }

    def update(self, mutator: Callable[[dict[str, Any]], dict[str, Any]]) -> dict[str, Any]:
        # Serialize read-modify-write across processes with an OS kernel lock (never unlinked,
        # so stale-lock cleanup can never race or delete another process's active lock).
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            lock_path = self.path.parent / "switcher-config.lock"
            with lock_path.open("a+b") as lock_file:
                acquired = False
                for attempt in range(50):
                    try:
                        if os.name == "nt":
                            import msvcrt

                            lock_file.seek(0)
                            msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                        else:
                            import fcntl

                            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        acquired = True
                        break
                    except OSError:
                        if attempt == 49:
                            raise TimeoutError("auto_switch_lock_busy")
                        time.sleep(0.02)
                try:
                    current, read_err = self.load()
                    if read_err:
                        raise RuntimeError("auto_switch_config_read_failed")
                    clean = self._clean(mutator(current))
                    atomic_write_json(self.path, clean)
                    return clean
                finally:
                    if acquired:
                        try:
                            if os.name == "nt":
                                import msvcrt

                                lock_file.seek(0)
                                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                            else:
                                import fcntl

                                fcntl.flock(lock_file, fcntl.LOCK_UN)
                        except OSError:
                            pass


class AutoSwitchController:
    """Background smart-switch controller for native AGY accounts."""

    def __init__(
        self,
        *,
        data_dir: Path,
        read_overview: Callable[[], dict[str, Any]],
        probe_trajectories: Callable[..., dict[str, Any]],
        read_host_quota: Callable[[dict[str, Any]], dict[str, Any] | None],
        commit_switch: Callable[[dict[str, Any]], dict[str, Any]],
        is_manual_busy: Callable[[], bool] = lambda: False,
        is_codex_busy: Callable[[], bool] = lambda: False,
        on_needs_refresh: Callable[[], None] | None = None,
        capture_resume_context: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
        dispatch_auto_resume: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        read_switch_status: Callable[[], dict[str, Any] | None] | None = None,
        auto_resume_ttl_ms: float = 300_000,
        auto_resume_settle_ms: float = 2_000,
        now_ms_fn: Callable[[], int] | None = None,
        poll_interval_sec: float = 5.0,
        failure_window_ms: float = 120_000,
        idle_required_ms: float = 30_000,
        min_earlier_ms: float = PROACTIVE_MIN_EARLIER_MS,
        max_candidate_age_ms: float = 300_000,
        cooldown_ms: float = 180_000,
    ) -> None:
        self._store = AutoSwitchStore(data_dir)
        self._config, self._read_error = self._store.load()
        self._write_error = False
        self._read_overview = read_overview
        self._probe_trajectories = probe_trajectories
        self._read_host_quota = read_host_quota
        self._commit_switch = commit_switch
        self._is_manual_busy = is_manual_busy
        self._is_codex_busy = is_codex_busy
        self._on_needs_refresh = on_needs_refresh
        self._capture_resume_context = capture_resume_context
        self._dispatch_auto_resume = dispatch_auto_resume
        self._read_switch_status = read_switch_status
        self._auto_resume_ttl_ms = auto_resume_ttl_ms
        self._auto_resume_settle_ms = auto_resume_settle_ms
        self._now_ms = now_ms_fn or (lambda: int(time.time() * 1000))
        self._poll_interval_sec = poll_interval_sec
        self._failure_window_ms = failure_window_ms
        self._idle_required_ms = idle_required_ms
        self._min_earlier_ms = min_earlier_ms
        self._max_candidate_age_ms = max_candidate_age_ms
        self._cooldown_ms = cooldown_ms

        self._lock = threading.RLock()
        self._revision = 0
        self._closed = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._latest_view: dict[str, Any] | None = None
        self._previous_event: str | None = None
        self._previous_event_window_exhausted: bool = False
        self._idle_since: float | None = None
        self._last_idle_sample_ms: float | None = None
        self._observed_email: str | None = None
        self._expected_email: str | None = None
        self._buffer_armed_email: str | None = None
        self._buffer_armed: bool | None = None
        self._status = "watching"
        self._reason_code: str | None = None

    def _reset_buffer_arm(self) -> None:
        self._buffer_armed_email = None
        self._buffer_armed = None

    def _update_status(self, next_status: str, reason: str | None = None) -> None:
        with self._lock:
            self._status = next_status
            self._reason_code = reason

    def _reset_idle(self) -> None:
        self._idle_since = None
        self._last_idle_sample_ms = None

    def _reset_evidence(self) -> None:
        self._previous_event = None
        self._previous_event_window_exhausted = False
        self._reset_idle()

    def _sample_idle(self, now_ms: float) -> None:
        max_gap = max(self._poll_interval_sec * 1000.0 * 2.5, 15_000.0)
        if self._idle_since is None or self._last_idle_sample_ms is None or (now_ms - self._last_idle_sample_ms > max_gap):
            self._idle_since = now_ms
        self._last_idle_sample_ms = now_ms

    def _adopt(self, next_cfg: dict[str, Any]) -> None:
        changed = (
            self._config["enabled"] != next_cfg["enabled"]
            or self._config["autoResumeMode"] != next_cfg["autoResumeMode"]
            or self._config["autoResumeAfterSwitch"] != next_cfg["autoResumeAfterSwitch"]
            or self._config.get("proactiveEarliestReset") != next_cfg.get("proactiveEarliestReset")
            or self._config.get("manualPinnedEmail") != next_cfg.get("manualPinnedEmail")
            or self._config["lowQuotaThresholdPct"] != next_cfg["lowQuotaThresholdPct"]
            or self._config["cooldownUntilMs"] != next_cfg["cooldownUntilMs"]
            or self._config["handledEvents"] != next_cfg["handledEvents"]
        )
        policy_changed = (
            self._config["enabled"] != next_cfg["enabled"]
            or self._config["lowQuotaThresholdPct"] != next_cfg["lowQuotaThresholdPct"]
        )
        mode_or_cd = (
            policy_changed
            or self._config.get("proactiveEarliestReset") != next_cfg.get("proactiveEarliestReset")
            or self._config.get("manualPinnedEmail") != next_cfg.get("manualPinnedEmail")
            or self._config["cooldownUntilMs"] != next_cfg["cooldownUntilMs"]
        )
        self._config = next_cfg
        if policy_changed:
            self._reset_buffer_arm()
        if changed:
            self._revision += 1
            self._reset_evidence()
        if mode_or_cd:
            cd = self._config.get("cooldownUntilMs")
            self._update_status("cooldown" if (cd is not None and cd > self._now_ms()) else "watching")

    def _sync(self) -> None:
        cfg, err = self._store.load()
        with self._lock:
            self._read_error = err
            if not err:
                self._adopt(cfg)

    def _save(self, mutator: Callable[[dict[str, Any]], dict[str, Any]]) -> bool:
        try:
            updated = self._store.update(mutator)
            with self._lock:
                self._adopt(updated)
                self._read_error = False
                self._write_error = False
            return True
        except (FileExistsError, TimeoutError):
            self._sync()
            return False
        except Exception:
            with self._lock:
                self._write_error = True
            self._sync()
            return False

    def select_candidate(self, view: dict[str, Any] | None, now_ms: float, *, for_proactive: bool = False, tail_only: bool = False) -> dict[str, Any] | None:
        if not isinstance(view, dict):
            return None
        return select_auto_switch_candidate(
            view.get("accounts"),
            (view.get("active") or {}).get("email"),
            now_ms,
            direct_backup_query_enabled=view.get("directBackupQueryEnabled"),
            for_proactive=for_proactive,
            tail_only=tail_only,
            low_quota_threshold_pct=self._config["lowQuotaThresholdPct"],
            max_candidate_age_ms=self._max_candidate_age_ms,
            require_mobile_ready=bool(view.get("mobileRemoteGuardEnabled") is True),
        )

    def state(self, view: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            active_view = view if view is not None else self._latest_view
            now_ms = float(self._now_ms())
            persistence_err = self._read_error or self._write_error
            enabled = self._config["enabled"] is True
            next_cand = self.select_candidate(active_view, now_ms, for_proactive=False) if active_view else None
            fallback = self.select_candidate(active_view, now_ms, tail_only=True) if active_view else None
            upcoming = (
                upcoming_weekly_reset(active_view.get("accounts") or [], (active_view.get("active") or {}).get("email"), now_ms)
                if active_view
                else None
            )
            return {
                "enabled": enabled,
                "proactiveEarliestReset": bool(self._config.get("proactiveEarliestReset") is True),
                "autoResumeMode": self._config["autoResumeMode"],
                "autoResumeAfterSwitch": self._config["autoResumeAfterSwitch"],
                "lastAutoResume": self._config["lastAutoResume"],
                "lowQuotaThresholdPct": self._config["lowQuotaThresholdPct"],
                "status": "error" if persistence_err else (self._status if enabled else "disabled"),
                "reasonCode": "auto_switch_persistence_failed" if persistence_err else (self._reason_code if enabled else None),
                "cooldownUntilMs": self._config.get("cooldownUntilMs"),
                "nextCandidate": next_cand,
                "fallbackCandidate": fallback,
                "upcomingReset": upcoming,
                "lastEvent": self._config.get("lastEvent"),
            }

    def _resume_result(
        self, pending: dict[str, Any], status: str, reason: str | None, resumed_id: str | None = None,
    ) -> dict[str, Any]:
        return {
            "status": status,
            "sourceConversationId": pending["sourceConversationId"],
            "resumedConversationId": resumed_id,
            "targetEmail": pending["targetEmail"],
            "atMs": self._now_ms(),
            "reason": reason,
        }

    def _consume_pending_resume(self, pending: dict[str, Any], result: dict[str, Any] | None) -> bool:
        claimed = False

        def _claim(cur: dict[str, Any]) -> dict[str, Any]:
            nonlocal claimed
            if cur["pendingAutoResume"] != pending:
                return cur
            if result is None and not (cur["enabled"] and cur["autoResumeMode"] == "structured_handoff"):
                return cur
            claimed = True
            cur["pendingAutoResume"] = None
            if result is not None:
                cur["lastAutoResume"] = result
            return cur

        return self._save(_claim) and claimed

    def reconcile_pending_auto_resume(self, view: dict[str, Any] | None = None) -> dict[str, Any] | None:
        self._sync()
        pending = self._config["pendingAutoResume"]
        if not pending or self._read_error or self._closed.is_set():
            return None
        now = self._now_ms()
        mode = self._config["autoResumeMode"]
        result = None
        if not self._config["enabled"] or mode == "off":
            result = self._resume_result(pending, "skipped", "disabled")
        elif now >= pending["expiresAtMs"]:
            result = self._resume_result(pending, "expired", "ttl_expired")
        else:
            if view is None:
                view = self._read_overview()
            has_switch_status_source = self._read_switch_status is not None or ("switchStatus" in view)
            status = (self._read_switch_status() if self._read_switch_status else view.get("switchStatus")) or {}
            last = status.get("lastResult") if isinstance(status, dict) and "lastResult" in status else status
            last = last if isinstance(last, dict) else {}
            tx_id = pending.get("txId")
            same_tx = bool(tx_id and last.get("txId") == tx_id)
            verified_tx = bool(tx_id and isinstance(status, dict) and status.get("lastVerifiedSwitchTxId") == tx_id)
            failed_tx = bool(tx_id and isinstance(status, dict) and status.get("lastFailedSwitchTxId") == tx_id)
            failed_result = (
                bool(last)
                and (last.get("rolledBack") is True or (last.get("ok") is False and not last.get("restartPending")))
                and (
                    same_tx
                    or (
                        not last.get("txId")
                        and normalize_email(last.get("toEmail")) == pending["targetEmail"]
                        and (_finite(last.get("atMs")) or 0.0) >= (pending["createdAtMs"] - 5_000.0)
                    )
                )
            )
            verified_result = verified_tx or (same_tx and last.get("ok") is True and last.get("verifiedEffective") is True)
            active = view.get("active") or {}
            if failed_tx or failed_result or (has_switch_status_source and not tx_id):
                result = self._resume_result(pending, "cancelled", "switch_failed")
            elif (
                view.get("switchPending") is not False or (same_tx and last.get("restartPending"))
                or (has_switch_status_source and not verified_result)
                or now - pending["createdAtMs"] < self._auto_resume_settle_ms
                or active.get("source") != "host_live"
                or normalize_email(active.get("email")) != pending["targetEmail"]
                or (mode == "structured_handoff" and self._dispatch_auto_resume is None)
            ):
                return None
            elif mode == "notify_in_place":
                result = self._resume_result(pending, "notified", "notify_in_place", None)

        # Commit the claim before any network call. An ambiguous CreateConversation
        # failure (or process exit after claiming) must never cause a second attempt.
        if not self._consume_pending_resume(pending, result):
            return None
        if result is not None:
            return result
        try:
            dispatched = self._dispatch_auto_resume(pending)
            if dispatched.get("status") not in ("dispatched", "skipped", "failed"):
                raise ValueError("invalid resume status")
            result = self._resume_result(
                pending, dispatched["status"], dispatched.get("reason"), dispatched.get("resumedConversationId"),
            )
        except Exception:
            result = self._resume_result(pending, "failed", "dispatch_failed")
        self._save(lambda cur: {**cur, "lastAutoResume": result})
        return result

    def observe_overview(self, view: dict[str, Any], *, allow_auto_resume: bool = True) -> None:
        if self._closed.is_set():
            return
        if allow_auto_resume:
            self.reconcile_pending_auto_resume(view)
        with self._lock:
            self._latest_view = view
            active = view.get("active") or {}
            if active.get("source") != "host_live":
                return
            email = normalize_email(active.get("email"))
            if not email:
                return
            if email == self._observed_email:
                if not view.get("switchPending"):
                    self._update_buffer_arm(view, float(self._now_ms()))
                return
            previous = self._observed_email
            self._observed_email = email
            external_change = bool(previous and email != self._expected_email)
            last_ev = self._config.get("lastEvent")
            matches_commit = bool(
                isinstance(last_ev, dict)
                and last_ev.get("outcome") == "restart_scheduled"
                and normalize_email(last_ev.get("targetEmail")) == email
            )
            if previous:
                self._reset_evidence()
                self._reset_buffer_arm()
            if external_change or matches_commit:
                now = float(self._now_ms())
                self._save(lambda cur: {
                    **cur,
                    "cooldownUntilMs": max(cur.get("cooldownUntilMs") or 0.0, now + self._cooldown_ms) if external_change else cur.get("cooldownUntilMs"),
                    "manualPinnedEmail": email if external_change else cur.get("manualPinnedEmail"),
                    "lastEvent": {**cur["lastEvent"], "outcome": "verified"} if (matches_commit and isinstance(cur.get("lastEvent"), dict)) else cur.get("lastEvent"),
                })
            if previous or email == self._expected_email:
                self._expected_email = None
            if not view.get("switchPending"):
                self._update_buffer_arm(view, float(self._now_ms()))

    def current_manual_pin(self) -> str | None:
        with self._lock:
            return normalize_email(self._config.get("manualPinnedEmail")) or None

    def restore_manual_pin(self, previous_pin: str | None, *, expected_current: str | None) -> bool:
        norm_prev = normalize_email(previous_pin) or None
        norm_expected = normalize_email(expected_current) or None
        with self._lock:
            self._expected_email = None
            return self._save(lambda cur: {
                **cur,
                "manualPinnedEmail": norm_prev if (normalize_email(cur.get("manualPinnedEmail")) or None) == norm_expected else cur.get("manualPinnedEmail"),
            })

    def record_commit(
        self,
        target_email: str,
        event_key: str | None = None,
        event: dict[str, Any] | None = None,
        *,
        manual: bool = False,
        pending_resume: dict[str, Any] | None = None,
    ) -> bool:
        with self._lock:
            self._reset_evidence()
            self._reset_buffer_arm()
            norm_target = normalize_email(target_email) or None
            now = float(self._now_ms())
            saved = self._save(lambda cur: {
                **cur,
                "cooldownUntilMs": max(cur.get("cooldownUntilMs") or 0.0, now + self._cooldown_ms),
                "manualPinnedEmail": norm_target if manual else None,
                "pendingAutoResume": pending_resume if (cur["enabled"] and cur["autoResumeMode"] != "off") else None,
                "handledEvents": ([k for k in cur["handledEvents"] if k != event_key] + [event_key])[-100:] if event_key else cur["handledEvents"],
                "lastEvent": _project_last_event(event) if event else cur.get("lastEvent"),
            })
            self._expected_email = norm_target if saved else None
            return saved

    def configure(self, patch: dict[str, Any]) -> dict[str, Any]:
        if self._closed.is_set():
            return self.state()
        next_resume_mode = resolve_auto_resume_patch(patch)
        self._sync()
        has_proactive = isinstance(patch.get("proactiveEarliestReset"), bool)

        def _mutate(cur: dict[str, Any]) -> dict[str, Any]:
            next_enabled = patch["enabled"] if isinstance(patch.get("enabled"), bool) else cur["enabled"]
            if next_resume_mode is not None:
                cur["autoResumeMode"] = next_resume_mode
                cur["autoResumeAfterSwitch"] = next_resume_mode == "structured_handoff"
            if cur["pendingAutoResume"] and not (next_enabled and cur["autoResumeMode"] != "off"):
                cur["lastAutoResume"] = self._resume_result(cur["pendingAutoResume"], "skipped", "disabled")
                cur["pendingAutoResume"] = None
            next_explicit = True if has_proactive else (cur.get("proactiveEarliestResetExplicit") is True)
            next_proactive = patch["proactiveEarliestReset"] if has_proactive else (cur.get("proactiveEarliestReset") is True)
            next_pin = None if (has_proactive and patch["proactiveEarliestReset"] is True) else cur.get("manualPinnedEmail")
            return {
                **cur,
                "enabled": next_enabled,
                "proactiveEarliestReset": next_proactive,
                "proactiveEarliestResetExplicit": next_explicit,
                "manualPinnedEmail": next_pin,
                "lowQuotaThresholdPct": (
                    normalize_threshold(patch["lowQuotaThresholdPct"])
                    if "lowQuotaThresholdPct" in patch and patch["lowQuotaThresholdPct"] is not None
                    else cur["lowQuotaThresholdPct"]
                ),
            }

        saved = self._save(_mutate)
        if saved and self._config["enabled"]:
            self.start()
            self.nudge()
        return self.state()

    def _active_account(self, view: dict[str, Any]) -> dict[str, Any] | None:
        active_email = normalize_email((view.get("active") or {}).get("email"))
        for acc in view.get("accounts") or ():
            if normalize_email(acc.get("email")) == active_email:
                return acc
        return None

    def _active_quota_fresh_and_readable(self, active: dict[str, Any] | None, now_ms: float) -> bool:
        if not is_fresh_account(active, now_ms, self._max_candidate_age_ms) or not evaluate_gemini_eligibility(active, now_ms)["eligible"]:
            return False
        pool = _gemini_pool(active) or {}
        weekly = pool.get("weekly") or {}
        five_hour = pool.get("fiveHour") or {}
        return _finite(weekly.get("remainingPct")) is not None and _finite(five_hour.get("remainingPct")) is not None

    def _buffer_breached(self, view: dict[str, Any], now_ms: float) -> bool:
        if self._config["lowQuotaThresholdPct"] <= 0:
            return False
        active = self._active_account(view)
        if not self._active_quota_fresh_and_readable(active, now_ms):
            return False
        pool = _gemini_pool(active) or {}
        weekly = pool.get("weekly") or {}
        five_hour = pool.get("fiveHour") or {}
        w_pct = _finite(weekly.get("remainingPct"))
        h_pct = _finite(five_hour.get("remainingPct"))
        assert w_pct is not None and h_pct is not None
        return w_pct < TAIL_WEEKLY_THRESHOLD_PCT or (not _reset_passed(five_hour, now_ms) and h_pct <= self._config["lowQuotaThresholdPct"])

    def _update_buffer_arm(self, view: dict[str, Any], now_ms: float) -> bool:
        """Edge-triggered low-quota buffer arming bound to the live active account."""
        active_email = normalize_email((view.get("active") or {}).get("email"))
        if not active_email:
            return False
        with self._lock:
            if self._buffer_armed_email != active_email:
                self._buffer_armed_email = active_email
                self._buffer_armed = None
            active = self._active_account(view)
            if not self._active_quota_fresh_and_readable(active, now_ms):
                return False
            breached = self._buffer_breached(view, now_ms)
            if not breached:
                self._buffer_armed = True
                return False
            if self._buffer_armed is None:
                # Entered this account already inside the low-quota buffer (manual switch or restart):
                # respect the user's choice until quota recovers healthy or hits confirmed exhaustion.
                self._buffer_armed = False
                return False
            return self._buffer_armed is True

    def _is_active_manually_pinned(self, view: dict[str, Any]) -> bool:
        active_email = normalize_email((view.get("active") or {}).get("email"))
        pinned = normalize_email(self._config.get("manualPinnedEmail"))
        return bool(active_email and pinned and active_email == pinned)

    def _qualifies_proactively(self, view: dict[str, Any], target: dict[str, Any], now_ms: float) -> bool:
        active = self._active_account(view)
        if (
            not self._config["enabled"]
            or self._config["lowQuotaThresholdPct"] <= 0
            or self._config.get("proactiveEarliestReset") is not True
            or self._is_active_manually_pinned(view)
            or not _is_auto_switch_included(active)
            or not is_fresh_account(active, now_ms, self._max_candidate_age_ms)
        ):
            return False
        if not evaluate_gemini_eligibility(active, now_ms)["eligible"]:
            return False
        active_reset = _future_reset((_gemini_pool(active) or {}).get("weekly"), now_ms)
        target_reset = _finite(target.get("weeklyResetAtMs"))
        return active_reset is not None and target_reset is not None and target_reset <= (active_reset - self._min_earlier_ms)

    def evaluate_once(self) -> None:
        self._sync()
        with self._lock:
            current_rev = self._revision
        def can_continue() -> bool:
            return not self._closed.is_set() and self._config["enabled"] is True and self._revision == current_rev
        def usable() -> bool:
            return can_continue() and not self._read_error and not self._write_error and not self._is_manual_busy()
        def can_commit() -> bool:
            self._sync()
            cd = self._config.get("cooldownUntilMs")
            return usable() and not (cd is not None and cd > self._now_ms())

        if not usable():
            if self._config["pendingAutoResume"]:
                self.reconcile_pending_auto_resume({})
            return
        view = self._read_overview()
        if not usable():
            return
        # Reconcile a verified switch even during the normal switch cooldown.
        self.observe_overview(view)

        cd = self._config.get("cooldownUntilMs")
        if view.get("switchPending") or (cd is not None and cd > self._now_ms()):
            self._reset_evidence()
            if view.get("switchPending") and not (cd is not None and cd > self._now_ms()):
                self._update_status("watching", "restart_pending")
            else:
                self._update_status("cooldown")
            return

        if self._is_codex_busy():
            self._reset_evidence()
            self._update_status("waiting_idle", "deferred_codex_busy")
            return

        if (view.get("active") or {}).get("source") != "host_live":
            self._reset_evidence()
            self._update_status("error", "active_host_unavailable")
            return

        active_rec = self._active_account(view)
        if not active_rec or active_rec.get("hasRefreshToken") is not True:
            self._reset_evidence()
            self._update_status("error", "active_account_missing_credential")
            return

        probe_started = float(self._now_ms())
        try:
            probe_res = self._probe_trajectories(now_ms=probe_started, failure_window_ms=self._failure_window_ms)
        except Exception:
            if can_continue():
                self._reset_evidence()
                self._update_status("error", "language_server_unavailable")
            return
        if not can_commit():
            return

        host_quota_checked = False

        def _host_quota_exhausted() -> bool:
            nonlocal host_quota_checked
            host_quota_checked = True
            return has_exhausted_gemini_window(self._read_host_quota(view), float(self._now_ms()))

        observation = detect_quota_block(
            probe_res.get("trajectories") or [],
            now_ms=float(self._now_ms()),
            failure_window_ms=self._failure_window_ms,
            host_quota_exhausted=_host_quota_exhausted,
        )
        if not can_commit():
            return

        now_ms = float(self._now_ms())
        live_exhausted_key: str | None = None
        if not observation.get("eventKey") and observation.get("idleVerified"):
            local_key = exhausted_window_event_key(active_rec, now_ms) if is_fresh_account(active_rec, now_ms, self._max_candidate_age_ms) else None
            if local_key and local_key not in self._config["handledEvents"]:
                live_active = self._read_host_quota(view)
                if not can_commit():
                    return
                now_ms = float(self._now_ms())
                if has_exhausted_gemini_window(live_active, now_ms):
                    live_exhausted_key = exhausted_window_event_key(live_active, now_ms) or local_key

        raw_key = observation.get("eventKey") or live_exhausted_key
        event_key = raw_key if (raw_key and raw_key not in self._config["handledEvents"]) else None
        explicit_trajectory_block = bool(
            event_key and event_key == observation.get("eventKey") and not host_quota_checked
        )
        # Capture active-window exhaustion baseline BEFORE any candidate refresh mutates `view`.
        initial_window_exhausted = has_exhausted_gemini_window(active_rec, now_ms)
        confirmed = bool(event_key and event_key == self._previous_event)
        active_window_exhausted_at_detect = (
            (self._previous_event_window_exhausted or initial_window_exhausted)
            if confirmed
            else bool(event_key and initial_window_exhausted)
        )
        self._previous_event = event_key
        self._previous_event_window_exhausted = active_window_exhausted_at_detect if event_key else False

        if not observation.get("idleVerified"):
            self._reset_idle()
            self._update_status("waiting_idle", "generation_in_progress" if observation.get("anyRunning") else "idle_unverified")
            return

        self._sample_idle(probe_started)
        mobile_guard = bool(view.get("mobileRemoteGuardEnabled") is True)
        armed_buffer_breach = self._update_buffer_arm(view, now_ms)
        effective_buffer_breach = False if mobile_guard else armed_buffer_breach
        need_switch_now = bool(event_key or effective_buffer_breach)
        # Confirmed-only ranking excludes surplus warnings, allowing reset calibration.
        if (
            self._on_needs_refresh and need_switch_now and view.get("directBackupQueryEnabled") is True
            and not rank_auto_switch_candidates(
                view.get("accounts") or [],
                (view.get("active") or {}).get("email"),
                now_ms,
                low_quota_threshold_pct=self._config["lowQuotaThresholdPct"],
                allow_assumed_weekly_reset=False,
                require_mobile_ready=mobile_guard,
            )
        ):
            try:
                self._on_needs_refresh()
                view = self._read_overview()
                if not can_commit():
                    return
                now_ms = float(self._now_ms())
                mobile_guard = bool(view.get("mobileRemoteGuardEnabled") is True)
                armed_buffer_breach = self._update_buffer_arm(view, now_ms)
                effective_buffer_breach = False if mobile_guard else armed_buffer_breach
            except Exception:
                pass

        normal = self.select_candidate(view, now_ms, for_proactive=False)
        fallback = None if normal else self.select_candidate(view, now_ms, tail_only=True)
        stale_candidates = False

        if not normal and not (fallback and event_key):
            if fallback:
                reason = "only_tail_fallback"
            elif mobile_guard:
                reason = "no_mobile_ready_candidates"
            else:
                reason = "candidate_quota_stale" if stale_candidates else "no_eligible_candidates"
            self._update_status("blocked_no_candidates", reason)
            return

        if event_key and not confirmed:
            self._update_status("watching", "quota_block_unconfirmed")
            return

        buffer_hit = not confirmed and effective_buffer_breach
        proactive = not confirmed and not buffer_hit
        if mobile_guard and not confirmed:
            # Mobile Remote Guard strictly blocks non-exhaustion switches (both low-quota buffer
            # and proactive earliest-reset) to prevent dropping an active mobile Remote Control session.
            self._update_status("watching")
            return
        chosen = self.select_candidate(view, now_ms, for_proactive=True) if proactive else (normal or fallback)
        if proactive and (not chosen or not self._qualifies_proactively(view, chosen, now_ms)):
            self._update_status("watching")
            return
        if proactive and self._idle_since is not None and (now_ms - self._idle_since) < self._idle_required_ms:
            self._update_status("waiting_idle", "idle_required")
            return
        if not chosen:
            return

        trigger = "quota_blocked" if confirmed else ("low_quota_buffer" if buffer_hit else "proactive_earliest_reset")
        is_tail_fallback = bool(not proactive and not normal and fallback is not None)
        source_email = normalize_email((view.get("active") or {}).get("email"))
        target_email = chosen["email"]
        self._update_status("switching")

        def _pre_check(read_current: Callable[[], dict[str, Any]], phase: str) -> str | None:
            if not can_commit():
                return "auto_switch_aborted"
            ident = self._probe_trajectories(now_ms=float(self._now_ms()), failure_window_ms=self._failure_window_ms, include_active=True, identity_only=True)
            if not can_commit():
                return "auto_switch_aborted"
            if normalize_email(ident.get("activeEmail")) != source_email:
                return "source_account_changed"
            current = read_current()
            if current.get("mobileRemoteGuardEnabled") is True and trigger != "quota_blocked":
                return "auto_switch_aborted"
            if current.get("switchPending") and phase == "before_credential_write":
                return "restart_pending"
            check_now = float(self._now_ms())
            # Re-verify target eligibility & trigger condition before writing credentials / restarting Desktop!
            if is_tail_fallback:
                if self.select_candidate(current, check_now, for_proactive=False) is not None:
                    return "target_not_eligible"
            reselected = self.select_candidate(
                current,
                check_now,
                for_proactive=proactive,
                tail_only=is_tail_fallback,
            )
            if not reselected or normalize_email(reselected.get("email")) != normalize_email(target_email):
                return "target_not_eligible"
            if proactive and not self._qualifies_proactively(current, reselected, check_now):
                return "target_not_eligible"
            if trigger == "low_quota_buffer":
                if not self._buffer_breached(current, check_now):
                    return "quota_block_recovered"
            if trigger == "quota_blocked":
                cur_active = self._active_account(current)
                # Explicit trajectory quota errors (e.g. "Individual quota reached" / RESOURCE_EXHAUSTED)
                # can fire while Google's quota summary still reports a non-zero residual balance (e.g. 0.7%)
                # or before the cached snapshot refreshes to 0%. Only treat a non-exhausted window as
                # recovery when the trigger depended on window exhaustion or transitioned from 0% -> >0%.
                if (
                    (not explicit_trajectory_block or active_window_exhausted_at_detect)
                    and cur_active is not None
                    and not has_exhausted_gemini_window(cur_active, check_now)
                ):
                    return "quota_block_recovered"
            live_act = trajectory_activity(
                (self._probe_trajectories(now_ms=float(self._now_ms()), failure_window_ms=self._failure_window_ms, summaries_only=True)).get("trajectories") or []
            )
            if not can_commit():
                return "auto_switch_aborted"
            if proactive and not self._qualifies_proactively(current, reselected, float(self._now_ms())):
                return "target_not_eligible"
            if not live_act["idleVerified"]:
                self._reset_idle()
                return "generation_in_progress" if live_act["anyRunning"] else "idle_unverified"
            return None

        resume_context = None
        cascade_id = _resume_text(observation.get("cascadeId"))
        if (
            trigger == "quota_blocked" and self._config["autoResumeMode"] != "off" and self._capture_resume_context
            and cascade_id and not cascade_id.startswith("active_quota_exhausted:")
            and event_key and event_key == observation.get("eventKey") and not event_key.startswith("active_quota_exhausted:")
        ):
            try:
                resume_context = self._capture_resume_context(observation)
            except Exception:
                pass  # Context capture is optional; quota recovery must still work.
            if not can_commit():
                return

        pending_resume = None

        def _on_commit(tx_id: str | None = None) -> bool:
            nonlocal pending_resume
            persisted_key = event_key if (confirmed and event_key and not event_key.endswith(":unknown_reset")) else None
            committed_at = float(self._now_ms())
            if resume_context is not None:
                pending_resume = _project_pending_resume({
                    **resume_context,
                    "targetEmail": target_email,
                    "txId": tx_id,
                    "createdAtMs": committed_at,
                    "expiresAtMs": committed_at + self._auto_resume_ttl_ms,
                })
            saved = self.record_commit(
                target_email,
                persisted_key,
                {"trigger": trigger, "atMs": committed_at, "targetEmail": target_email, "outcome": "restart_scheduled", "reasonCode": None},
                pending_resume=pending_resume,
            )
            if not saved:
                pending_resume = None
            return saved

        request = {
            "accountId": chosen["accountId"],
            "targetEmail": target_email,
            "sourceEmail": source_email,
            "canCommit": can_commit,
            "check": _pre_check,
            "onCommit": _on_commit,
        }
        if resume_context is not None:
            request.update(autoTrigger=trigger, resumeContext=resume_context)
        result: dict[str, Any] = {}
        try:
            result = self._commit_switch(request)
        finally:
            if pending_resume and result.get("status") != "restart_scheduled":
                self._consume_pending_resume(pending_resume, self._resume_result(pending_resume, "cancelled", "switch_failed"))
        self._sync()
        if not can_continue() or result.get("status") == "restart_scheduled":
            return
        reason = result.get("reason") if result.get("reason") in _REASON_CODES else "switch_failed"
        if reason == "auto_switch_aborted":
            return
        if reason == "deferred_codex_busy":
            self._reset_evidence()
            self._update_status("waiting_idle", reason)
            return
        outcome = "blocked" if result.get("status") == "blocked" else "failed"
        recovered_explicit_key = (
            event_key
            if (
                reason == "quota_block_recovered"
                and trigger == "quota_blocked"
                and explicit_trajectory_block
                and event_key
                and not event_key.endswith(":unknown_reset")
            )
            else None
        )
        saved = self._save(lambda cur: {
            **cur,
            "handledEvents": (
                ([k for k in cur["handledEvents"] if k != recovered_explicit_key] + [recovered_explicit_key])[-100:]
                if recovered_explicit_key
                else cur["handledEvents"]
            ),
            "lastEvent": _project_last_event({
                "trigger": trigger,
                "atMs": float(self._now_ms()),
                "targetEmail": target_email,
                "outcome": outcome,
                "reasonCode": reason,
            }),
        } if cur.get("enabled") else cur)
        if reason in {"generation_in_progress", "idle_unverified", "idle_required"}:
            self._update_status("waiting_idle", reason)
        elif reason == "quota_block_recovered":
            if saved or not recovered_explicit_key:
                self._reset_evidence()
            self._update_status("watching", reason)
        else:
            self._update_status("error", reason)

    def start(self) -> None:
        with self._lock:
            if self._closed.is_set():
                return
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._loop, name="agy-auto-switch", daemon=True)
            self._thread.start()

    def _loop(self) -> None:
        while not self._closed.is_set():
            try:
                self.evaluate_once()
            except Exception:
                pass
            self._wake.wait(timeout=self._poll_interval_sec)
            self._wake.clear()

    def nudge(self) -> None:
        self._wake.set()

    def close(self) -> None:
        self._closed.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
