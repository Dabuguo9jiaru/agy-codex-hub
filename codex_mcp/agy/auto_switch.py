"""Native Python AGY smart auto-switch ranking, safe reset-passed promotion, and controller."""

from __future__ import annotations

import json
import math
from pathlib import Path
import threading
import time
from typing import Any, Callable

from .credentials import atomic_write_json, normalize_email
from .host_api import detect_quota_block, trajectory_activity

DEFAULT_LOW_QUOTA_THRESHOLD_PCT = 10.0
TAIL_WEEKLY_THRESHOLD_PCT = 5.0
PROACTIVE_MIN_EARLIER_MS = 3600 * 1000
WEEKLY_CYCLE_MS = 7 * 24 * 3600 * 1000
RESET_CALIBRATION_GRACE_MS = 60_000
GEMINI_POOL = "shared_gemini_main"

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


def sort_accounts_by_switch_order(
    accounts: list[dict[str, Any]],
    active_email: str | None,
    now_ms: float,
    *,
    low_quota_threshold_pct: float = DEFAULT_LOW_QUOTA_THRESHOLD_PCT,
) -> list[dict[str, Any]]:
    """Return accounts sorted in canonical 7-tier switch order with `switchRank` and `switchGroup`."""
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
            annotated.append(((7, acc_id), "unavailable", acc))
            continue

        if not _is_auto_switch_included(acc):
            annotated.append(((6, normalize_email(acc.get("email")), acc_id), "manual_only", acc))
            continue

        pool = _gemini_pool(acc)
        weekly = (pool or {}).get("weekly") if isinstance(pool, dict) else None
        five_hour = (pool or {}).get("fiveHour") if isinstance(pool, dict) else None
        w_pct = _finite(weekly.get("remainingPct") if isinstance(weekly, dict) else None)
        h_pct = _finite(five_hour.get("remainingPct") if isinstance(five_hour, dict) else None)
        weekly_passed = _reset_passed(weekly, now_ms)
        five_hour_passed = _reset_passed(five_hour, now_ms)
        h_reset = _future_reset(five_hour, now_ms)
        h_key = h_reset if h_reset is not None else math.inf

        if weekly_passed:
            eff_5h = 100.0 if (five_hour_passed or _finite(five_hour.get("resetAtMs") if isinstance(five_hour, dict) else None) is None) else (h_pct if h_pct is not None else 100.0)
            proj_next = _projected_or_future_weekly_reset(weekly, now_ms)
            w_old = _finite(weekly.get("resetAtMs") if isinstance(weekly, dict) else None)
            w_old_key = w_old if w_old is not None else math.inf
            if eff_5h <= low_quota_threshold_pct and not five_hour_passed:
                annotated.append(((4, h_key, proj_next, -eff_5h, acc_id), "five_hour_limited", acc))
            else:
                key = (2, proj_next, w_old_key, h_key, -eff_5h, acc_id)
                annotated.append((key, "assumed_reset", acc))
            continue

        if w_pct is None or (h_pct is None and not five_hour_passed):
            annotated.append(((7, acc_id), "unavailable", acc))
            continue

        w_reset = _future_reset(weekly, now_ms)
        w_key = w_reset if w_reset is not None else math.inf
        eff_5h = 100.0 if five_hour_passed else h_pct

        if w_pct <= 0:
            annotated.append(((5, w_key, acc_id), "weekly_exhausted", acc))
        elif w_pct < TAIL_WEEKLY_THRESHOLD_PCT:
            if eff_5h > low_quota_threshold_pct:
                annotated.append(((3, w_key, h_key, -w_pct, -eff_5h, acc_id), "tail_fallback", acc))
            else:
                annotated.append(((4, h_key, w_key, -eff_5h, acc_id), "five_hour_limited", acc))
        elif eff_5h <= low_quota_threshold_pct:
            annotated.append(((4, h_key, w_key, -eff_5h, acc_id), "five_hour_limited", acc))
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


