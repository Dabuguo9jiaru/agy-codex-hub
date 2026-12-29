"""Daily multi-slot minimal-token warmup scheduler for the active AGY primary account.

Safety guarantees:
- Strictly targets ONLY the currently logged-in Antigravity Desktop primary account.
- Uses ONLY Antigravity's official local loopback ConversationService (`CreateConversation`
  + best-effort `UpdateConversation(archived=true)`).
- NEVER switches accounts, NEVER restarts Antigravity Desktop, and NEVER calls CloudCode
  or backup account OAuth credentials.
- Also surfaces detected Antigravity native scheduled automations (`GetSidecars`) so users
  who already run daily automations know they do not need to configure a redundant warmup.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Iterator

from ..proc import run_noninteractive
from ..schedule_detector import detect_agy_external_schedules
from ..warmup import (
    FIVE_HOUR_SEC,
    FLOATING_IDLE_MARGIN_SEC,
    MAX_ROLLOVER_RETRIES,
    NEXT_SLOT_COVER_MARGIN_SEC,
    POST_RESET_BUFFER_SEC,
    STALE_CLAIM_SEC,
    _is_finite_num,
    compute_next_slot_timestamp,
    sync_os_post_reset_task,
)
from .accounts import default_data_dir
from .host_api import (
    connect_local_host,
    create_conversation_with_prompt,
    fetch_host_quota_snapshot,
    fetch_host_user_status,
)

AGY_WARMUP_CONFIG_FILENAME = "agy-warmup-config.json"
AGY_WARMUP_STATE_FILENAME = "agy-warmup-state.json"
AGY_WARMUP_LAUNCHER_FILENAME = "agy-warmup-launch.pyw"
AGY_OS_TASK_PREFIX = "AGYCodexHub-AgyWarmup-"
AGY_OS_POST_RESET_TASK_NAME = "AGYCodexHub-AgyWarmupPostReset"
DEFAULT_WARMUP_TIME = "08:00"
MAX_WARMUP_SLOTS = 6
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_HISTORY_RETENTION_DAYS = 7
_EXTERNAL_CACHE_TTL_SEC = 30.0
_TERMINAL_SLOT_STATUSES = frozenset({"ok", "deferred", "skipped"})
_LOCK = threading.Lock()


def detect_active_5h_reset_agy(
    snapshot_res: dict[str, Any] | None,
    *,
    now_ts: float,
    recent_ok_ran_at: int | None = None,
) -> tuple[int | None, str | None]:
    """Return `(active_5h_resets_at_sec, email)` for the active AGY primary account's `shared_gemini_main` 5h bucket."""
    if not isinstance(snapshot_res, dict):
        return None, None
    raw_email = snapshot_res.get("email")
    email = raw_email.strip().lower() if isinstance(raw_email, str) and "@" in raw_email else None
    snap = snapshot_res.get("snapshot")
    pools = snap.get("pools") if isinstance(snap, dict) else None
    if not isinstance(pools, list):
        return None, email

    five_h_bucket: dict[str, Any] | None = None
    for pool in pools:
        if not isinstance(pool, dict) or pool.get("poolKey") != "shared_gemini_main":
            continue
        for bucket in pool.get("buckets") or []:
            if isinstance(bucket, dict) and bucket.get("windowKey") == "5h":
                five_h_bucket = bucket
                break
        if five_h_bucket is not None:
            break
    if five_h_bucket is None or five_h_bucket.get("isResetPassed") is True:
        return None, email

    reset_ms = five_h_bucket.get("resetAtMs")
    if not _is_finite_num(reset_ms):
        return None, email
    resets_at = int(round(float(reset_ms) / 1000.0))
    if resets_at <= now_ts or resets_at > now_ts + FIVE_HOUR_SEC + 300:
        return None, email

    rem_frac = five_h_bucket.get("remainingFraction")
    if _is_finite_num(rem_frac) and float(rem_frac) < 1.0:
        return resets_at, email
    if 0 < (resets_at - now_ts) < (FIVE_HOUR_SEC - FLOATING_IDLE_MARGIN_SEC):
        return resets_at, email
    if _is_finite_num(recent_ok_ran_at) and abs((resets_at - float(recent_ok_ran_at)) - FIVE_HOUR_SEC) <= 600:
        return resets_at, email
    return None, email


def default_agy_warmup_config() -> dict[str, Any]:
    return {
        "enabled": False,
        "times": [DEFAULT_WARMUP_TIME],
    }


