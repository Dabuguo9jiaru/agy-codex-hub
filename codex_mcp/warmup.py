"""Daily multi-slot minimal-token Codex warmup scheduler.

Triggers a lightweight, ephemeral `codex exec` call at user-configured local
HH:MM time slots for selected Codex accounts so each account's 5h / 7d rate-limit
window starts ticking on schedule instead of waiting for the first interactive turn.

Ownership:
- Runs independently of Antigravity chat via Windows Task Scheduler (`schtasks`)
  when available, with an in-process daemon fallback inside the MCP server.
- Both paths share a cross-process file-locked ledger (`codex-mcp-warmup-state.json`)
  keyed by `(YYYY-MM-DD, slot, account_id)` so a slot never fires twice.
- Zero external dependencies (Python standard library only).
"""

from __future__ import annotations

import argparse
from contextlib import suppress
from datetime import datetime
from functools import partial
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from typing import Any, Callable

from codex_mcp.account_pool import (
    AccountPoolStore,
    DEFAULT_ACCOUNT_ID,
    _has_auth_file,
    compute_quota_account_fingerprint,
)
from codex_mcp.prefs import DEFAULT_PREFS, read_prefs
from codex_mcp.schedule_detector import detect_codex_external_schedules
from codex_mcp.tibo_monitor import TiboResetMonitor, _parse_timestamp as _parse_reset_ts
from codex_mcp.warmup_common import (
    DEFAULT_WARMUP_TIME,
    FIVE_HOUR_SEC,
    FLOATING_IDLE_MARGIN_SEC,
    HISTORY_RETENTION_DAYS as _HISTORY_RETENTION_DAYS,
    MAX_ROLLOVER_RETRIES,
    MAX_WARMUP_SLOTS,
    NEXT_SLOT_COVER_MARGIN_SEC,
    POST_RESET_BUFFER_SEC,
    SINGLE_WINDOW_MIN_REMAINING_SEC,
    STALE_CLAIM_SEC,
    TIME_RE as _TIME_RE,
    WARMED_SWITCH_MIN_PRIMARY_PCT,
    WARMED_SWITCH_MIN_WEEKLY_PCT,
    atomic_write_json,
    build_oneshot_task_xml as _build_oneshot_task_xml,
    compute_next_slot_hhmm,
    compute_next_slot_timestamp,
    detect_active_5h_window,
    discover_existing_windows_tasks,
    is_finite_num as _is_finite_num,
    locked_file,
    normalize_warmup_time,
    normalize_warmup_times_list,
    prune_old_runs,
    relay_window_bucket,
    resolve_background_python as _resolve_background_python,
    run_schtasks as _run_schtasks,
    subprocess_no_window_kwargs as _subprocess_no_window_kwargs,
    sync_daily_os_schedule,
    sync_os_post_reset_task,
    task_name_for_slot,
)
from codex_mcp.warmup_probe import (
    _codex_exec_argv as _probe_exec_argv,
    _format_oneshot_rate_limits,
    _isolated_codex_env,
    _kill_process_tree,
    _resolve_default_codex_exe,
    probe_account_rate_limits_oneshot,
    run_minimal_codex_warmup,
)
from codex_mcp.warmup_relay import (
    RELAY_FAILURE_COOLDOWN_SEC,
    _QUOTA_CACHE_FRESH_SEC,
    execute_relay_warmup_check,
    prune_relay_runs,
)


WARMUP_STATE_FILENAME = "codex-mcp-warmup-state.json"
WARMUP_LAUNCHER_FILENAME = "codex-mcp-warmup-launch.pyw"
OS_TASK_PREFIX = "AGYCodexHub-DailyWarmup-"
OS_POST_RESET_TASK_NAME = "AGYCodexHub-DailyWarmupPostReset"
_TERMINAL_SLOT_STATUSES = frozenset({"ok", "rate_limited", "deferred", "skipped"})
_WARMUP_LOCK = threading.Lock()
_locked_file = partial(locked_file, thread_lock=_WARMUP_LOCK)
_discover_existing_windows_tasks = partial(discover_existing_windows_tasks, OS_TASK_PREFIX)


def detect_active_5h_reset_codex(
    snapshot: dict[str, Any] | None,
    *,
    now_ts: float,
    recent_ok_ran_at: int | None = None,
) -> int | None:
    """Return active 5h reset Unix timestamp iff the account's 5h window is genuinely ticking."""
    return detect_active_5h_window(snapshot, now_ts=now_ts, recent_ok_ran_at=recent_ok_ran_at)


def default_daily_warmup_config() -> dict[str, Any]:
    return {
        "enabled": False,
        "times": [DEFAULT_WARMUP_TIME],
        "account_scope": "all",
        "account_ids": [],
        "relay_enabled": True,
        "relay_threshold_percent": 50,
    }


def normalize_daily_warmup_config(raw: Any, *, strict: bool = False) -> dict[str, Any]:
    """Validate and normalize `daily_warmup` preferences (supports multi-slot `times`)."""
    base = default_daily_warmup_config()
    if raw is None:
        return base
    if not isinstance(raw, dict):
        if strict:
            raise ValueError("daily_warmup must be an object.")
        return base

    enabled = raw.get("enabled")
    if enabled is None:
        enabled_bool = False
    elif type(enabled) is bool:
        enabled_bool = enabled
    elif strict:
        raise ValueError("daily_warmup.enabled must be a boolean.")
    else:
        enabled_bool = bool(enabled)

    times = normalize_warmup_times_list(
        raw.get("times"), fallback_single_time=raw.get("time"), strict=strict, enabled_bool=enabled_bool,
    )
    scope = raw.get("account_scope", "all")
    if scope not in ("all", "selected", "active_only"):
        if strict:
            raise ValueError("daily_warmup.account_scope must be 'all', 'selected' or 'active_only'.")
        scope = "all"

    relay_enabled = raw.get("relay_enabled", base["relay_enabled"])
    if type(relay_enabled) is not bool:
        if strict:
            raise ValueError("daily_warmup.relay_enabled must be a boolean.")
        relay_enabled = base["relay_enabled"]
    threshold = raw.get("relay_threshold_percent", base["relay_threshold_percent"])
    if type(threshold) is not int or not 15 <= threshold <= 85:
        if strict:
            raise ValueError("daily_warmup.relay_threshold_percent must be an integer from 15 to 85.")
        threshold = max(15, min(85, threshold)) if type(threshold) is int else base["relay_threshold_percent"]

    raw_ids = raw.get("account_ids", [])
    if raw_ids is None:
        raw_ids = []
    if not isinstance(raw_ids, list):
        if strict:
            raise ValueError("daily_warmup.account_ids must be an array of strings.")
        raw_ids = []
    account_ids: list[str] = []
    for item in raw_ids[:32]:
        val = str(item or "").strip()
        if val and val not in account_ids:
            account_ids.append(val)

    return {
        "enabled": enabled_bool,
        "times": times,
        "account_scope": scope,
        "account_ids": account_ids,
        "relay_enabled": relay_enabled,
        "relay_threshold_percent": threshold,
    }


def resolve_warmup_target_accounts(
    config: dict[str, Any],
    configured_accounts: list[dict[str, Any]] | None,
    *,
    explicit_account_ids: list[str] | None = None,
    active_account_id: str | None = None,
) -> list[dict[str, Any]]:
    """Return normalized accounts targeted by the warmup configuration."""
    normalized = AccountPoolStore.normalize_accounts(configured_accounts)
    if explicit_account_ids is not None:
        wanted = {str(aid).strip() for aid in explicit_account_ids if str(aid).strip()}
        return [acc for acc in normalized if acc["id"] in wanted]
    if config.get("account_scope") == "active_only":
        return [acc for acc in normalized if acc["id"] == active_account_id and acc["enabled"]]
    if config.get("account_scope") == "selected":
        wanted = set(config.get("account_ids") or ())
        return [acc for acc in normalized if acc["id"] in wanted and acc.get("enabled", True)]
    return [acc for acc in normalized if acc.get("enabled", True)]


