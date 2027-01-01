"""Rank-1 standby pre-warmup, claimed once per active Codex 5h window."""

from __future__ import annotations

from contextlib import AbstractContextManager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from .warmup_common import (
    FIVE_HOUR_SEC,
    HISTORY_RETENTION_DAYS,
    RELAY_WINDOW_MATCH_SEC,
    STALE_CLAIM_SEC,
    is_finite_num,
    relay_window_bucket,
)

if TYPE_CHECKING:
    from .warmup import DailyWarmupManager


RELAY_FAILURE_COOLDOWN_SEC = 1800
_QUOTA_CACHE_FRESH_SEC = 300


def prune_relay_runs(relay_runs: dict[str, Any], now_ts: float) -> dict[str, Any]:
    cutoff = now_ts - HISTORY_RETENTION_DAYS * 86400
    return {
        key: entry for key, entry in relay_runs.items()
        if isinstance(entry, dict) and (entry.get("updated_at") or entry.get("ran_at") or 0) >= cutoff
    }


def execute_relay_warmup_check(
    manager: DailyWarmupManager,
    *,
    lock_file: Callable[[Path], AbstractContextManager[None]],
    normalize_config: Callable[[Any], dict[str, Any]],
    detect_active_reset: Callable[..., int | None],
    active_account_id: str,
    active_5h_resets_at: int,
    active_5h_remaining_percent: float,
    min_remaining_percent: float = 5.0,
) -> dict[str, Any]:
    """Pre-warm the first eligible standby at most once per active 5h window."""
    pool = manager._get_account_pool()

    def pick(prefs: dict[str, Any], now: int) -> dict[str, Any] | None:
        config = normalize_config(prefs.get("daily_warmup"))
        accounts = prefs.get("codex_accounts")
        if (
            manager._stop_event.is_set() or not config["relay_enabled"]
            or not prefs.get("account_rotation_enabled", True)
            or active_5h_resets_at <= now
            or not min_remaining_percent < active_5h_remaining_percent <= config["relay_threshold_percent"]
            or pool.get_active_account(accounts, persist=False)["id"] != active_account_id
        ):
            return None
        active = pool.get_runtime(active_account_id)
        remaining = active.get("primary_remaining_percent", active_5h_remaining_percent)
        if (
            active.get("paused") or active.get("resets_at") not in (None, int(active_5h_resets_at))
            or not min_remaining_percent < remaining <= config["relay_threshold_percent"]
        ):
            return None
        return pool.pick_relay_warmup_candidate(accounts, now_ts=now, min_remaining_percent=min_remaining_percent)

    prefs = manager._current_prefs()
    now_ts = int(manager._now_provider().timestamp())
    target = pick(prefs, now_ts)
    if target is None:
        return {"ok": True, "skipped": True, "reason": "no_eligible_target"}
    target_id = target["id"]
    bucket_ts = relay_window_bucket(active_5h_resets_at)
    key = f"{active_account_id}|{bucket_ts}"
    entry = {
        "relay_key": key, "active_account_id": active_account_id,
        "active_5h_resets_at": int(active_5h_resets_at), "active_5h_remaining_percent": active_5h_remaining_percent,
        "target_account_id": target_id, "target_label": target["label"],
        "status": "in_progress", "ran_at": now_ts, "updated_at": now_ts,
    }
    with lock_file(manager._state_path):
        state = manager._load_state_unlocked()
        runs = state["relay_runs"] = prune_relay_runs(state["relay_runs"], now_ts)
        previous = runs.get(key)
        if previous is None:
            for cand_prev in runs.values():
                if (
                    isinstance(cand_prev, dict)
                    and cand_prev.get("active_account_id") == active_account_id
                    and is_finite_num(cand_prev.get("active_5h_resets_at"))
                    and abs(int(cand_prev["active_5h_resets_at"]) - int(active_5h_resets_at)) <= RELAY_WINDOW_MATCH_SEC
                ):
                    previous = cand_prev
                    break
        if previous:
            status = previous["status"]
            age = now_ts - (previous.get("updated_at") or previous["ran_at"])
            if status in {"error", "rate_limited", "probe_failed"}:
                if age < RELAY_FAILURE_COOLDOWN_SEC:
                    return {"ok": True, "skipped": True, "reason": "failure_cooldown"}
            elif status != "in_progress" or age < STALE_CLAIM_SEC:
                return {"ok": True, "skipped": True, "reason": "already_ran"}
        sched_busy = any(
            isinstance(r, dict)
            and r.get("account_id") == target_id
            and r.get("status") == "in_progress"
            and is_finite_num(r.get("ran_at"))
            and (now_ts - int(r["ran_at"])) < STALE_CLAIM_SEC
            for r in (state.get("runs") or {}).values()
        )
        deferred_entry = (state.get("deferred_runs") or {}).get(target_id)
        deferred_busy = (
            isinstance(deferred_entry, dict)
            and deferred_entry.get("status") == "in_progress"
            and is_finite_num(deferred_entry.get("claimed_at") or deferred_entry.get("created_at"))
            and (now_ts - int(deferred_entry.get("claimed_at") or deferred_entry.get("created_at"))) < STALE_CLAIM_SEC
        )
        if sched_busy or deferred_busy:
            return {"ok": True, "skipped": True, "reason": "warmup_in_progress"}
        recent_ok = manager._recent_ok_ran_at(state, target_id, now_ts)
        runs[key] = entry
        manager._save_state_unlocked(state)

    def persist_if_owner() -> None:
        entry["updated_at"] = int(manager._now_provider().timestamp())
        with lock_file(manager._state_path):
            state = manager._load_state_unlocked()
            if state["relay_runs"].get(key, {}).get("ran_at") == now_ts:
                state["relay_runs"][key] = dict(entry)
                state["last_relay"] = dict(entry)
                manager._save_state_unlocked(state)

    try:
        exe = manager._codex_exe_provider()
        home = target["codex_home"]
        snap = manager._inspect_account_5h_snapshot(
            pool=pool, accounts_cfg=prefs.get("codex_accounts"), account_id=target_id,
            codex_exe=exe, codex_home=home, is_active=False, now_ts=now_ts,
            force_fresh=True,
        )
        now = int(manager._now_provider().timestamp())
        ticking = detect_active_reset(snap, now_ts=now, recent_ok_ran_at=recent_ok)
        weekly = snap.get("secondary_remaining_percent") if snap else None
        if not snap or snap.get("probe_failed") or snap.get("reset_unparseable"):
            entry["status"] = "probe_failed"
        elif ticking is not None:
            entry.update(status="skipped_active_5h", resets_at=ticking)
        elif is_finite_num(weekly) and weekly <= 0:
            entry["status"] = "skipped_weekly_exhausted"
        elif not (
            (snap.get("primary_remaining_percent") == 100 or snap.get("primary_used_percent") == 0)
            and is_finite_num(snap.get("observed_at"))
            and now - snap["observed_at"] <= _QUOTA_CACHE_FRESH_SEC
            and (
                (
                    snap.get("primary_reset_trusted")
                    and is_finite_num(snap.get("resets_at"))
                    and now < snap["resets_at"] <= now + FIVE_HOUR_SEC + 300
                )
                or (
                    snap.get("probe_live")
                    and snap.get("primary_present")
                    and (
                        snap.get("resets_at") is None
                        or (is_finite_num(snap.get("resets_at")) and snap["resets_at"] <= now + FIVE_HOUR_SEC + 300)
                    )
                )
            )
        ):
            entry["status"] = "probe_failed"
        else:
            # The active account, routing eligibility or profile may have changed during the probe.
            current = pick(manager._current_prefs(), now)
            with lock_file(manager._state_path):
                still_owner = manager._load_state_unlocked()["relay_runs"].get(key, {}).get("ran_at") == now_ts
            if not still_owner:
                return {"ok": True, "skipped": True, "reason": "claim_lost"}
            if not current or current["id"] != target_id or current["codex_home"] != home:
                entry["status"] = "skipped_target_changed"
            else:
                outcome = manager._warmup_executor(codex_exe=exe, codex_home=home)
                entry.update(outcome)
                # Persist execution outcome immediately before post-warmup refresh so a crash
                # during refresh never allows a stale in_progress reclaim in the same 5h cycle.
                persist_if_owner()
                if outcome["status"] in {"ok", "rate_limited"}:
                    entry["quota_refreshed"] = manager._refresh_account_quota_after_warmup(
                        pool=pool, account_id=target_id, account_label=target["label"],
                        codex_exe=exe, codex_home=home, is_active=False,
                    )
    except Exception as exc:
        entry.update(status="error", error=str(exc)[:160])

    persist_if_owner()
    return entry
