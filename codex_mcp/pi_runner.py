"""Pi Agent RPC execution runner, persistent Pi thread store, and Windows Job Object process tree control."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import threading
import time
from typing import Any
import uuid

from codex_mcp.engines.providers import default_user_pi_agent_dir
from codex_mcp.pi_runtime import (
    _atomic_write_json,
    _file_lock,
    _reject_symlink,
    _reject_symlinks_under,
    build_pi_launch_cmd,
    cleanup_pi_router_agent_dir,
    default_codex_root,
    default_pi_sessions_root,
    default_pi_threads_path,
    ensure_pi_router_agent_dir,
    find_pi_runtime,
    map_reasoning_to_pi_thinking,
    merge_no_proxy_env,
    sync_codex_auth_to_pi,
)
from codex_mcp.progress import TurnProgressTracker, redact_sensitive_text


PI_THREAD_ID_RE = re.compile(r"^pi_[a-f0-9]{16,32}$")


def is_pi_thread_id(thread_id: str | None) -> bool:
    return isinstance(thread_id, str) and thread_id.startswith("pi_")


def validate_pi_thread_id(thread_id: str) -> str:
    if not PI_THREAD_ID_RE.fullmatch(thread_id):
        raise ValueError(f"Invalid Pi thread_id format: {thread_id!r}")
    return thread_id


class _WinJobObject:
    """Bind a child process to a Win32 Job Object with KILL_ON_JOB_CLOSE for deterministic tree teardown."""

    def __init__(self) -> None:
        self._handle: int | None = None
        if os.name != "nt":
            return
        try:
            k32 = ctypes.windll.kernel32
            k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            handle = k32.CreateJobObjectW(None, None)
            if not handle:
                return

            class _IO_COUNTERS(ctypes.Structure):
                _fields_ = [(name, ctypes.c_uint64) for name in (
                    "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
                )]

            class _BASIC_LIMIT(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class _EXTENDED_LIMIT(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", _BASIC_LIMIT),
                    ("IoInfo", _IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            info = _EXTENDED_LIMIT()
            info.BasicLimitInformation.LimitFlags = 0x00002000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
            k32.SetInformationJobObject.restype = wintypes.BOOL
            if k32.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
                self._handle = int(handle)
            else:
                k32.CloseHandle(handle)
        except Exception:
            self._handle = None

    def assign(self, proc: subprocess.Popen[bytes]) -> bool:
        if os.name != "nt" or not self._handle:
            return False
        proc_handle = getattr(proc, "_handle", None)
        if not proc_handle:
            return False
        try:
            k32 = ctypes.windll.kernel32
            k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            k32.AssignProcessToJobObject.restype = wintypes.BOOL
            return bool(k32.AssignProcessToJobObject(wintypes.HANDLE(self._handle), wintypes.HANDLE(int(proc_handle))))
        except Exception:
            return False

    def terminate_and_close(self) -> None:
        if os.name != "nt" or not self._handle:
            return
        handle, self._handle = self._handle, None
        try:
            k32 = ctypes.windll.kernel32
            k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
            k32.TerminateJobObject.restype = wintypes.BOOL
            k32.TerminateJobObject(wintypes.HANDLE(handle), 1)
        except Exception:
            pass
        try:
            ctypes.windll.kernel32.CloseHandle(wintypes.HANDLE(handle))
        except Exception:
            pass


class PiThreadStore:
    """Persistent atomic metadata store for Pi Agent threads and their JSONL session files."""

    def __init__(self, *, home_dir: Path | None = None) -> None:
        self._home_dir = home_dir
        self._threads_path = default_pi_threads_path(home_dir)
        self._sessions_dir = default_pi_sessions_root(home_dir)
        self._lock = threading.Lock()

    def _load_unlocked(self) -> dict[str, dict[str, Any]]:
        if not self._threads_path.is_file():
            return {}
        try:
            data = json.loads(self._threads_path.read_text(encoding="utf-8-sig"))
            raw = data.get("threads") if isinstance(data, dict) else None
            if isinstance(raw, dict):
                return {k: dict(v) for k, v in raw.items() if isinstance(k, str) and isinstance(v, dict)}
        except (OSError, ValueError):
            pass
        return {}

    def _save_unlocked(self, threads: dict[str, dict[str, Any]]) -> None:
        _atomic_write_json(self._threads_path, {"schema_version": 1, "threads": threads}, owner_only=False)

    def session_file_for(self, thread_id: str) -> Path:
        validate_pi_thread_id(thread_id)
        _reject_symlink(default_codex_root(self._home_dir))
        _reject_symlink(self._sessions_dir)
        self._sessions_dir.mkdir(parents=True, exist_ok=True)
        raw_path = self._sessions_dir / f"{thread_id}.jsonl"
        _reject_symlinks_under(self._sessions_dir, raw_path)
        resolved = raw_path.resolve()
        root = self._sessions_dir.resolve()
        if resolved.parent != root or resolved.name != f"{thread_id}.jsonl":
            raise ValueError(f"Unsafe Pi session path for thread {thread_id!r}")
        return raw_path

    def get(self, thread_id: str) -> dict[str, Any] | None:
        validate_pi_thread_id(thread_id)
        with self._lock, _file_lock(f"pi-threads:{self._threads_path}"):
            meta = self._load_unlocked().get(thread_id)
            return dict(meta) if meta else None

    def list_all(self) -> dict[str, dict[str, Any]]:
        with self._lock, _file_lock(f"pi-threads:{self._threads_path}"):
            return self._load_unlocked()

    def upsert(self, thread_id: str, meta: dict[str, Any]) -> dict[str, Any]:
        validate_pi_thread_id(thread_id)
        clean = {k: v for k, v in meta.items() if k not in ("active_turn_id", "_token_total")}
        clean["thread_id"] = thread_id
        clean["engine"] = "pi"
        with self._lock, _file_lock(f"pi-threads:{self._threads_path}"):
            threads = self._load_unlocked()
            threads[thread_id] = clean
            self._save_unlocked(threads)
        return dict(clean)

    def remove(self, thread_id: str, *, delete_session: bool = False) -> bool:
        validate_pi_thread_id(thread_id)
        with self._lock, _file_lock(f"pi-threads:{self._threads_path}"):
            threads = self._load_unlocked()
            removed = threads.pop(thread_id, None)
            if removed is not None:
                self._save_unlocked(threads)
        if delete_session:
            try:
                sess = self.session_file_for(thread_id)
                if _reject_symlink(sess):
                    sess.unlink(missing_ok=True)
            except OSError:
                pass
        return removed is not None

    def clear_all(self) -> int:
        with self._lock, _file_lock(f"pi-threads:{self._threads_path}"):
            threads = self._load_unlocked()
            count = len(threads)
            if count:
                self._save_unlocked({})
            return count


class PiActiveTurn:
    """Handle for aborting an in-flight Pi RPC subprocess cleanly."""

    def __init__(self, proc: subprocess.Popen[bytes], job_obj: _WinJobObject) -> None:
        self.proc = proc
        self.job_obj = job_obj
        self._stdin_lock = threading.Lock()
        self.aborted = False

    def send_command(self, payload: dict[str, Any]) -> bool:
        raw = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        with self._stdin_lock:
            stdin = self.proc.stdin
            if stdin is None or stdin.closed:
                return False
            try:
                stdin.write(raw)
                stdin.flush()
                return True
            except OSError:
                return False

    def request_abort(self) -> None:
        self.aborted = True
        self.send_command({"id": f"abort-{uuid.uuid4().hex[:8]}", "type": "abort"})

    def close_stdin(self) -> None:
        with self._stdin_lock:
            stdin = self.proc.stdin
            if stdin is not None and not stdin.closed:
                try:
                    stdin.close()
                except OSError:
                    pass

    def shutdown_process(self, *, grace_sec: float = 2.0) -> None:
        self.close_stdin()
        try:
            self.proc.wait(timeout=grace_sec)
            self.job_obj.terminate_and_close()
            return
        except subprocess.TimeoutExpired:
            pass
        if os.name == "nt":
            self.job_obj.terminate_and_close()
        try:
            self.proc.terminate()
            self.proc.wait(timeout=2.0)
        except Exception:
            try:
                self.proc.kill()
                self.proc.wait(timeout=2.0)
            except Exception:
                pass
        finally:
            self.job_obj.terminate_and_close()


def _extract_text(content: Any) -> str:
    if isinstance(content, dict):
        content = content.get("content", [content] if "type" in content else content.get("text"))
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for block in content:
        if isinstance(block, dict) and block.get("type") == "text":
            txt = block.get("text")
            if isinstance(txt, str) and txt:
                parts.append(txt)
    return "".join(parts)


def _normalize_pi_usage(raw: Any) -> dict[str, int] | None:
    if not isinstance(raw, dict):
        return None
    inp = int(raw.get("input") or 0)
    out = int(raw.get("output") or 0)
    cache_read = int(raw.get("cacheRead") or 0)
    cache_write = int(raw.get("cacheWrite") or 0)
    total = int(raw.get("totalTokens") or (inp + out + cache_read + cache_write))
    if not any((inp, out, cache_read, cache_write, total)):
        return None
    return {
        "input_tokens": inp,
        "cached_input_tokens": cache_read,
        "output_tokens": out,
        "reasoning_output_tokens": 0,
        "total_tokens": total,
    }


def _pi_tool_to_progress_item(
    tool_call_id: str,
    tool_name: str,
    args: dict[str, Any] | None,
    *,
    is_error: bool = False,
    duration_ms: int | None = None,
) -> dict[str, Any]:
    name = (tool_name or "").strip().lower()
    a = args if isinstance(args, dict) else {}
    status = "failed" if is_error else "completed"
    base: dict[str, Any] = {"id": tool_call_id or f"pi-tool-{uuid.uuid4().hex[:8]}", "status": status}
    if isinstance(duration_ms, int):
        base["durationMs"] = duration_ms

    if name in ("bash", "powershell"):
        cmd = str(a.get("command") or a.get("cmd") or name)
        return {**base, "type": "commandExecution", "command": cmd}
    if name in ("edit", "write"):
        path = str(a.get("path") or a.get("file_path") or "")
        return {
            **base,
            "type": "fileChange",
            "changes": [{"path": path, "kind": {"type": "update" if name == "edit" else "add"}}] if path else [],
        }
    if name in ("read", "grep", "find", "ls"):
        path = str(a.get("path") or a.get("pattern") or "")
        return {
            **base,
            "type": "commandExecution",
            "command": f"{name} {path}".strip(),
            "commandActions": [{"type": "read" if name == "read" else "search" if name == "grep" else "listFiles", "path": path, "query": str(a.get("pattern") or "")}],
        }
    return {**base, "type": "mcpToolCall", "server": "pi", "tool": tool_name or "tool"}


def _sum_usage(acc: dict[str, int] | None, add: dict[str, int] | None) -> dict[str, int] | None:
    if not add:
        return acc
    if not acc:
        return dict(add)
    return {k: acc.get(k, 0) + add.get(k, 0) for k in add}


def build_pi_rpc_args(
    runtime: dict[str, Any],
    *,
    provider: str,
    model: str,
    thinking_level: str,
    sandbox: str,
    allow_tools: bool,
    session_file: Path,
    agent_dir: Path,
) -> list[str]:
    cmd = [
        *build_pi_launch_cmd(runtime),
        "--mode", "rpc",
        "--provider", provider,
        "--model", model,
        "--thinking", thinking_level,
        "--agent-dir", str(agent_dir),
        "--session", str(session_file),
        "--no-extensions",
        "--no-mcp",
        "--no-skills",
        "--no-prompt-templates",
        "--no-themes",
        "--no-approve",
        "--offline",
    ]
    if not allow_tools:
        cmd.append("--no-tools")
    elif sandbox == "read-only":
        cmd.extend(["--tools", "read,grep,find,ls"])
    else:
        shell_tool = "bash" if (os.name != "nt" or runtime.get("git_bash")) else "powershell"
        cmd.extend(["--tools", f"read,write,edit,{shell_tool},grep,find,ls"])
    return cmd


def run_pi_turn(
    *,
    prompt: str,
    cwd: str,
    sandbox: str,
    model: str,
    reasoning_effort: str | None,
    codex_home: Path,
    account_id: str,
    thread_store: PiThreadStore,
    thread_id: str | None = None,
    allow_tools: bool = True,
    timeout_sec: float = 600.0,
    session_key: str | None = None,
    progress_cb: Any = None,
    milestone_cb: Any = None,
    progress_snapshot_cb: Any = None,
    on_thread_ready: Callable[[str, Path], None] | None = None,
    check_cancelled: Callable[[], bool] | None = None,
    on_register_active: Callable[[str, PiActiveTurn], None] | None = None,
    on_unregister_active: Callable[[str], None] | None = None,
    home_dir: Path | None = None,
    profile_fingerprint: str | None = None,
    allow_api_key: bool = False,
    custom_provider: str | None = None,
    router_base_url: str | None = None,
    router_token: str | None = None,
    binding_mode: str = "follow_global",
) -> dict[str, Any]:
    if not os.path.isdir(cwd):
        raise ValueError(f"Working directory does not exist: {cwd}")

    runtime = find_pi_runtime(home_dir=home_dir)
    if not runtime["installed"]:
        raise RuntimeError(
            "PI_NOT_CONFIGURED: Pi Agent is not installed. Click '一键配置 Pi Agent' in the AGY-Codex panel or switch execution engine back to Codex."
        )
    if runtime.get("cli_js") and not runtime.get("node_ok"):
        raise RuntimeError(
            f"PI_NOT_CONFIGURED: Node.js >= 22.19.0 is required for Pi Agent (found: {runtime.get('node_version') or 'none'})."
        )

    clean_custom_provider = custom_provider.strip() if isinstance(custom_provider, str) and custom_provider.strip() else None
    ephemeral_router_dir: Path | None = None
    routed_pool = bool(router_base_url and not clean_custom_provider and binding_mode != "pinned")
    thinking_level = map_reasoning_to_pi_thinking(reasoning_effort)
    thread_reused = bool(thread_id)
    if thread_id:
        validate_pi_thread_id(thread_id)
        existing_meta = thread_store.get(thread_id)
        if existing_meta is None:
            raise ValueError(f"Pi thread '{thread_id}' not found.")
        owner_account = existing_meta.get("account_id")
        resolved_owner = owner_account.strip() if isinstance(owner_account, str) and owner_account.strip() else "default"
        owner_is_custom = resolved_owner.startswith("pi_provider:")
        target_is_custom = str(account_id or "").startswith("pi_provider:")
        if owner_is_custom != target_is_custom or (owner_is_custom and resolved_owner != account_id):
            raise ValueError(
                f"THREAD_PROVIDER_MISMATCH: Pi thread '{thread_id}' belongs to '{resolved_owner}', "
                f"not '{account_id}'."
            )
        if not (routed_pool and not existing_meta.get("pinned")):
            if resolved_owner != account_id:
                raise ValueError(
                    f"THREAD_ACCOUNT_MISMATCH: Pi thread '{thread_id}' belongs to Codex account '{resolved_owner}', "
                    f"not '{account_id}'. Switch back to '{resolved_owner}' or start a new thread."
                )
            owner_fp = existing_meta.get("profile_fingerprint")
            if profile_fingerprint and isinstance(owner_fp, str) and owner_fp and owner_fp != profile_fingerprint:
                raise ValueError(
                    f"THREAD_ACCOUNT_MISMATCH: Pi thread '{thread_id}' belongs to a different Codex login identity "
                    f"for account '{account_id}'. Start a new thread."
                )
        session_file = thread_store.session_file_for(thread_id)
        if not session_file.is_file():
            raise RuntimeError(f"Pi session file missing for thread '{thread_id}': {session_file}")
        tid = thread_id
    else:
        tid = f"pi_{uuid.uuid4().hex[:20]}"
        session_file = thread_store.session_file_for(tid)
        existing_meta = None

    if clean_custom_provider:
        provider = clean_custom_provider
        agent_dir = default_user_pi_agent_dir(home_dir)
    elif router_base_url:
        router_res = ensure_pi_router_agent_dir(
            router_token or uuid.uuid4().hex[:12],
            router_base_url,
            home_dir=home_dir,
        )
        provider = str(router_res.get("provider") or "openai-codex")
        agent_dir = Path(router_res["agent_dir"])
        ephemeral_router_dir = agent_dir
    else:
        auth_res = sync_codex_auth_to_pi(codex_home, account_id, home_dir=home_dir)
        if not auth_res["ok"]:
            raise RuntimeError(f"PI_AUTH_REQUIRED: {auth_res.get('error') or 'Codex authentication unavailable for Pi Agent.'}")
        provider = str(auth_res.get("provider") or "openai-codex")
        agent_dir = Path(auth_res["agent_dir"])

    turn_id = f"pi_turn_{uuid.uuid4().hex[:16]}"
    if allow_api_key:
        env = os.environ.copy()
    else:
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper() not in {"OPENAI_API_KEY", "CODEX_API_KEY"}
        }
    env["PI_CODING_AGENT_DIR"] = str(agent_dir)
    env["PI_OFFLINE"] = "1"
    if router_base_url:
        merge_no_proxy_env(env)
    if not clean_custom_provider:
        env["CODEX_HOME"] = str(codex_home)

    t0 = time.monotonic()
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    active: PiActiveTurn | None = None

    stderr_lines: deque[str] = deque(maxlen=60)
    event_queue: queue.Queue[dict[str, Any] | None] = queue.Queue()

    def _read_stderr() -> None:
        stream = proc.stderr
        if stream is None:
            return
        try:
            while raw := stream.readline():
                stderr_lines.append(redact_sensitive_text(raw.decode("utf-8", errors="replace").rstrip("\r\n")))
        except Exception:
            pass
        finally:
            stream.close()

    def _read_stdout() -> None:
        stream = proc.stdout
        if stream is None:
            return
        buf = bytearray()
        try:
            while True:
                chunk = stream.read1(8192) if hasattr(stream, "read1") else stream.readline()
                if not chunk:
                    break
                buf.extend(chunk)
                while True:
                    idx = buf.find(b"\n")
                    if idx < 0:
                        break
                    raw_line = bytes(buf[:idx]).rstrip(b"\r")
                    del buf[: idx + 1]
                    if not raw_line:
                        continue
                    try:
                        rec = json.loads(raw_line.decode("utf-8"))
                        if isinstance(rec, dict):
                            event_queue.put(rec)
                    except (UnicodeDecodeError, ValueError):
                        stderr_lines.append(redact_sensitive_text(raw_line.decode("utf-8", errors="replace")[:200]))
            if buf:
                raw_line = bytes(buf).rstrip(b"\r")
                if raw_line:
                    try:
                        rec = json.loads(raw_line.decode("utf-8"))
                        if isinstance(rec, dict):
                            event_queue.put(rec)
                    except (UnicodeDecodeError, ValueError):
                        pass
        finally:
            stream.close()
            event_queue.put(None)

    stderr_thread = threading.Thread(target=_read_stderr, daemon=True)
    stdout_thread = threading.Thread(target=_read_stdout, daemon=True)

    tracker = TurnProgressTracker(cwd) if progress_snapshot_cb is not None else None
    last_publish = 0.0

    def publish_progress(best_effort: bool = False) -> None:
        nonlocal last_publish
        if tracker is None or progress_snapshot_cb is None:
            return
        snap = tracker.snapshot()
        last_publish = time.monotonic()
        try:
            progress_snapshot_cb(snap)
        except Exception:
            if not best_effort:
                raise

    prompt_req_id = f"prompt-{uuid.uuid4().hex[:8]}"
    prompt_accepted = False
    settled = False
    aborted = False
    last_error: str | None = None
    last_assistant_text = ""
    delta_text_chunks: list[str] = []
    turn_usage: dict[str, int] | None = None
    msg_index = 0
    registered = False
    now = time.time()
    meta = {
        **(existing_meta or {}),
        "session_key": session_key,
        "account_id": account_id,
        "routed": routed_pool or bool((existing_meta or {}).get("routed")),
        "pinned": binding_mode == "pinned",
        **({"profile_fingerprint": profile_fingerprint} if profile_fingerprint else {}),
        "model": model,
        "reasoning_effort": thinking_level,
        "model_provider": provider,
        "sandbox": sandbox,
        "cwd": cwd,
        "session_file": str(session_file),
        "created_at": (existing_meta or {}).get("created_at", now),
        "last_used": now,
        "turn_count": int((existing_meta or {}).get("turn_count", 0)),
        "status": "running",
    }
    try:
        thread_store.upsert(tid, meta)
        if on_thread_ready is not None:
            on_thread_ready(tid, session_file)
        cmd = build_pi_rpc_args(
            runtime, provider=provider, model=model, thinking_level=thinking_level,
            sandbox=sandbox, allow_tools=allow_tools, session_file=session_file, agent_dir=agent_dir,
        )
        proc = subprocess.Popen(
            cmd, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, creationflags=creationflags,
        )
        job_obj = _WinJobObject()
        active = PiActiveTurn(proc, job_obj)
        if not job_obj.assign(proc) and os.name == "nt" and os.environ.get("PI_ALLOW_UNBOUND_JOB") != "1":
            proc.kill()
            raise RuntimeError("Failed to bind Pi Agent subprocess to Windows Job Object.")
        stderr_thread.start()
        stdout_thread.start()
        if on_register_active is not None:
            registered = True
            on_register_active(turn_id, active)
        if progress_cb:
            progress_cb(tid, turn_id, model, thinking_level, "running", "pi:starting")
        if not active.send_command({"id": prompt_req_id, "type": "prompt", "message": prompt}):
            raise RuntimeError("Failed to send prompt to Pi Agent RPC process.")

        last_activity = time.monotonic()
        while True:
            if check_cancelled and check_cancelled():
                if not active.aborted:
                    active.request_abort()
                aborted = True
                raise RuntimeError("PI_TURN_CANCELLED: Task cancelled by user.")

            elapsed_idle = time.monotonic() - last_activity
            if elapsed_idle > timeout_sec:
                active.request_abort()
                raise TimeoutError(f"Pi Agent turn timed out after {int(timeout_sec)}s of inactivity.")

            try:
                rec = event_queue.get(timeout=0.25)
            except queue.Empty:
                if proc.poll() is not None and event_queue.empty():
                    break
                continue

            if rec is None:
                break

            last_activity = time.monotonic()
            rtype = rec.get("type")

            if rtype == "response" and rec.get("id") == prompt_req_id:
                if not rec.get("success"):
                    err = str(rec.get("error") or "Pi RPC prompt failed.")
                    raise RuntimeError(err)
                prompt_accepted = True
                data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
                if data.get("disposition") == "handled":
                    settled = True
                    break
                continue

            if rtype == "tool_execution_start":
                tc_id = str(rec.get("toolCallId") or "")
                tname = str(rec.get("toolName") or "tool")
                targs = rec.get("args") if isinstance(rec.get("args"), dict) else {}
                if tracker is not None:
                    tracker.on_item_started(_pi_tool_to_progress_item(tc_id, tname, targs))
                    publish_progress()
                if progress_cb:
                    progress_cb(tid, turn_id, model, thinking_level, "running", f"pi:{tname}")
                if milestone_cb:
                    milestone_cb("tool_start", tname)
                continue

            if rtype == "tool_execution_end":
                tc_id = str(rec.get("toolCallId") or "")
                tname = str(rec.get("toolName") or "tool")
                targs = rec.get("args") if isinstance(rec.get("args"), dict) else {}
                is_err = bool(rec.get("isError"))
                dur = rec.get("durationMs") if isinstance(rec.get("durationMs"), int) else None
                if tracker is not None:
                    tracker.on_item_completed(_pi_tool_to_progress_item(tc_id, tname, targs, is_error=is_err, duration_ms=dur))
                    publish_progress()
                continue

            if rtype == "message_update":
                ame = rec.get("assistantMessageEvent")
                if isinstance(ame, dict):
                    atype = ame.get("type")
                    if atype == "text_delta" and isinstance(ame.get("delta"), str):
                        delta_text_chunks.append(ame["delta"])
                        if tracker is not None:
                            tracker.on_agent_message_delta(f"pi_msg_{msg_index}", ame["delta"])
                            if last_activity - last_publish >= 0.25:
                                publish_progress()
                    elif atype == "thinking_delta" and isinstance(ame.get("delta"), str):
                        if tracker is not None:
                            tracker.on_reasoning_summary_delta(f"pi_think_{msg_index}", 0, ame["delta"])
                            if last_activity - last_publish >= 0.25:
                                publish_progress()
                continue

            if rtype == "message_end":
                msg = rec.get("message")
                if isinstance(msg, dict) and msg.get("role") == "assistant":
                    msg_index += 1
                    extracted = _extract_text(msg.get("content"))
                    if extracted:
                        last_assistant_text = extracted
                        delta_text_chunks.clear()
                    # Deduplicated per-final-message usage aggregation.
                    msg_usage = _normalize_pi_usage(msg.get("usage"))
                    if msg_usage:
                        turn_usage = _sum_usage(turn_usage, msg_usage)
                        if tracker is not None:
                            tracker.on_token_usage({"total": turn_usage, "last": msg_usage}, thread_reused=False)
                            publish_progress()
                    stop_reason = str(msg.get("stopReason") or "").lower()
                    if stop_reason in ("error", "aborted"):
                        err_msg = str(msg.get("errorMessage") or "").strip()
                        if stop_reason == "aborted":
                            aborted = True
                        last_error = err_msg or f"Pi Agent stopped with reason: {stop_reason}"
                    else:
                        last_error = None
                continue

            if rtype == "compaction_end":
                if tracker is not None:
                    tracker.on_thread_compacted()
                    publish_progress()
                continue

            if rtype == "auto_retry_start":
                err_msg = str(rec.get("errorMessage") or "").strip()
                if progress_cb:
                    progress_cb(tid, turn_id, model, thinking_level, "running", f"pi:retrying ({err_msg[:60]})")
                continue

            if rtype == "auto_retry_end" and not rec.get("success"):
                final_err = str(rec.get("finalError") or "").strip()
                if final_err:
                    last_error = final_err
                continue

            if rtype == "agent_settled":
                settled = True
                if rec.get("aborted"):
                    aborted = True
                break

        if not settled:
            stderr_tail = "\n".join(stderr_lines).strip()
            if last_error:
                raise RuntimeError(last_error)
            if not prompt_accepted:
                raise RuntimeError(f"Pi Agent exited before accepting prompt (exit={proc.poll()}): {stderr_tail[-400:]}")
            raise RuntimeError(f"Pi Agent exited unexpectedly before settling (exit={proc.poll()}): {stderr_tail[-400:]}")
        if aborted:
            raise RuntimeError(last_error or "Pi Agent turn aborted.")
        if last_error:
            raise RuntimeError(last_error)

        output_text = last_assistant_text or "".join(delta_text_chunks)
        thread_store.upsert(tid, {
            **meta, "status": "completed", "last_used": time.time(), "turn_count": meta["turn_count"] + 1,
        })

        reported_model = f"{clean_custom_provider}/{model}" if clean_custom_provider else model
        return {
            "status": "completed",
            "engine": "pi",
            "account_id": account_id,
            "thread_id": tid,
            "turn_id": turn_id,
            "model": reported_model,
            "model_provider": provider,
            "reasoning_effort": thinking_level,
            "sandbox": sandbox,
            "cwd": cwd,
            "duration_ms": int((time.monotonic() - t0) * 1000),
            "token_usage": turn_usage,
            "token_usage_scope": "turn" if turn_usage else None,
            "text": output_text,
        }
    except BaseException as exc:
        exc.pi_thread_id = tid
        exc.pi_session_file = str(session_file)
        exc.partial_output = "".join(delta_text_chunks) or last_assistant_text
        try:
            thread_store.upsert(tid, {**meta, "status": "interrupted", "last_used": time.time()})
        except OSError:
            pass  # Preserve the original turn error if the store itself is unavailable.
        raise
    finally:
        if active is not None:
            active.shutdown_process(grace_sec=2.0)
        if stdout_thread.ident is not None:
            stdout_thread.join(timeout=1.5)
        if stderr_thread.ident is not None:
            stderr_thread.join(timeout=1.0)
        if registered and on_unregister_active is not None:
            on_unregister_active(turn_id)
        if ephemeral_router_dir is not None:
            cleanup_pi_router_agent_dir(ephemeral_router_dir, home_dir=home_dir)
        publish_progress(best_effort=True)
