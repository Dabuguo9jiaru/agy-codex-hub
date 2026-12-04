"""Persistent official OpenAI Codex app-server client."""

from __future__ import annotations

import atexit
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
from queue import Empty, Queue
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Literal
import uuid

from codex_mcp.__version__ import __version__
from codex_mcp.discovery import find_codex_exe, read_codex_defaults
from codex_mcp.git_audit import (
    _git_root,
    collect_review_context,
    capture_git_baseline,
    compute_git_delta,
    get_git_status_map,
    normalize_rel_path,
    paths_overlap,
)
from codex_mcp.prefs import (
    DEFAULT_PRIMARY_MODEL,
    adopt_session_override,
    _resolve_project_directory,
    normalize_project_key,
    read_prefs,
    write_prefs,
)
from codex_mcp.routing import EXECUTION_TRACKS, audit_track_compliance, get_routing_policy, validate_direct_scope
from codex_mcp.telemetry import TelemetryStore, _normalize_token_usage


DEFAULT_HIGH_COST_MODEL_TOKENS = ("astra",)
DEFAULT_QUOTA_WARN_PERCENT = 80
_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".svg"}


_ITEM_LABELS = {
    "commandExecution": "command execution",
    "fileChange": "file changes",
    "reasoning": "reasoning",
    "agentMessage": "agent message",
    "mcpToolCall": "MCP tool call",
    "dynamicToolCall": "dynamic tool call",
    "webSearch": "web search",
    "plan": "plan",
}

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _resolve_timeout(explicit: float | None, fallback: float) -> float:
    if explicit is not None:
        return max(10.0, float(explicit))
    raw = os.environ.get("CODEX_DEFAULT_TIMEOUT_SEC", "").strip()
    if raw:
        try:
            parsed = float(raw)
            if parsed >= 10.0:
                return parsed
        except ValueError:
            pass
    return fallback


class _PendingRequest:
    def __init__(self) -> None:
        self.event = threading.Event()
        self.response: dict[str, Any] | None = None


