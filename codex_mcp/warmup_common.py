"""Time slots, Windows tasks and ledger primitives shared by both warmup schedulers."""

from __future__ import annotations

from contextlib import AbstractContextManager
from datetime import datetime, timedelta
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable
from xml.sax.saxutils import escape as _xml_escape

from . import fs_utils
from .proc import run_noninteractive


DEFAULT_WARMUP_TIME = "08:00"
MAX_WARMUP_SLOTS = 6
POST_RESET_BUFFER_SEC = 60
NEXT_SLOT_COVER_MARGIN_SEC = 120
FIVE_HOUR_SEC = 5 * 3600
FLOATING_IDLE_MARGIN_SEC = 120
STALE_CLAIM_SEC = 300
MAX_ROLLOVER_RETRIES = 2
RELAY_BUCKET_SEC = 120
RELAY_WINDOW_MATCH_SEC = 300
WARMED_SWITCH_MIN_REMAINING_SEC = 20 * 60
WARMED_SWITCH_MIN_PRIMARY_PCT = 20.0
WARMED_SWITCH_MIN_WEEKLY_PCT = 15.0
WARMED_SWITCH_ACTIVE_URGENT_WEEKLY_SEC = 24 * 3600
WARMED_SWITCH_ACTIVE_URGENT_WEEKLY_PCT = 10.0
SINGLE_WINDOW_MIN_REMAINING_SEC = 60 * 60
TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
HISTORY_RETENTION_DAYS = 7


def is_finite_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(float(value))


def relay_window_bucket(resets_at: int | float) -> int:
    """Bucket a 5h reset timestamp to absorb 1-10s upstream clock jitter in relay deduplication."""
    return int(round(float(resets_at) / RELAY_BUCKET_SEC) * RELAY_BUCKET_SEC)


def detect_active_5h_window(
    snapshot: dict[str, Any] | None,
    *,
    now_ts: float,
    recent_ok_ran_at: int | None = None,
) -> int | None:
    """Return active 5h reset Unix timestamp iff the account's 5h window is genuinely ticking."""
    if not isinstance(snapshot, dict):
        return None
    if snapshot.get("primary_reset_trusted") is False:
        return None
    win_mins = snapshot.get("window_minutes")
    if is_finite_num(win_mins) and int(win_mins) > 0 and abs(int(win_mins) - 300) > 15:
        return None
    raw_reset = snapshot.get("resets_at")
    if not is_finite_num(raw_reset):
        return None
    resets_at = int(round(float(raw_reset)))
    if resets_at <= now_ts or resets_at > now_ts + FIVE_HOUR_SEC + 300:
        return None

    used = snapshot.get("primary_used_percent")
    rem = snapshot.get("primary_remaining_percent")
    has_usage = (
        (is_finite_num(used) and float(used) > 0.0)
        or (is_finite_num(rem) and float(rem) < 100.0)
    )
    if has_usage:
        return resets_at

    observed_raw = snapshot.get("observed_at")
    if observed_raw is None:
        observed_raw = snapshot.get("last_checked_at")
    if is_finite_num(observed_raw):
        observed_at = float(observed_raw)
        if 0 < (resets_at - observed_at) < (FIVE_HOUR_SEC - FLOATING_IDLE_MARGIN_SEC):
            return resets_at

    if is_finite_num(recent_ok_ran_at):
        ran_at = float(recent_ok_ran_at)
        if abs((resets_at - ran_at) - FIVE_HOUR_SEC) <= 600:
            return resets_at

    return None


def is_account_5h_dormant(
    rt: dict[str, Any] | None,
    *,
    now_ts: float,
    recent_ok_ran_at: int | None = None,
) -> bool:
    """Return True iff the account has positive evidence of a reset/unstarted (non-ticking) 5h window."""
    if not isinstance(rt, dict) or not rt or rt.get("paused"):
        return False
    if detect_active_5h_window(rt, now_ts=now_ts, recent_ok_ran_at=recent_ok_ran_at) is not None:
        return False
    resets_raw = rt.get("resets_at")
    trusted = rt.get("primary_reset_trusted", True) is not False
    if trusted and is_finite_num(resets_raw) and float(resets_raw) <= now_ts:
        return True
    rem = rt.get("primary_remaining_percent")
    used = rt.get("primary_used_percent")
    full_unused = (is_finite_num(rem) and float(rem) >= 100.0) or (is_finite_num(used) and float(used) <= 0.0)
    if full_unused and (resets_raw is None or (trusted and is_finite_num(resets_raw))):
        return True
    return False