def normalize_agy_warmup_time(raw: Any) -> str | None:
    text = str(raw or "").strip()
    m = _TIME_RE.fullmatch(text)
    if not m:
        return None
    return f"{m.group(1)}:{m.group(2)}"


def normalize_agy_warmup_config(raw: Any, *, strict: bool = False) -> dict[str, Any]:
    base = default_agy_warmup_config()
    if raw is None:
        return base
    if not isinstance(raw, dict):
        if strict:
            raise ValueError("agy warmup config must be an object.")
        return base

    enabled = raw.get("enabled")
    if enabled is None:
        enabled_bool = False
    elif type(enabled) is bool:
        enabled_bool = enabled
    elif strict:
        raise ValueError("agy warmup enabled must be a boolean.")
    else:
        enabled_bool = bool(enabled)

    raw_times = raw.get("times")
    if raw_times is None and "time" in raw and raw.get("time") is not None:
        raw_times = [raw.get("time")]
    if raw_times is None:
        times = [DEFAULT_WARMUP_TIME]
    else:
        if not isinstance(raw_times, list):
            if strict:
                raise ValueError("agy warmup times must be an array of HH:MM strings.")
            raw_times = []
        if strict and len(raw_times) > MAX_WARMUP_SLOTS:
            raise ValueError(f"agy warmup times cannot contain more than {MAX_WARMUP_SLOTS} slots.")
        cleaned: list[str] = []
        for idx, item in enumerate(raw_times[:MAX_WARMUP_SLOTS]):
            norm = normalize_agy_warmup_time(item)
            if norm is None:
                if strict:
                    raise ValueError(f"agy warmup times[{idx}] must be a valid 24h HH:MM time.")
                continue
            if norm not in cleaned:
                cleaned.append(norm)
        cleaned.sort()
        if not cleaned:
            if strict and enabled_bool:
                raise ValueError("agy warmup times must include at least one HH:MM slot when enabled.")
            cleaned = [DEFAULT_WARMUP_TIME]
        times = cleaned

    return {
        "enabled": enabled_bool,
        "times": times,
    }


def os_task_name_for_agy_slot(slot: str) -> str:
    return f"{AGY_OS_TASK_PREFIX}{slot.replace(':', '')}"


def _resolve_background_python() -> str:
    exe = Path(sys.executable)
    if os.name == "nt" and exe.name.lower() == "python.exe":
        pythonw = exe.with_name("pythonw.exe")
        if pythonw.is_file():
            return str(pythonw)
    return str(exe)


def _write_agy_launcher_script(data_dir: Path, repo_root: Path) -> Path:
    from ..fs_utils import atomic_write_text

    launcher = data_dir / AGY_WARMUP_LAUNCHER_FILENAME
    content = (
        "import sys\n"
        f"sys.path.insert(0, {str(repo_root)!r})\n"
        "from codex_mcp.agy.warmup import main\n"
        f"raise SystemExit(main(['--run', '--data-dir', {str(data_dir)!r}, *sys.argv[1:]]))\n"
    )
    atomic_write_text(launcher, content)
    return launcher


def _run_schtasks(args: list[str], *, timeout_sec: float = 15.0) -> subprocess.CompletedProcess[str]:
    return run_noninteractive(["schtasks", *args], timeout=timeout_sec)


def _discover_existing_agy_windows_tasks(tracked_names: list[str] | None = None) -> set[str]:
    names = {n for n in (tracked_names or []) if isinstance(n, str) and n.startswith(AGY_OS_TASK_PREFIX)}
    if os.name != "nt":
        return names
    try:
        proc = _run_schtasks(["/Query", "/FO", "CSV", "/NH"], timeout_sec=10.0)
        if proc.returncode == 0 and proc.stdout:
            for line in proc.stdout.splitlines():
                parts = line.split(",")
                if not parts:
                    continue
                raw_name = parts[0].strip().strip('"').lstrip("\\")
                if raw_name.startswith(AGY_OS_TASK_PREFIX):
                    names.add(raw_name)
    except (OSError, subprocess.SubprocessError):
        pass
    return names