def rank_auto_switch_candidates(
    accounts: list[dict[str, Any]],
    active_email: str | None,
    now_ms: float,
    *,
    tail_only: bool = False,
    low_quota_threshold_pct: float = DEFAULT_LOW_QUOTA_THRESHOLD_PCT,
    allow_assumed_weekly_reset: bool = False,
    allow_assumed_five_hour_reset: bool = True,
    require_mobile_ready: bool = False,
) -> list[dict[str, Any]]:
    """Rank eligible standby accounts.

    Tier 0 (tier=0): confirmed weekly >= 5% and 5h > bufferPct (or 5h reset passed),
      sorted by earliest weekly reset ascending.
    Assumed-Reset Safe Fallback (tier=1, only when `allow_assumed_weekly_reset=True` and not `tail_only`):
      standby accounts whose weekly reset timestamp has already passed (`isResetPassed=True`),
      so zero-direct-API mode is never blocked by stale 0% snapshots after reset!
    Tier 1 Tail Fallback (`tail_only=True`):
      0% < weekly < 5% (not reset-passed) and 5h > bufferPct, reserved strictly for real 0% exhaustion.
    """
    eligible: list[dict[str, Any]] = []
    for account in accounts:
        if not _is_standby(account, active_email) or not _is_auto_switch_included(account):
            continue
        if require_mobile_ready and not _is_mobile_eligible(account):
            continue
        pool = _gemini_pool(account) or {}
        weekly = pool.get("weekly")
        five_hour = pool.get("fiveHour")
        w_pct = _finite(weekly.get("remainingPct") if isinstance(weekly, dict) else None)
        h_pct = _finite(five_hour.get("remainingPct") if isinstance(five_hour, dict) else None)
        weekly_passed = _reset_passed(weekly, now_ms)
        five_hour_passed = _reset_passed(five_hour, now_ms)

        if weekly_passed:
            if not allow_assumed_weekly_reset or tail_only:
                continue
            # Assumed-reset candidate after weekly reset passed (matches sort_accounts_by_switch_order identically):
            h_reset_raw = _finite(five_hour.get("resetAtMs") if isinstance(five_hour, dict) else None)
            if five_hour_passed and not allow_assumed_five_hour_reset and h_pct is None:
                continue
            effective_5h = (
                100.0
                if ((five_hour_passed and allow_assumed_five_hour_reset) or h_reset_raw is None)
                else (h_pct if h_pct is not None else 100.0)
            )
            if effective_5h <= low_quota_threshold_pct and not (five_hour_passed and allow_assumed_five_hour_reset):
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

        if w_pct is None or (h_pct is None and not (five_hour_passed and allow_assumed_five_hour_reset)):
            continue

        if w_pct <= 0:
            continue

        five_hour_pct = 100.0 if (five_hour_passed and allow_assumed_five_hour_reset) else h_pct
        is_tail = w_pct < TAIL_WEEKLY_THRESHOLD_PCT
        if is_tail != tail_only or five_hour_pct <= low_quota_threshold_pct:
            continue

        w_reset_at = _future_reset(weekly, now_ms)
        h_reset_at = _future_reset(five_hour, now_ms)
        scores = (
            w_reset_at if w_reset_at is not None else math.inf,
            h_reset_at if h_reset_at is not None else math.inf,
            -w_pct,
            -five_hour_pct,
        )
        item: dict[str, Any] = {
            "accountId": account["accountId"],
            "email": account["email"],
            "weeklyResetAtMs": w_reset_at,
            "fiveHourResetAtMs": h_reset_at,
            "tier": 0,
            "sortKey": (0, *scores, account["accountId"]),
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
    items = list(accounts or ())
    non_future = [
        acc for acc in items
        if (captured := _finite(acc.get("quotaUpdatedAtMs"))) is None or captured <= now_ms
    ]
    # Confirmed same-cycle standbys (weekly >= 5%, not reset-passed) stay valid throughout the weekly cycle
    # without requiring 5-minute direct CloudCode polling!
    # For proactive earliest-reset optimization, require confirmed (non-assumed) 5h balance as well.
    confirmed_ranked = rank_auto_switch_candidates(
        non_future,
        active_email,
        now_ms,
        tail_only=tail_only,
        low_quota_threshold_pct=low_quota_threshold_pct,
        allow_assumed_weekly_reset=False,
        allow_assumed_five_hour_reset=not for_proactive,
        require_mobile_ready=require_mobile_ready,
    )
    if confirmed_ranked:
        return confirmed_ranked[0]

    # Proactive earliest-reset optimization never restarts Desktop on projected/assumed resets alone.
    if for_proactive:
        return None

    # For buffer/exhaustion switch (both safe mode and direct-query mode), promote reset-passed accounts
    # (ordered by Container B projectedNextResetAtMs). In direct-query mode, on-demand single-account
    # calibration verifies the top reset-passed candidate when eligible.
    if not tail_only:
        assumed_ranked = rank_auto_switch_candidates(
            non_future,
            active_email,
            now_ms,
            tail_only=False,
            low_quota_threshold_pct=low_quota_threshold_pct,
            allow_assumed_weekly_reset=True,
            require_mobile_ready=require_mobile_ready,
        )
        return assumed_ranked[0] if assumed_ranked else None
    return None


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


class AutoSwitchStore:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "switcher-config.json"
        self._lock = threading.RLock()

    def _default_config(self) -> dict[str, Any]:
        return {
            "schemaVersion": 1,
            "enabled": False,
            "proactiveEarliestReset": False,
            "proactiveEarliestResetExplicit": False,
            "manualPinnedEmail": None,
            "lowQuotaThresholdPct": DEFAULT_LOW_QUOTA_THRESHOLD_PCT,
            "cooldownUntilMs": None,
            "handledEvents": [],
            "lastEvent": None,
        }

    def load(self) -> tuple[dict[str, Any], bool]:
        with self._lock:
            if not self.path.is_file():
                return self._default_config(), False
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    return self._default_config(), True
                enabled = raw.get("enabled") is True
                explicit = raw.get("proactiveEarliestResetExplicit") is True
                proactive = (raw.get("proactiveEarliestReset") is True) if explicit else False
                manual_pin = normalize_email(raw.get("manualPinnedEmail")) or None
                threshold = normalize_threshold(raw.get("lowQuotaThresholdPct"))
                cooldown = _finite(raw.get("cooldownUntilMs"))
                handled = [str(x) for x in (raw.get("handledEvents") or ()) if isinstance(x, str)][-100:]
                return {
                    "schemaVersion": 1,
                    "enabled": enabled,
                    "proactiveEarliestReset": proactive,
                    "proactiveEarliestResetExplicit": explicit,
                    "manualPinnedEmail": manual_pin,
                    "lowQuotaThresholdPct": threshold,
                    "cooldownUntilMs": cooldown,
                    "handledEvents": handled,
                    "lastEvent": _project_last_event(raw.get("lastEvent")),
                }, False
            except (OSError, ValueError):
                return self._default_config(), True

    def update(self, mutator: Callable[[dict[str, Any]], dict[str, Any]]) -> dict[str, Any]:
        with self._lock:
            current, _ = self.load()
            updated = mutator(dict(current))
            enabled = updated.get("enabled") is True
            explicit = updated.get("proactiveEarliestResetExplicit") is True
            proactive = (updated.get("proactiveEarliestReset") is True) if explicit else False
            manual_pin = normalize_email(updated.get("manualPinnedEmail")) or None
            clean = {
                "schemaVersion": 1,
                "enabled": enabled,
                "proactiveEarliestReset": proactive,
                "proactiveEarliestResetExplicit": explicit,
                "manualPinnedEmail": manual_pin,
                "lowQuotaThresholdPct": normalize_threshold(updated.get("lowQuotaThresholdPct")),
                "cooldownUntilMs": _finite(updated.get("cooldownUntilMs")),
                "handledEvents": [str(x) for x in (updated.get("handledEvents") or ()) if isinstance(x, str)][-100:],
                "lastEvent": _project_last_event(updated.get("lastEvent")),
            }
            atomic_write_json(self.path, clean)
            return clean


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
        self._reset_idle()

    def _sample_idle(self, now_ms: float) -> None:
        max_gap = max(self._poll_interval_sec * 1000.0 * 2.5, 15_000.0)
        if self._idle_since is None or self._last_idle_sample_ms is None or (now_ms - self._last_idle_sample_ms > max_gap):
            self._idle_since = now_ms
        self._last_idle_sample_ms = now_ms

    def _adopt(self, next_cfg: dict[str, Any]) -> None:
        changed = (
            self._config["enabled"] != next_cfg["enabled"]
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
                "lowQuotaThresholdPct": self._config["lowQuotaThresholdPct"],
                "status": "error" if persistence_err else (self._status if enabled else "disabled"),
                "reasonCode": "auto_switch_persistence_failed" if persistence_err else (self._reason_code if enabled else None),
                "cooldownUntilMs": self._config.get("cooldownUntilMs"),
                "nextCandidate": next_cand,
                "fallbackCandidate": fallback,
                "upcomingReset": upcoming,
                "lastEvent": self._config.get("lastEvent"),
            }

    def observe_overview(self, view: dict[str, Any]) -> None:
        if self._closed.is_set():
            return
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
    ) -> bool:
        with self._lock:
            self._reset_evidence()
            self._reset_buffer_arm()
            norm_target = normalize_email(target_email) or None
            self._expected_email = norm_target
            now = float(self._now_ms())
            return self._save(lambda cur: {
                **cur,
                "cooldownUntilMs": max(cur.get("cooldownUntilMs") or 0.0, now + self._cooldown_ms),
                "manualPinnedEmail": norm_target if manual else None,
                "handledEvents": ([k for k in cur["handledEvents"] if k != event_key] + [event_key])[-100:] if event_key else cur["handledEvents"],
                "lastEvent": _project_last_event(event) if event else cur.get("lastEvent"),
            })

    def configure(self, patch: dict[str, Any]) -> dict[str, Any]:
        if self._closed.is_set():
            return self.state()
        self._sync()
        has_proactive = isinstance(patch.get("proactiveEarliestReset"), bool)

        def _mutate(cur: dict[str, Any]) -> dict[str, Any]:
            next_enabled = patch["enabled"] if isinstance(patch.get("enabled"), bool) else cur["enabled"]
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
            return
        view = self._read_overview()
        if not usable():
            return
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

        observation = detect_quota_block(
            probe_res.get("trajectories") or [],
            now_ms=float(self._now_ms()),
            failure_window_ms=self._failure_window_ms,
            host_quota_exhausted=lambda: has_exhausted_gemini_window(self._read_host_quota(view), float(self._now_ms())),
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
        confirmed = bool(event_key and event_key == self._previous_event)
        self._previous_event = event_key

        if not observation.get("idleVerified"):
            self._reset_idle()
            self._update_status("waiting_idle", "generation_in_progress" if observation.get("anyRunning") else "idle_unverified")
            return

        self._sample_idle(probe_started)
        mobile_guard = bool(view.get("mobileRemoteGuardEnabled") is True)
        ready_normal = rank_auto_switch_candidates(
            view.get("accounts") or [],
            (view.get("active") or {}).get("email"),
            now_ms,
            low_quota_threshold_pct=self._config["lowQuotaThresholdPct"],
            allow_assumed_weekly_reset=False,
            require_mobile_ready=mobile_guard,
        )
        armed_buffer_breach = self._update_buffer_arm(view, now_ms)
        effective_buffer_breach = False if mobile_guard else armed_buffer_breach
        need_switch_now = bool(event_key or effective_buffer_breach)
        if self._on_needs_refresh and need_switch_now and not ready_normal and view.get("directBackupQueryEnabled") is True:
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
                if cur_active is not None and not has_exhausted_gemini_window(cur_active, check_now):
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

        def _on_commit() -> bool:
            persisted_key = event_key if (confirmed and event_key and not event_key.endswith(":unknown_reset")) else None
            return self.record_commit(
                target_email,
                persisted_key,
                {"trigger": trigger, "atMs": float(self._now_ms()), "targetEmail": target_email, "outcome": "restart_scheduled", "reasonCode": None},
            )

        result = self._commit_switch({
            "accountId": chosen["accountId"],
            "targetEmail": target_email,
            "sourceEmail": source_email,
            "canCommit": can_commit,
            "check": _pre_check,
            "onCommit": _on_commit,
        })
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
        self._save(lambda cur: {
            **cur,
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
                if self._config.get("enabled"):
                    self.evaluate_once()
                else:
                    self._sync()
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
