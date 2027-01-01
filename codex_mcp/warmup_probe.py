"""Isolated Codex CLI warmup and one-shot app-server quota probing."""

from __future__ import annotations

from contextlib import suppress
from decimal import Decimal
import json
import math
import os
from pathlib import Path
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable

from .account_pool import is_usage_limit_error
from .client_reset_credits import parse_rate_limit_reset_credits
from .proc import run_noninteractive
from .warmup_common import subprocess_no_window_kwargs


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


def _codex_exec_argv(
    codex_exe: str, args: list[str], *, resolver: Callable[[str], str] | None = None,
) -> list[str]:
    resolved = str(codex_exe or "").strip()
    if not resolved or (
        resolved.lower() in {"codex", "codex.exe", "codex.cmd"} and not os.path.isfile(resolved)
    ):
        resolved = (resolver or _resolve_default_codex_exe)(resolved)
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
    popen_kwargs: dict[str, Any] = subprocess_no_window_kwargs()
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