def os_task_name_for_slot(slot: str) -> str:
    return task_name_for_slot(OS_TASK_PREFIX, slot)


def _write_launcher_script(state_dir: Path, repo_root: Path) -> Path:
    """Write a short `.pyw` launcher so Windows `schtasks /TR` stays well under 261 chars."""
    from .fs_utils import atomic_write_text

    launcher = state_dir / WARMUP_LAUNCHER_FILENAME
    content = (
        "import sys\n"
        f"sys.path.insert(0, {str(repo_root)!r})\n"
        "from codex_mcp.warmup import main\n"
        f"raise SystemExit(main(['--run', '--state-dir', {str(state_dir)!r}, *sys.argv[1:]]))\n"
    )
    atomic_write_text(launcher, content)
    return launcher


def sync_os_schedule(
    config: dict[str, Any],
    *,
    state_dir: Path,
    repo_root: Path,
    tracked_tasks: list[str] | None = None,
    runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """Create, update, or delete OS scheduled tasks to match `config`.

    On Windows, uses user-level `schtasks` (no admin needed). On non-Windows platforms,
    returns `mode='in_process_only'` cleanly so the MCP daemon handles execution.
    """
    norm = normalize_daily_warmup_config(config)
    return sync_daily_os_schedule(
        task_prefix=OS_TASK_PREFIX, launcher_writer=_write_launcher_script,
        state_dir=state_dir, repo_root=repo_root, enabled=norm["enabled"], times=norm["times"],
        fallback_mode="in_process_only", tracked_tasks=tracked_tasks, runner=runner,
    )


def _codex_exec_argv(codex_exe: str, args: list[str]) -> list[str]:
    return _probe_exec_argv(codex_exe, args, resolver=_resolve_default_codex_exe)


class DailyWarmupManager:
    """Thread-safe + cross-process daily warmup coordinator & state store."""

    def __init__(
        self,
        *,
        state_dir: Path,
        repo_root: Path | None = None,
        codex_exe_provider: Callable[[], str] | None = None,
        prefs_provider: Callable[[], dict[str, Any]] | None = None,
        account_pool: AccountPoolStore | None = None,
        active_quota_refresher: Callable[[], dict[str, Any] | None] | None = None,
        account_quota_refresher: Callable[[str], dict[str, Any] | None] | None = None,
        warmup_executor: Callable[..., dict[str, Any]] | None = None,
        quota_prober: Callable[..., dict[str, Any] | None] | None = None,
        quota_observer: Callable[[dict[str, Any], dict[str, Any]], None] | None = None,
        on_prefer_active_account: Callable[[str | None], Any] | None = None,
        os_sync_runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        self._state_dir = state_dir
        self._state_path = state_dir / WARMUP_STATE_FILENAME
        self._repo_root = repo_root or Path(__file__).resolve().parents[1]
        self._codex_exe_provider = codex_exe_provider or _resolve_default_codex_exe
        self._prefs_provider = prefs_provider
        self._account_pool = account_pool
        self._active_quota_refresher = active_quota_refresher
        self._account_quota_refresher = account_quota_refresher
        self._warmup_executor = warmup_executor or run_minimal_codex_warmup
        self._quota_prober = quota_prober or probe_account_rate_limits_oneshot
        self._quota_observer = quota_observer
        self._on_prefer_active_account = on_prefer_active_account
        self._recent_ok_cache_lock = threading.Lock()
        self._recent_ok_cache_sig: tuple[int, int] | None = None
        self._recent_ok_cache_state: dict[str, Any] | None = None
        self._relay_inflight_lock = threading.Lock()
        self._relay_inflight_keys: set[tuple[str, int]] = set()
        self._os_sync_runner = os_sync_runner
        self._now_provider = now_provider or (lambda: datetime.now().astimezone())
        self._running = False
        self._run_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None

    @staticmethod
    def _empty_state() -> dict[str, Any]:
        return {
            "schema_version": 1,
            "os_tasks": [],
            "os_post_reset_task": None,
            "os_sync": {
                "ok": True,
                "mode": "windows_schtasks" if os.name == "nt" else "in_process_only",
                "synced_at": None,
                "tasks": [],
                "error": None,
            },
            "runs": {},
            "deferred_runs": {},
            "relay_runs": {},
            "last_relay": None,
            "reconciled_resets": {},
            "last_by_account": {},
            "last_batch": None,
        }

    def _load_state_unlocked(self) -> dict[str, Any]:
        state = self._empty_state()
        try:
            raw = json.loads(self._state_path.read_text(encoding="utf-8-sig"))
        except (FileNotFoundError, OSError, ValueError):
            return state
        if not isinstance(raw, dict):
            return state
        for key in state:
            if key in raw and (state[key] is None or isinstance(raw[key], type(state[key]))):
                state[key] = raw[key]
        return state

    def _save_state_unlocked(self, state: dict[str, Any]) -> None:
        atomic_write_json(self._state_path, state)

    _prune_old_runs = staticmethod(prune_old_runs)
    _prune_relay_runs = staticmethod(prune_relay_runs)
    _compute_next_slot = staticmethod(compute_next_slot_hhmm)

    def _current_prefs(self) -> dict[str, Any]:
        if self._prefs_provider is not None:
            return self._prefs_provider()
        prefs_path = self._state_dir / "codex-mcp-dev-prefs.json"
        if prefs_path.is_file():
            return read_prefs(prefs_path)
        return dict(DEFAULT_PREFS)

    def _get_account_pool(self) -> AccountPoolStore:
        if self._account_pool is not None:
            return self._account_pool
        return AccountPoolStore(self._state_dir / "codex-mcp-account-pool.json")

    def _sync_post_reset_os_task_from_state(self, state: dict[str, Any], *, now_dt: datetime) -> bool:
        deferred = state.get("deferred_runs") if isinstance(state.get("deferred_runs"), dict) else {}
        earliest: int | None = None
        for entry in deferred.values():
            if not isinstance(entry, dict) or entry.get("status") == "in_progress":
                continue
            run_at = entry.get("run_at")
            if _is_finite_num(run_at):
                cand = int(run_at)
                if earliest is None or cand < earliest:
                    earliest = cand
        prev_task = state.get("os_post_reset_task")
        if earliest is None and not prev_task:
            return False
        res = sync_os_post_reset_task(
            earliest,
            task_name=OS_POST_RESET_TASK_NAME,
            state_dir=self._state_dir,
            repo_root=self._repo_root,
            launcher_writer=_write_launcher_script,
            runner=self._os_sync_runner,
            tzinfo=now_dt.tzinfo,
        )
        new_task = res.get("task") if res.get("ok") else (OS_POST_RESET_TASK_NAME if earliest is not None else None)
        if new_task != prev_task:
            state["os_post_reset_task"] = new_task
            return True
        return False

    def _prune_deferred_unlocked(
        self,
        state: dict[str, Any],
        *,
        config: dict[str, Any],
        target_ids: set[str],
        now_dt: datetime,
    ) -> bool:
        deferred = state.get("deferred_runs")
        if not isinstance(deferred, dict):
            state["deferred_runs"] = {}
            return False
        changed = False
        now_ts = int(now_dt.timestamp())
        _, next_slot_ts = compute_next_slot_timestamp(config.get("times") or [], now_dt)
        valid_slots = set(config.get("times") or [])
        for aid in list(deferred.keys()):
            entry = deferred.get(aid)
            if not isinstance(entry, dict):
                deferred.pop(aid, None)
                changed = True
                continue
            if not config.get("enabled") or aid not in target_ids:
                deferred.pop(aid, None)
                changed = True
                continue
            source_slot = str(entry.get("source_slot") or "")
            if source_slot != "reset" and source_slot not in valid_slots:
                deferred.pop(aid, None)
                changed = True
                continue
            stored_next = entry.get("next_slot_ts")
            effective_next = int(stored_next) if _is_finite_num(stored_next) else next_slot_ts
            run_at = entry.get("run_at")
            if not _is_finite_num(run_at):
                deferred.pop(aid, None)
                changed = True
                continue
            # Drop if the window until next regular slot has already passed or new schedule covers it.
            if effective_next is not None and now_ts >= effective_next - 60:
                deferred.pop(aid, None)
                changed = True
                continue
            if next_slot_ts is not None and int(run_at) >= next_slot_ts - NEXT_SLOT_COVER_MARGIN_SEC and now_ts < int(run_at):
                deferred.pop(aid, None)
                changed = True
                continue
        return changed

    def sync_schedule(self, config: dict[str, Any]) -> dict[str, Any]:
        """Synchronize OS scheduled tasks with `config` and persist sync status."""
        norm = normalize_daily_warmup_config(config)
        now_dt = self._now_provider()
        accounts_cfg = self._current_prefs().get("codex_accounts")
        active_id = self._get_account_pool().get_active_account(accounts_cfg, persist=False)["id"]
        targets = resolve_warmup_target_accounts(norm, accounts_cfg, active_account_id=active_id)
        target_ids = {a["id"] for a in targets}
        with _locked_file(self._state_path):
            state = self._load_state_unlocked()
            os_sync = sync_os_schedule(
                norm,
                state_dir=self._state_dir,
                repo_root=self._repo_root,
                tracked_tasks=state.get("os_tasks"),
                runner=self._os_sync_runner,
            )
            state["os_sync"] = os_sync
            state["os_tasks"] = list(os_sync.get("tasks") or [])
            self._prune_deferred_unlocked(state, config=norm, target_ids=target_ids, now_dt=now_dt)
            self._sync_post_reset_os_task_from_state(state, now_dt=now_dt)
            self._save_state_unlocked(state)
        self._wake_event.set()
        return os_sync

    def get_status(
        self,
        *,
        config: dict[str, Any] | None = None,
        configured_accounts: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        prefs = self._current_prefs() if (config is None or configured_accounts is None) else {}
        norm = normalize_daily_warmup_config(config if config is not None else prefs.get("daily_warmup"))
        accounts_cfg = configured_accounts if configured_accounts is not None else prefs.get("codex_accounts")
        active_id = self._get_account_pool().get_active_account(accounts_cfg, persist=False)["id"]
        targets = resolve_warmup_target_accounts(norm, accounts_cfg, active_account_id=active_id)
        target_ids = [a["id"] for a in targets]
        target_id_set = set(target_ids)
        now_dt = self._now_provider()
        now_ts = int(now_dt.timestamp())
        today_str = now_dt.strftime("%Y-%m-%d")

        with _locked_file(self._state_path):
            state = self._load_state_unlocked()

        runs = state.get("runs") or {}
        last_by_account = state.get("last_by_account") or {}
        today_by_account: dict[str, list[dict[str, Any]]] = {}
        for key, entry in runs.items():
            parts = str(key).split("|")
            if len(parts) == 3 and isinstance(entry, dict):
                entry_date = str(entry.get("date") or parts[0])
                if entry_date == today_str:
                    today_by_account.setdefault(parts[2], []).append(entry)
        for aid in today_by_account:
            today_by_account[aid].sort(key=lambda r: (str(r.get("slot") or ""), int(r.get("ran_at") or 0)))

        deferred_by_account: dict[str, dict[str, Any]] = {}
        raw_deferred = state.get("deferred_runs") if isinstance(state.get("deferred_runs"), dict) else {}
        if norm["enabled"]:
            for aid, entry in raw_deferred.items():
                if aid not in target_id_set or not isinstance(entry, dict):
                    continue
                next_ts = entry.get("next_slot_ts")
                if _is_finite_num(next_ts) and now_ts >= int(next_ts) - 60:
                    continue
                run_at = entry.get("run_at")
                if not _is_finite_num(run_at):
                    continue
                deferred_by_account[aid] = {
                    "account_id": aid,
                    "date": str(entry.get("date") or today_str),
                    "source_slot": str(entry.get("source_slot") or ""),
                    "resets_at": int(entry["resets_at"]) if _is_finite_num(entry.get("resets_at")) else None,
                    "run_at": int(run_at),
                    "target_hhmm": str(entry.get("target_hhmm") or ""),
                    "status": str(entry.get("status") or "pending"),
                }

        next_slot = self._compute_next_slot(norm, now_dt)
        normalized_accounts = AccountPoolStore.normalize_accounts(accounts_cfg)
        try:
            external_schedules = detect_codex_external_schedules(normalized_accounts)
        except Exception:
            external_schedules = None
        return {
            "config": norm,
            "target_account_ids": target_ids if norm["enabled"] else [],
            "running": self._running,
            "today": today_str,
            "next_slot": next_slot,
            "os_sync": state.get("os_sync"),
            "last_by_account": last_by_account,
            "today_by_account": today_by_account,
            "deferred_by_account": deferred_by_account,
            "last_batch": state.get("last_batch"),
            "last_relay": state.get("last_relay"),
            "external_schedules": external_schedules,
        }

    @staticmethod
    def _recent_ok_ran_at(state: dict[str, Any], account_id: str, now_ts: int) -> int | None:
        best: int | None = None
        last_entry = (state.get("last_by_account") or {}).get(account_id)
        if isinstance(last_entry, dict) and last_entry.get("status") == "ok":
            ran_at = last_entry.get("ran_at")
            if _is_finite_num(ran_at) and 0 <= (now_ts - int(ran_at)) <= FIVE_HOUR_SEC + 300:
                best = int(ran_at)
        for relay in (state.get("relay_runs") or {}).values():
            if not isinstance(relay, dict) or relay.get("target_account_id") != account_id or relay.get("status") != "ok":
                continue
            ran_at = relay.get("ran_at")
            if _is_finite_num(ran_at) and 0 <= (now_ts - int(ran_at)) <= FIVE_HOUR_SEC + 300:
                cand = int(ran_at)
                if best is None or cand > best:
                    best = cand
        return best

    def get_recent_ok_ran_at(self, account_id: str, now_ts: int | None = None) -> int | None:
        """Read-only mtime-cached lookup of the latest successful warmup timestamp within 5h."""
        ts = int(self._now_provider().timestamp()) if now_ts is None else int(now_ts)
        try:
            st = self._state_path.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            return None
        with self._recent_ok_cache_lock:
            if sig == self._recent_ok_cache_sig and self._recent_ok_cache_state is not None:
                return self._recent_ok_ran_at(self._recent_ok_cache_state, account_id, ts)
        with _locked_file(self._state_path):
            state = self._load_state_unlocked()
            try:
                st2 = self._state_path.stat()
                sig = (st2.st_mtime_ns, st2.st_size)
            except OSError:
                sig = None
        with self._recent_ok_cache_lock:
            self._recent_ok_cache_sig = sig
            self._recent_ok_cache_state = state
        return self._recent_ok_ran_at(state, account_id, ts)

    def _find_other_active_5h_account(
        self,
        *,
        pool: AccountPoolStore,
        accounts_cfg: list[dict[str, Any]] | None,
        exclude_account_id: str,
        now_ts: int,
        state_snapshot: dict[str, Any],
        min_remaining_sec: int = SINGLE_WINDOW_MIN_REMAINING_SEC,
    ) -> tuple[dict[str, Any], int] | None:
        """In `active_only` stagger mode, find another healthy auto-switch standby already running a 5h window."""
        normalized = AccountPoolStore.normalize_accounts(accounts_cfg)
        best: tuple[int, dict[str, Any]] | None = None
        for other in normalized:
            oid = other["id"]
            if oid == exclude_account_id:
                continue
            if not other.get("enabled", True) or not other.get("auto_switch_enabled", True):
                continue
            if not _has_auth_file(str(other.get("codex_home") or "")):
                continue
            rt = pool.get_runtime(oid)
            if not isinstance(rt, dict) or not rt or rt.get("paused"):
                continue
            sec_rem = rt.get("secondary_remaining_percent")
            if _is_finite_num(sec_rem) and float(sec_rem) < WARMED_SWITCH_MIN_WEEKLY_PCT:
                continue
            pri_rem = rt.get("primary_remaining_percent")
            if _is_finite_num(pri_rem) and float(pri_rem) < WARMED_SWITCH_MIN_PRIMARY_PCT:
                continue
            recent_ok = self._recent_ok_ran_at(state_snapshot, oid, now_ts)
            resets_at = detect_active_5h_window(rt, now_ts=now_ts, recent_ok_ran_at=recent_ok)
            if resets_at is None or (resets_at - now_ts) < min_remaining_sec:
                continue
            if best is None or resets_at < best[0]:
                best = (resets_at, other)
        if best is None:
            return None
        return best[1], best[0]

    def _observe_probed_quota(self, account: dict[str, Any], probed: dict[str, Any]) -> None:
        # Live refreshers already report their observations; only one-shot probes come here.
        with suppress(Exception):
            if self._quota_observer is not None:
                self._quota_observer(account, probed)
                return
            TiboResetMonitor(self._state_dir / "codex-mcp-tibo-cache.json").observe_quota(
                account_id=account["id"], account_label=account.get("label"),
                account_fingerprint=compute_quota_account_fingerprint(account.get("codex_home")),
                secondary=probed.get("secondary"), reset_credits_available=probed.get("reset_credits_available"),
                observed_at=probed.get("fetched_at"),
            )

    def _inspect_account_5h_snapshot(
        self,
        *,
        pool: AccountPoolStore,
        accounts_cfg: list[dict[str, Any]] | None,
        account_id: str,
        codex_exe: str,
        codex_home: str,
        is_active: bool,
        now_ts: int,
        force_fresh: bool = False,
    ) -> dict[str, Any] | None:
        """Read cached or freshly probed 5h rate-limit metadata for one Codex account."""
        cached: dict[str, Any] | None = None
        rt = pool.get_runtime(account_id)
        if isinstance(rt, dict) and rt:
            resets_raw = rt.get("resets_at")
            checked_raw = rt.get("last_checked_at")
            cached = {
                "resets_at": int(resets_raw) if _is_finite_num(resets_raw) else None,
                "primary_reset_trusted": rt.get("primary_reset_trusted", True),
                "primary_remaining_percent": rt.get("primary_remaining_percent"),
                "primary_used_percent": rt.get("primary_used_percent"),
                "secondary_remaining_percent": rt.get("secondary_remaining_percent"),
                "observed_at": int(checked_raw) if _is_finite_num(checked_raw) else None,
                "window_minutes": 300,
            }

        cached_valid_fresh = bool(
            cached
            and cached.get("primary_reset_trusted") is not False
            and _is_finite_num(cached.get("resets_at"))
            and now_ts < cached["resets_at"] <= now_ts + FIVE_HOUR_SEC + 300
            and (_is_finite_num(cached["primary_remaining_percent"]) or _is_finite_num(cached["primary_used_percent"]))
            and _is_finite_num(cached.get("observed_at"))
            and 0 <= now_ts - cached["observed_at"] <= _QUOTA_CACHE_FRESH_SEC
        )
        if not force_fresh and cached_valid_fresh:
            return cached

        # Probe fresh quota when forced, missing, stale, untrusted, or already past reset.
        live: dict[str, Any] | None = None
        try:
            if self._account_quota_refresher is not None:
                cand = self._account_quota_refresher(account_id)
                if isinstance(cand, dict) and cand.get("available") and cand.get("account_id") in (None, account_id):
                    live = cand
            elif is_active and self._active_quota_refresher is not None:
                cand = self._active_quota_refresher()
                if isinstance(cand, dict) and cand.get("available") and cand.get("account_id") in (None, account_id):
                    live = cand
            if live is None and _has_auth_file(codex_home):
                cand = self._quota_prober(codex_exe=codex_exe, codex_home=codex_home)
                if isinstance(cand, dict) and cand.get("available"):
                    live = cand
                    account = next((a for a in accounts_cfg or [] if a.get("id") == account_id), None)
                    self._observe_probed_quota(account or {"id": account_id, "codex_home": codex_home}, cand)
        except Exception:
            live = None

        if isinstance(live, dict) and live.get("available"):
            pri = live.get("primary") if isinstance(live.get("primary"), dict) else {}
            resets_raw = pri.get("resets_at")
            parsed_reset = _parse_reset_ts(resets_raw) if resets_raw is not None else None
            reset_unparseable = resets_raw is not None and parsed_reset is None
            fetched_raw = live.get("fetched_at")
            minutes = pri.get("window_minutes")
            return {
                "resets_at": int(parsed_reset) if parsed_reset is not None else None,
                "primary_reset_trusted": parsed_reset is not None and (
                    not _is_finite_num(minutes) or minutes <= 0 or abs(minutes - 300) <= 15
                ),
                "primary_remaining_percent": pri.get("remaining_percent"),
                "primary_used_percent": pri.get("used_percent"),
                "secondary_remaining_percent": (live.get("secondary") or {}).get("remaining_percent"),
                "observed_at": int(fetched_raw) if _is_finite_num(fetched_raw) else now_ts,
                "window_minutes": minutes,
                "probe_live": True,
                "primary_present": isinstance(live.get("primary"), dict),
                "reset_unparseable": reset_unparseable,
            }
        if cached is not None:
            cached["probe_failed"] = True
        return cached

    def maybe_trigger_relay_warmup(
        self, *, active_account_id: str, active_5h_resets_at: int,
        active_5h_remaining_percent: float, min_remaining_percent: float = 5.0,
    ) -> bool:
        """Keep pool selection, file locking and probes off the live quota read path."""
        key = (active_account_id, relay_window_bucket(active_5h_resets_at))
        with self._relay_inflight_lock:
            if key in self._relay_inflight_keys or self._stop_event.is_set():
                return False
            self._relay_inflight_keys.add(key)

        def worker() -> None:
            try:
                self.run_relay_warmup_check(
                    active_account_id=active_account_id, active_5h_resets_at=active_5h_resets_at,
                    active_5h_remaining_percent=active_5h_remaining_percent, min_remaining_percent=min_remaining_percent,
                )
            finally:
                with self._relay_inflight_lock:
                    self._relay_inflight_keys.discard(key)

        try:
            threading.Thread(target=worker, name="codex-relay-warmup", daemon=True).start()
        except RuntimeError:
            with self._relay_inflight_lock:
                self._relay_inflight_keys.discard(key)
            return False
        return True

    def run_relay_warmup_check(
        self, *, active_account_id: str, active_5h_resets_at: int,
        active_5h_remaining_percent: float, min_remaining_percent: float = 5.0,
    ) -> dict[str, Any]:
        """Pre-warm the first eligible standby at most once per active 5h window."""
        return execute_relay_warmup_check(
            self, lock_file=_locked_file, normalize_config=normalize_daily_warmup_config,
            detect_active_reset=detect_active_5h_reset_codex,
            active_account_id=active_account_id, active_5h_resets_at=active_5h_resets_at,
            active_5h_remaining_percent=active_5h_remaining_percent, min_remaining_percent=min_remaining_percent,
        )

    def run_warmup(
        self,
        *,
        slot: str | None = None,
        manual: bool = False,
        account_ids: list[str] | None = None,
        config_override: dict[str, Any] | None = None,
        configured_accounts: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Run minimal-token warmup across targeted accounts, deferring to post-reset when 5h window is active."""
        with self._run_lock:
            self._running = True
            try:
                prefs = self._current_prefs() if (config_override is None or configured_accounts is None) else {}
                norm = normalize_daily_warmup_config(
                    config_override if config_override is not None else prefs.get("daily_warmup")
                )
                if not manual and not norm["enabled"]:
                    return {"ok": True, "skipped": True, "reason": "disabled", "results": []}

                now_dt = self._now_provider()
                now_ts = int(now_dt.timestamp())
                today_str = now_dt.strftime("%Y-%m-%d")
                eff_slot = normalize_warmup_time(slot) if slot else (now_dt.strftime("%H:%M") if manual else (norm["times"][0] if norm["times"] else DEFAULT_WARMUP_TIME))
                if not eff_slot:
                    eff_slot = now_dt.strftime("%H:%M")

                accounts_cfg = configured_accounts if configured_accounts is not None else prefs.get("codex_accounts")
                pool = self._get_account_pool()
                active_acc = pool.get_active_account(accounts_cfg, persist=False)
                targets = resolve_warmup_target_accounts(
                    norm, accounts_cfg, explicit_account_ids=account_ids, active_account_id=active_acc["id"],
                )
                codex_exe = self._codex_exe_provider()
                _, next_slot_ts = compute_next_slot_timestamp(norm["times"], now_dt)

                results: list[dict[str, Any]] = []
                deferred_changed = False
                for acc in targets:
                    aid = acc["id"]
                    run_key = f"{today_str}|{eff_slot}|{aid}"
                    recent_ok_ran_at: int | None = None
                    if not manual:
                        with _locked_file(self._state_path):
                            state = self._load_state_unlocked()
                            recent_ok_ran_at = self._recent_ok_ran_at(state, aid, now_ts)
                            existing = (state.get("runs") or {}).get(run_key)
                            if isinstance(existing, dict):
                                st = existing.get("status")
                                in_prog_fresh = (
                                    st == "in_progress"
                                    and _is_finite_num(existing.get("ran_at"))
                                    and (now_ts - int(existing["ran_at"])) < STALE_CLAIM_SEC
                                )
                                if st in _TERMINAL_SLOT_STATUSES or in_prog_fresh:
                                    results.append({
                                        "account_id": aid,
                                        "label": acc.get("label") or aid,
                                        "slot": eff_slot,
                                        "status": "already_ran",
                                        "ran_at": existing.get("ran_at"),
                                        "error": None,
                                    })
                                    continue
                            relay_busy = any(
                                isinstance(r, dict)
                                and r.get("target_account_id") == aid
                                and r.get("status") == "in_progress"
                                and _is_finite_num(r.get("updated_at") or r.get("ran_at"))
                                and (now_ts - int(r.get("updated_at") or r.get("ran_at"))) < STALE_CLAIM_SEC
                                for r in (state.get("relay_runs") or {}).values()
                            )
                            if relay_busy:
                                results.append({
                                    "account_id": aid,
                                    "label": acc.get("label") or aid,
                                    "slot": eff_slot,
                                    "status": "skipped",
                                    "reason": "relay_in_progress",
                                    "ran_at": now_ts,
                                    "error": None,
                                })
                                continue
                            # Reserve slot immediately under cross-process lock to prevent parallel double-fire.
                            state["runs"][run_key] = {
                                "account_id": aid,
                                "slot": eff_slot,
                                "date": today_str,
                                "status": "in_progress",
                                "ran_at": now_ts,
                                "manual": False,
                            }
                            self._save_state_unlocked(state)

                    codex_home = str(acc.get("codex_home") or "")
                    if not _has_auth_file(codex_home):
                        entry = {
                            "account_id": aid,
                            "label": acc.get("label") or aid,
                            "slot": eff_slot,
                            "date": today_str,
                            "status": "skipped",
                            "model": None,
                            "duration_ms": 0,
                            "ran_at": now_ts,
                            "manual": manual,
                            "error": "auth.json missing",
                        }
                        results.append(entry)
                        self._record_account_result(run_key, aid, entry, today_str, record_slot=not manual)
                        continue

                    if not manual:
                        snap = self._inspect_account_5h_snapshot(
                            pool=pool,
                            accounts_cfg=accounts_cfg,
                            account_id=aid,
                            codex_exe=codex_exe,
                            codex_home=codex_home,
                            is_active=(aid == active_acc.get("id")),
                            now_ts=now_ts,
                            force_fresh=False,
                        )
                        active_resets_at = detect_active_5h_reset_codex(
                            snap, now_ts=now_ts, recent_ok_ran_at=recent_ok_ran_at,
                        )
                        if active_resets_at is not None:
                            run_at = active_resets_at + POST_RESET_BUFFER_SEC
                            target_dt = datetime.fromtimestamp(run_at, tz=now_dt.tzinfo) if now_dt.tzinfo is not None else datetime.fromtimestamp(run_at).astimezone()
                            target_hhmm = target_dt.strftime("%H:%M")
                            if next_slot_ts is not None and run_at >= next_slot_ts - NEXT_SLOT_COVER_MARGIN_SEC:
                                entry = {
                                    "account_id": aid,
                                    "label": acc.get("label") or aid,
                                    "slot": eff_slot,
                                    "date": today_str,
                                    "status": "skipped",
                                    "reason": "active_5h_window_covered_by_next_slot",
                                    "resets_at": active_resets_at,
                                    "model": None,
                                    "duration_ms": 0,
                                    "ran_at": now_ts,
                                    "manual": False,
                                    "error": None,
                                }
                                results.append(entry)
                                self._record_account_result(run_key, aid, entry, today_str, record_slot=True)
                                continue

                            entry = {
                                "account_id": aid,
                                "label": acc.get("label") or aid,
                                "slot": eff_slot,
                                "date": today_str,
                                "status": "deferred",
                                "reason": "active_5h_window",
                                "resets_at": active_resets_at,
                                "deferred_until": run_at,
                                "target_hhmm": target_hhmm,
                                "model": None,
                                "duration_ms": 0,
                                "ran_at": now_ts,
                                "manual": False,
                                "error": None,
                            }
                            pending_record = {
                                "account_id": aid,
                                "date": today_str,
                                "source_slot": eff_slot,
                                "resets_at": active_resets_at,
                                "run_at": run_at,
                                "target_hhmm": target_hhmm,
                                "next_slot_ts": next_slot_ts,
                                "created_at": now_ts,
                                "status": "pending",
                                "retries": 0,
                            }
                            with _locked_file(self._state_path):
                                state = self._load_state_unlocked()
                                state["runs"][run_key] = entry
                                state["deferred_runs"][aid] = pending_record
                                state["runs"] = self._prune_old_runs(state.get("runs") or {}, today_str)
                                self._save_state_unlocked(state)
                            deferred_changed = True
                            results.append(entry)
                            continue

                        if norm["account_scope"] == "active_only":
                            with _locked_file(self._state_path):
                                pool_state_snap = self._load_state_unlocked()
                            other_active = self._find_other_active_5h_account(
                                pool=pool,
                                accounts_cfg=accounts_cfg,
                                exclude_account_id=aid,
                                now_ts=now_ts,
                                state_snapshot=pool_state_snap,
                            )
                            if other_active is not None:
                                other_acc, other_resets_at = other_active
                                if self._on_prefer_active_account is not None:
                                    with suppress(Exception):
                                        self._on_prefer_active_account(other_acc["id"])
                                eff_active_id = pool.get_active_account(accounts_cfg, persist=False)["id"]
                                run_at = other_resets_at + POST_RESET_BUFFER_SEC
                                target_dt = datetime.fromtimestamp(run_at, tz=now_dt.tzinfo) if now_dt.tzinfo is not None else datetime.fromtimestamp(run_at).astimezone()
                                target_hhmm = target_dt.strftime("%H:%M")
                                if next_slot_ts is not None and run_at >= next_slot_ts - NEXT_SLOT_COVER_MARGIN_SEC:
                                    entry = {
                                        "account_id": aid,
                                        "label": acc.get("label") or aid,
                                        "slot": eff_slot,
                                        "date": today_str,
                                        "status": "skipped",
                                        "reason": "standby_active_5h_window",
                                        "covered_by_account_id": other_acc["id"],
                                        "resets_at": other_resets_at,
                                        "model": None,
                                        "duration_ms": 0,
                                        "ran_at": now_ts,
                                        "manual": False,
                                        "error": None,
                                    }
                                    results.append(entry)
                                    self._record_account_result(run_key, aid, entry, today_str, record_slot=True)
                                    continue

                                entry = {
                                    "account_id": aid,
                                    "label": acc.get("label") or aid,
                                    "slot": eff_slot,
                                    "date": today_str,
                                    "status": "deferred",
                                    "reason": "standby_active_5h_window",
                                    "covered_by_account_id": other_acc["id"],
                                    "resets_at": other_resets_at,
                                    "deferred_until": run_at,
                                    "target_hhmm": target_hhmm,
                                    "model": None,
                                    "duration_ms": 0,
                                    "ran_at": now_ts,
                                    "manual": False,
                                    "error": None,
                                }
                                pending_record = {
                                    "account_id": eff_active_id,
                                    "date": today_str,
                                    "source_slot": eff_slot,
                                    "resets_at": other_resets_at,
                                    "run_at": run_at,
                                    "target_hhmm": target_hhmm,
                                    "next_slot_ts": next_slot_ts,
                                    "created_at": now_ts,
                                    "status": "pending",
                                    "retries": 0,
                                }
                                with _locked_file(self._state_path):
                                    state = self._load_state_unlocked()
                                    state["runs"][run_key] = entry
                                    state["deferred_runs"][eff_active_id] = pending_record
                                    state["runs"] = self._prune_old_runs(state.get("runs") or {}, today_str)
                                    self._save_state_unlocked(state)
                                deferred_changed = True
                                results.append(entry)
                                continue

                    outcome = self._warmup_executor(codex_exe=codex_exe, codex_home=codex_home)
                    quota_refreshed = False
                    if outcome.get("status") in {"ok", "rate_limited"}:
                        quota_refreshed = self._refresh_account_quota_after_warmup(
                            pool=pool,
                            account_id=aid,
                            codex_exe=codex_exe,
                            codex_home=codex_home,
                            account_label=acc.get("label"),
                            is_active=(aid == active_acc.get("id")),
                        )
                    entry = {
                        "account_id": aid,
                        "label": acc.get("label") or aid,
                        "slot": eff_slot,
                        "date": today_str,
                        "status": str(outcome.get("status") or "error"),
                        "model": outcome.get("model"),
                        "duration_ms": int(outcome.get("duration_ms") or 0),
                        "quota_refreshed": quota_refreshed,
                        "ran_at": now_ts,
                        "manual": manual,
                        "error": outcome.get("error"),
                    }
                    results.append(entry)
                    self._record_account_result(run_key, aid, entry, today_str, record_slot=not manual)
                    if manual and entry["status"] == "ok":
                        with _locked_file(self._state_path):
                            state = self._load_state_unlocked()
                            if aid in (state.get("deferred_runs") or {}):
                                state["deferred_runs"].pop(aid, None)
                                self._save_state_unlocked(state)
                                deferred_changed = True

                succeeded = sum(1 for r in results if r["status"] == "ok")
                failed = sum(1 for r in results if r["status"] in {"error", "rate_limited"})
                batch = {
                    "ran_at": now_ts,
                    "date": today_str,
                    "slot": eff_slot,
                    "manual": manual,
                    "total": len(results),
                    "succeeded": succeeded,
                    "failed": failed,
                    "results": results,
                }
                with _locked_file(self._state_path):
                    state = self._load_state_unlocked()
                    state["last_batch"] = batch
                    state["runs"] = self._prune_old_runs(state.get("runs") or {}, today_str)
                    if deferred_changed:
                        self._sync_post_reset_os_task_from_state(state, now_dt=now_dt)
                    self._save_state_unlocked(state)
                if deferred_changed:
                    self._wake_event.set()
                return {"ok": failed == 0, "skipped": False, "batch": batch, "results": results}
            finally:
                self._running = False

    def run_due_post_reset(
        self,
        *,
        account_ids: list[str] | None = None,
        config_override: dict[str, Any] | None = None,
        configured_accounts: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Execute any due one-shot post-reset warmups once after their active 5h window resets."""
        with self._run_lock:
            prefs = self._current_prefs() if (config_override is None or configured_accounts is None) else {}
            norm = normalize_daily_warmup_config(
                config_override if config_override is not None else prefs.get("daily_warmup")
            )
            now_dt = self._now_provider()
            now_ts = int(now_dt.timestamp())
            exec_date = now_dt.strftime("%Y-%m-%d")
            exec_hhmm = now_dt.strftime("%H:%M")
            accounts_cfg = configured_accounts if configured_accounts is not None else prefs.get("codex_accounts")
            pool = self._get_account_pool()
            active_id = pool.get_active_account(accounts_cfg, persist=False)["id"]
            configured_target_ids = {
                a["id"] for a in resolve_warmup_target_accounts(norm, accounts_cfg, active_account_id=active_id)
            }
            targets = resolve_warmup_target_accounts(
                norm, accounts_cfg, explicit_account_ids=account_ids, active_account_id=active_id,
            )
            target_map = {a["id"]: a for a in targets}

            claimed: list[dict[str, Any]] = []
            state_changed = False
            with _locked_file(self._state_path):
                state = self._load_state_unlocked()
                if self._prune_deferred_unlocked(state, config=norm, target_ids=configured_target_ids, now_dt=now_dt):
                    state_changed = True
                if norm["enabled"]:
                    deferred = state.get("deferred_runs") or {}
                    for aid, entry in list(deferred.items()):
                        if aid not in target_map or not isinstance(entry, dict):
                            continue
                        run_at = entry.get("run_at")
                        if not _is_finite_num(run_at) or now_ts < int(run_at):
                            continue
                        if entry.get("status") == "in_progress":
                            claimed_at = entry.get("claimed_at")
                            if _is_finite_num(claimed_at) and (now_ts - int(claimed_at)) < STALE_CLAIM_SEC:
                                continue
                        entry["status"] = "in_progress"
                        entry["claimed_at"] = now_ts
                        claimed.append(dict(entry))
                        state_changed = True
                if state_changed:
                    if not claimed:
                        self._sync_post_reset_os_task_from_state(state, now_dt=now_dt)
                    self._save_state_unlocked(state)

            if not claimed:
                return {"ok": True, "skipped": True, "reason": "none_due", "results": []}

            self._running = True
            try:
                codex_exe = self._codex_exe_provider()
                results: list[dict[str, Any]] = []

                for item in claimed:
                    aid = str(item["account_id"])
                    acc = target_map.get(aid)
                    if acc is None:
                        continue
                    source_slot = str(item.get("source_slot") or "reset")
                    orig_resets_at = int(item["resets_at"]) if _is_finite_num(item.get("resets_at")) else 0
                    orig_created_at = item.get("created_at")
                    post_run_key = f"{item.get('date') or exec_date}|post_reset:{source_slot}|{aid}"
                    codex_home = str(acc.get("codex_home") or "")

                    def _matches_claim(cur: Any) -> bool:
                        return (
                            isinstance(cur, dict)
                            and cur.get("source_slot") == source_slot
                            and cur.get("resets_at") == item.get("resets_at")
                            and cur.get("created_at") == orig_created_at
                        )

                    if not _has_auth_file(codex_home):
                        entry = {
                            "account_id": aid,
                            "label": acc.get("label") or aid,
                            "slot": exec_hhmm,
                            "deferred_from": source_slot,
                            "date": exec_date,
                            "status": "skipped",
                            "reason": "auth_missing",
                            "ran_at": now_ts,
                            "manual": False,
                            "error": "auth.json missing",
                        }
                        with _locked_file(self._state_path):
                            state = self._load_state_unlocked()
                            if _matches_claim((state.get("deferred_runs") or {}).get(aid)):
                                state["deferred_runs"].pop(aid, None)
                            state["runs"][post_run_key] = entry
                            self._save_state_unlocked(state)
                        results.append(entry)
                        continue

                    # Force fresh verification after reset before firing.
                    snap = self._inspect_account_5h_snapshot(
                        pool=pool,
                        accounts_cfg=accounts_cfg,
                        account_id=aid,
                        codex_exe=codex_exe,
                        codex_home=codex_home,
                        is_active=(aid == active_id),
                        now_ts=now_ts,
                        force_fresh=True,
                    )
                    cur_active_reset = detect_active_5h_reset_codex(snap, now_ts=now_ts)
                    if cur_active_reset is not None:
                        if orig_resets_at > 0 and cur_active_reset > orig_resets_at + 300:
                            # A brand-new 5h window already started after reset (e.g. user chatted).
                            entry = {
                                "account_id": aid,
                                "label": acc.get("label") or aid,
                                "slot": exec_hhmm,
                                "deferred_from": source_slot,
                                "date": exec_date,
                                "status": "skipped",
                                "reason": "already_active_after_reset",
                                "resets_at": cur_active_reset,
                                "ran_at": now_ts,
                                "manual": False,
                                "error": None,
                            }
                            with _locked_file(self._state_path):
                                state = self._load_state_unlocked()
                                if _matches_claim((state.get("deferred_runs") or {}).get(aid)):
                                    state["deferred_runs"].pop(aid, None)
                                state["runs"][post_run_key] = entry
                                self._save_state_unlocked(state)
                            results.append(entry)
                            continue
                        retries = int(item.get("retries") or 0)
                        if retries < MAX_ROLLOVER_RETRIES:
                            bumped_run_at = max(now_ts + POST_RESET_BUFFER_SEC, cur_active_reset + POST_RESET_BUFFER_SEC)
                            bumped_dt = datetime.fromtimestamp(bumped_run_at, tz=now_dt.tzinfo) if now_dt.tzinfo is not None else datetime.fromtimestamp(bumped_run_at).astimezone()
                            with _locked_file(self._state_path):
                                state = self._load_state_unlocked()
                                cur_pending = (state.get("deferred_runs") or {}).get(aid)
                                if _matches_claim(cur_pending):
                                    cur_pending["run_at"] = bumped_run_at
                                    cur_pending["target_hhmm"] = bumped_dt.strftime("%H:%M")
                                    cur_pending["status"] = "pending"
                                    cur_pending["retries"] = retries + 1
                                    cur_pending.pop("claimed_at", None)
                                    self._save_state_unlocked(state)
                            results.append({
                                "account_id": aid,
                                "label": acc.get("label") or aid,
                                "slot": exec_hhmm,
                                "deferred_from": source_slot,
                                "status": "deferred",
                                "reason": "rollover_retry",
                                "deferred_until": bumped_run_at,
                                "ran_at": now_ts,
                                "error": None,
                            })
                            continue

                    if norm["account_scope"] == "active_only":
                        cur_active_id = pool.get_active_account(accounts_cfg, persist=False)["id"]
                        if aid != cur_active_id:
                            entry = {
                                "account_id": aid,
                                "label": acc.get("label") or aid,
                                "slot": exec_hhmm,
                                "deferred_from": source_slot,
                                "date": exec_date,
                                "status": "skipped",
                                "reason": "no_longer_active",
                                "ran_at": now_ts,
                                "manual": False,
                                "error": None,
                            }
                            with _locked_file(self._state_path):
                                state = self._load_state_unlocked()
                                if _matches_claim((state.get("deferred_runs") or {}).get(aid)):
                                    state["deferred_runs"].pop(aid, None)
                                state["runs"][post_run_key] = entry
                                self._save_state_unlocked(state)
                            results.append(entry)
                            continue
                        with _locked_file(self._state_path):
                            post_state_snap = self._load_state_unlocked()
                        other_active = self._find_other_active_5h_account(
                            pool=pool,
                            accounts_cfg=accounts_cfg,
                            exclude_account_id=aid,
                            now_ts=now_ts,
                            state_snapshot=post_state_snap,
                        )
                        if other_active is not None:
                            other_acc, other_resets_at = other_active
                            entry = {
                                "account_id": aid,
                                "label": acc.get("label") or aid,
                                "slot": exec_hhmm,
                                "deferred_from": source_slot,
                                "date": exec_date,
                                "status": "skipped",
                                "reason": "pool_already_has_active_5h_window",
                                "covered_by_account_id": other_acc["id"],
                                "resets_at": other_resets_at,
                                "ran_at": now_ts,
                                "manual": False,
                                "error": None,
                            }
                            with _locked_file(self._state_path):
                                state = self._load_state_unlocked()
                                if _matches_claim((state.get("deferred_runs") or {}).get(aid)):
                                    state["deferred_runs"].pop(aid, None)
                                state["runs"][post_run_key] = entry
                                self._save_state_unlocked(state)
                            results.append(entry)
                            continue

                    outcome = self._warmup_executor(codex_exe=codex_exe, codex_home=codex_home)
                    quota_refreshed = False
                    if outcome.get("status") in {"ok", "rate_limited"}:
                        quota_refreshed = self._refresh_account_quota_after_warmup(
                            pool=pool,
                            account_id=aid,
                            codex_exe=codex_exe,
                            codex_home=codex_home,
                            account_label=acc.get("label"),
                            is_active=(aid == active_id),
                        )
                    entry = {
                        "account_id": aid,
                        "label": acc.get("label") or aid,
                        "slot": exec_hhmm,
                        "deferred_from": source_slot,
                        "date": exec_date,
                        "status": str(outcome.get("status") or "error"),
                        "model": outcome.get("model"),
                        "duration_ms": int(outcome.get("duration_ms") or 0),
                        "quota_refreshed": quota_refreshed,
                        "ran_at": now_ts,
                        "manual": False,
                        "error": outcome.get("error"),
                    }
                    with _locked_file(self._state_path):
                        state = self._load_state_unlocked()
                        if _matches_claim((state.get("deferred_runs") or {}).get(aid)):
                            state["deferred_runs"].pop(aid, None)
                        state["runs"][post_run_key] = entry
                        state["last_by_account"][aid] = entry
                        state["runs"] = self._prune_old_runs(state.get("runs") or {}, exec_date)
                        self._save_state_unlocked(state)
                    results.append(entry)

                with _locked_file(self._state_path):
                    state = self._load_state_unlocked()
                    if self._sync_post_reset_os_task_from_state(state, now_dt=now_dt):
                        self._save_state_unlocked(state)
                failed = sum(1 for r in results if r["status"] in {"error", "rate_limited"})
                return {"ok": failed == 0, "skipped": False, "results": results}
            finally:
                self._running = False

    def reconcile_observed_reset(
        self,
        account_id: str,
        *,
        resets_at: int,
        primary_remaining: float | int | None = None,
        primary_used: float | int | None = None,
        observed_at: int | None = None,
        primary_reset_trusted: bool = True,
    ) -> bool:
        """Schedule ONE post-reset warmup if an off-cycle reset shifts 5h reset past the day's remaining slots."""
        prefs = self._current_prefs()
        norm = normalize_daily_warmup_config(prefs.get("daily_warmup"))
        if not norm["enabled"]:
            return False
        accounts_cfg = prefs.get("codex_accounts")
        active_id = self._get_account_pool().get_active_account(accounts_cfg, persist=False)["id"]
        targets = resolve_warmup_target_accounts(norm, accounts_cfg, active_account_id=active_id)
        if account_id not in {a["id"] for a in targets}:
            return False

        now_dt = self._now_provider()
        now_ts = int(now_dt.timestamp())
        today_str = now_dt.strftime("%Y-%m-%d")
        active_resets_at = detect_active_5h_reset_codex(
            {
                "resets_at": resets_at,
                "primary_reset_trusted": primary_reset_trusted,
                "primary_remaining_percent": primary_remaining,
                "primary_used_percent": primary_used,
                "observed_at": observed_at if observed_at is not None else now_ts,
                "window_minutes": 300,
            },
            now_ts=now_ts,
        )
        if active_resets_at is None:
            return False

        run_at = active_resets_at + POST_RESET_BUFFER_SEC
        _, next_slot_ts = compute_next_slot_timestamp(norm["times"], now_dt)
        if next_slot_ts is not None and run_at >= next_slot_ts - NEXT_SLOT_COVER_MARGIN_SEC:
            return False

        # Only reconcile when a regular scheduled warmup already ran today and reset shifted off-cycle
        # (>10 min away from expected ran_at + 5h), AND no remaining regular slot exists today before run_at.
        cur_hhmm = now_dt.strftime("%H:%M")
        has_later_slot_today = any(slot > cur_hhmm for slot in norm["times"])
        if has_later_slot_today:
            return False

        with _locked_file(self._state_path):
            state = self._load_state_unlocked()
            if norm["account_scope"] == "active_only":
                pool = self._get_account_pool()
                other_active = self._find_other_active_5h_account(
                    pool=pool,
                    accounts_cfg=accounts_cfg,
                    exclude_account_id=account_id,
                    now_ts=now_ts,
                    state_snapshot=state,
                )
                if other_active is not None and other_active[1] >= active_resets_at + SINGLE_WINDOW_MIN_REMAINING_SEC:
                    return False
            reconciled = state.get("reconciled_resets")
            if not isinstance(reconciled, dict):
                reconciled = {}
                state["reconciled_resets"] = reconciled
            if reconciled.get(account_id) == active_resets_at:
                return False

            # Require a regular (non-post-reset) ok warmup today whose 5h window disagrees with active_resets_at.
            regular_ok_ran_at: int | None = None
            for key, entry in (state.get("runs") or {}).items():
                parts = str(key).split("|")
                if len(parts) != 3 or parts[2] != account_id or not isinstance(entry, dict):
                    continue
                if str(entry.get("date") or parts[0]) != today_str:
                    continue
                if entry.get("status") != "ok" or entry.get("deferred_from"):
                    continue
                if _is_finite_num(entry.get("ran_at")):
                    cand_ran = int(entry["ran_at"])
                    if regular_ok_ran_at is None or cand_ran > regular_ok_ran_at:
                        regular_ok_ran_at = cand_ran
            if regular_ok_ran_at is None:
                return False
            if abs((active_resets_at - regular_ok_ran_at) - FIVE_HOUR_SEC) <= 600:
                return False

            existing_pending = (state.get("deferred_runs") or {}).get(account_id)
            if isinstance(existing_pending, dict) and existing_pending.get("resets_at") == active_resets_at:
                return False

            target_dt = datetime.fromtimestamp(run_at, tz=now_dt.tzinfo) if now_dt.tzinfo is not None else datetime.fromtimestamp(run_at).astimezone()
            state["deferred_runs"][account_id] = {
                "account_id": account_id,
                "date": today_str,
                "source_slot": "reset",
                "resets_at": active_resets_at,
                "run_at": run_at,
                "target_hhmm": target_dt.strftime("%H:%M"),
                "next_slot_ts": next_slot_ts,
                "created_at": now_ts,
                "status": "pending",
                "retries": 0,
            }
            reconciled[account_id] = active_resets_at
            self._sync_post_reset_os_task_from_state(state, now_dt=now_dt)
            self._save_state_unlocked(state)
        self._wake_event.set()
        return True

    def _record_account_result(
        self, run_key: str, account_id: str, entry: dict[str, Any], today_str: str, *, record_slot: bool,
    ) -> None:
        with _locked_file(self._state_path):
            state = self._load_state_unlocked()
            if record_slot:
                state["runs"][run_key] = entry
            elif entry.get("status") == "ok":
                # Keep manual run visible in today's summary under a distinct manual key.
                state["runs"][f"{today_str}|manual:{entry['slot']}|{account_id}"] = entry
            state["last_by_account"][account_id] = entry
            state["runs"] = self._prune_old_runs(state.get("runs") or {}, today_str)
            self._save_state_unlocked(state)

    def _refresh_account_quota_after_warmup(
        self,
        *,
        pool: AccountPoolStore,
        account_id: str,
        codex_exe: str,
        codex_home: str,
        is_active: bool,
        account_label: str | None = None,
    ) -> bool:
        try:
            if is_active and self._active_quota_refresher is not None:
                refreshed = self._active_quota_refresher()
                if isinstance(refreshed, dict) and refreshed.get("available"):
                    return True
            probed = self._quota_prober(codex_exe=codex_exe, codex_home=codex_home)
            if isinstance(probed, dict) and probed.get("available"):
                self._observe_probed_quota({"id": account_id, "codex_home": codex_home, "label": account_label}, probed)
                pri = probed.get("primary") if isinstance(probed.get("primary"), dict) else {}
                sec = probed.get("secondary") if isinstance(probed.get("secondary"), dict) else {}
                pri_rem = pri.get("remaining_percent")
                resets_raw = pri.get("resets_at")
                sec_resets_raw = sec.get("resets_at")
                resets_int = int(resets_raw) if isinstance(resets_raw, (int, float)) and resets_raw > 0 else None
                sec_resets_int = int(sec_resets_raw) if isinstance(sec_resets_raw, (int, float)) and sec_resets_raw > 0 else None
                paused = isinstance(pri_rem, (int, float)) and pri_rem <= 5
                pool.record_account_quota(
                    account_id,
                    primary_remaining=pri_rem,
                    primary_used=pri.get("used_percent"),
                    secondary_remaining=sec.get("remaining_percent"),
                    secondary_used=sec.get("used_percent"),
                    resets_at=resets_int,
                    secondary_resets_at=sec_resets_int,
                    plan_type=probed.get("plan_type"),
                    paused=paused,
                    reason="warmup_quota_low" if paused else None,
                    reset_credits_available=probed.get("reset_credits_available"),
                    reset_credits=probed.get("reset_credits"),
                    reset_eligible_hint=probed.get("reset_eligible_hint"),
                    credits_checked_at=probed.get("fetched_at"),
                    primary_reset_trusted=resets_int is not None,
                )
                return True
        except Exception:
            pass
        return False

    def start_scheduler(self) -> None:
        """Start the lightweight in-process fallback scheduler thread (idempotent)."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._scheduler_loop,
            name="codex-daily-warmup",
            daemon=True,
        )
        self._thread.start()

    def stop_scheduler(self) -> None:
        self._stop_event.set()
        self._wake_event.set()

    def _scheduler_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._check_due_slots_once()
            except Exception:
                pass
            self._wake_event.wait(timeout=20.0)
            self._wake_event.clear()

    def _check_due_slots_once(self) -> None:
        if self._on_prefer_active_account is not None:
            with suppress(Exception):
                self._on_prefer_active_account(None)
        prefs = self._current_prefs()
        cfg = normalize_daily_warmup_config(prefs.get("daily_warmup"))
        if not cfg["enabled"]:
            return
        self.run_due_post_reset(config_override=cfg, configured_accounts=prefs.get("codex_accounts"))
        now_dt = self._now_provider()
        cur_minutes = now_dt.hour * 60 + now_dt.minute
        for slot in cfg["times"]:
            hh, mm = map(int, slot.split(":"))
            slot_minutes = hh * 60 + mm
            # Fire within [slot, slot + 2 min] so sleep jitter never misses a slot; dedup ledger prevents duplicates.
            if 0 <= (cur_minutes - slot_minutes) <= 2:
                self.run_warmup(slot=slot, manual=False, config_override=cfg, configured_accounts=prefs.get("codex_accounts"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AGY-Codex Hub daily minimal-token warmup runner")
    parser.add_argument("--run", action="store_true", help="Execute scheduled warmup now")
    parser.add_argument("--post-reset", action="store_true", help="Execute due deferred post-reset warmups now")
    parser.add_argument("--force", action="store_true", help="Force manual execution ignoring daily dedup")
    parser.add_argument("--slot", type=str, default=None, help="Scheduled slot HH:MM")
    parser.add_argument("--state-dir", type=str, default=None, help="Directory holding codex-mcp-* state files")
    parser.add_argument("--account", action="append", default=None, help="Specific account_id to warm up")
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parents[1]
    state_dir = Path(args.state_dir) if args.state_dir else repo_root
    manager = DailyWarmupManager(state_dir=state_dir, repo_root=repo_root)
    if args.post_reset:
        result = manager.run_due_post_reset(account_ids=args.account)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("ok") else 1
    if args.run or args.force:
        result = manager.run_warmup(
            slot=args.slot,
            manual=bool(args.force),
            account_ids=args.account,
        )
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("ok") else 1
    print(json.dumps(manager.get_status(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
