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
import tempfile
import threading
import time
from typing import Any, Callable, Iterator

from ..proc import run_noninteractive
from ..schedule_detector import detect_agy_external_schedules
from .accounts import default_data_dir
from .host_api import (
    connect_local_host,
    create_conversation_with_prompt,
    fetch_host_user_status,
)

AGY_WARMUP_CONFIG_FILENAME = "agy-warmup-config.json"
AGY_WARMUP_STATE_FILENAME = "agy-warmup-state.json"
AGY_WARMUP_LAUNCHER_FILENAME = "agy-warmup-launch.pyw"
AGY_OS_TASK_PREFIX = "AGYCodexHub-AgyWarmup-"
DEFAULT_WARMUP_TIME = "08:00"
MAX_WARMUP_SLOTS = 6
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_HISTORY_RETENTION_DAYS = 7
_EXTERNAL_CACHE_TTL_SEC = 30.0
_LOCK = threading.Lock()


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
    data_dir.mkdir(parents=True, exist_ok=True)
    launcher = data_dir / AGY_WARMUP_LAUNCHER_FILENAME
    content = (
        "import sys\n"
        f"sys.path.insert(0, {str(repo_root)!r})\n"
        "from codex_mcp.agy.warmup import main\n"
        f"raise SystemExit(main(['--run', '--data-dir', {str(data_dir)!r}, *sys.argv[1:]]))\n"
    )
    tmp = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=data_dir, prefix=launcher.name + ".", delete=False,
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
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")
    with _LOCK:
        with lock_path.open("a+b") as lock_file:
            if os.name == "nt":
                import msvcrt
                lock_file.seek(0)
                if lock_file.tell() == 0 and lock_file.seek(0, os.SEEK_END) == 0:
                    lock_file.write(b"0")
                    lock_file.flush()
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=path.name + ".", delete=False,
    )
    tmp_path = Path(tmp.name)
    try:
        with tmp:
            json.dump(data, tmp, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)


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
        external_detector: Callable[[], dict[str, Any]] | None = None,
        os_syncer: Callable[..., dict[str, Any]] | None = None,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        self._data_dir = Path(data_dir) if data_dir is not None else default_data_dir()
        self._repo_root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[2]
        self._config_path = self._data_dir / AGY_WARMUP_CONFIG_FILENAME
        self._state_path = self._data_dir / AGY_WARMUP_STATE_FILENAME
        self._connect_host = connect_host_fn or connect_local_host
        self._ping_executor = ping_executor or (lambda: run_agy_primary_warmup_ping(connect_host_fn=self._connect_host))
        self._external_detector = external_detector or (lambda: detect_agy_external_schedules(connect_host_fn=self._connect_host))
        self._os_syncer = os_syncer or sync_agy_os_schedule
        self._now_provider = now_provider or datetime.now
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
        }
        try:
            if self._state_path.is_file():
                data = json.loads(self._state_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return {
                        "runs": data.get("runs") if isinstance(data.get("runs"), dict) else {},
                        "last_run": data.get("last_run") if isinstance(data.get("last_run"), dict) else None,
                        "os_sync": data.get("os_sync") if isinstance(data.get("os_sync"), dict) else None,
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

    def get_status(self, *, refresh_external: bool = False) -> dict[str, Any]:
        cfg = self._load_config()
        now_dt = self._now_provider()
        today_str = now_dt.strftime("%Y-%m-%d")
        with _locked_file(self._state_path):
            state = self._load_state_unlocked()
        return {
            "config": cfg,
            "running": self._running,
            "today": today_str,
            "next_slot": self._compute_next_slot(cfg, now_dt),
            "os_sync": state.get("os_sync"),
            "last_run": state.get("last_run"),
            "external_schedules": self._get_external_schedules(force=refresh_external),
        }

    def configure(self, raw_config: dict[str, Any]) -> dict[str, Any]:
        norm = normalize_agy_warmup_config(raw_config, strict=True)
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
                today_str = now_dt.strftime("%Y-%m-%d")
                eff_slot = normalize_agy_warmup_time(slot) if slot else (
                    now_dt.strftime("%H:%M") if manual else (cfg["times"][0] if cfg["times"] else DEFAULT_WARMUP_TIME)
                )
                if not eff_slot:
                    eff_slot = now_dt.strftime("%H:%M")

                run_key = f"{today_str}|{eff_slot}"
                if not manual:
                    with _locked_file(self._state_path):
                        state = self._load_state_unlocked()
                        existing = (state.get("runs") or {}).get(run_key)
                        if isinstance(existing, dict) and existing.get("status") in {"ok", "in_progress"}:
                            return {"ok": True, "skipped": True, "reason": "already_ran", "run": existing}
                        state["runs"][run_key] = {
                            "date": today_str,
                            "slot": eff_slot,
                            "status": "in_progress",
                            "ran_at": int(time.time()),
                            "manual": False,
                        }
                        self._save_state_unlocked(state)

                outcome = self._ping_executor()
                entry = {
                    "date": today_str,
                    "slot": eff_slot,
                    "status": str(outcome.get("status") or "error"),
                    "account_email": outcome.get("account_email"),
                    "conversation_id": outcome.get("conversation_id"),
                    "duration_ms": int(outcome.get("duration_ms") or 0),
                    "ran_at": int(time.time()),
                    "manual": manual,
                    "error": outcome.get("error"),
                }
                with _locked_file(self._state_path):
                    state = self._load_state_unlocked()
                    if not manual:
                        state["runs"][run_key] = entry
                    elif entry["status"] == "ok":
                        state["runs"][f"{today_str}|manual:{eff_slot}"] = entry
                    state["last_run"] = entry
                    state["runs"] = self._prune_old_runs(state.get("runs") or {}, today_str)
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
    parser.add_argument("--force", action="store_true", help="Force manual execution ignoring daily dedup")
    parser.add_argument("--slot", type=str, default=None, help="Scheduled slot HH:MM")
    parser.add_argument("--data-dir", type=str, default=None, help="AGY data directory")
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parents[2]
    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    manager = AgyWarmupManager(data_dir=data_dir, repo_root=repo_root)
    if args.run or args.force:
        result = manager.run_warmup(slot=args.slot, manual=bool(args.force))
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("ok") else 1
    print(json.dumps(manager.get_status(refresh_external=True), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