def normalize_warmup_time(raw: Any) -> str | None:
    text = str(raw or "").strip()
    m = TIME_RE.fullmatch(text)
    if not m:
        return None
    return f"{m.group(1)}:{m.group(2)}"


def normalize_warmup_times_list(
    raw_times: Any,
    *,
    fallback_single_time: Any = None,
    strict: bool = False,
    enabled_bool: bool = False,
    label_prefix: str = "daily_warmup",
) -> list[str]:
    """Normalize multi-slot times, accepting the legacy single-time preference."""
    if raw_times is None:
        if fallback_single_time is None:
            return [DEFAULT_WARMUP_TIME]
        raw_times = [fallback_single_time]

    label = f"{label_prefix} times" if label_prefix == "agy warmup" else f"{label_prefix}.times"
    if not isinstance(raw_times, list):
        if strict:
            raise ValueError(f"{label} must be an array of HH:MM strings.")
        return [DEFAULT_WARMUP_TIME]
    if strict and len(raw_times) > MAX_WARMUP_SLOTS:
        raise ValueError(f"{label} cannot contain more than {MAX_WARMUP_SLOTS} slots.")
    cleaned: set[str] = set()
    for idx, item in enumerate(raw_times[:MAX_WARMUP_SLOTS]):
        slot = normalize_warmup_time(item)
        if slot is not None:
            cleaned.add(slot)
        elif strict:
            raise ValueError(f"{label}[{idx}] must be a valid 24h HH:MM time.")
    if not cleaned and strict and enabled_bool:
        slot_label = "slot" if label_prefix == "agy warmup" else "time slot"
        raise ValueError(f"{label} must include at least one HH:MM {slot_label} when enabled.")
    return sorted(cleaned) or [DEFAULT_WARMUP_TIME]


def compute_next_slot_timestamp(times: list[str], now_dt: datetime) -> tuple[str | None, int | None]:
    """Return `(slot_hhmm, unix_ts)` for the next configured slot strictly after `now_dt` (DST-safe)."""
    if not times:
        return None, None
    local_now = now_dt if now_dt.tzinfo is not None else now_dt.astimezone()
    tz = local_now.tzinfo
    cur_date = local_now.date()
    for day_offset in (0, 1):
        target_date = cur_date + timedelta(days=day_offset)
        for slot in times:
            norm = normalize_warmup_time(slot)
            if not norm:
                continue
            hh, mm = map(int, norm.split(":"))
            cand = datetime(target_date.year, target_date.month, target_date.day, hh, mm, tzinfo=tz)
            if cand > local_now:
                return norm, int(cand.timestamp())
    return None, None


def compute_next_slot_hhmm(config: dict[str, Any], now_dt: datetime) -> str | None:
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


def prune_old_runs(
    runs: dict[str, Any], today_str: str, *, validate_dates: bool = False,
) -> dict[str, Any]:
    try:
        today = datetime.strptime(today_str, "%Y-%m-%d").date()
    except ValueError:
        return dict(runs) if validate_dates else runs
    cutoff = (today - timedelta(days=HISTORY_RETENTION_DAYS)).isoformat()
    kept = {}
    for key, entry in runs.items():
        date_part = str(key).split("|", 1)[0]
        if validate_dates:
            try:
                date_part = datetime.strptime(date_part, "%Y-%m-%d").date().isoformat()
            except ValueError:
                continue
        if date_part >= cutoff:
            kept[key] = entry
    return kept


def locked_file(
    path: Path, thread_lock: threading.Lock, *, ensure_nonempty: bool = False,
) -> AbstractContextManager[None]:
    return fs_utils.interprocess_lock(path, thread_lock=thread_lock, ensure_nonempty=ensure_nonempty)


def atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    fs_utils.atomic_write_json(path, data, indent=2, ensure_ascii=False, trailing_newline=False)


