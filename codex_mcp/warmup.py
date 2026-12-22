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
from contextlib import contextmanager
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Iterator

from codex_mcp.account_pool import (
    AccountPoolStore,
    DEFAULT_ACCOUNT_ID,
    _has_auth_file,
    is_usage_limit_error,
)
from codex_mcp.prefs import DEFAULT_PREFS, read_prefs
from codex_mcp.proc import run_noninteractive
from codex_mcp.schedule_detector import detect_codex_external_schedules


WARMUP_STATE_FILENAME = "codex-mcp-warmup-state.json"
WARMUP_LAUNCHER_FILENAME = "codex-mcp-warmup-launch.pyw"
OS_TASK_PREFIX = "AGYCodexHub-DailyWarmup-"
DEFAULT_WARMUP_TIME = "08:00"
MAX_WARMUP_SLOTS = 6
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_HISTORY_RETENTION_DAYS = 7
_WARMUP_LOCK = threading.Lock()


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
    state_dir.mkdir(parents=True, exist_ok=True)
    launcher = state_dir / WARMUP_LAUNCHER_FILENAME
    content = (
        "import sys\n"
        f"sys.path.insert(0, {str(repo_root)!r})\n"
        "from codex_mcp.warmup import main\n"
        f"raise SystemExit(main(['--run', '--state-dir', {str(state_dir)!r}, *sys.argv[1:]]))\n"
    )
    tmp = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=state_dir, prefix=launcher.name + ".", delete=False,
    )
    tmp_path = Path(tmp.name)
    try:
        with tmp:
            tmp.write(content)
        os.replace(tmp_path, launcher)
    finally:
        tmp_path.unlink(missing_ok=True)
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


def _isolated_codex_env(codex_home: str) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() not in {"OPENAI_API_KEY", "CODEX_API_KEY"}
    }
    if codex_home:
        env["CODEX_HOME"] = codex_home
    else:
        env.pop("CODEX_HOME", None)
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
        base_cmd = [
            codex_exe,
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
        ]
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


def probe_account_rate_limits_oneshot(
    *,
    codex_exe: str,
    codex_home: str,
    timeout_sec: float = 15.0,
) -> dict[str, Any] | None:
    """Read live 5h/7d rate limits for an isolated CODEX_HOME via a short-lived app-server."""
    env = _isolated_codex_env(codex_home)
    proc: subprocess.Popen[str] | None = None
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
            **_subprocess_no_window_kwargs(),
        )
        assert proc.stdin is not None and proc.stdout is not None
        init_req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": "agy-codex-warmup", "version": "1.0"}},
        }
        proc.stdin.write(json.dumps(init_req) + "\n")
        proc.stdin.flush()

        deadline = time.monotonic() + timeout_sec
        initialized = False
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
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
            line = proc.stdout.readline()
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
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except OSError:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except (OSError, subprocess.SubprocessError):
                try:
                    proc.kill()
                except OSError:
                    pass


def _format_oneshot_rate_limits(raw: dict[str, Any]) -> dict[str, Any]:
    rl = raw.get("rateLimits") or {}

    def _fmt(win: Any) -> dict[str, Any] | None:
        if not isinstance(win, dict):
            return None
        used = win.get("usedPercent")
        if type(used) not in (int, float):
            return None
        used_clamped = max(0.0, min(100.0, float(used)))
        rem = round(100.0 - used_clamped, 2)
        return {
            "used_percent": round(used_clamped, 2),
            "remaining_percent": rem,
            "window_minutes": int(win.get("windowDurationMins") or 0),
            "resets_at": win.get("resetsAt"),
        }

    credits = raw.get("rateLimitResetCredits") or {}
    avail = credits.get("availableCount")
    return {
        "available": True,
        "mode": "chatgpt_official",
        "plan_type": rl.get("planType") or raw.get("planType"),
        "primary": _fmt(rl.get("primary")),
        "secondary": _fmt(rl.get("secondary")),
        "reset_credits_available": int(avail) if type(avail) is int else None,
        "fetched_at": int(time.time()),
    }


