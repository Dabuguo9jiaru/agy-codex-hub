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
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta
from decimal import Decimal
import json
import math
import os
from pathlib import Path
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Iterator
from xml.sax.saxutils import escape as _xml_escape

from codex_mcp.account_pool import (
    AccountPoolStore,
    DEFAULT_ACCOUNT_ID,
    _has_auth_file,
    is_usage_limit_error,
)
from codex_mcp.client_reset_credits import parse_rate_limit_reset_credits
from codex_mcp.prefs import DEFAULT_PREFS, read_prefs
from codex_mcp.proc import run_noninteractive
from codex_mcp.schedule_detector import detect_codex_external_schedules


WARMUP_STATE_FILENAME = "codex-mcp-warmup-state.json"
WARMUP_LAUNCHER_FILENAME = "codex-mcp-warmup-launch.pyw"
OS_TASK_PREFIX = "AGYCodexHub-DailyWarmup-"
OS_POST_RESET_TASK_NAME = "AGYCodexHub-DailyWarmupPostReset"
DEFAULT_WARMUP_TIME = "08:00"
MAX_WARMUP_SLOTS = 6
POST_RESET_BUFFER_SEC = 60
NEXT_SLOT_COVER_MARGIN_SEC = 120
FIVE_HOUR_SEC = 5 * 3600
FLOATING_IDLE_MARGIN_SEC = 120
STALE_CLAIM_SEC = 300
MAX_ROLLOVER_RETRIES = 2
_QUOTA_CACHE_FRESH_SEC = 300
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_HISTORY_RETENTION_DAYS = 7
_TERMINAL_SLOT_STATUSES = frozenset({"ok", "rate_limited", "deferred", "skipped"})
_WARMUP_LOCK = threading.Lock()


def _is_finite_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(float(value))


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