def subprocess_no_window_kwargs() -> dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def resolve_background_python() -> str:
    exe = Path(sys.executable)
    if os.name == "nt" and exe.name.lower() == "python.exe":
        pythonw = exe.with_name("pythonw.exe")
        if pythonw.is_file():
            return str(pythonw)
    return str(exe)


def run_schtasks(args: list[str], *, timeout_sec: float = 15.0) -> subprocess.CompletedProcess[str]:
    return run_noninteractive(["schtasks", *args], timeout=timeout_sec)


def discover_existing_windows_tasks(prefix: str, tracked_names: list[str] | None = None) -> set[str]:
    names = {n for n in (tracked_names or []) if isinstance(n, str) and n.startswith(prefix)}
    if os.name != "nt":
        return names
    try:
        proc = run_schtasks(["/Query", "/FO", "CSV", "/NH"], timeout_sec=10.0)
        if proc.returncode == 0 and proc.stdout:
            for line in proc.stdout.splitlines():
                parts = line.split(",")
                if not parts:
                    continue
                raw_name = parts[0].strip().strip('"').lstrip("\\")
                if raw_name.startswith(prefix):
                    names.add(raw_name)
    except (OSError, subprocess.SubprocessError):
        pass
    return names


def task_name_for_slot(prefix: str, slot: str) -> str:
    return f"{prefix}{slot.replace(':', '')}"