class CodexAppServerClient:
    """Thread-safe persistent wrapper around official `codex app-server --stdio`."""

    def __init__(self, codex_exe: str | None = None) -> None:
        self._explicit_exe = codex_exe
        self._resolved_exe: str | None = None
        self._proc: subprocess.Popen[str] | None = None
        self._lifecycle_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._next_id = 1
        self._pending: dict[int, _PendingRequest] = {}
        self._thread_queues: dict[str, Queue[dict[str, Any] | None]] = {}
        self._threads: dict[str, dict[str, Any]] = {}
        self._thread_locks: dict[str, threading.Lock] = {}
        self._thread_lock_users: dict[str, int] = {}
        self._active_write_scopes: dict[str, tuple[str, list[str] | None]] = {}
        self._stderr_tail: deque[str] = deque(maxlen=60)
        self._stderr_thread: threading.Thread | None = None
        self._jobs: dict[str, dict[str, Any]] = {}
        self._user_agent: str | None = None
        self._account: dict[str, Any] = {}
        self._ask_cwd: str | None = None
        self._quota_cache: tuple[float, dict[str, Any]] | None = None
        self._quota_refreshing = False
        self._reset_credit_lock = threading.RLock()
        self.telemetry = TelemetryStore()
        self._quota_cache_path = self.telemetry.path.parent / "codex-mcp-quota-cache.json"
        self._load_quota_disk_cache()
        atexit.register(self.shutdown)

    @property
    def codex_exe(self) -> str:
        if not self._resolved_exe or not os.path.isfile(self._resolved_exe):
            self._resolved_exe = find_codex_exe(self._explicit_exe)
        return self._resolved_exe

    def _get_ask_cwd(self) -> str:
        if self._ask_cwd and os.path.isdir(self._ask_cwd):
            return self._ask_cwd
        self._ask_cwd = tempfile.mkdtemp(prefix="codex-mcp-ask-")
        return self._ask_cwd

    def _allow_api_key(self) -> bool:
        return os.environ.get("CODEX_ALLOW_API_KEY", "").strip().lower() in {"1", "true", "yes"}

    @property
    def _prefs_path(self) -> Path:
        return self.telemetry.path.parent / "codex-mcp-dev-prefs.json"

    def _with_effective_prefs(self, prefs: dict[str, Any]) -> dict[str, Any]:
        fallback = os.environ.get("CODEX_PRIMARY_MODEL", "").strip() or DEFAULT_PRIMARY_MODEL
        primary = prefs["auto_primary_model"].strip() or fallback
        if prefs["mode"] == "manual":
            primary = prefs["manual_model"].strip() or primary
        return {**prefs, "primary_model": primary, "effective_mode": prefs["mode"]}

    def get_prefs(self, session_key: str | None = None) -> dict[str, Any]:
        return self._with_effective_prefs(read_prefs(self._prefs_path, session_key=session_key))

    def adopt_session_override(self, source_key: str, target_key: str) -> dict[str, Any]:
        return self._with_effective_prefs(adopt_session_override(
            self._prefs_path, source_key=source_key, target_key=target_key
        ))

    def set_prefs(
        self,
        updates: dict[str, Any],
        session_key: str | None = None,
        reset_session_override: bool = False,
    ) -> dict[str, Any]:
        return self._with_effective_prefs(write_prefs(
            self._prefs_path, updates, session_key=session_key, reset_session_override=reset_session_override
        ))

    @staticmethod
    def _ensure_codex_enabled(prefs: dict[str, Any], session_key: str | None = None) -> None:
        if prefs["codex_enabled"] is False:
            raise RuntimeError("CODEX_DISABLED: Codex is disabled for this session/global configuration.")

    def _high_cost_tokens(self) -> tuple[str, ...]:
        raw = os.environ.get("CODEX_HIGH_COST_MODELS", "").strip()
        if not raw:
            return DEFAULT_HIGH_COST_MODEL_TOKENS
        return tuple(tok.strip().lower() for tok in raw.split(",") if tok.strip())

    def _quota_warn_threshold(self) -> int:
        raw = os.environ.get("CODEX_QUOTA_WARN_PERCENT", "").strip()
        if raw:
            try:
                val = int(raw)
                if 1 <= val <= 100:
                    return val
            except ValueError:
                pass
        return DEFAULT_QUOTA_WARN_PERCENT

    def _resolve_execution_options(
        self,
        model: str | None,
        reasoning_effort: str | None,
        *,
        stage: Literal["plan", "execute", "review"],
        prefs: dict[str, Any],
        allow_high_cost_model: bool = False,
    ) -> tuple[str, str | None]:
        primary = prefs["primary_model"]
        if prefs["mode"] == "manual":
            return primary, prefs["manual_reasoning_effort"]

        default_model = (prefs["auto_review_model"].strip() or primary) if stage == "review" else primary
        chosen = self._guard_auto_model((model or "").strip() or default_model, prefs, allow_high_cost_model)
        effort = prefs["auto_effort_by_stage"][stage] if reasoning_effort is None else reasoning_effort
        return chosen, effort

    def _guard_auto_model(self, chosen: str, prefs: dict[str, Any], allow_high_cost_model: bool) -> str:
        user_models = {prefs["auto_primary_model"].strip(), prefs["auto_review_model"].strip()}
        if (
            prefs["block_high_cost_models"]
            and chosen not in user_models
            and not allow_high_cost_model
            and any(token in chosen.lower() for token in self._high_cost_tokens())
        ):
            primary = prefs["primary_model"]
            raise ValueError(
                f"Model '{chosen}' is blocked by Plus 5h quota guard (high-cost model). "
                f"Use '{primary}' and tune 'reasoning_effort' (low/medium/high/xhigh) by task difficulty, "
                "or pass allow_high_cost_model=true to explicitly override."
            )
        return chosen

    def _build_quota_warning(self) -> dict[str, Any] | None:
        cached = self.get_cached_rate_limits()
        if not isinstance(cached, dict) or not cached.get("available"):
            return None
        primary = cached.get("primary")
        if not isinstance(primary, dict):
            return None
        used = int(primary.get("used_percent") or 0)
        rem = int(primary.get("remaining_percent") if primary.get("remaining_percent") is not None else max(0, 100 - used))
        threshold = self._quota_warn_threshold()
        if used < threshold:
            return None
        return {
            "window": "5h",
            "used_percent": used,
            "remaining_percent": rem,
            "resets_at": primary.get("resets_at"),
            "threshold_percent": threshold,
            "message": (
                f"Codex 5h quota used {used}% (remaining {rem}%). "
                "Keep simple tasks on Gemini 4 Neon and reserve Codex for medium reviews or complex tasks; "
                "select reasoning_effort according to task complexity."
            ),
        }

    @staticmethod
    def _workspace_write_scope(cwd: str, allowed_paths: list[str] | None) -> tuple[str, list[str] | None]:
        root = os.path.normcase(os.path.realpath(_git_root(cwd) or cwd))
        norm_allowed = [normalize_rel_path(p) for p in (allowed_paths or []) if normalize_rel_path(p)] or None
        return root, norm_allowed

    def _check_write_scope_locked(self, root: str, allowed_paths: list[str] | None) -> None:
        for active_root, active_paths in self._active_write_scopes.values():
            if active_root == root and paths_overlap(active_paths, allowed_paths):
                raise RuntimeError(
                    f"Workspace write conflict in '{root}': an active write task owns scope "
                    f"{active_paths or ['<entire repo>']}, which overlaps with requested scope "
                    f"{allowed_paths or ['<entire repo>']}. Wait for completion or pass disjoint allowed_paths."
                )

    @contextmanager
    def _write_scope_guard(
        self,
        cwd: str,
        sandbox: str,
        allowed_paths: list[str] | None,
    ) -> Iterator[None]:
        if sandbox != "workspace-write":
            yield
            return
        root, norm_allowed = self._workspace_write_scope(cwd, allowed_paths)
        token = uuid.uuid4().hex
        with self._state_lock:
            self._check_write_scope_locked(root, norm_allowed)
            self._active_write_scopes[token] = (root, norm_allowed)
        try:
            yield
        finally:
            with self._state_lock:
                self._active_write_scopes.pop(token, None)

    @staticmethod
    def _augment_scoped_prompt(
        prompt: str,
        allowed_paths: list[str] | None,
        forbidden_paths: list[str] | None,
    ) -> str:
        lines: list[str] = []
        if allowed_paths:
            lines.append(f"- Allowed write scope (do NOT modify files outside these paths): {', '.join(allowed_paths)}")
        if forbidden_paths:
            lines.append(f"- Forbidden paths (NEVER modify): {', '.join(forbidden_paths)}")
        if not lines:
            return prompt
        return prompt.rstrip() + "\n\n[Workspace Scope Guard]\n" + "\n".join(lines)

    @staticmethod
    def _parse_review_response(text: str) -> dict[str, Any]:
        stripped = (text or "").strip()
        candidates = [stripped]
        fence_start = stripped.find("```json")
        if fence_start != -1:
            body_start = fence_start + len("```json")
            fence_end = stripped.find("```", body_start)
            if fence_end != -1:
                candidates.append(stripped[body_start:fence_end].strip())
        elif not stripped.startswith(("{", "[")):
            first_brace = stripped.find("{")
            last_brace = stripped.rfind("}")
            if first_brace != -1 and last_brace > first_brace:
                candidates.append(stripped[first_brace : last_brace + 1])

        def reject_json_constant(value: str) -> Any:
            raise ValueError(f"Invalid JSON constant: {value}")

        for candidate in candidates:
            try:
                parsed = json.loads(candidate, parse_constant=reject_json_constant)
            except (ValueError, RecursionError):
                continue
            if not isinstance(parsed, dict):
                break
            verdict = parsed.get("verdict")
            blockers = parsed.get("blockers")
            suggestions = parsed.get("suggestions")
            summary = parsed.get("summary")
            if (
                verdict not in ("pass", "fail")
                or not isinstance(blockers, list)
                or not isinstance(suggestions, list)
                or not isinstance(summary, str)
                or not summary.strip()
            ):
                break
            return {
                "verdict": "fail" if blockers else verdict,
                "blockers": blockers,
                "suggestions": suggestions,
                "summary": summary.strip(),
                "structured": True,
            }

        return {
            "verdict": "fail",
            "blockers": [],
            "suggestions": [],
            "summary": stripped[:600],
            "structured": False,
        }

    def _build_env(self) -> dict[str, str]:
        if self._allow_api_key():
            return dict(os.environ)
        return {
            k: v
            for k, v in os.environ.items()
            if k.upper() not in {"OPENAI_API_KEY", "CODEX_API_KEY"}
        }

    def _send_json(self, payload: dict[str, Any]) -> None:
        line = json.dumps(payload, ensure_ascii=True)
        with self._write_lock:
            proc = self._proc
            if proc is None or proc.stdin is None or proc.poll() is not None:
                raise self._app_server_error("Codex app-server process is not running.")
            try:
                proc.stdin.write(line + "\n")
                proc.stdin.flush()
            except (OSError, ValueError) as exc:
                raise self._app_server_error("Codex app-server connection closed while writing.") from exc

    def _app_server_error(self, message: str, stderr_tail: deque[str] | None = None) -> RuntimeError:
        with self._state_lock:
            tail = "\n".join(self._stderr_tail if stderr_tail is None else stderr_tail)
        if tail:
            message += f"\nCodex app-server stderr:\n{tail}"
        return RuntimeError(message)

    def _read_stderr(self, proc: subprocess.Popen[str], tail: deque[str]) -> None:
        assert proc.stderr is not None
        with proc.stderr:
            for line in proc.stderr:
                with self._state_lock:
                    tail.append(line.rstrip())

    def _reader_loop(self, proc: subprocess.Popen[str], stderr_thread: threading.Thread) -> None:
        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                if self._proc is not proc:
                    break
                raw_line = raw_line.strip()
                if not raw_line:
                    continue
                try:
                    event = json.loads(raw_line)
                except ValueError:
                    continue

                if "method" in event and "id" in event:
                    try:
                        self._send_json(
                            {
                                "id": event["id"],
                                "error": {
                                    "code": -32601,
                                    "message": "Server requests are disabled.",
                                },
                            }
                        )
                    except RuntimeError:
                        break
                    continue

                if "id" in event and "method" not in event:
                    req_id = event["id"]
                    with self._state_lock:
                        pending = self._pending.get(req_id)
                    if pending is not None:
                        pending.response = event
                        pending.event.set()
                    continue

                params = event.get("params") or {}
                thread_id = params.get("threadId")
                if thread_id:
                    with self._state_lock:
                        queue = self._thread_queues.get(thread_id)
                    if queue is not None:
                        queue.put(event)
        finally:
            stderr_thread.join(timeout=0.5)
            with self._state_lock:
                if self._proc is proc:
                    self._notify_disconnected_locked()

    def _notify_disconnected_locked(self) -> None:
        for pending in self._pending.values():
            pending.event.set()
        for queue in self._thread_queues.values():
            queue.put(None)

    def _request(self, method: str, params: dict[str, Any], timeout_sec: float = 30.0) -> dict[str, Any]:
        with self._state_lock:
            req_id = self._next_id
            self._next_id += 1
            pending = _PendingRequest()
            self._pending[req_id] = pending
            stderr_tail = self._stderr_tail

        try:
            self._send_json({"id": req_id, "method": method, "params": params})
            if not pending.event.wait(timeout=timeout_sec):
                raise RuntimeError(f"Codex {method} timed out after {timeout_sec:.0f}s.")
            if pending.response is None:
                raise self._app_server_error(f"Codex app-server closed while waiting for {method}.", stderr_tail)
            if "error" in pending.response:
                err = pending.response["error"]
                raise RuntimeError(f"Codex {method} failed: {err.get('message', err)}")
            return pending.response.get("result") or {}
        finally:
            with self._state_lock:
                self._pending.pop(req_id, None)

    def ensure_started(self) -> None:
        with self._lifecycle_lock:
            if self._proc is not None and self._proc.poll() is None:
                return
            self._start_locked()

    def _start_locked(self) -> None:
        self._terminate_proc_locked()
        with self._state_lock:
            self._clear_threads_locked()
            self._thread_queues.clear()
            self._stderr_tail = deque(maxlen=60)
        self._user_agent = None
        self._account = {}
        exe = self.codex_exe
        env = self._build_env()
        try:
            proc = subprocess.Popen(
                [exe, "app-server", "--stdio"],
                cwd=str(Path.home()),
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except OSError as exc:
            raise self._app_server_error(f"Could not start Codex app-server: {exc}") from exc
        self._proc = proc
        stderr_thread = threading.Thread(target=self._read_stderr, args=(proc, self._stderr_tail), daemon=True)
        self._stderr_thread = stderr_thread
        stderr_thread.start()
        threading.Thread(target=self._reader_loop, args=(proc, stderr_thread), daemon=True).start()

        try:
            init_res = self._request(
                "initialize",
                {"clientInfo": {"name": "codex_mcp", "version": __version__}},
                timeout_sec=20.0,
            )
            self._user_agent = init_res.get("userAgent")
            self._send_json({"method": "initialized"})

            acct_res = self._request("account/read", {"refreshToken": False}, timeout_sec=15.0)
            account = acct_res.get("account") or {}
            if not self._allow_api_key() and account.get("type") != "chatgpt":
                raise RuntimeError(
                    "Codex app-server did not report an active ChatGPT login. Run `codex login` first."
                )
            self._account = account
        except Exception as exc:
            self._terminate_proc_locked()
            message = str(exc).partition("\nCodex app-server stderr:\n")[0]
            raise self._app_server_error(message) from exc

    def _terminate_proc_locked(self) -> None:
        with self._state_lock:
            proc = self._proc
            self._proc = None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
        except (OSError, subprocess.SubprocessError):
            try:
                proc.kill()
                proc.wait(timeout=2)
            except (OSError, subprocess.SubprocessError):
                pass
        finally:
            if self._stderr_thread is not None:
                self._stderr_thread.join(timeout=0.5)
                self._stderr_thread = None
            with self._state_lock:
                self._notify_disconnected_locked()
            for stream in (proc.stdin, proc.stdout):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass

    def shutdown(self) -> None:
        with self._lifecycle_lock:
            self._terminate_proc_locked()
            with self._state_lock:
                self._clear_threads_locked()
        if self._ask_cwd and os.path.isdir(self._ask_cwd):
            shutil.rmtree(self._ask_cwd, ignore_errors=True)
            self._ask_cwd = None

    def list_models(self, session_key: str | None = None) -> dict[str, Any]:
        prefs = self.get_prefs(session_key=session_key)
        defaults = read_codex_defaults()
        configured = {
            "configured_default_model": defaults.get("default_model"),
            "configured_default_reasoning_effort": defaults.get("default_reasoning_effort"),
            "user_prefs": prefs,
            "routing_policy": get_routing_policy(),
            "codex_enabled": prefs["codex_enabled"],
        }
        if prefs["codex_enabled"] is False:
            return {
                **configured,
                "codex_exe": self._resolved_exe,
                "user_agent": self._user_agent,
                "account": {"type": self._account.get("type"), "plan_type": self._account.get("planType")},
                "models": [],
            }
        self.ensure_started()
        live = self._request("model/list", {}, timeout_sec=15.0)
        cached = defaults.get("cached_models") or {}

        models: list[dict[str, Any]] = []
        for entry in live.get("data") or []:
            model_id = entry.get("id") or entry.get("model")
            if not model_id:
                continue
            cache_meta = cached.get(model_id) or {}
            supported = cache_meta.get("supported_reasoning_levels") or [
                lvl.get("effort")
                for lvl in (entry.get("supportedReasoningEfforts") or [])
                if lvl.get("effort")
            ]
            models.append(
                {
                    "id": model_id,
                    "display_name": entry.get("displayName") or cache_meta.get("display_name") or model_id,
                    "description": entry.get("description") or cache_meta.get("description") or "",
                    "default_reasoning_effort": (
                        entry.get("defaultReasoningEffort")
                        or cache_meta.get("default_reasoning_level")
                    ),
                    "supported_reasoning_efforts": supported,
                    "is_cli_default": bool(entry.get("isDefault")),
                    "is_configured_default": model_id == defaults.get("default_model"),
                }
            )

        return {
            **configured,
            "codex_exe": self.codex_exe,
            "user_agent": self._user_agent,
            "account": {
                "type": self._account.get("type"),
                "plan_type": self._account.get("planType"),
            },
            "models": models,
        }

    def run_doctor(self) -> dict[str, Any]:
        defaults = read_codex_defaults()
        allow_api_key = self._allow_api_key()
        report: dict[str, Any] = {
            "ok": False,
            "server_version": __version__,
            "python_version": sys.version.split()[0],
            "protocol": "codex app-server --stdio",
            "official_binary": True,
            "external_proxy": False,
            "telemetry_storage": "local_jsonl",
            "auth_mode": "api_key" if allow_api_key else "chatgpt_official",
            "codex_exe": None,
            "user_agent": None,
            "account": {},
            "configured_default_model": defaults.get("default_model"),
            "configured_default_reasoning_effort": defaults.get("default_reasoning_effort"),
            "model_count": 0,
            "ui_bundles": {},
        }
        errors = []
        if sys.version_info < (3, 11):
            errors.append("Python 3.11 or newer is required.")

        for name in ("sidebar", "dashboard"):
            path = _PROJECT_ROOT / "ui" / "dist" / f"{name}.html"
            exists = False
            size = 0
            try:
                info = path.stat()
                exists = stat.S_ISREG(info.st_mode)
                if exists:
                    size = info.st_size
            except OSError:
                pass
            report["ui_bundles"][name] = {"path": str(path), "exists": exists, "size_bytes": size}
            if not size:
                errors.append(f"UI bundle is missing or empty: {path}")

        try:
            report["codex_exe"] = self.codex_exe
            self.ensure_started()
            models = self.list_models()
            for key in ("user_agent", "account", "configured_default_model", "configured_default_reasoning_effort"):
                report[key] = models[key]
            report["model_count"] = len(models["models"])
            acct_type = (report["account"] or {}).get("type")
            if acct_type == "chatgpt":
                report["auth_mode"] = "chatgpt_official"
            elif allow_api_key:
                report["auth_mode"] = "api_key"
        except (OSError, RuntimeError) as exc:
            errors.append(str(exc))

        report["ok"] = not errors
        if errors:
            report["errors"] = errors
        return report

    @contextmanager
    def _thread_turn_lock(self, thread_id: str | None) -> Iterator[None]:
        if not thread_id:
            yield
            return
        with self._state_lock:
            lock = self._thread_locks.get(thread_id)
            if lock is None:
                lock = self._thread_locks[thread_id] = threading.Lock()
            self._thread_lock_users[thread_id] = self._thread_lock_users.get(thread_id, 0) + 1
        try:
            with lock:
                yield
        finally:
            with self._state_lock:
                self._thread_lock_users[thread_id] -= 1
                if not self._thread_lock_users[thread_id]:
                    del self._thread_lock_users[thread_id]
                    if thread_id not in self._threads:
                        self._thread_locks.pop(thread_id, None)

    def _clear_threads_locked(self) -> None:
        self._threads.clear()
        for thread_id in self._thread_locks.keys() - self._thread_lock_users.keys():
            del self._thread_locks[thread_id]

    @staticmethod
    def _thread_sandbox(response: dict[str, Any]) -> str | None:
        sandbox = response.get("sandbox")
        if isinstance(sandbox, dict):
            sandbox = sandbox.get("type")
        return sandbox if isinstance(sandbox, str) else None

    def _resume_thread(self, thread_id: str) -> dict[str, Any]:
        with self._state_lock:
            tracked = self._threads.get(thread_id)
            if tracked is not None:
                return dict(tracked)
        self.ensure_started()
        try:
            resumed = self._request("thread/resume", {"threadId": thread_id}, timeout_sec=15.0)
        except RuntimeError as exc:
            raise RuntimeError(
                f"Thread '{thread_id}' is not active or could not be resumed: {exc}"
            ) from exc
        meta = {
            "thread_id": thread_id,
            "model": resumed.get("model"),
            "reasoning_effort": resumed.get("reasoningEffort"),
            "model_provider": resumed.get("modelProvider"),
            "sandbox": self._thread_sandbox(resumed),
            "cwd": resumed.get("cwd") or (resumed.get("thread") or {}).get("cwd"),
            "created_at": time.time(),
            "last_used": time.time(),
            "turn_count": 0,
        }
        with self._state_lock:
            self._threads[thread_id] = meta
        return dict(meta)

    def _get_thread_metadata(self, thread_id: str) -> dict[str, Any]:
        with self._state_lock:
            tracked = self._threads.get(thread_id)
            if tracked is not None:
                return dict(tracked)
        with self._thread_turn_lock(thread_id):
            return self._resume_thread(thread_id)

    @staticmethod
    def _check_thread_workspace(thread_id: str, thread_cwd: str | None, cwd: str) -> None:
        if not thread_cwd:
            raise ValueError(f"Thread '{thread_id}' did not report a working directory.")
        if _resolve_project_directory(cwd) == _resolve_project_directory(thread_cwd):
            return
        if normalize_project_key(cwd) != normalize_project_key(thread_cwd):
            raise ValueError(f"cwd conflicts with thread '{thread_id}' working directory: {thread_cwd}")

    @staticmethod
    def _check_read_only_thread(thread_id: str, meta: dict[str, Any]) -> None:
        sandbox = meta.get("sandbox")
        if sandbox not in ("read-only", "readOnly"):
            raise ValueError(f"Thread '{thread_id}' must use a read-only sandbox to continue a read-only turn.")

    def _start_or_resume_thread(
        self,
        *,
        cwd: str,
        sandbox: str,
        model: str | None,
        reasoning_effort: str | None,
        thread_id: str | None,
    ) -> tuple[str, dict[str, Any]]:
        if thread_id:
            return thread_id, self._resume_thread(thread_id)

        params: dict[str, Any] = {
            "cwd": cwd,
            "sandbox": sandbox,
            "approvalPolicy": "never",
            "ephemeral": False,
        }
        if model:
            params["model"] = model
        if reasoning_effort:
            params["config"] = {"model_reasoning_effort": reasoning_effort}

        started = self._request("thread/start", params, timeout_sec=20.0)
        new_tid = (started.get("thread") or {}).get("id")
        if not new_tid:
            raise RuntimeError("Codex thread/start did not return a thread id.")

        reported_sandbox = self._thread_sandbox(started)
        meta = {
            "thread_id": new_tid,
            "model": started.get("model"),
            "reasoning_effort": started.get("reasoningEffort"),
            "model_provider": started.get("modelProvider"),
            "sandbox": reported_sandbox,
            "cwd": started.get("cwd") or (started.get("thread") or {}).get("cwd") or cwd,
            "created_at": time.time(),
            "last_used": time.time(),
            "turn_count": 0,
        }
        with self._state_lock:
            self._threads[new_tid] = meta
        return new_tid, dict(meta)

    def _execute_turn(
        self,
        *,
        prompt: str,
        cwd: str,
        sandbox: str,
        model: str | None = None,
        reasoning_effort: str | None = None,
        thread_id: str | None = None,
        timeout_sec: float = 180.0,
        progress_cb: Any = None,
        milestone_cb: Any = None,
        before_turn: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        if not os.path.isdir(cwd):
            raise ValueError(f"Working directory does not exist: {cwd}")

        if before_turn is not None:
            before_turn()
        self.ensure_started()
        t0 = time.monotonic()
        tid, meta = self._start_or_resume_thread(
            cwd=cwd,
            sandbox=sandbox,
            model=model,
            reasoning_effort=reasoning_effort,
            thread_id=thread_id,
        )
        if thread_id:
            self._check_thread_workspace(thread_id, meta.get("cwd"), cwd)
            if sandbox == "read-only":
                self._check_read_only_thread(thread_id, meta)

        with self._thread_turn_lock(tid if not thread_id else None):
            return self._run_turn(
                tid, meta, prompt, cwd, sandbox, model, reasoning_effort, timeout_sec, t0, progress_cb, milestone_cb,
                before_turn=before_turn,
            )

    def _run_turn(
        self,
        tid: str,
        meta: dict[str, Any],
        prompt: str,
        cwd: str,
        sandbox: str,
        model: str | None,
        reasoning_effort: str | None,
        timeout_sec: float,
        t0: float,
        progress_cb: Any,
        milestone_cb: Any,
        *,
        before_turn: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        effective_model = model or meta.get("model")
        effective_effort = reasoning_effort or meta.get("reasoning_effort")

        event_queue: Queue[dict[str, Any] | None] = Queue()
        with self._state_lock:
            self._thread_queues[tid] = event_queue
            stderr_tail = self._stderr_tail

        turn_id: str | None = None
        token_usage: dict[str, int] | None = None
        try:
            if progress_cb:
                progress_cb(tid, None, effective_model, effective_effort, "inProgress", "thread ready")
            turn_params: dict[str, Any] = {
                "threadId": tid,
                "input": [{"type": "text", "text": prompt}],
            }
            if model:
                turn_params["model"] = model
            if reasoning_effort:
                turn_params["effort"] = reasoning_effort

            if before_turn is not None:
                before_turn()
            turn_res = self._request("turn/start", turn_params, timeout_sec=20.0)
            turn_id = (turn_res.get("turn") or {}).get("id")
            if progress_cb:
                progress_cb(tid, turn_id, effective_model, effective_effort, "inProgress", "running")

            final_messages: list[str] = []
            all_messages: list[str] = []
            idle_timeout = max(10.0, float(timeout_sec))
            hard_cap = max(idle_timeout * 3.0, 3600.0)
            turn_started = time.monotonic()
            last_activity = turn_started
            last_step = "running"

            while True:
                now = time.monotonic()
                idle_remaining = (last_activity + idle_timeout) - now
                hard_remaining = (turn_started + hard_cap) - now
                remaining = min(idle_remaining, hard_remaining)
                if remaining <= 0:
                    self._try_interrupt(tid, turn_id)
                    reason = (
                        f"Codex turn exceeded hard limit of {hard_cap:.0f}s"
                        if hard_remaining <= 0
                        else f"Codex turn timed out after {idle_timeout:.0f}s without progress"
                    )
                    raise RuntimeError(f"{reason} (thread_id={tid}, last_step={last_step}).")
                try:
                    event = event_queue.get(timeout=remaining)
                except Empty:
                    self._try_interrupt(tid, turn_id)
                    now = time.monotonic()
                    reason = (
                        f"Codex turn exceeded hard limit of {hard_cap:.0f}s"
                        if (turn_started + hard_cap) - now <= 0
                        else f"Codex turn timed out after {idle_timeout:.0f}s without progress"
                    )
                    raise RuntimeError(f"{reason} (thread_id={tid}, last_step={last_step}).") from None

                if event is None:
                    raise self._app_server_error("Codex app-server connection closed during turn.", stderr_tail)

                method = event.get("method")
                params = event.get("params") or {}
                if turn_id and params.get("turnId", turn_id) != turn_id:
                    continue
                item = params.get("item") or {}

                if method == "thread/tokenUsage/updated":
                    last_activity = time.monotonic()
                    tu = params.get("tokenUsage") or {}
                    normalized = _normalize_token_usage(tu.get("last") or tu.get("total"))
                    if normalized is not None:
                        token_usage = normalized
                elif method in {"item/started", "item/completed"}:
                    last_activity = time.monotonic()
                    kind = item.get("type")
                    if not kind:
                        continue
                    completed = method == "item/completed"
                    item_label = _ITEM_LABELS.get(kind, kind)
                    label = f"{'Completed' if completed else 'Started'} {item_label}"
                    if completed and kind == "agentMessage":
                        text = item.get("text") or ""
                        if text:
                            all_messages.append(text)
                            if item.get("phase") == "final_answer":
                                final_messages.append(text)
                            label = text[:200]
                    last_step = label[:120]
                    if progress_cb:
                        progress_cb(tid, turn_id, effective_model, effective_effort, "inProgress", label)
                    if milestone_cb:
                        milestone_cb(kind, label)
                elif method == "turn/completed":
                    turn = params.get("turn") or {}
                    if turn_id and turn.get("id") and turn.get("id") != turn_id:
                        continue
                    status = turn.get("status")
                    if status != "completed":
                        err = turn.get("error") or status
                        raise RuntimeError(f"Codex turn did not complete cleanly: {err}")

                    output_text = "\n\n".join(final_messages or all_messages).strip()
                    if not output_text:
                        raise RuntimeError("Codex completed the turn without returning any text.")

                    with self._state_lock:
                        if tid in self._threads:
                            self._threads[tid]["model"] = effective_model
                            self._threads[tid]["reasoning_effort"] = effective_effort
                            self._threads[tid]["last_used"] = time.time()
                            self._threads[tid]["turn_count"] = self._threads[tid].get("turn_count", 0) + 1

                    return {
                        "status": "completed",
                        "thread_id": tid,
                        "turn_id": turn.get("id") or turn_id,
                        "model": effective_model,
                        "reasoning_effort": effective_effort,
                        "sandbox": meta.get("sandbox") or sandbox,
                        "cwd": cwd,
                        "duration_ms": int((time.monotonic() - t0) * 1000),
                        "token_usage": token_usage,
                        "text": output_text,
                    }
        finally:
            with self._state_lock:
                if self._thread_queues.get(tid) is event_queue:
                    self._thread_queues.pop(tid)

    def _try_interrupt(self, thread_id: str, turn_id: str | None) -> None:
        if not turn_id:
            return
        try:
            self._request("turn/interrupt", {"threadId": thread_id, "turnId": turn_id}, timeout_sec=5.0)
        except RuntimeError:
            pass

    def ask(
        self,
        *,
        prompt: str,
        model: str | None = None,
        reasoning_effort: str | None = None,
        thread_id: str | None = None,
        cwd: str | None = None,
        allow_high_cost_model: bool = False,
        timeout_sec: float | None = None,
        session_key: str | None = None,
    ) -> dict[str, Any]:
        prefs = self.get_prefs(session_key=session_key)
        self._ensure_codex_enabled(prefs, session_key)
        if thread_id:
            tracked = self._get_thread_metadata(thread_id)
            self._check_read_only_thread(thread_id, tracked)
            thread_cwd = tracked.get("cwd")
            if not thread_cwd:
                raise RuntimeError(f"Thread '{thread_id}' did not report a working directory.")
            if cwd is not None and _resolve_project_directory(cwd) != _resolve_project_directory(thread_cwd):
                raise ValueError(f"cwd conflicts with thread '{thread_id}' working directory: {thread_cwd}")
            cwd = thread_cwd

        guarded_model, reasoning_effort = self._resolve_execution_options(
            model, reasoning_effort, stage="plan", prefs=prefs, allow_high_cost_model=allow_high_cost_model
        )
        effective_timeout = _resolve_timeout(timeout_sec, 600.0)
        target_cwd = cwd or self._get_ask_cwd()
        defaults = read_codex_defaults()
        call_id = self.telemetry.start_call(
            tool="codex_ask",
            session_key=prefs["session_key"],
            model=guarded_model,
            reasoning_effort=reasoning_effort or defaults.get("default_reasoning_effort"),
            sandbox="read-only",
            cwd=target_cwd,
            prompt=prompt,
            thread_id=thread_id,
        )
        t0 = time.monotonic()

        def _on_progress(tid: str, _turn_id: str | None, m: str | None, e: str | None, _st: str, note: str | None) -> None:
            self.telemetry.update_call(call_id, thread_id=tid, model=m, reasoning_effort=e, progress_note=note)

        try:
            with self._thread_turn_lock(thread_id):
                res = self._execute_turn(
                    prompt=prompt,
                    cwd=target_cwd,
                    sandbox="read-only",
                    model=guarded_model,
                    reasoning_effort=reasoning_effort,
                    thread_id=thread_id,
                    timeout_sec=effective_timeout,
                    progress_cb=_on_progress,
                    milestone_cb=lambda kind, label: self.telemetry.record_step(call_id, kind, label),
                )
            quota_warning = self._build_quota_warning()
            if quota_warning:
                res["quota_warning"] = quota_warning
            self.telemetry.finish_call(
                call_id,
                status="completed",
                model=res.get("model"),
                reasoning_effort=res.get("reasoning_effort"),
                sandbox=res.get("sandbox"),
                cwd=res.get("cwd"),
                thread_id=res.get("thread_id"),
                duration_ms=res.get("duration_ms", 0),
                token_usage=res.get("token_usage"),
                summary_preview=res.get("text", ""),
            )
            return res
        except Exception as exc:
            self.telemetry.finish_call(
                call_id,
                status="failed",
                duration_ms=int((time.monotonic() - t0) * 1000),
                error=str(exc),
            )
            raise

    def run_task(
        self,
        *,
        prompt: str,
        cwd: str,
        model: str | None = None,
        reasoning_effort: str | None = None,
        sandbox: str = "workspace-write",
        thread_id: str | None = None,
        allowed_paths: list[str] | None = None,
        forbidden_paths: list[str] | None = None,
        task_tier: str = "complex",
        allow_high_cost_model: bool = False,
        timeout_sec: float | None = None,
        session_key: str | None = None,
        execution_track: str | None = None,
        progress_cb: Any = None,
        milestone_cb: Any = None,
        _telemetry_tool: str = "codex_run_task",
        _job_id: str | None = None,
        _execution_options: tuple[str, str | None] | None = None,
    ) -> dict[str, Any]:
        prefs = self.get_prefs(session_key=session_key)
        self._ensure_codex_enabled(prefs, session_key)
        if sandbox not in {"read-only", "workspace-write"}:
            raise ValueError("sandbox must be 'read-only' or 'workspace-write'.")
        if execution_track is not None and execution_track not in EXECUTION_TRACKS:
            raise ValueError(f"Invalid execution_track: {execution_track!r}")
        if execution_track == "direct" and allowed_paths:
            validate_direct_scope(cwd, allowed_paths)
        if task_tier not in {"simple", "medium", "complex"}:
            raise ValueError("task_tier must be 'simple', 'medium', or 'complex'.")
        if thread_id:
            self._check_thread_workspace(thread_id, self._get_thread_metadata(thread_id).get("cwd"), cwd)
        guarded_model, reasoning_effort = _execution_options or self._resolve_execution_options(
            model, reasoning_effort, stage="execute", prefs=prefs, allow_high_cost_model=allow_high_cost_model
        )
        effective_timeout = _resolve_timeout(timeout_sec, 900.0)
        effective_prompt = self._augment_scoped_prompt(prompt, allowed_paths, forbidden_paths)

        defaults = read_codex_defaults()
        call_id = self.telemetry.start_call(
            tool=_telemetry_tool,
            session_key=prefs["session_key"],
            model=guarded_model,
            reasoning_effort=reasoning_effort or defaults.get("default_reasoning_effort"),
            sandbox=sandbox,
            cwd=cwd,
            prompt=prompt,
            thread_id=thread_id,
            job_id=_job_id,
            execution_track=execution_track,
        )
        t0 = time.monotonic()

        def _combined_progress(tid: str, turn_id: str | None, m: str | None, e: str | None, st: str, note: str | None) -> None:
            self.telemetry.update_call(call_id, thread_id=tid, model=m, reasoning_effort=e, progress_note=note)
            if progress_cb:
                progress_cb(tid, turn_id, m, e, st, note)

        def _combined_milestone(kind: str, label: str) -> None:
            self.telemetry.record_step(call_id, kind, label)
            if milestone_cb:
                milestone_cb(kind, label)

        def _recheck_enabled() -> None:
            self._ensure_codex_enabled(self.get_prefs(session_key=session_key), session_key)

        before_map = None
        delta: dict[str, Any] = {}

        def _audit_workspace() -> dict[str, Any]:
            return compute_git_delta(
                cwd,
                before_map,
                allowed_paths=allowed_paths,
                forbidden_paths=forbidden_paths,
                exact_allowed_files=execution_track == "direct",
            )

        try:
            with self._write_scope_guard(cwd, sandbox, allowed_paths), self._thread_turn_lock(thread_id):
                before_map = capture_git_baseline(cwd)
                try:
                    result = self._execute_turn(
                        prompt=effective_prompt,
                        cwd=cwd,
                        sandbox=sandbox,
                        model=guarded_model,
                        reasoning_effort=reasoning_effort,
                        thread_id=thread_id,
                        timeout_sec=effective_timeout,
                        progress_cb=_combined_progress,
                        milestone_cb=_combined_milestone,
                        before_turn=_recheck_enabled if _job_id is not None else None,
                    )
                    delta = _audit_workspace()
                except Exception:
                    if execution_track is not None and before_map is not None:
                        try:
                            delta = _audit_workspace()
                        except Exception:
                            delta = {"is_git_repo": True, "audit_complete": False}
                    raise
                result.update(delta)
            if execution_track is not None:
                result["track_audit"] = audit_track_compliance(execution_track, result)
            track_audit = result.get("track_audit", {})
            quota_warning = self._build_quota_warning()
            if quota_warning:
                result["quota_warning"] = quota_warning
            self.telemetry.finish_call(
                call_id,
                status="completed",
                model=result.get("model"),
                reasoning_effort=result.get("reasoning_effort"),
                sandbox=result.get("sandbox"),
                cwd=result.get("cwd"),
                thread_id=result.get("thread_id"),
                duration_ms=result.get("duration_ms", 0),
                token_usage=result.get("token_usage"),
                summary_preview=result.get("text", ""),
                execution_track=track_audit.get("effective_track"),
                track_reasons=track_audit.get("reason_codes"),
                changed_files=result.get("changed_files"),
                diff_stat=result.get("diff_stat", ""),
            )
            return result
        except Exception as exc:
            failed_audit: dict[str, Any] = {}
            if execution_track is not None and delta:
                try:
                    failed_audit = audit_track_compliance(execution_track, delta)
                except Exception:
                    pass  # Preserve the original task error if auditing also fails.
            self.telemetry.finish_call(
                call_id,
                status="failed",
                duration_ms=int((time.monotonic() - t0) * 1000),
                error=str(exc),
                changed_files=delta.get("changed_files"),
                diff_stat=delta.get("diff_stat", ""),
                execution_track=failed_audit.get("effective_track"),
                track_reasons=failed_audit.get("reason_codes"),
            )
            raise

    def start_task(
        self,
        *,
        prompt: str,
        cwd: str,
        model: str | None = None,
        reasoning_effort: str | None = None,
        sandbox: str = "workspace-write",
        thread_id: str | None = None,
        allowed_paths: list[str] | None = None,
        forbidden_paths: list[str] | None = None,
        task_tier: str = "complex",
        allow_high_cost_model: bool = False,
        timeout_sec: float | None = None,
        session_key: str | None = None,
        execution_track: str | None = None,
    ) -> dict[str, Any]:
        prefs = self.get_prefs(session_key=session_key)
        self._ensure_codex_enabled(prefs, session_key)
        if not os.path.isdir(cwd):
            raise ValueError(f"Working directory does not exist: {cwd}")
        if sandbox not in {"read-only", "workspace-write"}:
            raise ValueError("sandbox must be 'read-only' or 'workspace-write'.")
        if execution_track is not None and execution_track not in EXECUTION_TRACKS:
            raise ValueError(f"Invalid execution_track: {execution_track!r}")
        if execution_track == "direct" and allowed_paths:
            validate_direct_scope(cwd, allowed_paths)
        if task_tier not in {"simple", "medium", "complex"}:
            raise ValueError("task_tier must be 'simple', 'medium', or 'complex'.")
        if thread_id:
            self._check_thread_workspace(thread_id, self._get_thread_metadata(thread_id).get("cwd"), cwd)
        guarded_model, reasoning_effort = self._resolve_execution_options(
            model, reasoning_effort, stage="execute", prefs=prefs, allow_high_cost_model=allow_high_cost_model
        )
        if sandbox == "workspace-write":
            root, norm_allowed = self._workspace_write_scope(cwd, allowed_paths)
            with self._state_lock:
                self._check_write_scope_locked(root, norm_allowed)
        effective_timeout = _resolve_timeout(timeout_sec, 1800.0)

        defaults = read_codex_defaults()
        expected_model = guarded_model
        expected_effort = reasoning_effort or defaults.get("default_reasoning_effort")
        job_id = uuid.uuid4().hex[:10]

        job: dict[str, Any] = {
            "job_id": job_id,
            "status": "running",
            "cwd": cwd,
            "sandbox": sandbox,
            "model": expected_model,
            "reasoning_effort": expected_effort,
            "thread_id": thread_id,
            "turn_id": None,
            "allowed_paths": list(allowed_paths or []),
            "forbidden_paths": list(forbidden_paths or []),
            "started_at": time.monotonic(),
            "progress_note": "starting",
            "steps": [],
            "result": None,
            "error": None,
        }
        with self._state_lock:
            self._jobs[job_id] = job

        def _on_progress(tid: str, turn_id: str | None, m: str | None, e: str | None, st: str, note: str | None) -> None:
            with self._state_lock:
                j = self._jobs.get(job_id)
                if not j:
                    return
                j["thread_id"] = tid
                if turn_id:
                    j["turn_id"] = turn_id
                if m:
                    j["model"] = m
                if e:
                    j["reasoning_effort"] = e
                if note:
                    j["progress_note"] = note

        def _on_milestone(kind: str, label: str) -> None:
            with self._state_lock:
                j = self._jobs.get(job_id)
                if not j:
                    return
                steps: list[dict[str, str]] = j["steps"]
                steps.append(
                    {"ts": datetime.now().astimezone().isoformat(timespec="seconds"), "kind": kind, "label": label}
                )
                del steps[:-12]

        def _worker() -> None:
            try:
                res = self.run_task(
                    prompt=prompt,
                    cwd=cwd,
                    sandbox=sandbox,
                    thread_id=thread_id,
                    allowed_paths=allowed_paths,
                    forbidden_paths=forbidden_paths,
                    timeout_sec=effective_timeout,
                    session_key=session_key,
                    progress_cb=_on_progress,
                    milestone_cb=_on_milestone,
                    execution_track=execution_track,
                    _telemetry_tool="codex_start_task",
                    _job_id=job_id,
                    _execution_options=(guarded_model, reasoning_effort),
                )
                with self._state_lock:
                    j = self._jobs.get(job_id)
                    if j and j["status"] != "cancelled":
                        j["status"] = "completed"
                        j["model"] = res.get("model")
                        j["reasoning_effort"] = res.get("reasoning_effort")
                        j["thread_id"] = res.get("thread_id")
                        j["turn_id"] = res.get("turn_id")
                        j["result"] = res
            except Exception as exc:
                with self._state_lock:
                    j = self._jobs.get(job_id)
                    if j and j["status"] != "cancelled":
                        j["status"] = "failed"
                        j["error"] = str(exc)

        threading.Thread(target=_worker, daemon=True).start()
        response: dict[str, Any] = {
            "job_id": job_id,
            "status": "running",
            "model": expected_model,
            "reasoning_effort": expected_effort,
            "sandbox": sandbox,
            "thread_id": thread_id,
            "cwd": cwd,
            "allowed_paths": list(allowed_paths or []),
            "forbidden_paths": list(forbidden_paths or []),
            "progress_note": "starting",
            "steps": [],
        }
        quota_warning = self._build_quota_warning()
        if quota_warning:
            response["quota_warning"] = quota_warning
        return response

    def review(
        self,
        *,
        cwd: str,
        acceptance_criteria: str,
        paths: list[str] | None = None,
        base_ref: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        allow_high_cost_model: bool = False,
        review_round: int = 1,
        timeout_sec: float | None = None,
        session_key: str | None = None,
    ) -> dict[str, Any]:
        """Run an isolated read-only final review in a brand-new thread against acceptance criteria."""
        prefs = self.get_prefs(session_key=session_key)
        self._ensure_codex_enabled(prefs, session_key)
        if not os.path.isdir(cwd):
            raise ValueError(f"Working directory does not exist: {cwd}")
        if review_round < 1 or review_round > 2:
            raise ValueError("review_round must be 1 or 2 (max 2 review rounds; escalate to user/Planner if still failing).")
        guarded_model, reasoning_effort = self._resolve_execution_options(
            model,
            reasoning_effort,
            stage="review",
            prefs=prefs,
            allow_high_cost_model=allow_high_cost_model,
        )
        effective_timeout = _resolve_timeout(timeout_sec, 600.0)

        context = collect_review_context(cwd, base_ref=base_ref, paths=paths)
        status_block = "\n".join(context["status_lines"]) or "(working tree clean or non-git directory)"
        untracked_sections: list[str] = []
        for item in context["untracked_files"]:
            untracked_sections.append(f"### Untracked: {item['path']}\n```\n{item['preview']}\n```")
        untracked_block = "\n\n".join(untracked_sections) if untracked_sections else "(none)"

        review_prompt = (
            "你是独立只读终审专家（只看不改，严禁修改任何文件）。\n"
            f"当前为第 {review_round}/2 轮终审。请对照下方验收标准，逐条审查本次全部改动（包括 git diff 与未跟踪的新文件），"
            "必要时可在只读模式下检查相关源码文件以确认事实。\n\n"
            "问题严格分为两级：\n"
            "1. blockers（【挡上线】）：会导致算错钱、丢数据、越权、破坏约定接口、发错消息、功能明显未满足验收标准或引发发布事故，且必须讲清触发条件与具体文件位置。\n"
            "2. suggestions（【建议】）：代码风格、可维护性或锦上添花的优化项，不挡上线。\n\n"
            "请务必输出一个合法 JSON 代码块（```json ... ```），结构严格如下：\n"
            "{\n"
            '  "verdict": "pass" | "fail",\n'
            '  "summary": "一句话中文结论",\n'
            '  "blockers": [{"title": "...", "file": "...", "trigger": "...", "detail": "..."}],\n'
            '  "suggestions": [{"title": "...", "file": "...", "detail": "..."}]\n'
            "}\n"
            "规则：只要 blockers 非空，verdict 必须为 \"fail\"；若无 blockers，verdict 必须为 \"pass\"。\n\n"
            f"## 验收标准\n{acceptance_criteria.strip()}\n\n"
            f"## 审查范围（paths）\n{', '.join(paths) if paths else '全量工作区改动'}\n\n"
            f"## Git Status\n{status_block}\n\n"
            f"## Git Diff Stat\n{context['diff_stat'] or '(empty)'}\n\n"
            f"## Git Diff\n```diff\n{context['diff_text'] or '(empty)'}\n```\n\n"
            f"## 未跟踪新文件预览\n{untracked_block}\n"
        )

        defaults = read_codex_defaults()
        call_id = self.telemetry.start_call(
            tool="codex_review",
            session_key=prefs["session_key"],
            model=guarded_model,
            reasoning_effort=reasoning_effort or defaults.get("default_reasoning_effort"),
            sandbox="read-only",
            cwd=cwd,
            prompt=f"[Review round {review_round}/2] {acceptance_criteria}",
            thread_id=None,
        )
        t0 = time.monotonic()

        def _on_progress(tid: str, _turn_id: str | None, m: str | None, e: str | None, _st: str, note: str | None) -> None:
            self.telemetry.update_call(call_id, thread_id=tid, model=m, reasoning_effort=e, progress_note=note)

        try:
            res = self._execute_turn(
                prompt=review_prompt,
                cwd=cwd,
                sandbox="read-only",
                model=guarded_model,
                reasoning_effort=reasoning_effort,
                thread_id=None,
                timeout_sec=effective_timeout,
                progress_cb=_on_progress,
                milestone_cb=lambda kind, label: self.telemetry.record_step(call_id, kind, label),
            )
            parsed = self._parse_review_response(res.get("text", ""))
            res.update(
                {
                    "verdict": parsed["verdict"],
                    "blockers": parsed["blockers"],
                    "suggestions": parsed["suggestions"],
                    "review_summary": parsed["summary"],
                    "structured_review": parsed["structured"],
                    "review_round": review_round,
                    "max_rounds": 2,
                    "is_git_repo": context["is_git_repo"],
                    "reviewed_status_count": len(context["status_lines"]),
                    "untracked_files_count": len(context["untracked_files"]),
                    "context_truncated": context["truncated"],
                }
            )
            quota_warning = self._build_quota_warning()
            if quota_warning:
                res["quota_warning"] = quota_warning
            self.telemetry.finish_call(
                call_id,
                status="completed",
                model=res.get("model"),
                reasoning_effort=res.get("reasoning_effort"),
                sandbox="read-only",
                cwd=res.get("cwd"),
                thread_id=res.get("thread_id"),
                duration_ms=res.get("duration_ms", 0),
                token_usage=res.get("token_usage"),
                summary_preview=f"[{parsed['verdict'].upper()}] {parsed['summary'] or res.get('text', '')}",
            )
            return res
        except Exception as exc:
            self.telemetry.finish_call(
                call_id,
                status="failed",
                duration_ms=int((time.monotonic() - t0) * 1000),
                error=str(exc),
            )
            raise

    def generate_image(
        self,
        *,
        prompt: str,
        cwd: str,
        output_dir: str = "images",
        variants: int = 2,
        purpose: str = "illustration",
        model: str | None = None,
        reasoning_effort: str | None = None,
        allow_high_cost_model: bool = False,
        timeout_sec: float | None = None,
        session_key: str | None = None,
    ) -> dict[str, Any]:
        """Optional Codex image generation wrapper for Step 3 (reference) and Step 7 (illustration)."""
        prefs = self.get_prefs(session_key=session_key)
        self._ensure_codex_enabled(prefs, session_key)
        if not os.path.isdir(cwd):
            raise ValueError(f"Working directory does not exist: {cwd}")
        if variants < 1 or variants > 4:
            raise ValueError("variants must be between 1 and 4.")
        if purpose not in {"reference", "illustration"}:
            raise ValueError("purpose must be 'reference' or 'illustration'.")

        norm_out = normalize_rel_path(output_dir) or "images"
        if norm_out.startswith("..") or "/../" in f"/{norm_out}/":
            raise ValueError("output_dir must stay inside cwd.")
        base_real = Path(cwd).resolve()
        target_dir = (base_real / norm_out).resolve()
        try:
            target_dir.relative_to(base_real)
        except ValueError as exc:
            raise ValueError("output_dir must stay inside cwd.") from exc
        guarded_model, reasoning_effort = self._resolve_execution_options(
            model, reasoning_effort, stage="execute", prefs=prefs, allow_high_cost_model=allow_high_cost_model
        )
        target_dir.mkdir(parents=True, exist_ok=True)
        effective_timeout = _resolve_timeout(timeout_sec, 600.0)

        def _snapshot_images() -> dict[str, tuple[int, int]]:
            snap: dict[str, tuple[int, int]] = {}
            if not target_dir.is_dir():
                return snap
            for item in target_dir.rglob("*"):
                if item.is_file() and item.suffix.lower() in _IMAGE_EXTENSIONS:
                    st = item.stat()
                    snap[str(item.relative_to(base_real)).replace("\\", "/")] = (st.st_mtime_ns, st.st_size)
            return snap

        before_imgs = _snapshot_images()
        purpose_label = "参考图（用于确认风格与方向）" if purpose == "reference" else "正式配图（用于页面/交付物）"
        img_prompt = (
            f"请使用你的图片生成能力生成 {variants} 版{purpose_label}，保存到相对目录 `./{norm_out}/`，"
            "文件名使用简洁的英文（如 `hero_v1.png`）。\n"
            "若当前运行环境或账号不具备本地图片生成能力，请直接明确说明不可用，严禁伪造空文件或占位图。\n"
            f"完成后用中文逐张列出生成图片的相对路径与一句说明。\n\n画面要求：\n{prompt.strip()}"
        )

        defaults = read_codex_defaults()
        call_id = self.telemetry.start_call(
            tool="codex_generate_image",
            session_key=prefs["session_key"],
            model=guarded_model,
            reasoning_effort=reasoning_effort or defaults.get("default_reasoning_effort"),
            sandbox="workspace-write",
            cwd=cwd,
            prompt=f"[{purpose}] {prompt}",
            thread_id=None,
        )
        t0 = time.monotonic()

        def _on_progress(tid: str, _turn_id: str | None, m: str | None, e: str | None, _st: str, note: str | None) -> None:
            self.telemetry.update_call(call_id, thread_id=tid, model=m, reasoning_effort=e, progress_note=note)

        try:
            with self._write_scope_guard(cwd, "workspace-write", [norm_out]):
                res = self._execute_turn(
                    prompt=img_prompt,
                    cwd=cwd,
                    sandbox="workspace-write",
                    model=guarded_model,
                    reasoning_effort=reasoning_effort,
                    thread_id=None,
                    timeout_sec=effective_timeout,
                    progress_cb=_on_progress,
                    milestone_cb=lambda kind, label: self.telemetry.record_step(call_id, kind, label),
                )
            after_imgs = _snapshot_images()
            generated_files = sorted(
                path for path, sig in after_imgs.items() if before_imgs.get(path) != sig
            )
            res["purpose"] = purpose
            res["output_dir"] = norm_out
            res["generated_files"] = generated_files
            if not generated_files:
                res["fallback_hint"] = (
                    "No new image files were written by Codex. You can switch to Antigravity's built-in "
                    "image-generator subagent (zero Codex 5h quota cost)."
                )
            quota_warning = self._build_quota_warning()
            if quota_warning:
                res["quota_warning"] = quota_warning
            self.telemetry.finish_call(
                call_id,
                status="completed",
                model=res.get("model"),
                reasoning_effort=res.get("reasoning_effort"),
                sandbox="workspace-write",
                cwd=res.get("cwd"),
                thread_id=res.get("thread_id"),
                duration_ms=res.get("duration_ms", 0),
                token_usage=res.get("token_usage"),
                summary_preview=res.get("text", ""),
            )
            return res
        except Exception as exc:
            self.telemetry.finish_call(
                call_id,
                status="failed",
                duration_ms=int((time.monotonic() - t0) * 1000),
                error=str(exc),
            )
            raise

    def task_status(self, job_id: str) -> dict[str, Any]:
        with self._state_lock:
            job = self._jobs.get(job_id)
            if not job:
                raise ValueError(f"Unknown job_id: {job_id}")
            snapshot = dict(job)
            snapshot["steps"] = [dict(s) for s in job.get("steps") or []]
        snapshot["elapsed_ms"] = int((time.monotonic() - snapshot.pop("started_at")) * 1000)
        return snapshot

    def cancel_task(self, job_id: str) -> dict[str, Any]:
        with self._state_lock:
            job = self._jobs.get(job_id)
            if not job:
                raise ValueError(f"Unknown job_id: {job_id}")
            tid = job.get("thread_id")
            turn_id = job.get("turn_id")
            if job["status"] == "running":
                job["status"] = "cancelled"
        if tid and turn_id:
            self._try_interrupt(tid, turn_id)
        return self.task_status(job_id)

    def manage_threads(self, action: str, thread_id: str | None = None) -> dict[str, Any]:
        if action == "list":
            with self._state_lock:
                threads = [dict(v) for v in self._threads.values()]
            return {"action": "list", "count": len(threads), "threads": threads}

        if action == "close":
            if not thread_id:
                raise ValueError("thread_id is required when action is 'close'.")
            with self._state_lock:
                removed = self._threads.pop(thread_id, None)
                if thread_id not in self._thread_lock_users:
                    self._thread_locks.pop(thread_id, None)
            return {
                "action": "close",
                "thread_id": thread_id,
                "closed": removed is not None,
            }

        if action == "reset":
            with self._lifecycle_lock:
                self._terminate_proc_locked()
                with self._state_lock:
                    cleared = len(self._threads)
                    self._clear_threads_locked()
            return {"action": "reset", "cleared_threads": cleared}

        raise ValueError("action must be one of: 'list', 'close', 'reset'.")

    def get_telemetry(
        self, limit: int = 50, *, session_key: str | None = None, session_only: bool = False,
    ) -> dict[str, Any]:
        defaults = read_codex_defaults()
        exe_path: str | None = None
        try:
            exe_path = self.codex_exe
        except FileNotFoundError:
            exe_path = None
        snap = self.telemetry.get_snapshot(
            limit=limit,
            session_key=session_key,
            session_only=session_only,
            defaults={
                "default_model": defaults.get("default_model"),
                "default_reasoning_effort": defaults.get("default_reasoning_effort"),
                "codex_exe": exe_path,
            },
        )
        cached_quota = self.get_cached_rate_limits()
        if cached_quota is not None:
            snap["quota"] = cached_quota
        return snap

    def clear_telemetry(self) -> dict[str, Any]:
        return self.telemetry.clear()

    def _load_quota_disk_cache(self) -> None:
        try:
            if not self._quota_cache_path.is_file():
                return
            data = json.loads(self._quota_cache_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("available"):
                age = max(0.0, time.time() - float(data.get("fetched_at") or 0))
                self._quota_cache = (time.monotonic() - age, data)
        except (OSError, ValueError):
            pass

    def _save_quota_disk_cache(self, payload: dict[str, Any]) -> None:
        if not payload.get("available"):
            return
        try:
            self._quota_cache_path.parent.mkdir(parents=True, exist_ok=True)
            self._quota_cache_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def get_cached_rate_limits(self) -> dict[str, Any] | None:
        if self._allow_api_key():
            return {
                "available": False,
                "mode": "api_key",
                "reason": "API Key billing mode has no 5h/weekly subscription window.",
                "primary": None,
                "secondary": None,
                "plan_type": None,
                "reset_credits_available": 0,
            }
        with self._state_lock:
            cached = self._quota_cache
        return dict(cached[1]) if cached is not None else None

    def _fetch_rate_limits_live(self) -> dict[str, Any]:
        now = time.monotonic()
        try:
            self.ensure_started()
            raw = self._request("account/rateLimits/read", {}, timeout_sec=15.0)
            rl = raw.get("rateLimits") or {}
            primary = rl.get("primary")
            secondary = rl.get("secondary")
            reset_credits = raw.get("rateLimitResetCredits") or {}

            def _fmt_window(win: dict[str, Any] | None) -> dict[str, Any] | None:
                if not isinstance(win, dict):
                    return None
                raw_used = win.get("usedPercent")
                used = max(0, min(100, int(raw_used))) if raw_used is not None else None
                return {
                    "used_percent": used,
                    "remaining_percent": 100 - used if used is not None else None,
                    "window_minutes": int(win.get("windowDurationMins") or 0),
                    "resets_at": win.get("resetsAt"),
                }

            payload: dict[str, Any] = {
                "available": bool(primary or secondary),
                "mode": "chatgpt_official",
                "ordinary_usage_allowed": bool(raw.get("ordinaryUsageAllowed", True)),
                "plan_type": rl.get("planType") or self._account.get("planType"),
                "primary": _fmt_window(primary),
                "secondary": _fmt_window(secondary),
                "reset_credits_available": int(reset_credits.get("availableCount") or 0),
                "fetched_at": int(time.time()),
            }
        except (OSError, RuntimeError) as exc:
            payload = {
                "available": False,
                "mode": "unavailable",
                "reason": str(exc),
                "primary": None,
                "secondary": None,
                "plan_type": self._account.get("planType"),
                "reset_credits_available": 0,
            }

        with self._state_lock:
            if payload.get("available") or self._quota_cache is None:
                self._quota_cache = (now, payload)
        self._save_quota_disk_cache(payload)
        return dict(payload)

    def get_rate_limits(self, *, force: bool = False, session_key: str | None = None) -> dict[str, Any]:
        """Read official 5h/weekly rate limits with disk-backed SWR cache (60s fresh TTL)."""
        now = time.monotonic()
        if self._allow_api_key():
            return self.get_cached_rate_limits() or {}

        if self.get_prefs(session_key=session_key)["codex_enabled"] is False:
            cached_only = self.get_cached_rate_limits()
            if cached_only is not None:
                return cached_only
            return {
                "available": False,
                "mode": "unavailable",
                "reason": "Codex is disabled for this session/global configuration.",
                "primary": None,
                "secondary": None,
                "plan_type": None,
                "reset_credits_available": 0,
            }

        with self._state_lock:
            cached = self._quota_cache
            refreshing = self._quota_refreshing

        if not force and cached is not None:
            age = now - cached[0]
            if age < 60.0:
                return dict(cached[1])
            # Stale-While-Revalidate: return cached immediately and refresh asynchronously
            if not refreshing:
                with self._state_lock:
                    self._quota_refreshing = True

                def _bg_refresh() -> None:
                    try:
                        self._fetch_rate_limits_live()
                    finally:
                        with self._state_lock:
                            self._quota_refreshing = False

                threading.Thread(target=_bg_refresh, daemon=True).start()
            return dict(cached[1])

        return self._fetch_rate_limits_live()

    def consume_reset_credit(
        self, *, credit_id: str | None = None, idempotency_key: str | None = None
    ) -> dict[str, Any]:
        """Redeem a credit using the official Codex app-server RPC."""
        key = str(uuid.uuid4()) if idempotency_key is None else idempotency_key
        params = {"idempotencyKey": key}
        if credit_id is not None:
            params["creditId"] = credit_id
        with self._reset_credit_lock:
            self.ensure_started()
            result = self._request("account/rateLimitResetCredit/consume", params, timeout_sec=15.0)
            outcome = result["outcome"]
            quota = self.get_rate_limits(force=True)
        return {
            "ok": outcome in ("reset", "alreadyRedeemed"),
            "outcome": outcome,
            "idempotency_key": key,
            "quota": quota,
        }

    def use_reset_credit(self, *, dry_run: bool = False, reason: str | None = None) -> dict[str, Any]:
        """Check the user's policy against live quota before model-initiated redemption."""
        if type(dry_run) is not bool:
            raise ValueError("dry_run must be a boolean.")
        if reason is not None and not isinstance(reason, str):
            raise ValueError("reason must be a string.")

        with self._reset_credit_lock:
            policy = self.get_prefs()["reset_credit_policy"]
            quota = self.get_rate_limits(force=True)
            failed_checks = []
            if not policy["allow_model_auto_use"]:
                failed_checks.append("allow_model_auto_use")
            if quota.get("available") is not True:
                failed_checks.append("quota.available")
            credits = quota.get("reset_credits_available")
            if type(credits) is not int or credits <= policy["min_reset_credits_reserve"]:
                failed_checks.append("reset_credits_available")

            primary = quota.get("primary")
            secondary = quota.get("secondary")
            for name, window, limit in (
                ("primary", primary, policy["min_5h_remaining_percent"]),
                ("secondary", secondary, policy["min_weekly_remaining_percent"]),
            ):
                remaining = (window or {}).get("remaining_percent")
                if type(remaining) not in (int, float) or not 0 <= remaining <= limit:
                    failed_checks.append(f"{name}.remaining_percent")

            max_hours = policy["max_hours_to_weekly_reset"]
            resets_at = (secondary or {}).get("resets_at")
            if max_hours > 0:
                if isinstance(resets_at, str):
                    try:
                        reset_time = datetime.fromisoformat(resets_at)
                        if reset_time.tzinfo is None:
                            reset_time = reset_time.replace(tzinfo=timezone.utc)
                        resets_at = reset_time.timestamp()
                    except (ValueError, OSError, OverflowError):
                        resets_at = None
                if (
                    type(resets_at) not in (int, float)
                    or (type(resets_at) is float and not math.isfinite(resets_at))
                    or max(0, (resets_at - time.time()) / 3600) > max_hours
                ):
                    failed_checks.append("max_hours_to_weekly_reset")

            eligible = not failed_checks
            if eligible and not dry_run:
                return {**self.consume_reset_credit(), "eligible": True, "policy": policy}
            return {
                "ok": False,
                "eligible": eligible,
                "dry_run": dry_run,
                "failed_checks": failed_checks,
                "policy": policy,
                "quota": quota,
            }