def detect_active_5h_reset_codex(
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
    if _is_finite_num(win_mins) and int(win_mins) > 0 and abs(int(win_mins) - 300) > 15:
        return None
    raw_reset = snapshot.get("resets_at")
    if not _is_finite_num(raw_reset):
        return None
    resets_at = int(round(float(raw_reset)))
    if resets_at <= now_ts or resets_at > now_ts + FIVE_HOUR_SEC + 300:
        return None

    used = snapshot.get("primary_used_percent")
    rem = snapshot.get("primary_remaining_percent")
    has_usage = (
        (_is_finite_num(used) and float(used) > 0.0)
        or (_is_finite_num(rem) and float(rem) < 100.0)
    )
    if has_usage:
        return resets_at

    observed_raw = snapshot.get("observed_at")
    if _is_finite_num(observed_raw):
        observed_at = float(observed_raw)
        if 0 < (resets_at - observed_at) < (FIVE_HOUR_SEC - FLOATING_IDLE_MARGIN_SEC):
            return resets_at

    if _is_finite_num(recent_ok_ran_at):
        ran_at = float(recent_ok_ran_at)
        if abs((resets_at - ran_at) - FIVE_HOUR_SEC) <= 600:
            return resets_at

    return None


def _build_oneshot_task_xml(*, start_dt: datetime, command: str, arguments: str) -> str:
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
    exec_cmd = runner or _run_schtasks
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
        py_exe = _resolve_background_python()
        start_dt = datetime.fromtimestamp(int(run_at), tz=tzinfo) if tzinfo is not None else datetime.fromtimestamp(int(run_at)).astimezone()
        xml_text = _build_oneshot_task_xml(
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


def default_daily_warmup_config() -> dict[str, Any]:
    return {
        "enabled": False,
        "times": [DEFAULT_WARMUP_TIME],
        "account_scope": "all",
        "account_ids": [],
    }


def normalize_warmup_time(raw: Any) -> str | None:
    text = str(raw or "").strip()
    m = _TIME_RE.fullmatch(text)
    if not m:
        return None
    return f"{m.group(1)}:{m.group(2)}"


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

    raw_times = raw.get("times")
    if raw_times is None and "time" in raw and raw.get("time") is not None:
        raw_times = [raw.get("time")]
    if raw_times is None:
        times = [DEFAULT_WARMUP_TIME]
    else:
        if not isinstance(raw_times, list):
            if strict:
                raise ValueError("daily_warmup.times must be an array of HH:MM strings.")
            raw_times = []
        if strict and len(raw_times) > MAX_WARMUP_SLOTS:
            raise ValueError(f"daily_warmup.times cannot contain more than {MAX_WARMUP_SLOTS} slots.")
        cleaned: list[str] = []
        for idx, item in enumerate(raw_times[:MAX_WARMUP_SLOTS]):
            norm = normalize_warmup_time(item)
            if norm is None:
                if strict:
                    raise ValueError(f"daily_warmup.times[{idx}] must be a valid 24h HH:MM time.")
                continue
            if norm not in cleaned:
                cleaned.append(norm)
        cleaned.sort()
        if not cleaned:
            if strict and enabled_bool:
                raise ValueError("daily_warmup.times must include at least one HH:MM time slot when enabled.")
            cleaned = [DEFAULT_WARMUP_TIME]
        times = cleaned

    scope = raw.get("account_scope", "all")
    if scope not in ("all", "selected"):
        if strict:
            raise ValueError("daily_warmup.account_scope must be 'all' or 'selected'.")
        scope = "all"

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
    }


def resolve_warmup_target_accounts(
    config: dict[str, Any],
    configured_accounts: list[dict[str, Any]] | None,
    *,
    explicit_account_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Return normalized accounts targeted by the warmup configuration."""
    normalized = AccountPoolStore.normalize_accounts(configured_accounts)
    if explicit_account_ids is not None:
        wanted = {str(aid).strip() for aid in explicit_account_ids if str(aid).strip()}
        return [acc for acc in normalized if acc["id"] in wanted]
    if config.get("account_scope") == "selected":
        wanted = set(config.get("account_ids") or ())
        return [acc for acc in normalized if acc["id"] in wanted and acc.get("enabled", True)]
    return [acc for acc in normalized if acc.get("enabled", True)]


def os_task_name_for_slot(slot: str) -> str:
    hhmm = slot.replace(":", "")
    return f"{OS_TASK_PREFIX}{hhmm}"


def _subprocess_no_window_kwargs() -> dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def _resolve_background_python() -> str:
    exe = Path(sys.executable)
    if os.name == "nt" and exe.name.lower() == "python.exe":
        pythonw = exe.with_name("pythonw.exe")
        if pythonw.is_file():
            return str(pythonw)
    return str(exe)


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


def _run_schtasks(args: list[str], *, timeout_sec: float = 15.0) -> subprocess.CompletedProcess[str]:
    return run_noninteractive(["schtasks", *args], timeout=timeout_sec)


def _discover_existing_windows_tasks(tracked_names: list[str] | None = None) -> set[str]:
    names = {n for n in (tracked_names or []) if isinstance(n, str) and n.startswith(OS_TASK_PREFIX)}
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
                if raw_name.startswith(OS_TASK_PREFIX):
                    names.add(raw_name)
    except (OSError, subprocess.SubprocessError):
        pass
    return names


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
    existing = _discover_existing_windows_tasks(tracked_tasks) if runner is None else set(tracked_tasks or [])
    desired: dict[str, str] = {}
    if norm["enabled"]:
        for slot in norm["times"]:
            desired[os_task_name_for_slot(slot)] = slot

    errors: list[str] = []
    # 1. Remove disabled or removed slots first.
    for old_name in sorted(existing - set(desired)):
        try:
            res = exec_cmd(["/Delete", "/TN", old_name, "/F"])
            if res.returncode != 0:
                msg = (res.stderr or res.stdout or "").strip()
                # Ignore "cannot find the file specified" when already deleted manually.
                if "cannot find" not in msg.lower() and "找不到" not in msg:
                    errors.append(f"delete {old_name}: {msg or f'exit {res.returncode}'}")
        except (OSError, subprocess.SubprocessError) as exc:
            errors.append(f"delete {old_name}: {exc}")

    created: list[str] = []
    if desired:
        try:
            launcher = _write_launcher_script(state_dir, repo_root)
            py_exe = _resolve_background_python()
        except OSError as exc:
            return {
                "ok": False,
                "mode": "in_process_only",
                "synced_at": now_ts,
                "tasks": [],
                "error": f"launcher write failed: {exc}",
            }

        for task_name, slot in desired.items():
            tr_cmd = f'"{py_exe}" "{launcher}" --slot {slot}'
            try:
                res = exec_cmd(["/Create", "/F", "/SC", "DAILY", "/TN", task_name, "/ST", slot, "/TR", tr_cmd])
                if res.returncode == 0:
                    created.append(task_name)
                else:
                    msg = (res.stderr or res.stdout or "").strip()
                    errors.append(f"create {task_name}: {msg or f'exit {res.returncode}'}")
            except (OSError, subprocess.SubprocessError) as exc:
                errors.append(f"create {task_name}: {exc}")

    return {
        "ok": not errors,
        "mode": "windows_schtasks" if (not errors or created) else "in_process_only",
        "synced_at": now_ts,
        "tasks": sorted(created),
        "error": "; ".join(errors[:3]) if errors else None,
    }


def _resolve_default_codex_exe(explicit: str | None = None) -> str:
    """Resolve an executable Codex CLI path so standalone OS scheduled runs never hit WinError 2."""
    raw = str(explicit or "").strip()
    if raw and os.path.isfile(raw):
        return raw
    env_override = (os.environ.get("CODEX_CLI_PATH") or os.environ.get("CODEX_BIN") or "").strip()
    explicit_arg: str | None = None
    if raw and raw.lower() not in {"codex", "codex.exe", "codex.cmd"}:
        explicit_arg = raw
    elif env_override:
        explicit_arg = env_override
    try:
        from codex_mcp.discovery import find_codex_exe

        return find_codex_exe(explicit_path=explicit_arg)
    except Exception:
        pass
    which_bin = shutil.which(raw or env_override or "codex")
    if which_bin:
        return which_bin
    return raw or env_override or "codex"


def _codex_exec_argv(codex_exe: str, args: list[str]) -> list[str]:
    resolved = str(codex_exe or "").strip()
    if not resolved or (
        resolved.lower() in {"codex", "codex.exe", "codex.cmd"} and not os.path.isfile(resolved)
    ):
        resolved = _resolve_default_codex_exe(resolved)
    if sys.platform == "win32" and Path(resolved).suffix.lower() in {".cmd", ".bat"}:
        return ["cmd.exe", "/d", "/s", "/c", resolved, *args]
    return [resolved, *args]


def _isolated_codex_env(codex_home: str) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() not in {"OPENAI_API_KEY", "CODEX_API_KEY"}
    }
    if codex_home:
        env["CODEX_HOME"] = codex_home
    return env


def run_minimal_codex_warmup(
    *,
    codex_exe: str,
    codex_home: str,
    model: str | None = None,
    timeout_sec: float = 90.0,
) -> dict[str, Any]:
    """Execute a minimal-token, ephemeral, read-only `codex exec` ping for one account."""
    started = time.monotonic()
    env = _isolated_codex_env(codex_home)
    with tempfile.TemporaryDirectory(prefix="codex-warmup-") as tmpdir:
        base_cmd = _codex_exec_argv(
            codex_exe,
            [
                "exec",
                "--ephemeral",
                "--skip-git-repo-check",
                "--ignore-user-config",
                "--ignore-rules",
                "-s",
                "read-only",
                "-C",
                tmpdir,
                "-c",
                "model_reasoning_effort=low",
            ],
        )
        attempts: list[str | None] = [model, None] if model else [None]
        last_err = ""
        used_model = model
        for chosen_model in attempts:
            cmd = list(base_cmd)
            if chosen_model:
                cmd.extend(["-m", chosen_model])
            cmd.append("Reply with OK only.")
            try:
                proc = run_noninteractive(
                    cmd,
                    cwd=tmpdir,
                    env=env,
                    timeout=timeout_sec,
                )
            except subprocess.TimeoutExpired:
                return {
                    "status": "error",
                    "model": chosen_model,
                    "duration_ms": int((time.monotonic() - started) * 1000),
                    "error": f"codex exec timed out after {int(timeout_sec)}s",
                }
            except OSError as exc:
                return {
                    "status": "error",
                    "model": chosen_model,
                    "duration_ms": int((time.monotonic() - started) * 1000),
                    "error": str(exc),
                }

            combined = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()
            if proc.returncode == 0:
                return {
                    "status": "ok",
                    "model": chosen_model or "default",
                    "duration_ms": int((time.monotonic() - started) * 1000),
                    "error": None,
                }
            if is_usage_limit_error(combined):
                return {
                    "status": "rate_limited",
                    "model": chosen_model or "default",
                    "duration_ms": int((time.monotonic() - started) * 1000),
                    "error": combined[-240:] or "Usage limit reached",
                }
            last_err = combined[-240:] or f"codex exec exited with code {proc.returncode}"
            used_model = chosen_model
            # Only retry without `-m` when an explicit model flag failed.
            if not chosen_model:
                break

    return {
        "status": "error",
        "model": used_model or "default",
        "duration_ms": int((time.monotonic() - started) * 1000),
        "error": last_err,
    }


def _kill_process_tree(proc: subprocess.Popen[str]) -> None:
    """Force-terminate a probe subprocess and any child processes holding stdout."""
    pid = getattr(proc, "pid", None)
    if isinstance(pid, int) and pid > 0:
        if sys.platform == "win32":
            with suppress(OSError, subprocess.SubprocessError):
                run_noninteractive(
                    ["taskkill", "/F", "/T", "/PID", str(pid)],
                    timeout=3.0,
                )
        elif hasattr(os, "killpg"):
            with suppress(OSError):
                os.killpg(pid, signal.SIGKILL)
    with suppress(OSError):
        proc.kill()


def probe_account_rate_limits_oneshot(
    *,
    codex_exe: str,
    codex_home: str,
    timeout_sec: float = 15.0,
) -> dict[str, Any] | None:
    """Read live 5h/7d rate limits for an isolated CODEX_HOME via a short-lived app-server."""
    env = _isolated_codex_env(codex_home)
    popen_kwargs: dict[str, Any] = _subprocess_no_window_kwargs()
    if sys.platform != "win32":
        popen_kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(
            [codex_exe, "app-server"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            **popen_kwargs,
        )
    except FileNotFoundError:
        fallback_argv = _codex_exec_argv(codex_exe, ["app-server"])
        if fallback_argv == [codex_exe, "app-server"]:
            return None
        try:
            proc = subprocess.Popen(
                fallback_argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                **popen_kwargs,
            )
        except (OSError, subprocess.SubprocessError):
            return None
    except (OSError, subprocess.SubprocessError):
        return None

    # A launcher wrapper can spawn grandchildren that inherit stdout and never send EOF.
    # Read lines in a daemon thread + queue so the caller never blocks past deadline,
    # and kill the entire process tree on timeout or cleanup.
    deadline = time.monotonic() + timeout_sec
    line_queue: queue.Queue[str | None] = queue.Queue()

    def _stdout_reader() -> None:
        try:
            assert proc.stdout is not None
            for raw_line in iter(proc.stdout.readline, ""):
                line_queue.put(raw_line)
        except (OSError, ValueError):
            pass
        finally:
            line_queue.put(None)
            with suppress(OSError):
                if proc.stdout:
                    proc.stdout.close()

    def _read_line_before_deadline() -> str | None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        try:
            return line_queue.get(timeout=remaining)
        except queue.Empty:
            return None

    killed = threading.Event()

    def _kill_once() -> None:
        if not killed.is_set():
            killed.set()
            _kill_process_tree(proc)

    watchdog = threading.Timer(timeout_sec, _kill_once)
    reader: threading.Thread | None = None
    try:
        watchdog.start()
        assert proc.stdin is not None and proc.stdout is not None
        reader = threading.Thread(target=_stdout_reader, name="codex-oneshot-stdout", daemon=True)
        reader.start()

        init_req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": "agy-codex-warmup", "version": "1.0"}},
        }
        proc.stdin.write(json.dumps(init_req) + "\n")
        proc.stdin.flush()

        initialized = False
        while time.monotonic() < deadline:
            line = _read_line_before_deadline()
            if not line:
                return None
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("id") == 1:
                if "error" in msg:
                    return None
                initialized = True
                break
        if not initialized:
            return None

        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "initialized", "params": {}}) + "\n")
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "account/rateLimits/read", "params": {}}) + "\n")
        proc.stdin.flush()

        while time.monotonic() < deadline:
            line = _read_line_before_deadline()
            if not line:
                return None
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("id") == 2:
                raw = msg.get("result")
                if not isinstance(raw, dict):
                    return None
                return _format_oneshot_rate_limits(raw)
        return None
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        watchdog.cancel()
        # Close stdin and terminate/kill the process tree BEFORE joining/closing stdout so
        # a blocked readline thread never deadlocks cleanup on Python's buffered-reader lock.
        with suppress(OSError):
            if proc.stdin:
                proc.stdin.close()
        try:
            remaining_wait = max(0.0, min(1.5, deadline - time.monotonic()))
            if killed.is_set():
                with suppress(OSError, subprocess.SubprocessError):
                    proc.wait(timeout=0.5)
            elif remaining_wait > 0:
                proc.terminate()
                proc.wait(timeout=remaining_wait)
            else:
                _kill_once()
                with suppress(OSError, subprocess.SubprocessError):
                    proc.wait(timeout=0.5)
        except (OSError, subprocess.SubprocessError):
            _kill_once()
            with suppress(OSError, subprocess.SubprocessError):
                proc.wait(timeout=0.5)
        if reader is not None:
            reader.join(timeout=0.5)
        else:
            with suppress(OSError):
                if proc.stdout:
                    proc.stdout.close()


def _format_oneshot_rate_limits(raw: dict[str, Any]) -> dict[str, Any]:
    rl = raw.get("rateLimits") or {}

    def _percent(value: Decimal) -> int | float:
        return int(value) if value == int(value) else float(value)

    def _fmt(win: Any) -> dict[str, Any] | None:
        if not isinstance(win, dict):
            return None
        used = win.get("usedPercent")
        if type(used) not in (int, float) or not math.isfinite(used):
            return None
        used_clamped = max(Decimal(0), min(Decimal(100), Decimal(str(used))))
        return {
            "used_percent": _percent(used_clamped),
            "remaining_percent": _percent(Decimal(100) - used_clamped),
            "window_minutes": int(win.get("windowDurationMins") or 0),
            "resets_at": win.get("resetsAt"),
        }

    primary = _fmt(rl.get("primary"))
    secondary = _fmt(rl.get("secondary"))
    return {
        "available": primary is not None or secondary is not None,
        "mode": "chatgpt_official",
        "plan_type": rl.get("planType") or raw.get("planType"),
        "primary": primary,
        "secondary": secondary,
        **parse_rate_limit_reset_credits(
            raw, primary_used=(primary or {}).get("used_percent"), secondary_used=(secondary or {}).get("used_percent"),
        ),
        "fetched_at": int(time.time()),
    }


@contextmanager
def _locked_file(path: Path) -> Iterator[None]:
    from .fs_utils import interprocess_lock

    with interprocess_lock(path, thread_lock=_WARMUP_LOCK):
        yield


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
        from .fs_utils import atomic_write_json

        atomic_write_json(self._state_path, state, indent=2, ensure_ascii=False, trailing_newline=False)

    @staticmethod
    def _prune_old_runs(runs: dict[str, Any], today_str: str) -> dict[str, Any]:
        try:
            today = datetime.strptime(today_str, "%Y-%m-%d").date()
            cutoff = (today - timedelta(days=_HISTORY_RETENTION_DAYS)).isoformat()
        except ValueError:
            return runs
        return {k: v for k, v in runs.items() if str(k).split("|", 1)[0] >= cutoff}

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
        prefs = self._current_prefs()
        targets = resolve_warmup_target_accounts(norm, prefs.get("codex_accounts"))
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
        targets = resolve_warmup_target_accounts(norm, accounts_cfg)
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
            "external_schedules": external_schedules,
        }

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

    @staticmethod
    def _recent_ok_ran_at(state: dict[str, Any], account_id: str, now_ts: int) -> int | None:
        last_entry = (state.get("last_by_account") or {}).get(account_id)
        if isinstance(last_entry, dict) and last_entry.get("status") == "ok":
            ran_at = last_entry.get("ran_at")
            if _is_finite_num(ran_at) and 0 <= (now_ts - int(ran_at)) <= FIVE_HOUR_SEC + 300:
                return int(ran_at)
        return None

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
                "observed_at": int(checked_raw) if _is_finite_num(checked_raw) else None,
                "window_minutes": 300,
            }

        cached_valid_fresh = bool(
            cached
            and cached.get("primary_reset_trusted") is not False
            and _is_finite_num(cached.get("resets_at"))
            and int(cached["resets_at"]) > now_ts
            and _is_finite_num(cached.get("observed_at"))
            and (now_ts - int(cached["observed_at"])) <= _QUOTA_CACHE_FRESH_SEC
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
        except Exception:
            live = None

        if isinstance(live, dict) and live.get("available"):
            pri = live.get("primary") if isinstance(live.get("primary"), dict) else {}
            resets_raw = pri.get("resets_at")
            fetched_raw = live.get("fetched_at")
            return {
                "resets_at": int(resets_raw) if _is_finite_num(resets_raw) else None,
                "primary_reset_trusted": _is_finite_num(resets_raw),
                "primary_remaining_percent": pri.get("remaining_percent"),
                "primary_used_percent": pri.get("used_percent"),
                "observed_at": int(fetched_raw) if _is_finite_num(fetched_raw) else now_ts,
                "window_minutes": pri.get("window_minutes"),
            }
        return cached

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
                targets = resolve_warmup_target_accounts(norm, accounts_cfg, explicit_account_ids=account_ids)
                pool = self._get_account_pool()
                active_acc = pool.get_active_account(accounts_cfg, persist=False)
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

                    outcome = self._warmup_executor(codex_exe=codex_exe, codex_home=codex_home)
                    quota_refreshed = False
                    if outcome.get("status") in {"ok", "rate_limited"}:
                        quota_refreshed = self._refresh_account_quota_after_warmup(
                            pool=pool,
                            account_id=aid,
                            codex_exe=codex_exe,
                            codex_home=codex_home,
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
            configured_target_ids = {
                a["id"] for a in resolve_warmup_target_accounts(norm, accounts_cfg)
            }
            targets = resolve_warmup_target_accounts(norm, accounts_cfg, explicit_account_ids=account_ids)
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
                pool = self._get_account_pool()
                active_acc = pool.get_active_account(accounts_cfg, persist=False)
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
                        is_active=(aid == active_acc.get("id")),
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

                    outcome = self._warmup_executor(codex_exe=codex_exe, codex_home=codex_home)
                    quota_refreshed = False
                    if outcome.get("status") in {"ok", "rate_limited"}:
                        quota_refreshed = self._refresh_account_quota_after_warmup(
                            pool=pool,
                            account_id=aid,
                            codex_exe=codex_exe,
                            codex_home=codex_home,
                            is_active=(aid == active_acc.get("id")),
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
        targets = resolve_warmup_target_accounts(norm, prefs.get("codex_accounts"))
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
    ) -> bool:
        try:
            if is_active and self._active_quota_refresher is not None:
                refreshed = self._active_quota_refresher()
                if isinstance(refreshed, dict) and refreshed.get("available"):
                    return True
            probed = self._quota_prober(codex_exe=codex_exe, codex_home=codex_home)
            if isinstance(probed, dict) and probed.get("available"):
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