def sync_agy_os_schedule(
    config: dict[str, Any],
    *,
    data_dir: Path,
    repo_root: Path,
    tracked_tasks: list[str] | None = None,
    runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    norm = normalize_agy_warmup_config(config)
    now_ts = int(time.time())
    if os.name != "nt" and runner is None:
        return {
            "ok": True,
            "mode": "in_process_only",
            "synced_at": now_ts,
            "tasks": [],
            "error": None,
        }

    exec_cmd = runner or _run_schtasks
    existing = _discover_existing_agy_windows_tasks(tracked_tasks) if runner is None else set(tracked_tasks or [])
    desired: dict[str, str] = {}
    if norm["enabled"]:
        for slot in norm["times"]:
            desired[os_task_name_for_agy_slot(slot)] = slot

    errors: list[str] = []
    for old_name in sorted(existing - set(desired)):
        try:
            proc = exec_cmd(["/Delete", "/TN", old_name, "/F"])
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "").strip()
                if detail and "cannot find" not in detail.lower() and "找不到" not in detail:
                    errors.append(f"delete {old_name}: {detail[:120]}")
        except Exception as exc:
            errors.append(f"delete {old_name}: {exc}")

    created_names: list[str] = []
    if desired:
        try:
            launcher = _write_agy_launcher_script(data_dir, repo_root)
            py_exe = _resolve_background_python()
        except Exception as exc:
            return {
                "ok": False,
                "mode": "in_process_fallback",
                "synced_at": now_ts,
                "tasks": [],
                "error": f"launcher_write_failed: {exc}",
            }
        for task_name, slot in sorted(desired.items()):
            tr_cmd = f'"{py_exe}" "{launcher}" --slot {slot}'
            try:
                proc = exec_cmd(["/Create", "/F", "/SC", "DAILY", "/ST", slot, "/TN", task_name, "/TR", tr_cmd])
                if proc.returncode == 0:
                    created_names.append(task_name)
                else:
                    detail = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
                    errors.append(f"create {task_name}: {detail[:140]}")
            except Exception as exc:
                errors.append(f"create {task_name}: {exc}")

    return {
        "ok": len(errors) == 0,
        "mode": "windows_schtasks" if (len(errors) == 0 and (created_names or not desired)) else "in_process_fallback",
        "synced_at": now_ts,
        "tasks": created_names,
        "error": "; ".join(errors) if errors else None,
    }


@contextmanager
def _locked_file(path: Path) -> Iterator[None]:
    from ..fs_utils import interprocess_lock

    with interprocess_lock(path, thread_lock=_LOCK, ensure_nonempty=True):
        yield


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    from ..fs_utils import atomic_write_json

    atomic_write_json(path, data, indent=2, ensure_ascii=False, trailing_newline=False)