def sync_daily_os_schedule(
    *,
    task_prefix: str,
    launcher_writer: Callable[[Path, Path], Path],
    state_dir: Path,
    repo_root: Path,
    enabled: bool,
    times: list[str],
    fallback_mode: str,
    tracked_tasks: list[str] | None = None,
    runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """Reconcile Windows daily tasks against normalized local slots."""
    now_ts = int(time.time())
    if os.name != "nt" and runner is None:
        return {"ok": True, "mode": "in_process_only", "synced_at": now_ts, "tasks": [], "error": None}

    exec_cmd = runner or run_schtasks
    existing = discover_existing_windows_tasks(task_prefix, tracked_tasks) if runner is None else set(tracked_tasks or [])
    desired = {task_name_for_slot(task_prefix, slot): slot for slot in times} if enabled else {}
    # Preserve each scheduler's runner arguments and failure reporting on partial sync.
    agy_mode = fallback_mode == "in_process_fallback"
    task_errors = Exception if agy_mode else (OSError, subprocess.SubprocessError)
    launcher_errors = Exception if agy_mode else OSError
    errors: list[str] = []
    for old_name in sorted(existing - desired.keys()):
        try:
            res = exec_cmd(["/Delete", "/TN", old_name, "/F"])
            if res.returncode != 0:
                msg = (res.stderr or res.stdout or "").strip()
                if "cannot find" in msg.lower() or "找不到" in msg:
                    continue
                if not agy_mode or msg:
                    detail = msg[:120] if agy_mode else msg or f"exit {res.returncode}"
                    errors.append(f"delete {old_name}: {detail}")
        except task_errors as exc:
            errors.append(f"delete {old_name}: {exc}")

    created: list[str] = []
    if desired:
        try:
            launcher = launcher_writer(state_dir, repo_root)
            py_exe = resolve_background_python()
        except launcher_errors as exc:
            label = "launcher_write_failed" if agy_mode else "launcher write failed"
            return {
                "ok": False, "mode": fallback_mode, "synced_at": now_ts,
                "tasks": [], "error": f"{label}: {exc}",
            }
        for task_name, slot in desired.items():
            tr_cmd = f'"{py_exe}" "{launcher}" --slot {slot}'
            flags = ["/ST", slot, "/TN", task_name] if agy_mode else ["/TN", task_name, "/ST", slot]
            try:
                res = exec_cmd(["/Create", "/F", "/SC", "DAILY", *flags, "/TR", tr_cmd])
                if res.returncode == 0:
                    created.append(task_name)
                else:
                    msg = res.stderr or res.stdout or ""
                    exit_msg = f"exit {res.returncode}"
                    detail = (msg or exit_msg).strip()[:140] if agy_mode else msg.strip() or exit_msg
                    errors.append(f"create {task_name}: {detail}")
            except task_errors as exc:
                errors.append(f"create {task_name}: {exc}")

    return {
        "ok": not errors,
        "mode": fallback_mode if errors and (agy_mode or not created) else "windows_schtasks",
        "synced_at": now_ts,
        "tasks": sorted(created),
        "error": "; ".join(errors if agy_mode else errors[:3]) if errors else None,
    }


def build_oneshot_task_xml(*, start_dt: datetime, command: str, arguments: str) -> str:
    boundary = start_dt.strftime("%Y-%m-%dT%H:%M:%S")
    cmd_xml = _xml_escape(command)
    arg_xml = _xml_escape(arguments)
    return (
        '<?xml version="1.0" encoding="UTF-16"?>\n'
        '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
        "  <Triggers>\n"
        "    <TimeTrigger>\n"
        f"      <StartBoundary>{boundary}</StartBoundary>\n"
        "      <Enabled>true</Enabled>\n"
        "    </TimeTrigger>\n"
        "  </Triggers>\n"
        "  <Settings>\n"
        "    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>\n"
        "    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\n"
        "    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\n"
        "    <StartWhenAvailable>true</StartWhenAvailable>\n"
        "    <Enabled>true</Enabled>\n"
        "    <Hidden>true</Hidden>\n"
        "  </Settings>\n"
        "  <Actions Context=\"Author\">\n"
        "    <Exec>\n"
        f"      <Command>{cmd_xml}</Command>\n"
        f"      <Arguments>{arg_xml}</Arguments>\n"
        "    </Exec>\n"
        "  </Actions>\n"
        "</Task>\n"
    )


def sync_os_post_reset_task(
    run_at: int | None,
    *,
    task_name: str,
    state_dir: Path,
    repo_root: Path,
    launcher_writer: Callable[[Path, Path], Path],
    runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
    tzinfo: Any = None,
) -> dict[str, Any]:
    """Register or remove a locale-independent Windows one-shot post-reset wakeup task."""
    if os.name != "nt" and runner is None:
        return {"ok": True, "mode": "in_process_only", "task": None, "run_at": run_at, "error": None}
    exec_cmd = runner or run_schtasks
    if run_at is None:
        try:
            res = exec_cmd(["/Delete", "/TN", task_name, "/F"])
            if res.returncode != 0:
                msg = (res.stderr or res.stdout or "").strip()
                if msg and "cannot find" not in msg.lower() and "找不到" not in msg:
                    return {"ok": False, "mode": "in_process_only", "task": None, "run_at": None, "error": msg[:160]}
        except (OSError, subprocess.SubprocessError) as exc:
            return {"ok": False, "mode": "in_process_only", "task": None, "run_at": None, "error": str(exc)[:160]}
        return {"ok": True, "mode": "windows_schtasks", "task": None, "run_at": None, "error": None}

    xml_path: Path | None = None
    try:
        launcher = launcher_writer(state_dir, repo_root)
        py_exe = resolve_background_python()
        start_dt = datetime.fromtimestamp(int(run_at), tz=tzinfo) if tzinfo is not None else datetime.fromtimestamp(int(run_at)).astimezone()
        xml_text = build_oneshot_task_xml(
            start_dt=start_dt,
            command=py_exe,
            arguments=f'"{launcher}" --post-reset',
        )
        state_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix="agy-warmup-once-",
            suffix=".xml",
            dir=str(state_dir),
            delete=False,
        ) as tmp:
            tmp.write(xml_text.encode("utf-16"))
            xml_path = Path(tmp.name)
        res = exec_cmd(["/Create", "/F", "/TN", task_name, "/XML", str(xml_path)])
        if res.returncode == 0:
            return {"ok": True, "mode": "windows_schtasks", "task": task_name, "run_at": int(run_at), "error": None}
        msg = (res.stderr or res.stdout or f"exit {res.returncode}").strip()
        return {"ok": False, "mode": "in_process_only", "task": None, "run_at": int(run_at), "error": msg[:160]}
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "mode": "in_process_only", "task": None, "run_at": int(run_at), "error": str(exc)[:160]}
    finally:
        if xml_path is not None:
            try:
                xml_path.unlink(missing_ok=True)
            except OSError:
                pass