@contextmanager
def _locked_file(path: Path) -> Iterator[None]:
    with _WARMUP_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.with_name(path.name + ".lock").open("a+b") as lock:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(lock, fcntl.LOCK_UN)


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
        warmup_executor: Callable[..., dict[str, Any]] | None = None,
        quota_prober: Callable[..., dict[str, Any] | None] | None = None,
        os_sync_runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        self._state_dir = state_dir
        self._state_path = state_dir / WARMUP_STATE_FILENAME
        self._repo_root = repo_root or Path(__file__).resolve().parents[1]
        self._codex_exe_provider = codex_exe_provider or (lambda: os.environ.get("CODEX_CLI_PATH") or "codex")
        self._prefs_provider = prefs_provider
        self._account_pool = account_pool
        self._active_quota_refresher = active_quota_refresher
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
            "os_sync": {
                "ok": True,
                "mode": "windows_schtasks" if os.name == "nt" else "in_process_only",
                "synced_at": None,
                "tasks": [],
                "error": None,
            },
            "runs": {},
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
        self._state_dir.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self._state_dir, prefix=self._state_path.name + ".", delete=False,
        )
        tmp_path = Path(tmp.name)
        try:
            with tmp:
                json.dump(state, tmp, ensure_ascii=False, indent=2)
            os.replace(tmp_path, self._state_path)
        finally:
            tmp_path.unlink(missing_ok=True)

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

    def sync_schedule(self, config: dict[str, Any]) -> dict[str, Any]:
        """Synchronize OS scheduled tasks with `config` and persist sync status."""
        norm = normalize_daily_warmup_config(config)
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
        now_dt = self._now_provider()
        today_str = now_dt.strftime("%Y-%m-%d")

        with _locked_file(self._state_path):
            state = self._load_state_unlocked()

        runs = state.get("runs") or {}
        last_by_account = state.get("last_by_account") or {}
        today_by_account: dict[str, list[dict[str, Any]]] = {}
        for key, entry in runs.items():
            parts = str(key).split("|")
            if len(parts) == 3 and parts[0] == today_str and isinstance(entry, dict):
                today_by_account.setdefault(parts[2], []).append(entry)
        for aid in today_by_account:
            today_by_account[aid].sort(key=lambda r: (str(r.get("slot") or ""), int(r.get("ran_at") or 0)))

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

    def run_warmup(
        self,
        *,
        slot: str | None = None,
        manual: bool = False,
        account_ids: list[str] | None = None,
        config_override: dict[str, Any] | None = None,
        configured_accounts: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Run minimal-token warmup across targeted accounts, deduplicated per `(date, slot, account_id)`."""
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
                today_str = now_dt.strftime("%Y-%m-%d")
                eff_slot = normalize_warmup_time(slot) if slot else (now_dt.strftime("%H:%M") if manual else (norm["times"][0] if norm["times"] else DEFAULT_WARMUP_TIME))
                if not eff_slot:
                    eff_slot = now_dt.strftime("%H:%M")

                accounts_cfg = configured_accounts if configured_accounts is not None else prefs.get("codex_accounts")
                targets = resolve_warmup_target_accounts(norm, accounts_cfg, explicit_account_ids=account_ids)
                pool = self._get_account_pool()
                active_acc = pool.get_active_account(accounts_cfg, persist=False)
                codex_exe = self._codex_exe_provider()

                results: list[dict[str, Any]] = []
                for acc in targets:
                    aid = acc["id"]
                    run_key = f"{today_str}|{eff_slot}|{aid}"
                    if not manual:
                        with _locked_file(self._state_path):
                            state = self._load_state_unlocked()
                            existing = (state.get("runs") or {}).get(run_key)
                            if isinstance(existing, dict) and existing.get("status") in {"ok", "rate_limited", "in_progress"}:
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
                                "ran_at": int(time.time()),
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
                            "ran_at": int(time.time()),
                            "manual": manual,
                            "error": "auth.json missing",
                        }
                        results.append(entry)
                        self._record_account_result(run_key, aid, entry, today_str, record_slot=not manual)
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
                        "ran_at": int(time.time()),
                        "manual": manual,
                        "error": outcome.get("error"),
                    }
                    results.append(entry)
                    self._record_account_result(run_key, aid, entry, today_str, record_slot=not manual)

                succeeded = sum(1 for r in results if r["status"] == "ok")
                failed = sum(1 for r in results if r["status"] in {"error", "rate_limited"})
                batch = {
                    "ran_at": int(time.time()),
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
                    self._save_state_unlocked(state)
                return {"ok": failed == 0, "skipped": False, "batch": batch, "results": results}
            finally:
                self._running = False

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
    parser.add_argument("--force", action="store_true", help="Force manual execution ignoring daily dedup")
    parser.add_argument("--slot", type=str, default=None, help="Scheduled slot HH:MM")
    parser.add_argument("--state-dir", type=str, default=None, help="Directory holding codex-mcp-* state files")
    parser.add_argument("--account", action="append", default=None, help="Specific account_id to warm up")
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parents[1]
    state_dir = Path(args.state_dir) if args.state_dir else repo_root
    manager = DailyWarmupManager(state_dir=state_dir, repo_root=repo_root)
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