def run_agy_primary_warmup_ping(
    *,
    connect_host_fn: Callable[[], Any] | None = None,
    create_conv_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Send a minimal local-host conversation ping to the active AGY primary account and archive it."""
    started = time.monotonic()
    connector = connect_host_fn or connect_local_host
    try:
        client = connector()
    except Exception as exc:
        return {
            "status": "desktop_offline",
            "account_email": None,
            "conversation_id": None,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "error": f"Antigravity Desktop is not running ({exc})",
        }

    account_email: str | None = None
    try:
        status = fetch_host_user_status(client)
        raw_email = status.get("email")
        if isinstance(raw_email, str) and "@" in raw_email:
            account_email = raw_email.strip()
    except Exception:
        account_email = None

    try:
        if create_conv_fn is not None:
            launch = create_conv_fn(
                prompt="Reply with OK only.",
                title="[AGY Warmup] 5h 窗口预热",
                model="flash",
                tags=["agy-warmup"],
            )
        else:
            launch = create_conversation_with_prompt(
                "Reply with OK only.",
                title="[AGY Warmup] 5h 窗口预热",
                model="flash",
                tags=["agy-warmup"],
                archive_after_create=True,
                client=client,
            )
        if not launch.get("launched"):
            return {
                "status": "error",
                "account_email": account_email,
                "conversation_id": None,
                "duration_ms": int((time.monotonic() - started) * 1000),
                "error": str(launch.get("fallback_reason") or "create_conversation_failed")[:240],
            }
        return {
            "status": "ok",
            "account_email": account_email,
            "conversation_id": launch.get("conversation_id"),
            "duration_ms": int((time.monotonic() - started) * 1000),
            "error": None,
        }
    except Exception as exc:
        return {
            "status": "error",
            "account_email": account_email,
            "conversation_id": None,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "error": str(exc)[:240],
        }


class AgyWarmupManager:
    """Manages active-primary-account daily warmup config, OS tasks, in-process scheduler & external detection."""

    def __init__(
        self,
        *,
        data_dir: Path | None = None,
        repo_root: Path | None = None,
        connect_host_fn: Callable[[], Any] | None = None,
        ping_executor: Callable[[], dict[str, Any]] | None = None,
        quota_reader: Callable[[], dict[str, Any] | None] | None = None,
        external_detector: Callable[[], dict[str, Any]] | None = None,
        os_syncer: Callable[..., dict[str, Any]] | None = None,
        os_post_reset_runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        self._data_dir = Path(data_dir) if data_dir is not None else default_data_dir()
        self._repo_root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[2]
        self._config_path = self._data_dir / AGY_WARMUP_CONFIG_FILENAME
        self._state_path = self._data_dir / AGY_WARMUP_STATE_FILENAME
        self._connect_host = connect_host_fn or connect_local_host
        self._ping_executor = ping_executor or (lambda: run_agy_primary_warmup_ping(connect_host_fn=self._connect_host))
        self._quota_reader = quota_reader
        self._external_detector = external_detector or (lambda: detect_agy_external_schedules(connect_host_fn=self._connect_host))
        self._os_syncer = os_syncer or sync_agy_os_schedule
        self._os_post_reset_runner = os_post_reset_runner
        self._now_provider = now_provider or (lambda: datetime.now().astimezone())
        self._run_lock = threading.Lock()
        self._running = False
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._ext_cache_lock = threading.Lock()
        self._ext_cache: tuple[float, dict[str, Any]] | None = None

    def _load_config(self) -> dict[str, Any]:
        try:
            if self._config_path.is_file():
                raw = json.loads(self._config_path.read_text(encoding="utf-8"))
                return normalize_agy_warmup_config(raw)
        except (OSError, ValueError):
            pass
        return default_agy_warmup_config()

    def _load_state_unlocked(self) -> dict[str, Any]:
        default_state: dict[str, Any] = {
            "runs": {},
            "last_run": None,
            "os_sync": None,
            "pending_post_reset": None,
            "os_post_reset_task": None,
        }
        try:
            if self._state_path.is_file():
                data = json.loads(self._state_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return {
                        "runs": data.get("runs") if isinstance(data.get("runs"), dict) else {},
                        "last_run": data.get("last_run") if isinstance(data.get("last_run"), dict) else None,
                        "os_sync": data.get("os_sync") if isinstance(data.get("os_sync"), dict) else None,
                        "pending_post_reset": (
                            data.get("pending_post_reset") if isinstance(data.get("pending_post_reset"), dict) else None
                        ),
                        "os_post_reset_task": (
                            data.get("os_post_reset_task") if isinstance(data.get("os_post_reset_task"), str) else None
                        ),
                    }
        except (OSError, ValueError):
            pass
        return default_state

    def _save_state_unlocked(self, state: dict[str, Any]) -> None:
        _atomic_write_json(self._state_path, state)

    @staticmethod
    def _prune_old_runs(runs: dict[str, Any], today_str: str) -> dict[str, Any]:
        try:
            today_dt = datetime.strptime(today_str, "%Y-%m-%d")
        except ValueError:
            return dict(runs)
        kept: dict[str, Any] = {}
        for key, val in runs.items():
            date_part = str(key).split("|", 1)[0]
            try:
                dt = datetime.strptime(date_part, "%Y-%m-%d")
                if (today_dt - dt).days <= _HISTORY_RETENTION_DAYS:
                    kept[key] = val
            except ValueError:
                continue
        return kept

    @staticmethod
    def _compute_next_slot(config: dict[str, Any], now_dt: datetime) -> str | None:
        if not config.get("enabled"):
            return None
        times = config.get("times") or []
        if not times:
            return None
        cur_hhmm = now_dt.strftime("%H:%M")
        for slot in times:
            if slot > cur_hhmm:
                return slot
        return times[0]

    def _get_external_schedules(self, *, force: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        with self._ext_cache_lock:
            if not force and self._ext_cache is not None and (now - self._ext_cache[0]) <= _EXTERNAL_CACHE_TTL_SEC:
                return dict(self._ext_cache[1])
        try:
            detected = self._external_detector()
        except Exception:
            detected = {
                "checked_at": int(time.time()),
                "source": "none",
                "total_count": 0,
                "active_count": 0,
                "daily_active_count": 0,
                "warmup_redundant": False,
                "tasks": [],
            }
        with self._ext_cache_lock:
            self._ext_cache = (now, detected)
        return dict(detected)

    def _read_active_quota_snapshot(self, now_ts: int) -> dict[str, Any] | None:
        try:
            if self._quota_reader is not None:
                return self._quota_reader()
            client = self._connect_host()
            return fetch_host_quota_snapshot(client, now_ms=now_ts * 1000)
        except Exception:
            return None

    def _sync_post_reset_os_task(self, state: dict[str, Any], *, now_dt: datetime) -> bool:
        pending = state.get("pending_post_reset")
        run_at: int | None = None
        if isinstance(pending, dict) and pending.get("status") != "in_progress" and _is_finite_num(pending.get("run_at")):
            run_at = int(pending["run_at"])
        prev_task = state.get("os_post_reset_task")
        if run_at is None and not prev_task:
            return False
        res = sync_os_post_reset_task(
            run_at,
            task_name=AGY_OS_POST_RESET_TASK_NAME,
            state_dir=self._data_dir,
            repo_root=self._repo_root,
            launcher_writer=_write_agy_launcher_script,
            runner=self._os_post_reset_runner,
            tzinfo=now_dt.tzinfo,
        )
        new_task = res.get("task") if res.get("ok") else (AGY_OS_POST_RESET_TASK_NAME if run_at is not None else None)
        if new_task != prev_task:
            state["os_post_reset_task"] = new_task
            return True
        return False

    def _prune_pending_unlocked(self, state: dict[str, Any], *, cfg: dict[str, Any], now_dt: datetime) -> bool:
        pending = state.get("pending_post_reset")
        if not isinstance(pending, dict):
            return False
        now_ts = int(now_dt.timestamp())
        _, next_slot_ts = compute_next_slot_timestamp(cfg.get("times") or [], now_dt)
        valid_slots = set(cfg.get("times") or [])
        source_slot = str(pending.get("source_slot") or "")
        run_at = pending.get("run_at")
        stored_next = pending.get("next_slot_ts")
        effective_next = int(stored_next) if _is_finite_num(stored_next) else next_slot_ts
        invalid = (
            not cfg.get("enabled")
            or (source_slot != "reset" and source_slot not in valid_slots)
            or not _is_finite_num(run_at)
            or (effective_next is not None and now_ts >= effective_next - 60)
            or (next_slot_ts is not None and int(run_at) >= next_slot_ts - NEXT_SLOT_COVER_MARGIN_SEC and now_ts < int(run_at))
        )
        if invalid:
            state["pending_post_reset"] = None
            return True
        return False

    def get_status(self, *, refresh_external: bool = False) -> dict[str, Any]:
        cfg = self._load_config()
        now_dt = self._now_provider()
        now_ts = int(now_dt.timestamp())
        today_str = now_dt.strftime("%Y-%m-%d")
        with _locked_file(self._state_path):
            state = self._load_state_unlocked()
        pending_raw = state.get("pending_post_reset")
        pending_out: dict[str, Any] | None = None
        if cfg["enabled"] and isinstance(pending_raw, dict) and _is_finite_num(pending_raw.get("run_at")):
            next_ts = pending_raw.get("next_slot_ts")
            if not (_is_finite_num(next_ts) and now_ts >= int(next_ts) - 60):
                pending_out = {
                    "date": str(pending_raw.get("date") or today_str),
                    "source_slot": str(pending_raw.get("source_slot") or ""),
                    "account_email": pending_raw.get("account_email"),
                    "resets_at": int(pending_raw["resets_at"]) if _is_finite_num(pending_raw.get("resets_at")) else None,
                    "run_at": int(pending_raw["run_at"]),
                    "target_hhmm": str(pending_raw.get("target_hhmm") or ""),
                    "status": str(pending_raw.get("status") or "pending"),
                }
        return {
            "config": cfg,
            "running": self._running,
            "today": today_str,
            "next_slot": self._compute_next_slot(cfg, now_dt),
            "os_sync": state.get("os_sync"),
            "last_run": state.get("last_run"),
            "pending_post_reset": pending_out,
            "external_schedules": self._get_external_schedules(force=refresh_external),
        }

    def configure(self, raw_config: dict[str, Any]) -> dict[str, Any]:
        norm = normalize_agy_warmup_config(raw_config, strict=True)
        now_dt = self._now_provider()
        with _locked_file(self._state_path):
            _atomic_write_json(self._config_path, norm)
            state = self._load_state_unlocked()
            prev_tasks = ((state.get("os_sync") or {}).get("tasks") or []) if isinstance(state.get("os_sync"), dict) else []
            os_sync = self._os_syncer(
                norm,
                data_dir=self._data_dir,
                repo_root=self._repo_root,
                tracked_tasks=list(prev_tasks),
            )
            state["os_sync"] = os_sync
            self._prune_pending_unlocked(state, cfg=norm, now_dt=now_dt)
            self._sync_post_reset_os_task(state, now_dt=now_dt)
            self._save_state_unlocked(state)
        self._wake_event.set()
        return self.get_status(refresh_external=True)

    def run_warmup(self, *, slot: str | None = None, manual: bool = False) -> dict[str, Any]:
        with self._run_lock:
            self._running = True
            try:
                cfg = self._load_config()
                if not manual and not cfg["enabled"]:
                    return {"ok": True, "skipped": True, "reason": "disabled", "run": None}
                now_dt = self._now_provider()
                now_ts = int(now_dt.timestamp())
                today_str = now_dt.strftime("%Y-%m-%d")
                eff_slot = normalize_agy_warmup_time(slot) if slot else (
                    now_dt.strftime("%H:%M") if manual else (cfg["times"][0] if cfg["times"] else DEFAULT_WARMUP_TIME)
                )
                if not eff_slot:
                    eff_slot = now_dt.strftime("%H:%M")

                run_key = f"{today_str}|{eff_slot}"
                recent_ok_ran_at: int | None = None
                if not manual:
                    with _locked_file(self._state_path):
                        state = self._load_state_unlocked()
                        last_r = state.get("last_run")
                        if isinstance(last_r, dict) and last_r.get("status") == "ok" and _is_finite_num(last_r.get("ran_at")):
                            if 0 <= (now_ts - int(last_r["ran_at"])) <= FIVE_HOUR_SEC + 300:
                                recent_ok_ran_at = int(last_r["ran_at"])
                        existing = (state.get("runs") or {}).get(run_key)
                        if isinstance(existing, dict):
                            st = existing.get("status")
                            in_prog_fresh = (
                                st == "in_progress"
                                and _is_finite_num(existing.get("ran_at"))
                                and (now_ts - int(existing["ran_at"])) < STALE_CLAIM_SEC
                            )
                            if st in _TERMINAL_SLOT_STATUSES or in_prog_fresh:
                                return {"ok": True, "skipped": True, "reason": "already_ran", "run": existing}
                        state["runs"][run_key] = {
                            "date": today_str,
                            "slot": eff_slot,
                            "status": "in_progress",
                            "ran_at": now_ts,
                            "manual": False,
                        }
                        self._save_state_unlocked(state)

                    snap_res = self._read_active_quota_snapshot(now_ts)
                    active_resets_at, active_email = detect_active_5h_reset_agy(
                        snap_res, now_ts=now_ts, recent_ok_ran_at=recent_ok_ran_at,
                    )
                    if active_resets_at is not None:
                        run_at = active_resets_at + POST_RESET_BUFFER_SEC
                        _, next_slot_ts = compute_next_slot_timestamp(cfg["times"], now_dt)
                        target_dt = datetime.fromtimestamp(run_at, tz=now_dt.tzinfo) if now_dt.tzinfo is not None else datetime.fromtimestamp(run_at).astimezone()
                        target_hhmm = target_dt.strftime("%H:%M")
                        if next_slot_ts is not None and run_at >= next_slot_ts - NEXT_SLOT_COVER_MARGIN_SEC:
                            entry = {
                                "date": today_str,
                                "slot": eff_slot,
                                "status": "skipped",
                                "reason": "active_5h_window_covered_by_next_slot",
                                "account_email": active_email,
                                "resets_at": active_resets_at,
                                "duration_ms": 0,
                                "ran_at": now_ts,
                                "manual": False,
                                "error": None,
                            }
                            with _locked_file(self._state_path):
                                state = self._load_state_unlocked()
                                state["runs"][run_key] = entry
                                state["last_run"] = entry
                                state["runs"] = self._prune_old_runs(state.get("runs") or {}, today_str)
                                self._save_state_unlocked(state)
                            return {"ok": True, "skipped": True, "reason": "active_5h_window_covered_by_next_slot", "run": entry}

                        entry = {
                            "date": today_str,
                            "slot": eff_slot,
                            "status": "deferred",
                            "reason": "active_5h_window",
                            "account_email": active_email,
                            "resets_at": active_resets_at,
                            "deferred_until": run_at,
                            "target_hhmm": target_hhmm,
                            "duration_ms": 0,
                            "ran_at": now_ts,
                            "manual": False,
                            "error": None,
                        }
                        pending = {
                            "date": today_str,
                            "source_slot": eff_slot,
                            "account_email": active_email,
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
                            state["last_run"] = entry
                            state["pending_post_reset"] = pending
                            state["runs"] = self._prune_old_runs(state.get("runs") or {}, today_str)
                            self._sync_post_reset_os_task(state, now_dt=now_dt)
                            self._save_state_unlocked(state)
                        self._wake_event.set()
                        return {"ok": True, "skipped": False, "deferred": True, "run": entry}

                outcome = self._ping_executor()
                entry = {
                    "date": today_str,
                    "slot": eff_slot,
                    "status": str(outcome.get("status") or "error"),
                    "account_email": outcome.get("account_email"),
                    "conversation_id": outcome.get("conversation_id"),
                    "duration_ms": int(outcome.get("duration_ms") or 0),
                    "ran_at": now_ts,
                    "manual": manual,
                    "error": outcome.get("error"),
                }
                clear_os_task = False
                with _locked_file(self._state_path):
                    state = self._load_state_unlocked()
                    if not manual:
                        state["runs"][run_key] = entry
                    elif entry["status"] == "ok":
                        state["runs"][f"{today_str}|manual:{eff_slot}"] = entry
                        if state.get("pending_post_reset") is not None:
                            state["pending_post_reset"] = None
                            clear_os_task = True
                    state["last_run"] = entry
                    state["runs"] = self._prune_old_runs(state.get("runs") or {}, today_str)
                    if clear_os_task:
                        self._sync_post_reset_os_task(state, now_dt=now_dt)
                    self._save_state_unlocked(state)
                return {"ok": entry["status"] == "ok", "skipped": False, "run": entry}
            finally:
                self._running = False

    def run_due_post_reset(self) -> dict[str, Any]:
        """Execute a due deferred AGY primary-account warmup once after its 5h window resets."""
        with self._run_lock:
            cfg = self._load_config()
            now_dt = self._now_provider()
            now_ts = int(now_dt.timestamp())
            exec_date = now_dt.strftime("%Y-%m-%d")
            exec_hhmm = now_dt.strftime("%H:%M")

            claimed: dict[str, Any] | None = None
            with _locked_file(self._state_path):
                state = self._load_state_unlocked()
                pruned = self._prune_pending_unlocked(state, cfg=cfg, now_dt=now_dt)
                pending = state.get("pending_post_reset")
                if cfg["enabled"] and isinstance(pending, dict) and _is_finite_num(pending.get("run_at")):
                    if now_ts >= int(pending["run_at"]):
                        in_prog_fresh = (
                            pending.get("status") == "in_progress"
                            and _is_finite_num(pending.get("claimed_at"))
                            and (now_ts - int(pending["claimed_at"])) < STALE_CLAIM_SEC
                        )
                        if not in_prog_fresh:
                            pending["status"] = "in_progress"
                            pending["claimed_at"] = now_ts
                            claimed = dict(pending)
                            self._save_state_unlocked(state)
                elif pruned:
                    self._sync_post_reset_os_task(state, now_dt=now_dt)
                    self._save_state_unlocked(state)

            if claimed is None:
                return {"ok": True, "skipped": True, "reason": "none_due", "run": None}

            self._running = True
            try:
                source_slot = str(claimed.get("source_slot") or "reset")
                orig_resets_at = int(claimed["resets_at"]) if _is_finite_num(claimed.get("resets_at")) else 0
                orig_email = claimed.get("account_email")
                orig_created_at = claimed.get("created_at")
                post_run_key = f"{claimed.get('date') or exec_date}|post_reset:{source_slot}"

                def _matches_claim(cur: Any) -> bool:
                    return (
                        isinstance(cur, dict)
                        and cur.get("source_slot") == source_slot
                        and cur.get("resets_at") == claimed.get("resets_at")
                        and cur.get("created_at") == orig_created_at
                    )

                snap_res = self._read_active_quota_snapshot(now_ts)
                cur_active_reset, cur_email = detect_active_5h_reset_agy(snap_res, now_ts=now_ts)
                if orig_email and cur_email and cur_email != orig_email:
                    entry = {
                        "date": exec_date,
                        "slot": exec_hhmm,
                        "deferred_from": source_slot,
                        "status": "skipped",
                        "reason": "account_changed",
                        "account_email": cur_email,
                        "duration_ms": 0,
                        "ran_at": now_ts,
                        "manual": False,
                        "error": None,
                    }
                    with _locked_file(self._state_path):
                        state = self._load_state_unlocked()
                        if _matches_claim(state.get("pending_post_reset")):
                            state["pending_post_reset"] = None
                        state["runs"][post_run_key] = entry
                        state["last_run"] = entry
                        self._sync_post_reset_os_task(state, now_dt=now_dt)
                        self._save_state_unlocked(state)
                    return {"ok": True, "skipped": True, "reason": "account_changed", "run": entry}

                if cur_active_reset is not None:
                    if orig_resets_at > 0 and cur_active_reset > orig_resets_at + 300:
                        entry = {
                            "date": exec_date,
                            "slot": exec_hhmm,
                            "deferred_from": source_slot,
                            "status": "skipped",
                            "reason": "already_active_after_reset",
                            "account_email": cur_email or orig_email,
                            "resets_at": cur_active_reset,
                            "duration_ms": 0,
                            "ran_at": now_ts,
                            "manual": False,
                            "error": None,
                        }
                        with _locked_file(self._state_path):
                            state = self._load_state_unlocked()
                            if _matches_claim(state.get("pending_post_reset")):
                                state["pending_post_reset"] = None
                            state["runs"][post_run_key] = entry
                            state["last_run"] = entry
                            self._sync_post_reset_os_task(state, now_dt=now_dt)
                            self._save_state_unlocked(state)
                        return {"ok": True, "skipped": True, "reason": "already_active_after_reset", "run": entry}
                    retries = int(claimed.get("retries") or 0)
                    if retries < MAX_ROLLOVER_RETRIES:
                        bumped_run_at = max(now_ts + POST_RESET_BUFFER_SEC, cur_active_reset + POST_RESET_BUFFER_SEC)
                        bumped_dt = datetime.fromtimestamp(bumped_run_at, tz=now_dt.tzinfo) if now_dt.tzinfo is not None else datetime.fromtimestamp(bumped_run_at).astimezone()
                        with _locked_file(self._state_path):
                            state = self._load_state_unlocked()
                            cur_pending = state.get("pending_post_reset")
                            if _matches_claim(cur_pending):
                                cur_pending["run_at"] = bumped_run_at
                                cur_pending["target_hhmm"] = bumped_dt.strftime("%H:%M")
                                cur_pending["status"] = "pending"
                                cur_pending["retries"] = retries + 1
                                cur_pending.pop("claimed_at", None)
                                self._sync_post_reset_os_task(state, now_dt=now_dt)
                                self._save_state_unlocked(state)
                        return {"ok": True, "skipped": False, "deferred": True, "reason": "rollover_retry", "run": None}

                outcome = self._ping_executor()
                entry = {
                    "date": exec_date,
                    "slot": exec_hhmm,
                    "deferred_from": source_slot,
                    "status": str(outcome.get("status") or "error"),
                    "account_email": outcome.get("account_email") or cur_email or orig_email,
                    "conversation_id": outcome.get("conversation_id"),
                    "duration_ms": int(outcome.get("duration_ms") or 0),
                    "ran_at": now_ts,
                    "manual": False,
                    "error": outcome.get("error"),
                }
                with _locked_file(self._state_path):
                    state = self._load_state_unlocked()
                    if _matches_claim(state.get("pending_post_reset")):
                        state["pending_post_reset"] = None
                    state["runs"][post_run_key] = entry
                    state["last_run"] = entry
                    state["runs"] = self._prune_old_runs(state.get("runs") or {}, exec_date)
                    self._sync_post_reset_os_task(state, now_dt=now_dt)
                    self._save_state_unlocked(state)
                return {"ok": entry["status"] == "ok", "skipped": False, "run": entry}
            finally:
                self._running = False

    def start_scheduler(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._scheduler_loop, name="agy-primary-warmup", daemon=True)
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
        cfg = self._load_config()
        if not cfg["enabled"]:
            return
        self.run_due_post_reset()
        now_dt = self._now_provider()
        cur_minutes = now_dt.hour * 60 + now_dt.minute
        for slot in cfg["times"]:
            hh, mm = map(int, slot.split(":"))
            slot_minutes = hh * 60 + mm
            if 0 <= (cur_minutes - slot_minutes) <= 2:
                self.run_warmup(slot=slot, manual=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AGY-Codex Hub active primary AGY account daily warmup runner")
    parser.add_argument("--run", action="store_true", help="Execute scheduled primary warmup now")
    parser.add_argument("--post-reset", action="store_true", help="Execute due deferred post-reset primary warmup now")
    parser.add_argument("--force", action="store_true", help="Force manual execution ignoring daily dedup")
    parser.add_argument("--slot", type=str, default=None, help="Scheduled slot HH:MM")
    parser.add_argument("--data-dir", type=str, default=None, help="AGY data directory")
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parents[2]
    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    manager = AgyWarmupManager(data_dir=data_dir, repo_root=repo_root)
    if args.post_reset:
        result = manager.run_due_post_reset()
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("ok") else 1
    if args.run or args.force:
        result = manager.run_warmup(slot=args.slot, manual=bool(args.force))
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("ok") else 1
    print(json.dumps(manager.get_status(refresh_external=True), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
