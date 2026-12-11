"""Persistent official OpenAI Codex app-server client."""

from __future__ import annotations

import atexit
from collections import deque
from collections.abc import Callable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, wait
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
from queue import Empty, Queue
import re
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
from codex_mcp.account_pool import (
    DEFAULT_ACCOUNT_ID,
    AccountPoolStore,
    is_usage_limit_error,
    parse_usage_limit_reset_hint,
)
from codex_mcp.agy_sessions import inspect_conversation_states, is_conversation_id, resolve_session_titles
from codex_mcp.discovery import find_codex_exe, read_codex_defaults
from codex_mcp.doctor import collect_config_warnings
from codex_mcp.git_audit import (
    _git_root,
    collect_review_context,
    capture_git_baseline,
    compute_git_delta,
    get_git_status_map,
    normalize_rel_path,
    paths_overlap,
)
from codex_mcp.jobs import ExecutionJob, JobManager, execution_stage
from codex_mcp.prefs import (
    DEFAULT_PRIMARY_MODEL,
    DEFAULT_PREFS,
    adopt_session_override,
    _resolve_project_directory,
    normalize_project_key,
    read_prefs,
    write_prefs,
)
from codex_mcp.routing import (
    EXECUTION_TRACKS,
    audit_track_compliance,
    get_routing_policy,
    validate_and_build_blind_plan_prompt,
    validate_direct_scope,
)
from codex_mcp.telemetry import TelemetryStore, _normalize_token_usage
from codex_mcp.tibo_monitor import TiboResetMonitor


DEFAULT_HIGH_COST_MODEL_TOKENS = ("astra",)
DEFAULT_QUOTA_WARN_PERCENT = 80
DEFAULT_MCP_HANDOFF_SEC = 140.0
MAX_TASK_WAIT_SEC = 140.0
MCP_REQUEST_TIMEOUT_SEC = 180.0
TURN_START_RECOVERY_SEC = 20.0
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


def _build_quota_disposition(
    prefs: dict[str, Any], guard_state: dict[str, Any], *, stage: str, reason: str,
    rotation_state: str, withdrawn_jobs: list[dict[str, Any]],
) -> dict[str, Any]:
    policy = prefs.get("quota_exhausted_behavior", DEFAULT_PREFS["quota_exhausted_behavior"])
    ask_user = policy == "ask_user"
    reason = {
        "weekly_quota_exhausted": "weekly_exhausted",
        "ordinary_usage_blocked": "usage_limit_exceeded",
    }.get(reason, reason)
    reset = guard_state.get("resets_at") if not guard_state.get("reset_estimated") else None
    seconds = None
    if type(reset) is int:
        remaining = guard_state.get("seconds_until_reset")
        seconds = max(0, remaining if type(remaining) is int else int(reset - time.time()))
    resume_wait = max(30, seconds + 30) if seconds is not None else None
    action = "ask_user_choice" if ask_user else "handback_local"
    owner = "awaiting_user_choice" if ask_user else "antigravity"
    recommended = "handback_local" if seconds is None or seconds > 7200 or reason == "weekly_exhausted" else "wait_for_reset"
    choices = ["handback_local"] if resume_wait is None else ["handback_local", "wait_for_reset"]
    if rotation_state in {"waiting_drain", "ready_to_rotate"}:
        action = recommended = "wait_rotation"
        owner = "codex_rotating"
        choices = ["wait_rotation", "handback_local"]
    elif rotation_state == "rotated":
        action = recommended = "retry_on_rotated_account"
        owner = "codex"
        choices = [action]
    return {
        "policy": policy,
        "action_required": action,
        "stage": stage,
        "reason": reason,
        "owner": owner,
        "resets_at": reset if type(reset) is int else None,
        "resets_at_iso": guard_state.get("resets_at_iso") if seconds is not None else None,
        "seconds_until_reset": seconds,
        "resume_wait_sec": resume_wait,
        "recommended_choice": recommended,
        "available_choices": choices,
        "rotation_state": rotation_state,
        "withdrawn_jobs": withdrawn_jobs,
    }


def _withdrawn_jobs_for_session(jobs: list[dict[str, Any]], session_key: str | None) -> list[dict[str, Any]]:
    if session_key is None:
        return []
    return [
        {key: job[key] for key in ("job_id", "tool", "status", "handback_to_antigravity")}
        for job in jobs if job.get("session_key") == session_key
    ]


class QuotaBlockedError(RuntimeError):
    def __init__(self, message: str, quota_disposition: dict[str, Any]) -> None:
        super().__init__(message)
        self.quota_disposition = quota_disposition


class _QuotaExhaustedRPCError(RuntimeError):
    pass


def _looks_like_quota_exhausted_error(error: Any) -> bool:
    if isinstance(error, _QuotaExhaustedRPCError) or is_usage_limit_error(error):
        return True
    data = error.get("data") if isinstance(error, dict) else None
    return (isinstance(data, dict) and is_usage_limit_error(data)) or bool(re.search(
        r"\b(?:insufficient_quota|quota_exhausted|quota_exceeded|out\s+of\s+quota|"
        r"quota\s+(?:(?:is|was|has\s+been)\s+)?(?:exhausted|exceeded)|"
        r"(?:exhausted|exceeded)\s+(?:your\s+)?(?:current\s+)?quota)\b", str(error), re.IGNORECASE,
    ))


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


def _resolve_handoff_sec(explicit: float | None) -> float:
    if explicit is None:
        try:
            value = float(os.environ.get("CODEX_MCP_HANDOFF_SEC", ""))
        except ValueError:
            return DEFAULT_MCP_HANDOFF_SEC
        return value if math.isfinite(value) else DEFAULT_MCP_HANDOFF_SEC
    if isinstance(explicit, bool) or not isinstance(explicit, (int, float)) or not math.isfinite(explicit):
        raise ValueError("handoff_sec must be a finite number.")
    return explicit


class _PendingRequest:
    def __init__(self) -> None:
        self.event = threading.Event()
        self.response: dict[str, Any] | None = None


class _LateTurnStart(RuntimeError):
    def __init__(self, response: dict[str, Any], proc: subprocess.Popen[str] | None, timeout_sec: float) -> None:
        super().__init__(f"Codex turn/start timed out after {timeout_sec:.0f}s.")
        self.turn_id = ((response.get("result") or {}).get("turn") or {}).get("id")
        self.rejected = "error" in response
        self.proc = proc


class CodexAppServerClient:
    """Thread-safe persistent wrapper around official `codex app-server --stdio`."""

    def __init__(self, codex_exe: str | None = None) -> None:
        self._explicit_exe = codex_exe
        self._resolved_exe: str | None = None
        self._proc: subprocess.Popen[str] | None = None
        self._lifecycle_lock = threading.RLock()
        self._write_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._next_id = 1
        self._pending: dict[int, _PendingRequest] = {}
        self._thread_queues: dict[str, Queue[dict[str, Any] | None]] = {}
        self._threads: dict[str, dict[str, Any]] = {}
        self._thread_locks: dict[str, threading.RLock] = {}
        self._thread_lock_users: dict[str, int] = {}
        self._active_write_scopes: dict[str, tuple[str, list[str] | None]] = {}
        self._stderr_tail: deque[str] = deque(maxlen=60)
        self._stderr_thread: threading.Thread | None = None
        self.job_manager = JobManager()
        self._jobs = self.job_manager.jobs
        self._job_context = threading.local()
        self._connection_generation = 0
        self._job_connection_generation = 0
        self._agy_restart_reservation: tuple[str, float] | None = None
        self._shutdown_signal: Future[None] = Future()
        self._ask_cwd_lock = threading.Lock()
        self._user_agent: str | None = None
        self._account: dict[str, Any] = {}
        self._ask_cwd: str | None = None
        self._quota_cache: tuple[float, dict[str, Any]] | None = None
        self._live_quota_identity: tuple[str, int] | None = None
        self._quota_refreshing = False
        self._quota_guard_state: dict[str, Any] | None = None
        self._in_flight_turns = 0
        self._pending_rotation_after_drain: int | None = None
        self._browser_login_lock = threading.RLock()
        self._browser_login_proc: subprocess.Popen[str] | None = None
        self._browser_login_staging: Path | None = None
        self._browser_login_state: dict[str, Any] = {
            "active": False,
            "status": "idle",
            "auth_url": None,
            "started_at": None,
            "completed_account_id": None,
            "completed_account_label": None,
            "updated_existing": False,
            "error": None,
        }
        self._reset_credit_in_progress = False
        self.telemetry = TelemetryStore()
        self._quota_cache_path = self.telemetry.path.parent / "codex-mcp-quota-cache.json"
        self._quota_guard_path = self.telemetry.path.parent / "codex-mcp-quota-guard.json"
        self.account_pool = AccountPoolStore(self.telemetry.path.parent / "codex-mcp-account-pool.json")
        self.tibo_monitor = TiboResetMonitor(self.telemetry.path.parent / "codex-mcp-tibo-cache.json")
        self._load_quota_disk_cache()
        self._load_quota_guard_disk_state()
        atexit.register(self.shutdown)

    @property
    def codex_exe(self) -> str:
        if not self._resolved_exe or not os.path.isfile(self._resolved_exe):
            self._resolved_exe = find_codex_exe(self._explicit_exe)
        return self._resolved_exe

    def _get_ask_cwd(self) -> str:
        with self._ask_cwd_lock:
            if not self._ask_cwd or not os.path.isdir(self._ask_cwd):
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
        with self._lifecycle_lock:
            prev_active_id = (
                self.account_pool.get_active_account(self.get_prefs().get("codex_accounts"))["id"]
                if "codex_accounts" in updates
                else None
            )
            result = self._with_effective_prefs(write_prefs(
                self._prefs_path, updates, session_key=session_key, reset_session_override=reset_session_override
            ))
            if prev_active_id is not None:
                next_active_id = self.account_pool.get_active_account(result.get("codex_accounts"))["id"]
                if next_active_id != prev_active_id:
                    self._clear_account_connection_locked()
            return result

    def _quota_identity_locked(self, configured: Any) -> tuple[str, int]:
        return self.account_pool.get_active_account(configured)["id"], self._connection_generation

    def _quota_identity_matches_locked(self, identity: tuple[str, int], configured: Any) -> bool:
        return identity[1] == self._connection_generation and self._quota_identity_locked(configured) == identity

    def _ensure_codex_enabled(
        self,
        prefs: dict[str, Any],
        session_key: str | None = None,
        *,
        allow_rotate: bool = True,
        stage: str = "other",
    ) -> None:
        if prefs["codex_enabled"] is False:
            raise RuntimeError("CODEX_DISABLED: Codex is disabled for this session/global configuration.")
        configured = prefs.get("codex_accounts")
        while True:
            with self._lifecycle_lock:
                identity = self._quota_identity_locked(configured)
            guard = self.evaluate_quota_guard(
                prefs=prefs, session_key=session_key, allow_live_refresh=True,
                _expected_identity=identity, _defer_withdrawal=True,
            )
            with self._lifecycle_lock:
                if not self._quota_identity_matches_locked(identity, configured):
                    continue
                if not guard.get("paused"):
                    return
                if allow_rotate and guard.get("can_rotate"):
                    if self._try_rotate_to_next_healthy_account(prefs=prefs) is not None:
                        return
                rotation = (guard.get("disposition") or {}).get("rotation_state", "none")
                withdrawn = [] if rotation != "none" else self.withdraw_queued_jobs(
                    reason=guard.get("reason") or "5h_quota_low",
                    resets_at=guard.get("resets_at"), resets_at_iso=guard.get("resets_at_iso"),
                    reset_estimated=guard.get("reset_estimated", False),
                    account_id=identity[0], exclude_job=self._current_job(),
                )
                break
        withdrawn = _withdrawn_jobs_for_session(withdrawn, session_key)
        rem = guard.get("primary_remaining_percent")
        threshold = guard.get("threshold_percent")
        resets_at = guard.get("resets_at")
        resets_iso = guard.get("resets_at_iso") or "unknown"
        withdrawn_note = f" Withdrawn queued jobs: {len(withdrawn)}." if withdrawn else ""
        limit_message = (
            "Codex weekly quota is exhausted." if guard.get("reason") == "weekly_quota_exhausted"
            else f"Codex 5h quota remaining {rem}% (<= {threshold}%)."
        )
        disposition = _build_quota_disposition(
            prefs, guard, stage=stage, reason=guard.get("reason") or "5h_quota_low",
            rotation_state=rotation, withdrawn_jobs=withdrawn,
        )
        if rotation == "waiting_drain":
            next_step = "A healthy Codex standby is waiting for in-flight work to finish."
        elif rotation == "ready_to_rotate":
            next_step = "A healthy Codex standby is ready for rotation."
        elif disposition["policy"] == "ask_user":
            next_step = "Ask the user how to proceed."
        else:
            next_step = "In-flight Codex tasks will finish; queued/new tasks are handed back to Antigravity to execute locally."
        raise QuotaBlockedError(
            f"CODEX_QUOTA_PAUSED: {limit_message} "
            f"{next_step} Quota reset at {resets_iso} (resets_at={resets_at}).{withdrawn_note}",
            disposition,
        )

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
            env = dict(os.environ)
        else:
            env = {
                k: v
                for k, v in os.environ.items()
                if k.upper() not in {"OPENAI_API_KEY", "CODEX_API_KEY"}
            }
        try:
            active = self.account_pool.get_active_account(self.get_prefs().get("codex_accounts"))
            codex_home = str(active.get("codex_home") or "").strip()
            if codex_home:
                env["CODEX_HOME"] = codex_home
        except (OSError, ValueError):
            pass
        return env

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
                        if self._proc is proc and pending is not None:
                            pending.response = event
                            pending.event.set()
                    continue

                params = event.get("params") or {}
                thread_id = params.get("threadId")
                if thread_id:
                    with self._state_lock:
                        if event.get("method") == "turn/completed" and thread_id in self._threads:
                            completed_turn_id = (params.get("turn") or {}).get("id")
                            active_tid = self._threads[thread_id].get("active_turn_id")
                            if not completed_turn_id or active_tid in (True, completed_turn_id):
                                self._threads[thread_id].pop("active_turn_id", None)
                        queue = self._thread_queues.get(thread_id)
                    if queue is not None:
                        queue.put(event)
        finally:
            stderr_thread.join(timeout=0.5)
            with self._state_lock:
                if self._proc is proc:
                    self._notify_disconnected_locked()

    def _notify_disconnected_locked(self) -> None:
        self._connection_generation += 1
        self._job_connection_generation += 1
        self._live_quota_identity = None
        for meta in self._threads.values():
            meta.pop("active_turn_id", None)
        for pending in self._pending.values():
            pending.event.set()
        for queue in self._thread_queues.values():
            queue.put(None)
        self.job_manager.wake_all_waiters(shutdown=False)

    def _request(self, method: str, params: dict[str, Any], timeout_sec: float = 30.0) -> dict[str, Any]:
        with self._state_lock:
            req_id = self._next_id
            self._next_id += 1
            pending = _PendingRequest()
            self._pending[req_id] = pending
            stderr_tail = self._stderr_tail

        try:
            payload = {"id": req_id, "method": method, "params": params}
            job = self._current_job()
            proc = None
            if method == "turn/start" or (job is not None and method in {"thread/start", "thread/resume"}):
                with self._lifecycle_lock:
                    self._check_job_connection()
                    if job is not None:
                        self._check_job(job)
                        if method == "turn/start" and not self.job_manager.begin_turn(job):
                            raise RuntimeError("Codex job was cancelled before dispatch.")
                    proc = self._proc
                    self._send_json(payload)
            else:
                self._send_json(payload)
            if not pending.event.wait(timeout=timeout_sec):
                if method == "turn/start":
                    # Keep the request registered and the worker's execution locks held.
                    # The reader can deliver a late reply without blocking on interrupt RPC.
                    pending.event.wait(TURN_START_RECOVERY_SEC)
                    with self._state_lock:
                        response = pending.response
                    if response is not None:
                        raise _LateTurnStart(response, proc, timeout_sec)
                    self._reset_uncertain_turn(proc)
                raise RuntimeError(f"Codex {method} timed out after {timeout_sec:.0f}s.")
            if pending.response is None:
                if method == "turn/start":
                    self._reset_uncertain_turn(proc)
                raise self._app_server_error(f"Codex app-server closed while waiting for {method}.", stderr_tail)
            if "error" in pending.response:
                err = pending.response["error"]
                message = err.get("message", err) if isinstance(err, dict) else err
                failure = _QuotaExhaustedRPCError if _looks_like_quota_exhausted_error(err) else RuntimeError
                raise failure(f"Codex {method} failed: {message}")
            return pending.response.get("result") or {}
        finally:
            with self._state_lock:
                self._pending.pop(req_id, None)

    def _reset_uncertain_turn(self, proc: subprocess.Popen[str] | None) -> None:
        with self._lifecycle_lock:
            if proc is not None and self._proc is proc:
                self._reset_connection_locked()

    def ensure_started(self) -> None:
        with self._lifecycle_lock:
            self._check_job_connection()
            if self._proc is not None and self._proc.poll() is None:
                return
            self._start_locked()

    def _start_locked(self) -> None:
        self._terminate_proc_locked()
        with self._state_lock:
            self._connection_generation += 1
            self._live_quota_identity = None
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

    def _reset_connection_locked(self) -> None:
        with self._state_lock:
            self._connection_generation += 1
            self._job_connection_generation += 1
            self._live_quota_identity = None
        self._terminate_proc_locked()
        self.job_manager.wake_all_waiters(shutdown=False)

    def shutdown(self) -> None:
        with self._state_lock:
            if self._shutdown_signal.done():
                return
            self._shutdown_signal.set_result(None)
        self.job_manager.wake_all_waiters(shutdown=True)
        try:
            self.cancel_browser_account_login()
        except Exception:
            pass
        with self._lifecycle_lock:
            self._reset_connection_locked()
            self.release_agy_restart_window()
            with self._state_lock:
                self._clear_threads_locked()
        with self._ask_cwd_lock:
            if self._ask_cwd and os.path.isdir(self._ask_cwd):
                shutil.rmtree(self._ask_cwd, ignore_errors=True)
                self._ask_cwd = None

    def list_models(self, session_key: str | None = None) -> dict[str, Any]:
        prefs = self.get_prefs(session_key=session_key)
        defaults = read_codex_defaults()
        guard = self.evaluate_quota_guard(prefs=prefs, session_key=session_key, allow_live_refresh=True)
        configured = {
            "configured_default_model": defaults.get("default_model"),
            "configured_default_reasoning_effort": defaults.get("default_reasoning_effort"),
            "user_prefs": prefs,
            "routing_policy": get_routing_policy(),
            "codex_enabled": prefs["codex_enabled"],
            "quota_guard": guard,
        }
        if "disposition" in guard:
            configured["quota_disposition"] = guard["disposition"]
        if prefs["codex_enabled"] is False:
            return {
                **configured,
                "codex_exe": self._resolved_exe,
                "user_agent": self._user_agent,
                "account": {"type": self._account.get("type"), "plan_type": self._account.get("planType")},
                "models": [],
            }
        self.ensure_started()
        generation = self._connection_generation
        try:
            live = self._request("model/list", {}, timeout_sec=15.0)
        except RuntimeError as exc:
            if not _looks_like_quota_exhausted_error(exc):
                raise
            raise self._handle_usage_limit_error(
                exc, admitted=True, connection_generation=generation, session_key=session_key,
            ) from exc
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
        warnings = collect_config_warnings()
        if warnings:
            report["warnings"] = warnings
        return report

    @contextmanager
    def _thread_turn_lock(self, thread_id: str | None) -> Iterator[None]:
        if not thread_id:
            yield
            return
        with self._state_lock:
            lock = self._thread_locks.get(thread_id)
            if lock is None:
                lock = self._thread_locks[thread_id] = threading.RLock()
            self._thread_lock_users[thread_id] = self._thread_lock_users.get(thread_id, 0) + 1
        try:
            job = self._current_job()
            if job is None:
                with lock:
                    yield
            else:
                while True:
                    self._check_job(job)
                    if lock.acquire(timeout=0.1):
                        break
                try:
                    self._check_job(job)
                    yield
                finally:
                    lock.release()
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

    def _resume_thread(self, thread_id: str, session_key: str | None = None) -> dict[str, Any]:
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
            "session_key": session_key,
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

    def _get_thread_metadata(self, thread_id: str, session_key: str | None = None) -> dict[str, Any]:
        with self._state_lock:
            tracked = self._threads.get(thread_id)
            if tracked is not None:
                return dict(tracked)
        with self._thread_turn_lock(thread_id):
            return self._resume_thread(thread_id, session_key)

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
        session_key: str | None,
    ) -> tuple[str, dict[str, Any]]:
        if thread_id:
            return thread_id, self._resume_thread(thread_id, session_key)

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
            "session_key": session_key,
            "model": started.get("model"),
            "reasoning_effort": started.get("reasoningEffort"),
            "model_provider": started.get("modelProvider"),
            "sandbox": reported_sandbox,
            "cwd": started.get("cwd") or (started.get("thread") or {}).get("cwd") or cwd,
            "created_at": time.time(),
            "last_used": time.time(),
            "turn_count": 0,
        }
        return new_tid, meta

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
        session_key: str | None = None,
        stage: str = "other",
    ) -> dict[str, Any]:
        if not os.path.isdir(cwd):
            raise ValueError(f"Working directory does not exist: {cwd}")

        if before_turn is not None:
            before_turn()
        self.ensure_started()
        t0 = time.monotonic()
        generation = self._connection_generation
        try:
            tid, meta = self._start_or_resume_thread(
                cwd=cwd,
                sandbox=sandbox,
                model=model,
                reasoning_effort=reasoning_effort,
                thread_id=thread_id,
                session_key=session_key,
            )
        except RuntimeError as exc:
            if not _looks_like_quota_exhausted_error(exc):
                raise
            raise self._handle_usage_limit_error(
                exc, admitted=self._current_job() is not None, connection_generation=generation,
                session_key=session_key, stage=stage,
            ) from exc
        if thread_id:
            self._check_thread_workspace(thread_id, meta.get("cwd"), cwd)
            if sandbox == "read-only":
                self._check_read_only_thread(thread_id, meta)

        job_stack = getattr(self._job_context, "locks", None)
        if job_stack is not None and not thread_id:
            job_stack.enter_context(self._thread_turn_lock(tid))
        with self._thread_turn_lock(tid if not thread_id and job_stack is None else None):
            with self._state_lock:
                if not thread_id:
                    self._threads[tid] = dict(meta)
                elif session_key is not None:
                    tracked = self._threads.get(tid)
                    if tracked is not None and tracked.get("session_key") != session_key:
                        self._threads[tid] = {**tracked, "session_key": session_key}
            return self._run_turn(
                tid, meta, prompt, cwd, sandbox, model, reasoning_effort, timeout_sec, t0, progress_cb, milestone_cb,
                before_turn=before_turn,
                session_key=session_key, stage=stage,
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
        session_key: str | None = None,
        stage: str = "other",
    ) -> dict[str, Any]:
        effective_model = model or meta.get("model")
        effective_effort = reasoning_effort or meta.get("reasoning_effort")

        event_queue: Queue[dict[str, Any] | None] = Queue()
        with self._state_lock:
            self._thread_queues[tid] = event_queue
            stderr_tail = self._stderr_tail

        turn_id: str | None = None
        token_usage: dict[str, int] | None = None
        turn_entered = False
        final_messages: list[str] = []
        all_messages: list[str] = []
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
            job = self._current_job()
            with self._lifecycle_lock:
                self._check_job_connection()
                connection_generation = self._connection_generation
                if job is not None:
                    self._check_job(job)
                else:
                    self._check_agy_restart_window_locked()
                    with self._state_lock:
                        self._in_flight_turns += 1
                        turn_entered = True
            try:
                turn_res = self._request("turn/start", turn_params, timeout_sec=20.0)
            except _LateTurnStart as exc:
                self._finish_late_turn(tid, exc, event_queue, job)
                raise
            except RuntimeError as exc:
                if _looks_like_quota_exhausted_error(exc):
                    raise self._handle_usage_limit_error(
                        exc, admitted=job is not None, connection_generation=connection_generation,
                        session_key=session_key, stage=stage,
                    ) from exc
                raise
            turn_id = (turn_res.get("turn") or {}).get("id")
            with self._state_lock:
                if tid in self._threads and self._connection_generation == connection_generation:
                    self._threads[tid]["active_turn_id"] = turn_id or True
            if job is not None and self.job_manager.update_progress(job, thread_id=tid, turn_id=turn_id):
                self._try_interrupt(tid, turn_id)
            if progress_cb:
                progress_cb(tid, turn_id, effective_model, effective_effort, "inProgress", "running")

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
                    with self._state_lock:
                        if tid in self._threads:
                            self._threads[tid].pop("active_turn_id", None)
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
                    with self._state_lock:
                        if tid in self._threads:
                            self._threads[tid].pop("active_turn_id", None)
                    status = turn.get("status")
                    if status != "completed":
                        err = turn.get("error") or status
                        if _looks_like_quota_exhausted_error(err):
                            partial = "\n\n".join(final_messages or all_messages).strip()
                            raise self._handle_usage_limit_error(
                                err, partial_output=partial, admitted=job is not None,
                                connection_generation=connection_generation,
                                session_key=session_key, stage=stage,
                            )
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
            if turn_entered:
                self._rotate_after_drain(self._release_turn())
                self._maybe_proactive_rotate_earliest_reset()

    def _release_turn(self) -> int | None:
        with self._state_lock:
            self._in_flight_turns -= 1
            if self._in_flight_turns:
                return None
            return self._pending_rotation_after_drain

    def _finish_late_turn(
        self, tid: str, error: _LateTurnStart, queue: Queue[dict[str, Any] | None], job: ExecutionJob | None,
    ) -> None:
        if error.rejected:
            return
        if error.turn_id and self._proc is error.proc:
            if job is not None:
                self.job_manager.update_progress(job, thread_id=tid, turn_id=error.turn_id)
            self._try_interrupt(tid, error.turn_id)
            deadline = time.monotonic() + TURN_START_RECOVERY_SEC
            while (remaining := deadline - time.monotonic()) > 0:
                try:
                    event = queue.get(timeout=remaining)
                except Empty:
                    break
                if event is None:
                    break
                if event.get("method") == "turn/completed":
                    turn = (event.get("params") or {}).get("turn") or {}
                    if turn.get("id") == error.turn_id:
                        return
        self._reset_uncertain_turn(error.proc)

    def _rotate_after_drain(self, connection_generation: int | None) -> None:
        if connection_generation is not None:
            try:
                with self._lifecycle_lock:
                    with self._state_lock:
                        if (
                            connection_generation != self._connection_generation
                            or connection_generation != self._pending_rotation_after_drain
                        ):
                            return
                        self._pending_rotation_after_drain = None
                    self._try_rotate_to_next_healthy_account()
            except Exception:
                pass

    def _current_job(self) -> ExecutionJob | None:
        return getattr(self._job_context, "job", None)

    def _check_job_connection(self) -> None:
        if self._shutdown_signal.done():
            raise RuntimeError("Codex client is shutting down.")
        generation = self._job_connection_generation
        if getattr(self._job_context, "generation", generation) != generation:
            raise RuntimeError("Codex connection changed during thread setup.")

    def _check_job(self, job: ExecutionJob) -> None:
        if self._shutdown_signal.done():
            raise RuntimeError("Codex client is shutting down.")
        snapshot = self.job_manager.snapshot(job)
        if snapshot.get("quota_disposition"):
            raise QuotaBlockedError(snapshot["error"], snapshot["quota_disposition"])
        if snapshot["handback_to_antigravity"]:
            raise RuntimeError(snapshot["error"])
        if snapshot["cancel_requested"]:
            raise RuntimeError("Codex job was cancelled before dispatch.")

    def _check_job_enabled(self, session_key: str | None) -> None:
        job = self._current_job()
        if job is not None:
            self._check_job(job)
            if not self.get_prefs(session_key=session_key)["codex_enabled"]:
                raise RuntimeError("CODEX_DISABLED: Codex is disabled for this session/global configuration.")

    def _admit_job(self, prefs: dict[str, Any], **metadata: Any) -> None:
        job = self._current_job()
        if job is None:
            with self._lifecycle_lock:
                self._check_agy_restart_window_locked()
            return
        self._check_job(job)
        self.job_manager.update_progress(job, session_key=prefs.get("session_key"), **metadata)
        if job["claimed"]:
            return
        while True:
            with self._lifecycle_lock:
                self._check_agy_restart_window_locked()
                self._check_job_connection()
                account_id = self.account_pool.get_active_account(prefs.get("codex_accounts"))["id"]
                with self._state_lock:
                    guard = self._quota_guard_state or {}
                    reset_at = self._parse_reset_timestamp(guard.get("resets_at"))
                    paused = (
                        guard.get("paused") and guard.get("account_id") == account_id
                        and reset_at is not None and reset_at > time.time()
                    )
                    if not paused:
                        if self.job_manager.claim(job, account_id=account_id):
                            self._job_context.generation = self._job_connection_generation
                            self._in_flight_turns += 1
                            return
                        break
            self._check_job(job)
            self._ensure_codex_enabled(prefs, prefs.get("session_key"), stage=execution_stage(job["tool"]))
        self._check_job(job)
        raise RuntimeError("Codex job could not be admitted.")

    def _hold_job_thread(self, thread_id: str) -> None:
        if self._current_job() is not None:
            self._job_context.locks.enter_context(self._thread_turn_lock(thread_id))

    def _job_progress(self, **fields: Any) -> None:
        job = self._current_job()
        if job is not None:
            self.job_manager.update_progress(job, **fields)

    def _job_step(self, call_id: str, kind: str, label: str) -> None:
        self.telemetry.record_step(call_id, kind, label)
        job = self._current_job()
        if job is not None:
            self.job_manager.append_step(job, kind, label)

    def _start_job_worker(
        self, job: ExecutionJob, runner: Callable[[], dict[str, Any]],
        *, preflight: Callable[[], None] | None = None,
    ) -> list[BaseException]:
        errors: list[BaseException] = []
        ready: Future[None] | None = Future() if preflight is not None else None

        def execute() -> None:
            self._job_context.job = job
            result: dict[str, Any] = {}
            error: BaseException | None = None
            try:
                with ExitStack() as locks:
                    self._job_context.locks = locks
                    self._check_job(job)
                    if preflight is not None and ready is not None:
                        preflight()
                        ready.set_result(None)
                    result = runner()
            except BaseException as exc:
                error = exc
                if job["tool"] != "codex_start_task":
                    errors.append(exc)
            finally:
                claimed = job["claimed"]
                self._job_context.__dict__.clear()
                rotation_generation = self._release_turn() if claimed else None
                if error is not None:
                    message = str(error)
                    disposition = getattr(error, "quota_disposition", None)
                    self.job_manager.fail(
                        job, message,
                        handback=message.startswith(("CODEX_QUOTA_PAUSED:", "CODEX_QUOTA_HANDBACK:"))
                        and (disposition is None or (
                            disposition["policy"] == "auto_handback" and disposition["rotation_state"] == "none"
                        )),
                        quota_disposition=disposition,
                    )
                    if ready is not None and not ready.done():
                        self.job_manager.discard_unsubmitted_failure(job, preflight=True)
                        ready.set_exception(error)
                else:
                    self.job_manager.complete(job, result)
                self._rotate_after_drain(rotation_generation)

        def worker() -> None:
            try:
                execute()
            finally:
                with self._lifecycle_lock:
                    self.job_manager.release_worker(job)
                    self._maybe_proactive_rotate_earliest_reset()

        try:
            threading.Thread(target=worker, name=f"codex-job-{job.job_id}", daemon=True).start()
        except RuntimeError as exc:
            with self._lifecycle_lock:
                self.job_manager.release_worker(job)
                self.job_manager.fail(job, str(exc))
                self.job_manager.discard_unsubmitted_failure(job)
                self._maybe_proactive_rotate_earliest_reset()
            raise
        if ready is not None:
            wait((ready, self._shutdown_signal), return_when=FIRST_COMPLETED)
            if not ready.done():
                raise RuntimeError("Codex client is shutting down.")
            ready.result()
        return errors

    def run_with_handoff(
        self,
        tool_name: str,
        runner: Callable[[], dict[str, Any]],
        *,
        handoff_sec: float | None = None,
        request_received_at: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        started_at = time.monotonic() if request_received_at is None else request_received_at
        budget = _resolve_handoff_sec(handoff_sec)
        if budget > 0 and time.monotonic() - started_at >= MCP_REQUEST_TIMEOUT_SEC:
            raise RuntimeError("Codex request expired before dispatch. Submit it again to start a new job.")
        with self._lifecycle_lock:
            self._check_agy_restart_window_locked()
            job = self.job_manager.create_job(tool_name, for_worker=True, **{**(metadata or {}), "started_at": started_at})
        errors = self._start_job_worker(job, runner)
        remaining = None if budget <= 0 else max(0.0, budget - (time.monotonic() - started_at))
        self.job_manager.wait(job, remaining, until_terminal=True)
        snapshot = self.job_manager.mark_handed_off(job)
        if snapshot["status"] == "completed":
            return snapshot["result"]
        if snapshot["status"] != "running":
            self.job_manager.discard_unsubmitted_failure(job)
            if errors:
                raise errors[0]
            if snapshot.get("quota_disposition"):
                raise QuotaBlockedError(snapshot["error"], snapshot["quota_disposition"])
            raise RuntimeError(snapshot["error"] or f"Codex job {job.job_id} was {snapshot['status']}.")
        return {
            **{key: snapshot[key] for key in (
                "status", "handed_off", "job_id", "tool", "thread_id", "model", "reasoning_effort",
                "progress_note", "steps", "elapsed_ms",
            )},
            "next_action": (
                f"Task is still running in background. Call codex_task_status(job_id={job.job_id!r}, "
                "wait_sec=120) to wait for completion without hitting the 180s MCP timeout."
            ),
        }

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
        prompt: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        thread_id: str | None = None,
        cwd: str | None = None,
        allow_high_cost_model: bool = False,
        timeout_sec: float | None = None,
        session_key: str | None = None,
        blind_plan: bool = False,
        user_request: str | None = None,
        context_paths: list[str] | None = None,
        constraints: list[str] | None = None,
    ) -> dict[str, Any]:
        if blind_plan:
            if cwd is None and context_paths:
                cwd = os.getcwd()
            prompt, source = validate_and_build_blind_plan_prompt(
                prompt=prompt, thread_id=thread_id, user_request=user_request, context_paths=context_paths,
                constraints=constraints, session_key=session_key, cwd=cwd,
            )
            thread_id = None
        elif not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("Parameter 'prompt' must be a non-empty string.")
        prefs = self.get_prefs(session_key=session_key)
        self._ensure_codex_enabled(prefs, session_key, stage="plan")
        if thread_id:
            self._hold_job_thread(thread_id)
            self._admit_job(prefs)
            tracked = self._get_thread_metadata(thread_id, session_key)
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
            self._job_progress(thread_id=tid, turn_id=_turn_id, model=m, reasoning_effort=e, progress_note=note)
            self.telemetry.update_call(call_id, thread_id=tid, model=m, reasoning_effort=e, progress_note=note)

        try:
            with self._thread_turn_lock(thread_id):
                self._admit_job(
                    prefs, cwd=target_cwd, sandbox="read-only", model=guarded_model,
                    reasoning_effort=reasoning_effort or defaults.get("default_reasoning_effort"),
                )
                res = self._execute_turn(
                    prompt=prompt,
                    cwd=target_cwd,
                    sandbox="read-only",
                    model=guarded_model,
                    reasoning_effort=reasoning_effort,
                    thread_id=thread_id,
                    timeout_sec=effective_timeout,
                    progress_cb=_on_progress,
                    milestone_cb=lambda kind, label: self._job_step(call_id, kind, label),
                    before_turn=lambda: self._check_job_enabled(session_key),
                    session_key=session_key, stage="plan",
                )
            if blind_plan:
                res["blind_plan"] = {
                    "enforced": True, "source": source, "fresh_thread": True,
                    "context_paths_count": len(context_paths or []),
                }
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
        if (job := self._current_job()) is not None and job["claimed"]:
            self._check_job_enabled(session_key)
        else:
            self._ensure_codex_enabled(prefs, session_key, stage="execute")
        if sandbox not in {"read-only", "workspace-write"}:
            raise ValueError("sandbox must be 'read-only' or 'workspace-write'.")
        if execution_track is not None and execution_track not in EXECUTION_TRACKS:
            raise ValueError(f"Invalid execution_track: {execution_track!r}")
        if execution_track == "direct" and allowed_paths:
            validate_direct_scope(cwd, allowed_paths)
        if task_tier not in {"simple", "medium", "complex"}:
            raise ValueError("task_tier must be 'simple', 'medium', or 'complex'.")
        if thread_id:
            self._hold_job_thread(thread_id)
            self._admit_job(prefs)
            tracked = self._get_thread_metadata(thread_id, session_key)
            self._check_thread_workspace(thread_id, tracked.get("cwd"), cwd)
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
            job_id=_job_id or (self._current_job() or {}).get("job_id"),
            execution_track=execution_track,
        )
        t0 = time.monotonic()

        def _combined_progress(tid: str, turn_id: str | None, m: str | None, e: str | None, st: str, note: str | None) -> None:
            self._job_progress(thread_id=tid, turn_id=turn_id, model=m, reasoning_effort=e, progress_note=note)
            self.telemetry.update_call(call_id, thread_id=tid, model=m, reasoning_effort=e, progress_note=note)
            if progress_cb:
                progress_cb(tid, turn_id, m, e, st, note)

        def _combined_milestone(kind: str, label: str) -> None:
            self._job_step(call_id, kind, label)
            if milestone_cb:
                milestone_cb(kind, label)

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
                    self._admit_job(
                        prefs, cwd=cwd, sandbox=sandbox, model=guarded_model,
                        reasoning_effort=reasoning_effort or defaults.get("default_reasoning_effort"),
                    )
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
                        before_turn=lambda: self._check_job_enabled(session_key),
                        session_key=session_key, stage="execute",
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
        self._ensure_codex_enabled(prefs, session_key, stage="execute")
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
        with self._state_lock:
            tracked = self._threads.get(thread_id) if thread_id else None
            thread_cwd = tracked.get("cwd") if tracked is not None else None
        if thread_id and tracked is not None:
            self._check_thread_workspace(thread_id, thread_cwd, cwd)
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
        with self._lifecycle_lock:
            self._check_agy_restart_window_locked()
            job = self.job_manager.create_job(
                "codex_start_task", for_worker=True,
                cwd=cwd, sandbox=sandbox, model=expected_model, reasoning_effort=expected_effort,
                thread_id=thread_id, prompt=prompt, allowed_paths=allowed_paths,
                forbidden_paths=forbidden_paths, session_key=prefs["session_key"],
            )

        def validate_saved_thread() -> None:
            self._hold_job_thread(thread_id)
            self._admit_job(prefs)
            self._check_job_enabled(session_key)
            tracked = self._get_thread_metadata(thread_id, session_key)
            self._check_thread_workspace(thread_id, tracked.get("cwd"), cwd)

        self._start_job_worker(
            job,
            lambda: self.run_task(
                prompt=prompt,
                cwd=cwd,
                sandbox=sandbox,
                thread_id=thread_id,
                allowed_paths=allowed_paths,
                forbidden_paths=forbidden_paths,
                timeout_sec=effective_timeout,
                session_key=session_key,
                execution_track=execution_track,
                _telemetry_tool="codex_start_task",
                _job_id=job.job_id,
                _execution_options=(guarded_model, reasoning_effort),
            ),
            preflight=validate_saved_thread if thread_id and tracked is None else None,
        )
        response: dict[str, Any] = {
            "job_id": job.job_id,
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
        self._ensure_codex_enabled(prefs, session_key, stage="review")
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
            self._job_progress(thread_id=tid, turn_id=_turn_id, model=m, reasoning_effort=e, progress_note=note)
            self.telemetry.update_call(call_id, thread_id=tid, model=m, reasoning_effort=e, progress_note=note)

        try:
            self._admit_job(
                prefs, cwd=cwd, sandbox="read-only", model=guarded_model,
                reasoning_effort=reasoning_effort or defaults.get("default_reasoning_effort"),
            )
            res = self._execute_turn(
                prompt=review_prompt,
                cwd=cwd,
                sandbox="read-only",
                model=guarded_model,
                reasoning_effort=reasoning_effort,
                thread_id=None,
                timeout_sec=effective_timeout,
                progress_cb=_on_progress,
                milestone_cb=lambda kind, label: self._job_step(call_id, kind, label),
                before_turn=lambda: self._check_job_enabled(session_key),
                session_key=session_key, stage="review",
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
            self._job_progress(thread_id=tid, turn_id=_turn_id, model=m, reasoning_effort=e, progress_note=note)
            self.telemetry.update_call(call_id, thread_id=tid, model=m, reasoning_effort=e, progress_note=note)

        try:
            with self._write_scope_guard(cwd, "workspace-write", [norm_out]):
                self._admit_job(
                    prefs, cwd=cwd, sandbox="workspace-write", model=guarded_model,
                    reasoning_effort=reasoning_effort or defaults.get("default_reasoning_effort"),
                    allowed_paths=[norm_out],
                )
                target_dir.mkdir(parents=True, exist_ok=True)
                before_imgs = _snapshot_images()
                res = self._execute_turn(
                    prompt=img_prompt,
                    cwd=cwd,
                    sandbox="workspace-write",
                    model=guarded_model,
                    reasoning_effort=reasoning_effort,
                    thread_id=None,
                    timeout_sec=effective_timeout,
                    progress_cb=_on_progress,
                    milestone_cb=lambda kind, label: self._job_step(call_id, kind, label),
                    before_turn=lambda: self._check_job_enabled(session_key),
                    session_key=session_key, stage="other",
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

    def task_status(
        self, job_id: str, wait_sec: float = 0.0, *, request_received_at: float | None = None,
    ) -> dict[str, Any]:
        if (
            isinstance(wait_sec, bool) or not isinstance(wait_sec, (int, float))
            or wait_sec < 0 or (isinstance(wait_sec, float) and not math.isfinite(wait_sec))
        ):
            raise ValueError("Parameter 'wait_sec' must be a finite non-negative number.")
        remaining = min(wait_sec, MAX_TASK_WAIT_SEC)
        if request_received_at is not None:
            remaining -= time.monotonic() - request_received_at
        if remaining > 0:
            return self.job_manager.wait(job_id, remaining)
        return self.job_manager.snapshot(job_id)

    def cancel_task(self, job_id: str) -> dict[str, Any]:
        tid, turn_id, already_terminal = self.job_manager.request_cancel(job_id)
        if not already_terminal and tid and turn_id:
            self._try_interrupt(tid, turn_id)
        return self.job_manager.snapshot(job_id)

    def manage_threads(self, action: str, thread_id: str | None = None) -> dict[str, Any]:
        if action in ("list", "prune_archived"):
            with self._state_lock:
                inspected_threads = dict(self._threads)
                session_keys = {
                    meta["session_key"] for meta in inspected_threads.values()
                    if is_conversation_id(meta.get("session_key"))
                }
            states = inspect_conversation_states(session_keys)
            prune_states = {"archived", "deleted"} if action == "prune_archived" else {"deleted"}
            pruned = []
            with self._state_lock:
                for tid, meta in inspected_threads.items():
                    if (
                        self._threads.get(tid) is not meta
                        or tid in self._thread_lock_users
                        or meta.get("active_turn_id")
                    ):
                        continue
                    if states.get(meta.get("session_key"), {}).get("state") in prune_states:
                        del self._threads[tid]
                        self._thread_locks.pop(tid, None)
                        pruned.append(tid)
                if action == "prune_archived":
                    return {"action": action, "pruned_count": len(pruned), "pruned_thread_ids": sorted(pruned)}
                threads = [
                    {k: v for k, v in meta.items() if k != "active_turn_id"}
                    for meta in self._threads.values()
                ]
            for thread in threads:
                key = thread.setdefault("session_key", None)
                metadata = states.get(key, {})
                state = metadata.get("state")
                thread["session_title"] = metadata.get("title")
                thread["conversation_state"] = state if state in ("active", "archived") else "unknown"
            threads.sort(key=lambda t: (-float(t.get("last_used") or 0), str(t.get("thread_id") or "")))
            return {
                "action": "list",
                "count": len(threads),
                "threads": threads,
                "auto_pruned_deleted": len(pruned),
                "archived_count": sum(t["conversation_state"] == "archived" for t in threads),
            }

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
                self._reset_connection_locked()
                with self._state_lock:
                    cleared = len(self._threads)
                    self._clear_threads_locked()
            return {"action": "reset", "cleared_threads": cleared}

        raise ValueError("action must be one of: 'list', 'close', 'reset', 'prune_archived'.")

    def get_telemetry(
        self, limit: int = 50, *, session_key: str | None = None, session_only: bool = False,
    ) -> dict[str, Any]:
        defaults = read_codex_defaults()
        snap = self.telemetry.get_snapshot(
            limit=limit,
            session_key=session_key,
            session_only=session_only,
            defaults={
                "default_model": defaults.get("default_model"),
                "default_reasoning_effort": defaults.get("default_reasoning_effort"),
                "codex_exe": self._resolved_exe,
            },
        )
        session_keys = {
            key
            for section in ("active_calls", "history")
            for entry in snap.get(section, ())
            if isinstance(key := entry.get("session_key"), str) and key
        }
        snap["session_titles"] = resolve_session_titles(session_keys)
        if self._lifecycle_lock.acquire(blocking=False):
            try:
                cached_quota = self.get_cached_rate_limits()
                if cached_quota is not None:
                    cached_quota["quota_guard"] = self.evaluate_quota_guard(
                        quota=cached_quota, session_key=session_key,
                    )
            finally:
                self._lifecycle_lock.release()
        else:
            with self._state_lock:
                cached_quota = dict(self._quota_cache[1]) if self._quota_cache else None
                if cached_quota is not None:
                    cached_quota["quota_guard"] = dict(self._quota_guard_state or {})
        if cached_quota is not None:
            snap["quota"] = cached_quota
        return snap

    def get_tibo_reset_status(self, *, force: bool = False) -> dict[str, Any]:
        enabled = bool(self.get_prefs().get("tibo_monitor_enabled", True))
        return self.tibo_monitor.get_status(enabled=enabled, force=force)

    def dismiss_tibo_reset_alert(self, post_id: str) -> dict[str, Any]:
        enabled = bool(self.get_prefs().get("tibo_monitor_enabled", True))
        return self.tibo_monitor.dismiss(post_id, enabled=enabled)

    def clear_telemetry(self) -> dict[str, Any]:
        return self.telemetry.clear()

    @staticmethod
    def _parse_reset_timestamp(resets_at: Any) -> float | None:
        if isinstance(resets_at, str):
            try:
                reset_time = datetime.fromisoformat(resets_at.replace("Z", "+00:00"))
                if reset_time.tzinfo is None:
                    reset_time = reset_time.replace(tzinfo=timezone.utc)
                return reset_time.timestamp()
            except (ValueError, OSError, OverflowError):
                return None
        if type(resets_at) in (int, float) and (type(resets_at) is int or math.isfinite(resets_at)):
            return float(resets_at)
        return None

    def _load_quota_guard_disk_state(self) -> None:
        try:
            if not self._quota_guard_path.is_file():
                return
            data = json.loads(self._quota_guard_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("paused") is True:
                self._quota_guard_state = data
        except (OSError, ValueError):
            pass

    def _save_quota_guard_disk_state(self, state: dict[str, Any] | None) -> None:
        try:
            if state is None:
                self._quota_guard_path.unlink(missing_ok=True)
                return
            self._quota_guard_path.parent.mkdir(parents=True, exist_ok=True)
            self._quota_guard_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def has_active_codex_work(self) -> bool:
        """Return whether any Codex job or turn is still active."""
        with self._state_lock:
            if self._in_flight_turns:
                return True
        with self.job_manager._lock:
            return bool(self.job_manager._active_workers) or any(
                job.get("status") in {"running", "queued"} for job in self._jobs.values()
            )

    def _active_agy_restart_reservation_locked(self) -> tuple[str, float] | None:
        reservation = self._agy_restart_reservation
        if reservation is not None and reservation[1] <= time.monotonic():
            self._agy_restart_reservation = None
        return self._agy_restart_reservation

    def _check_agy_restart_window_locked(self) -> None:
        if self._active_agy_restart_reservation_locked() is not None:
            raise RuntimeError("AGY Desktop restart is committing. Retry the Codex job after the restart.")

    def reserve_agy_restart_window(self, token: str, ttl_sec: float = 15.0) -> bool:
        with self._lifecycle_lock:
            reservation = self._active_agy_restart_reservation_locked()
            if self._shutdown_signal.done() or self.has_active_codex_work() or (
                reservation is not None and reservation[0] != token
            ):
                return False
            self._agy_restart_reservation = (token, time.monotonic() + ttl_sec)
            return True

    def release_agy_restart_window(self, token: str | None = None) -> None:
        with self._lifecycle_lock:
            reservation = self._agy_restart_reservation
            if reservation is not None and (token is None or reservation[0] == token):
                self._agy_restart_reservation = None

    def withdraw_queued_jobs(
        self,
        *,
        reason: str = "5h_quota_low",
        resets_at: int | None = None,
        resets_at_iso: str | None = None,
        reset_estimated: bool = False,
        account_id: str | None = None,
        exclude_job: ExecutionJob | None = None,
    ) -> list[dict[str, Any]]:
        def build_disposition(job: dict[str, Any]) -> dict[str, Any]:
            try:
                prefs = self.get_prefs(session_key=job.get("session_key"))
            except ValueError:
                prefs = self.get_prefs()
            return _build_quota_disposition(
                prefs, {"resets_at": resets_at, "resets_at_iso": resets_at_iso, "reset_estimated": reset_estimated},
                stage=execution_stage(job.get("tool")), reason=reason, rotation_state="none",
                withdrawn_jobs=[],
            )

        return self.job_manager.withdraw_queued(
            reason, resets_at=resets_at, resets_at_iso=resets_at_iso, account_id=account_id,
            exclude_job=exclude_job, build_disposition=build_disposition,
        )

    def _handle_usage_limit_error(
        self, err: Any, *, partial_output: str = "", admitted: bool = False,
        connection_generation: int | None = None,
        session_key: str | None = None, stage: str = "other",
    ) -> RuntimeError:
        """Record 5h reset time, withdraw queued jobs, schedule rotation if another account is healthy, and build handback error."""
        now = time.time()
        err_text = str(err)
        prefs = self.get_prefs(session_key=session_key)
        configured = prefs.get("codex_accounts")
        stale = QuotaBlockedError(
            f"CODEX_QUOTA_EXCEEDED: Codex usage limit reported on a closed connection ({err_text}).",
            _build_quota_disposition(
                prefs, {}, stage=stage, reason="usage_limit_exceeded", rotation_state="none", withdrawn_jobs=[],
            ),
        )
        with self._lifecycle_lock:
            if connection_generation is not None and connection_generation != self._connection_generation:
                return stale
            active = self.account_pool.get_active_account(configured)
            identity = active["id"], self._connection_generation

        resets_at = parse_usage_limit_reset_hint(err_text, now_ts=now)
        weekly = {}
        weekly_reset = None
        try:
            live_quota = self._fetch_rate_limits_live(_defer_withdrawal=True)
            if live_quota.get("available"):
                live_resets = self._parse_reset_timestamp((live_quota.get("primary") or {}).get("resets_at"))
                if live_resets is not None and live_resets > now:
                    resets_at = int(live_resets)
                weekly = live_quota.get("secondary") or {}
                reset = self._parse_reset_timestamp(weekly.get("resets_at"))
                remaining = weekly.get("remaining_percent")
                if type(remaining) in (int, float) and remaining <= 0 and reset is not None and reset > now:
                    weekly_reset = int(reset)
        except Exception:
            pass
        primary_reset_trusted = resets_at is not None
        if resets_at is None:
            resets_at = int(now + 5 * 3600)
        guard_reset = weekly_reset if weekly_reset is not None else resets_at
        reason = "weekly_quota_exhausted" if weekly_reset is not None else "usage_limit_exceeded"
        resets_iso = datetime.fromtimestamp(guard_reset, tz=timezone.utc).isoformat()

        new_state = {
            "paused": True,
            "account_id": active["id"],
            "threshold_percent": float(prefs.get("quota_guard_5h_min_remaining_percent", 5)),
            "triggered_at": int(now),
            "resets_at": guard_reset,
            "resets_at_iso": resets_iso,
            "reset_estimated": weekly_reset is None and not primary_reset_trusted,
            "primary_remaining_percent": 0,
            "primary_used_percent": 100,
            "reason": reason,
        }
        with self._lifecycle_lock:
            if not self._quota_identity_matches_locked(identity, configured):
                return stale
            prefs = self.get_prefs(session_key=session_key)
            self._set_quota_guard_state_locked(new_state)
            self.account_pool.record_account_quota(
                active["id"],
                primary_remaining=0,
                primary_used=100,
                secondary_remaining=weekly.get("remaining_percent"),
                secondary_resets_at=weekly_reset,
                resets_at=resets_at,
                plan_type=self._account.get("planType"),
                paused=True,
                reason=reason,
                triggered_at=int(now),
                primary_reset_trusted=primary_reset_trusted,
            )
            next_acc = self._find_quota_rotation(prefs)
            rotated = None
            if next_acc is not None:
                with self._state_lock:
                    busy = bool(self._in_flight_turns)
                    if busy:
                        self._pending_rotation_after_drain = identity[1]
                if not busy:
                    rotated = self._commit_auto_switch_locked(active, next_acc, configured, "quota_blocked")
                if not busy and rotated is None:
                    next_acc = None
            if next_acc is not None:
                withdrawn = []
            else:
                with self._state_lock:
                    self._pending_rotation_after_drain = None
                withdrawn = self.withdraw_queued_jobs(
                    reason=reason, resets_at=guard_reset, resets_at_iso=resets_iso, account_id=identity[0],
                    reset_estimated=new_state["reset_estimated"],
                    exclude_job=self._current_job(),
                )
        rotation = "rotated" if rotated is not None else "waiting_drain" if next_acc is not None else "none"
        withdrawn = _withdrawn_jobs_for_session(withdrawn, session_key)
        disposition = _build_quota_disposition(
            prefs, new_state, stage=stage, reason=reason, rotation_state=rotation, withdrawn_jobs=withdrawn,
        )
        if rotated is not None:
            rotate_note = f" Auto-rotated to Codex account '{next_acc['label']}' ({next_acc['id']})."
        elif next_acc is not None:
            rotate_note = (
                f" Auto-rotating to next healthy Codex account '{next_acc['label']}' ({next_acc['id']}) once in-flight work clears."
            )
        elif disposition["policy"] == "ask_user":
            rotate_note = " No alternative healthy Codex account is available. Ask the user how to proceed."
        elif not admitted:
            rotate_note = (
                f" No alternative healthy Codex account available; Antigravity should take over and complete the task locally until {resets_iso}."
            )
        else:
            rotate_note = " No alternative healthy Codex account is available."
        withdrawn_note = f" Withdrawn queued jobs: {len(withdrawn)}." if withdrawn else ""
        partial_note = f" Partial output preserved ({len(partial_output)} chars)." if partial_output else ""
        error_code = "CODEX_QUOTA_EXCEEDED" if admitted else "CODEX_QUOTA_HANDBACK"
        window = "weekly" if weekly_reset is not None else "5h"
        return QuotaBlockedError(
            f"{error_code}: Codex account '{active['label']}' hit usage limit ({err_text}). "
            f"Recorded {window} reset at {resets_iso} (resets_at={guard_reset}).{rotate_note}{withdrawn_note}{partial_note}",
            disposition,
        )

    def _find_quota_rotation(self, prefs: dict[str, Any]) -> dict[str, Any] | None:
        if not prefs.get("account_rotation_enabled", True):
            return None
        candidate = self.account_pool.pick_auto_switch_candidate(
            prefs.get("codex_accounts"),
            min_remaining_percent=float(prefs.get("quota_guard_5h_min_remaining_percent", 5)),
        )
        if not self.account_pool.can_auto_rotate():
            self.account_pool.record_auto_switch_event("quota_blocked", "blocked", "cooldown_active", candidate)
            return None
        if candidate is None:
            self.account_pool.record_auto_switch_event("quota_blocked", "blocked", "no_eligible_candidates")
        return candidate

    def _commit_auto_switch_locked(
        self, active: dict[str, Any], candidate: dict[str, Any],
        configured: list[dict[str, Any]] | None, trigger: str,
    ) -> dict[str, Any] | None:
        try:
            self._reset_connection_locked()
            self.account_pool.set_active_account(candidate["id"], configured)
        except Exception:
            self.account_pool.record_auto_switch_event(trigger, "failed", "switch_failed", candidate)
            return None
        self._clear_account_quota_locked()
        self.account_pool.mark_auto_rotated()
        self.account_pool.record_auto_switch_event(trigger, "switched", candidate["selection_reason"], candidate)
        return {
            "rotated": True,
            "from_account_id": active["id"],
            "to_account_id": candidate["id"],
            "to_account_label": candidate["label"],
        }

    def _try_rotate_to_next_healthy_account(self, *, prefs: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Fail over to the highest-ranked eligible account after in-flight turns finish."""
        with self._lifecycle_lock:
            if self._shutdown_signal.done() or self._reset_credit_in_progress:
                return None
            eff_prefs = self.get_prefs(session_key=prefs.get("session_key")) if prefs is not None else self.get_prefs()
            configured = eff_prefs.get("codex_accounts")
            active = self.account_pool.get_active_account(configured)
            candidate = self._find_quota_rotation(eff_prefs)
            if candidate is None:
                return None
            with self._state_lock:
                if self._in_flight_turns > 0:
                    self._pending_rotation_after_drain = self._connection_generation
                    return None
            return self._commit_auto_switch_locked(active, candidate, configured, "quota_blocked")

    def _fresh_active_quota_snapshot_locked(self, identity: tuple[str, int]) -> dict[str, Any] | None:
        if self._allow_api_key() or self._account.get("type") != "chatgpt":
            return None
        with self._state_lock:
            cached = self._quota_cache
            guard = self._quota_guard_state or {}
            if guard.get("paused") and guard.get("account_id") in (None, identity[0]):
                return None
            if (
                self._live_quota_identity != identity or identity[1] != self._connection_generation
                or cached is None or self._proc is None or self._proc.poll() is not None
            ):
                return None
        stamp, payload = cached
        if (
            not payload.get("available") or payload.get("account_id") != identity[0]
            or not 0 <= time.monotonic() - stamp <= 60
        ):
            return None
        secondary = payload.get("secondary") or {}
        return {**payload, "secondary": {**secondary, "resets_at": self._parse_reset_timestamp(secondary.get("resets_at"))}}

    def _maybe_proactive_rotate_earliest_reset(self) -> dict[str, Any] | None:
        with self._lifecycle_lock:
            if self._shutdown_signal.done() or self._reset_credit_in_progress:
                return None
            prefs = self.get_prefs()
            if (
                not prefs.get("account_rotation_enabled", True)
                or not prefs.get("account_proactive_earliest_reset", False)
                or not prefs["codex_enabled"]
                or self.has_active_codex_work()
                or not self.account_pool.can_auto_rotate()
            ):
                return None
            configured = prefs.get("codex_accounts")
            active = self.account_pool.get_active_account(configured)
            snap_identity = (active["id"], self._connection_generation)
            snapshot = self._fresh_active_quota_snapshot_locked(snap_identity)
            if snapshot is None or not active["enabled"]:
                return None
            now = time.time()
            threshold = float(prefs.get("quota_guard_5h_min_remaining_percent", 5))
            candidate = self.account_pool.pick_auto_switch_candidate(
                configured, now_ts=now, min_remaining_percent=threshold,
            )
            if not self.account_pool.proactive_switch_ready(
                active["id"], snapshot, candidate, min_remaining_percent=threshold, now_ts=now,
            ):
                return None
            if self._fresh_active_quota_snapshot_locked(snap_identity) is None:
                return None
            return self._commit_auto_switch_locked(active, candidate, configured, "proactive_earliest_reset")

    def get_pending_login_status(self) -> dict[str, Any]:
        with self._browser_login_lock:
            return dict(self._browser_login_state)

    def cancel_browser_account_login(self) -> dict[str, Any]:
        proc: subprocess.Popen[str] | None = None
        staging: Path | None = None
        with self._browser_login_lock:
            proc = self._browser_login_proc
            staging = self._browser_login_staging
            self._browser_login_proc = None
            self._browser_login_staging = None
            was_active = bool(self._browser_login_state.get("active"))
            self._browser_login_state = {
                "active": False,
                "status": "cancelled" if was_active else "idle",
                "auth_url": None,
                "started_at": None,
                "completed_account_id": None,
                "completed_account_label": None,
                "updated_existing": False,
                "error": None,
            }
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if staging is not None and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        return {
            "ok": True,
            "login": self.get_pending_login_status(),
            "pool": self.get_accounts_status(),
        }

    def start_browser_account_login(self, *, label: str | None = None, timeout_sec: int = 300) -> dict[str, Any]:
        """Launch official `codex login` in an isolated CODEX_HOME so the user signs in via browser OAuth."""
        self.cancel_browser_account_login()
        flow_id = uuid.uuid4().hex[:10]
        staging = self.account_pool.create_login_staging_dir(flow_id)
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper() not in {"OPENAI_API_KEY", "CODEX_API_KEY"}
        }
        env["CODEX_HOME"] = str(staging)
        exe = self.codex_exe
        popen_kwargs: dict[str, Any] = {
            "cwd": str(staging),
            "env": env,
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.Popen([exe, "login"], **popen_kwargs)
        except OSError as exc:
            shutil.rmtree(staging, ignore_errors=True)
            raise RuntimeError(f"Failed to start official `codex login`: {exc}") from exc

        url_ready = threading.Event()
        started_ts = int(time.time())
        with self._browser_login_lock:
            self._browser_login_proc = proc
            self._browser_login_staging = staging
            self._browser_login_state = {
                "active": True,
                "status": "waiting",
                "auth_url": None,
                "started_at": started_ts,
                "completed_account_id": None,
                "completed_account_label": None,
                "updated_existing": False,
                "error": None,
            }

        url_re = re.compile(r"https://[^\s\"'<>`)\]]+")

        def _watchdog() -> None:
            with self._browser_login_lock:
                if self._browser_login_proc is not proc:
                    return
                self._browser_login_state["error"] = "Browser login timed out (5m)."
            try:
                proc.terminate()
            except Exception:
                pass

        timer = threading.Timer(max(15, int(timeout_sec)), _watchdog)
        timer.daemon = True
        timer.start()

        def _watch() -> None:
            output_tail: deque[str] = deque(maxlen=25)
            try:
                if proc.stdout is not None:
                    with proc.stdout:
                        for raw_line in proc.stdout:
                            line = raw_line.strip()
                            if line:
                                output_tail.append(line)
                            m = url_re.search(line)
                            if m:
                                found_url = m.group(0).rstrip(".,;:")
                                with self._browser_login_lock:
                                    if self._browser_login_proc is proc and not self._browser_login_state.get("auth_url"):
                                        self._browser_login_state["auth_url"] = found_url
                                url_ready.set()
                rc = proc.wait()
            except Exception as exc:
                rc = -1
                output_tail.append(str(exc))
            finally:
                timer.cancel()
                url_ready.set()

            with self._browser_login_lock:
                if self._browser_login_proc is not proc:
                    # Cancelled or superseded by a newer login flow.
                    return

            if rc == 0:
                try:
                    prefs = self.get_prefs()
                    existing = self.account_pool.normalize_accounts(prefs.get("codex_accounts"))
                    entry, updated_existing, ident = self.account_pool.finalize_browser_login(
                        staging_dir=staging,
                        configured=existing,
                        label=label,
                    )
                    if not updated_existing:
                        self.set_prefs({"codex_accounts": [*existing, entry]})
                    if ident.get("plan_type"):
                        self.account_pool.update_runtime(entry["id"], {"plan_type": ident["plan_type"]})
                    with self._browser_login_lock:
                        if self._browser_login_proc is proc:
                            self._browser_login_proc = None
                            self._browser_login_staging = None
                            self._browser_login_state = {
                                "active": False,
                                "status": "completed",
                                "auth_url": None,
                                "started_at": started_ts,
                                "completed_account_id": entry["id"],
                                "completed_account_label": entry["label"],
                                "updated_existing": updated_existing,
                                "error": None,
                            }
                    return
                except Exception as exc:
                    err_msg = str(exc)
            else:
                with self._browser_login_lock:
                    preset_err = self._browser_login_state.get("error")
                err_msg = preset_err or ("\n".join(output_tail) or f"`codex login` exited with status {rc}.")

            shutil.rmtree(staging, ignore_errors=True)
            with self._browser_login_lock:
                if self._browser_login_proc is proc:
                    self._browser_login_proc = None
                    self._browser_login_staging = None
                    self._browser_login_state = {
                        "active": False,
                        "status": "failed",
                        "auth_url": None,
                        "started_at": started_ts,
                        "completed_account_id": None,
                        "completed_account_label": None,
                        "updated_existing": False,
                        "error": err_msg[:300],
                    }

        threading.Thread(target=_watch, daemon=True, name=f"codex-login-{flow_id}").start()
        url_ready.wait(timeout=3.5)
        return {
            "ok": True,
            "login": self.get_pending_login_status(),
            "pool": self.get_accounts_status(),
        }

    def get_accounts_status(self) -> dict[str, Any]:
        with self._lifecycle_lock:
            prefs = self.get_prefs()
            configured = prefs.get("codex_accounts")
            identity = self._quota_identity_locked(configured)
            with self._state_lock:
                in_flight = self._in_flight_turns
                pending_rotation = self._pending_rotation_after_drain == identity[1]
            status = self.account_pool.build_status(
                configured,
                rotation_enabled=bool(prefs.get("account_rotation_enabled", True)),
                proactive_earliest_reset=bool(prefs.get("account_proactive_earliest_reset", False)),
                min_remaining_percent=float(prefs.get("quota_guard_5h_min_remaining_percent", 5)),
                pending_rotation=pending_rotation,
                in_flight_turns=in_flight,
                active_quota_snapshot=self._fresh_active_quota_snapshot_locked(identity),
                active_jobs=self.has_active_codex_work(),
            )
        status["pending_login"] = self.get_pending_login_status()
        return status

    def import_account(
        self,
        *,
        label: str,
        auth_json_path: str | None = None,
        codex_home: str | None = None,
        capture_current: bool = False,
    ) -> dict[str, Any]:
        prefs = self.get_prefs()
        existing = self.account_pool.normalize_accounts(prefs.get("codex_accounts"))
        new_entry = self.account_pool.prepare_imported_profile(
            label=label,
            configured=existing,
            auth_json_path=auth_json_path,
            codex_home=codex_home,
            capture_current=capture_current,
        )
        updated_accounts = [*existing, new_entry]
        self.set_prefs({"codex_accounts": updated_accounts})
        return {
            "ok": True,
            "account": new_entry,
            "pool": self.get_accounts_status(),
        }

    def switch_account(self, account_id: str, *, force: bool = False) -> dict[str, Any]:
        prefs = self.get_prefs()
        with self._lifecycle_lock:
            with self._state_lock:
                if self._in_flight_turns > 0 and not force:
                    raise RuntimeError(
                        f"Cannot switch Codex account while {self._in_flight_turns} turn(s) are still running; wait for completion."
                    )
            target = self.account_pool.set_active_account(account_id, prefs.get("codex_accounts"))
            self._clear_account_connection_locked()
        return {
            "ok": True,
            "active_account": target,
            "pool": self.get_accounts_status(),
        }

    def _set_quota_guard_state_locked(self, state: dict[str, Any] | None) -> None:
        with self._state_lock:
            self._quota_guard_state = state
        self._save_quota_guard_disk_state(state)

    def _clear_account_connection_locked(self) -> None:
        self._reset_connection_locked()
        self._clear_account_quota_locked()

    def _clear_account_quota_locked(self) -> None:
        with self._state_lock:
            self._quota_cache = None
            self._live_quota_identity = None
            self._pending_rotation_after_drain = None
        self._set_quota_guard_state_locked(None)

    def remove_account(self, account_id: str) -> dict[str, Any]:
        prefs = self.get_prefs()
        existing = self.account_pool.normalize_accounts(prefs.get("codex_accounts"))
        if len(existing) <= 1:
            raise ValueError("Cannot remove the last remaining Codex account.")
        remaining = [a for a in existing if a["id"] != account_id]
        if len(remaining) == len(existing):
            raise ValueError(f"Unknown Codex account id: {account_id!r}")
        active = self.account_pool.get_active_account(existing)
        with self._lifecycle_lock:
            self.set_prefs({"codex_accounts": remaining})
            if active["id"] == account_id:
                self.account_pool.set_active_account(remaining[0]["id"], remaining)
                self._clear_account_connection_locked()
        return {"ok": True, "removed_id": account_id, "pool": self.get_accounts_status()}

    def update_account_config(
        self,
        account_id: str,
        *,
        enabled: bool | None = None,
        priority: int | None = None,
    ) -> dict[str, Any]:
        prefs = self.get_prefs()
        existing = self.account_pool.normalize_accounts(prefs.get("codex_accounts"))
        found = False
        updated = []
        for acc in existing:
            if acc["id"] == account_id:
                found = True
                next_acc = dict(acc)
                if enabled is not None:
                    next_acc["enabled"] = bool(enabled)
                if priority is not None:
                    if type(priority) is not int or not 1 <= priority <= 99:
                        raise ValueError("priority must be an integer between 1 and 99.")
                    next_acc["priority"] = priority
                updated.append(next_acc)
            else:
                updated.append(acc)
        if not found:
            raise ValueError(f"Unknown Codex account id: {account_id!r}")
        if not any(a["enabled"] for a in updated):
            raise ValueError("At least one Codex account must remain enabled.")
        self.set_prefs({"codex_accounts": updated})
        return {"ok": True, "pool": self.get_accounts_status()}

    def set_account_enabled(self, account_id: str, enabled: bool) -> dict[str, Any]:
        return self.update_account_config(account_id, enabled=enabled)

    def rotate_next_account(self, *, force: bool = False, prefer_highest_quota: bool = False) -> dict[str, Any]:
        with self._state_lock:
            if self._in_flight_turns > 0 and not force:
                raise RuntimeError(
                    f"Cannot rotate Codex account while {self._in_flight_turns} turn(s) are still running; wait for completion."
                )
        prefs = self.get_prefs()
        configured = prefs.get("codex_accounts")
        threshold = float(prefs.get("quota_guard_5h_min_remaining_percent", 5))
        active = self.account_pool.get_active_account(configured)
        next_acc = self.account_pool.pick_next_available_account(
            configured,
            exclude_ids={active["id"]},
            prefer_highest_quota=prefer_highest_quota,
            min_remaining_percent=threshold,
        )
        if next_acc is None:
            raise RuntimeError("No other healthy enabled Codex account is currently available to rotate to.")
        return self.switch_account(next_acc["id"], force=force)

    def switch_to_best_account(self, *, force: bool = False) -> dict[str, Any]:
        return self.rotate_next_account(force=force, prefer_highest_quota=True)

    def evaluate_quota_guard(
        self,
        *,
        prefs: dict[str, Any] | None = None,
        quota: dict[str, Any] | None = None,
        session_key: str | None = None,
        allow_live_refresh: bool = False,
        _expected_identity: tuple[str, int] | None = None,
        _defer_withdrawal: bool = False,
    ) -> dict[str, Any]:
        """Dynamically evaluate 5h quota boundary; keep running turns finishing, withdraw queued, rotate or pause until 5h reset."""
        eff_prefs = prefs if prefs is not None else self.get_prefs(session_key=session_key)
        threshold = float(eff_prefs.get("quota_guard_5h_min_remaining_percent", 5))
        configured_accounts = eff_prefs.get("codex_accounts")
        with self._lifecycle_lock:
            if _expected_identity is not None and _expected_identity[1] != self._connection_generation:
                return {"active": False, "paused": False, "strategy_tier": "unknown", "reason": "account_changed"}
            active_account = self.account_pool.get_active_account(configured_accounts)
            identity = active_account["id"], self._connection_generation
            with self._state_lock:
                in_flight = self._in_flight_turns
                persisted = dict(self._quota_guard_state) if self._quota_guard_state else None
            current_quota = quota if quota is not None else self.get_cached_rate_limits()
        base: dict[str, Any] = {
            "active": False,
            "paused": False,
            "strategy_tier": "disabled",
            "threshold_percent": threshold,
            "primary_remaining_percent": None,
            "primary_used_percent": None,
            "resets_at": None,
            "resets_at_iso": None,
            "seconds_until_reset": None,
            "triggered_at": None,
            "auto_resumed": False,
            "reason": None,
            "message": None,
            "active_account_id": active_account["id"],
            "active_account_label": active_account["label"],
            "can_rotate": False,
            "next_available_account": None,
            "in_flight_turns": in_flight,
            "exhausted_behavior": eff_prefs.get("quota_exhausted_behavior", DEFAULT_PREFS["quota_exhausted_behavior"]),
        }
        next_step = (
            "Ask the user how to proceed."
            if base["exhausted_behavior"] == "ask_user" else "Antigravity handles tasks locally."
        )

        def paused_view(withdrawn: list[dict[str, Any]] | None = None) -> dict[str, Any]:
            with self._state_lock:
                base["in_flight_turns"] = self._in_flight_turns
            rotation = "none"
            if base["can_rotate"]:
                rotation = "waiting_drain" if base["in_flight_turns"] > 0 else "ready_to_rotate"
            base["disposition"] = _build_quota_disposition(
                eff_prefs, base, stage="other", reason=base["reason"],
                rotation_state=rotation, withdrawn_jobs=_withdrawn_jobs_for_session(withdrawn or [], session_key),
            )
            return base

        if _expected_identity is not None and _expected_identity != identity:
            base.update(strategy_tier="unknown", reason="account_changed")
            return base
        if eff_prefs.get("codex_enabled") is False:
            base["reason"] = "codex_disabled"
            return base
        if self._allow_api_key():
            base["strategy_tier"] = "api_key"
            base["reason"] = "api_key"
            return base

        base["active"] = True
        now = time.time()
        auto_resumed = False

        if persisted and persisted.get("account_id") not in (None, identity[0]):
            persisted = None

        def clear_pause() -> None:
            with self._lifecycle_lock:
                if self._quota_identity_matches_locked(identity, configured_accounts):
                    with self._state_lock:
                        self._pending_rotation_after_drain = None
                    self._set_quota_guard_state_locked(None)

        def find_rotation() -> dict[str, Any] | None:
            with self._lifecycle_lock:
                if not self._quota_identity_matches_locked(identity, configured_accounts):
                    return None
                current_prefs = self.get_prefs(session_key=session_key)
                return self._find_quota_rotation({**current_prefs, "quota_guard_5h_min_remaining_percent": threshold})

        def quota_recovered(snapshot: dict[str, Any] | None, pause: dict[str, Any]) -> bool:
            if not snapshot or not snapshot.get("available") or snapshot.get("ordinary_usage_allowed") is False:
                return False
            primary = (snapshot.get("primary") or {}).get("remaining_percent")
            weekly = (snapshot.get("secondary") or {}).get("remaining_percent")
            return (
                type(primary) in (int, float) and primary > threshold
                and (pause.get("reason") != "weekly_quota_exhausted" or (type(weekly) in (int, float) and weekly > 0))
            )

        # Check whether a previously recorded 5h pause has elapsed or been cleared by fresh quota.
        if persisted and persisted.get("paused"):
            rec_resets = self._parse_reset_timestamp(persisted.get("resets_at"))
            triggered_at = float(persisted.get("triggered_at") or 0)
            fresh_quota = (
                isinstance(current_quota, dict)
                and current_quota.get("available") is True
                and float(current_quota.get("fetched_at") or 0) > triggered_at
            )
            if fresh_quota and quota_recovered(current_quota, persisted):
                clear_pause()
                persisted = None
                auto_resumed = True

            if persisted is not None and rec_resets is not None and now >= rec_resets:
                if allow_live_refresh:
                    refreshed = self._fetch_rate_limits_live(_defer_withdrawal=_defer_withdrawal)
                    if refreshed.get("available"):
                        current_quota = refreshed
                if quota_recovered(current_quota, persisted):
                    clear_pause()
                    persisted = None
                    auto_resumed = True
                elif not allow_live_refresh:
                    # Reset timestamp already passed while reading cached state: release lock so next live check refreshes.
                    clear_pause()
                    persisted = None
                    auto_resumed = True

        # Evaluate current quota snapshot against threshold.
        if isinstance(current_quota, dict) and current_quota.get("available") is True:
            primary = current_quota.get("primary") or {}
            rem = primary.get("remaining_percent")
            used = primary.get("used_percent")
            resets_ts = self._parse_reset_timestamp(primary.get("resets_at"))
            ordinary_blocked = current_quota.get("ordinary_usage_allowed") is False
            sec_win = current_quota.get("secondary") or {}
            sec_rem = sec_win.get("remaining_percent")
            sec_resets = self._parse_reset_timestamp(sec_win.get("resets_at"))
            base["primary_remaining_percent"] = rem if type(rem) in (int, float) else None
            base["primary_used_percent"] = used if type(used) in (int, float) else None

            low_5h = type(rem) in (int, float) and rem <= threshold
            low_weekly = type(sec_rem) in (int, float) and sec_rem <= 0 and sec_resets is not None and sec_resets > now
            if low_5h or low_weekly or ordinary_blocked:
                effective_resets = int(resets_ts) if resets_ts is not None else int(now + 5 * 3600)
                reset_estimated = resets_ts is None
                if persisted and persisted.get("resets_at") and (resets_ts is None or resets_ts <= now):
                    rec_ts = self._parse_reset_timestamp(persisted.get("resets_at"))
                    if rec_ts is not None and rec_ts > now and persisted.get("reason") != "weekly_quota_exhausted":
                        effective_resets = int(rec_ts)
                        reset_estimated = persisted.get("reset_estimated", False)
                guard_resets = int(sec_resets) if low_weekly else effective_resets
                reset_estimated = reset_estimated and not low_weekly
                resets_iso = datetime.fromtimestamp(guard_resets, tz=timezone.utc).isoformat()
                triggered_ts = int(persisted.get("triggered_at") or now) if persisted else int(now)
                reason = "weekly_quota_exhausted" if low_weekly else "5h_quota_low" if low_5h else "ordinary_usage_blocked"
                new_state = {
                    "paused": True,
                    "account_id": active_account["id"],
                    "threshold_percent": threshold,
                    "triggered_at": triggered_ts,
                    "resets_at": guard_resets,
                    "resets_at_iso": resets_iso,
                    "reset_estimated": reset_estimated,
                    "primary_remaining_percent": base["primary_remaining_percent"],
                    "primary_used_percent": base["primary_used_percent"],
                    "reason": reason,
                }
                withdrawn = []
                with self._lifecycle_lock:
                    if not self._quota_identity_matches_locked(identity, configured_accounts):
                        base.update(strategy_tier="unknown", reason="account_changed")
                        return base
                    self._set_quota_guard_state_locked(new_state)
                    self.account_pool.record_account_quota(
                        identity[0],
                        primary_remaining=base["primary_remaining_percent"],
                        primary_used=base["primary_used_percent"],
                        secondary_remaining=sec_win.get("remaining_percent"),
                        secondary_used=sec_win.get("used_percent"),
                        secondary_resets_at=int(sec_resets) if sec_resets is not None else None,
                        reset_credits_available=current_quota.get("reset_credits_available"),
                        resets_at=effective_resets,
                        plan_type=current_quota.get("plan_type"),
                        paused=True,
                        reason=reason,
                        triggered_at=triggered_ts,
                        primary_reset_trusted=resets_ts is not None and effective_resets == int(resets_ts),
                    )
                    next_acc = find_rotation()
                    if next_acc is not None:
                        with self._state_lock:
                            if self._in_flight_turns:
                                self._pending_rotation_after_drain = identity[1]
                    else:
                        with self._state_lock:
                            self._pending_rotation_after_drain = None
                        if not _defer_withdrawal:
                            withdrawn = self.withdraw_queued_jobs(
                                reason=reason, resets_at=guard_resets, resets_at_iso=resets_iso, account_id=identity[0],
                                reset_estimated=reset_estimated,
                            )
                base.update(
                    {
                        "paused": True,
                        "strategy_tier": "paused_antigravity_only",
                        "resets_at": guard_resets,
                        "resets_at_iso": resets_iso,
                        "reset_estimated": reset_estimated,
                        "seconds_until_reset": max(0, int(guard_resets - now)),
                        "triggered_at": triggered_ts,
                        "reason": reason,
                        "can_rotate": next_acc is not None,
                        "next_available_account": next_acc["id"] if next_acc else None,
                        "message": (
                            ("Codex weekly quota exhausted. " if low_weekly else
                             f"Codex 5h quota remaining {base['primary_remaining_percent']}% (<= {threshold:g}%). ")
                            + (
                                f"Next healthy account '{next_acc['label']}' ready for rotation after in-flight tasks complete."
                                if next_acc
                                else f"Codex calls paused until reset ({resets_iso}). {next_step}"
                            )
                        ),
                    }
                )
                return paused_view(withdrawn)

            # Not low: if there is still an unexpired persisted pause (e.g., stale quota), honor it only if quota wasn't fresher.
            if persisted and persisted.get("paused"):
                rec_resets = self._parse_reset_timestamp(persisted.get("resets_at"))
                if rec_resets is not None and now < rec_resets:
                    next_acc = find_rotation()
                    resets_int = int(rec_resets)
                    resets_iso = datetime.fromtimestamp(resets_int, tz=timezone.utc).isoformat()
                    base.update(
                        {
                            "paused": True,
                            "strategy_tier": "paused_antigravity_only",
                            "primary_remaining_percent": persisted.get("primary_remaining_percent", base["primary_remaining_percent"]),
                            "primary_used_percent": persisted.get("primary_used_percent", base["primary_used_percent"]),
                            "resets_at": resets_int,
                            "resets_at_iso": resets_iso,
                            "reset_estimated": persisted.get("reset_estimated", False),
                            "seconds_until_reset": max(0, int(resets_int - now)),
                            "triggered_at": persisted.get("triggered_at"),
                            "can_rotate": next_acc is not None,
                            "next_available_account": next_acc["id"] if next_acc else None,
                            "reason": persisted.get("reason") or "5h_quota_low",
                            "message": (
                                f"Next healthy account '{next_acc['label']}' ready for rotation after in-flight tasks complete."
                                if next_acc
                                else f"Codex quota paused until {resets_iso}. {next_step}"
                            ),
                        }
                    )
                    return paused_view()

            # Active and above stop threshold.
            resets_int = int(resets_ts) if resets_ts is not None else None
            resets_iso = datetime.fromtimestamp(resets_int, tz=timezone.utc).isoformat() if resets_int is not None else None
            sec_used = sec_win.get("used_percent")
            with self._lifecycle_lock:
                if not self._quota_identity_matches_locked(identity, configured_accounts):
                    base.update(strategy_tier="unknown", reason="account_changed")
                    return base
                self.account_pool.record_account_quota(
                    active_account["id"],
                    primary_remaining=base["primary_remaining_percent"],
                    primary_used=base["primary_used_percent"],
                    secondary_remaining=sec_rem if type(sec_rem) in (int, float) else None,
                    secondary_used=sec_used if type(sec_used) in (int, float) else None,
                    secondary_resets_at=int(sec_resets) if sec_resets is not None else None,
                    reset_credits_available=current_quota.get("reset_credits_available"),
                    resets_at=resets_int,
                    plan_type=current_quota.get("plan_type"),
                    paused=False,
                    reason=None,
                )
            base.update(
                {
                    "strategy_tier": "normal",
                    "resets_at": resets_int,
                    "resets_at_iso": resets_iso,
                    "seconds_until_reset": max(0, int(resets_int - now)) if resets_int is not None else None,
                    "auto_resumed": auto_resumed,
                }
            )
            return base

        # No cached quota available, but persisted pause is still active before resets_at.
        if persisted and persisted.get("paused"):
            rec_resets = self._parse_reset_timestamp(persisted.get("resets_at"))
            if rec_resets is not None and now < rec_resets:
                next_acc = find_rotation()
                resets_int = int(rec_resets)
                resets_iso = datetime.fromtimestamp(resets_int, tz=timezone.utc).isoformat()
                base.update(
                    {
                        "paused": True,
                        "strategy_tier": "paused_antigravity_only",
                        "primary_remaining_percent": persisted.get("primary_remaining_percent"),
                        "primary_used_percent": persisted.get("primary_used_percent"),
                        "resets_at": resets_int,
                        "resets_at_iso": resets_iso,
                        "reset_estimated": persisted.get("reset_estimated", False),
                        "seconds_until_reset": max(0, int(resets_int - now)),
                        "triggered_at": persisted.get("triggered_at"),
                        "can_rotate": next_acc is not None,
                        "next_available_account": next_acc["id"] if next_acc else None,
                        "reason": persisted.get("reason") or "5h_quota_low",
                        "message": (
                            f"Next healthy account '{next_acc['label']}' ready for rotation after in-flight tasks complete."
                            if next_acc
                            else f"Codex quota paused until {resets_iso}. {next_step}"
                        ),
                    }
                )
                return paused_view()

        base["strategy_tier"] = "unknown"
        base["auto_resumed"] = auto_resumed
        return base

    def _load_quota_disk_cache(self) -> None:
        try:
            if not self._quota_cache_path.is_file():
                return
            data = json.loads(self._quota_cache_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("available"):
                account_id = self.account_pool.get_active_account(self.get_prefs().get("codex_accounts"))["id"]
                if not isinstance(data.get("account_id"), str) or data.get("account_id") != account_id:
                    return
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
        with self._lifecycle_lock:
            account_id, _ = self._quota_identity_locked(self.get_prefs().get("codex_accounts"))
            if self._allow_api_key():
                return {
                    "available": False,
                    "mode": "api_key",
                    "reason": "API Key billing mode has no 5h/weekly subscription window.",
                    "primary": None,
                    "secondary": None,
                    "plan_type": None,
                    "reset_credits_available": 0,
                    "account_id": account_id,
                }
            with self._state_lock:
                cached = self._quota_cache
            if cached is not None and cached[1].get("account_id", account_id) == account_id:
                return {**cached[1], "account_id": account_id}
            return None

    def _fetch_rate_limits_live(
        self, *, auto_switch: bool = False, _defer_withdrawal: bool = False,
    ) -> dict[str, Any]:
        identity = None
        try:
            with self._lifecycle_lock:
                self.ensure_started()
                identity = self._quota_identity_locked(self.get_prefs().get("codex_accounts"))
            raw = self._request("account/rateLimits/read", {}, timeout_sec=15.0)
            rl = raw.get("rateLimits") or {}
            primary = rl.get("primary")
            secondary = rl.get("secondary")
            reset_credits = raw.get("rateLimitResetCredits") or {}
            raw_credit_rows = reset_credits.get("credits")
            credit_details: list[dict[str, Any]] = []
            if isinstance(raw_credit_rows, list):
                for item in raw_credit_rows:
                    if isinstance(item, dict) and item.get("id"):
                        credit_details.append(
                            {
                                "id": str(item["id"]),
                                "status": str(item.get("status") or "unknown"),
                                "reset_type": str(item.get("resetType") or "unknown"),
                                "granted_at": item.get("grantedAt"),
                                "expires_at": item.get("expiresAt"),
                                "title": item.get("title"),
                                "description": item.get("description"),
                            }
                        )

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

            fmt_primary = _fmt_window(primary)
            fmt_secondary = _fmt_window(secondary)
            ordinary_allowed = raw.get("ordinaryUsageAllowed")
            ordinary_allowed_bool = True if ordinary_allowed is None else bool(ordinary_allowed)
            reset_eligible_hint = (
                (ordinary_allowed is False)
                or (fmt_primary is not None and fmt_primary.get("used_percent") == 100)
                or (fmt_secondary is not None and fmt_secondary.get("used_percent") == 100)
            )

            payload: dict[str, Any] = {
                "available": bool(primary or secondary),
                "mode": "chatgpt_official",
                "ordinary_usage_allowed": ordinary_allowed_bool,
                "reset_eligible_hint": reset_eligible_hint,
                "plan_type": rl.get("planType") or self._account.get("planType"),
                "primary": fmt_primary,
                "secondary": fmt_secondary,
                "reset_credits_available": int(reset_credits.get("availableCount") or 0),
                "reset_credits": credit_details,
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
                "reset_credits": [],
            }

        with self._lifecycle_lock:
            active_identity = self._quota_identity_locked(self.get_prefs().get("codex_accounts"))
            with self._state_lock:
                if identity is not None and (
                    identity != active_identity or identity[1] != self._connection_generation
                ):
                    return {
                        "available": False, "mode": "unavailable",
                        "reason": "Codex account changed during quota refresh.",
                        "primary": None, "secondary": None, "reset_credits_available": 0,
                        "account_id": active_identity[0],
                    }
                payload["account_id"] = active_identity[0]
                if payload.get("available") or self._quota_cache is None:
                    self._quota_cache = (time.monotonic(), payload)
                    self._live_quota_identity = identity if payload.get("available") else None
            self._save_quota_disk_cache(payload)
            guard = self.evaluate_quota_guard(
                quota=payload, _expected_identity=identity, _defer_withdrawal=_defer_withdrawal,
            )
            if auto_switch and not self._reset_credit_in_progress:
                if guard.get("paused") and guard.get("can_rotate"):
                    self._try_rotate_to_next_healthy_account()
                elif payload.get("available"):
                    self._maybe_proactive_rotate_earliest_reset()
            return {**payload, "quota_guard": guard}

    def get_rate_limits(self, *, force: bool = False, session_key: str | None = None) -> dict[str, Any]:
        """Read official 5h/weekly rate limits with disk-backed SWR cache (60s fresh TTL)."""
        now = time.monotonic()
        if self._allow_api_key():
            return self.get_cached_rate_limits() or {}

        prefs = self.get_prefs(session_key=session_key)
        if prefs["codex_enabled"] is False:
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
                "account_id": self.account_pool.get_active_account(prefs.get("codex_accounts"))["id"],
            }

        with self._lifecycle_lock:
            identity = self._quota_identity_locked(prefs.get("codex_accounts"))
            with self._state_lock:
                cached = self._quota_cache

        if not force and cached is not None and cached[1].get("account_id", identity[0]) == identity[0]:
            age = now - cached[0]
            cached_payload = {**cached[1], "account_id": identity[0]}
            cached_payload["quota_guard"] = self.evaluate_quota_guard(
                quota=cached_payload, prefs=prefs, session_key=session_key, _expected_identity=identity
            )
            if age < 60.0:
                return cached_payload
            # Stale-While-Revalidate: return cached immediately and refresh asynchronously
            with self._state_lock:
                start_refresh = not self._quota_refreshing
                if start_refresh:
                    self._quota_refreshing = True

            if start_refresh:
                def _bg_refresh() -> None:
                    try:
                        self._fetch_rate_limits_live(auto_switch=True)
                    finally:
                        with self._state_lock:
                            self._quota_refreshing = False

                try:
                    threading.Thread(target=_bg_refresh, daemon=True).start()
                except RuntimeError:
                    with self._state_lock:
                        self._quota_refreshing = False
            return cached_payload

        return self._fetch_rate_limits_live(auto_switch=True)

    @contextmanager
    def _reset_credit_transaction(self) -> Iterator[None]:
        # Policy checks, redemption and the resulting quota must use the same account.
        with self._lifecycle_lock:
            already_started = self._reset_credit_in_progress
            self._reset_credit_in_progress = True
            try:
                yield
            finally:
                self._reset_credit_in_progress = already_started

    def consume_reset_credit(
        self, *, credit_id: str | None = None, idempotency_key: str | None = None,
        expected_account_id: str | None = None,
    ) -> dict[str, Any]:
        """Redeem a credit using the official Codex app-server RPC."""
        key = str(uuid.uuid4()) if idempotency_key is None else idempotency_key
        params = {"idempotencyKey": key}
        if credit_id is not None:
            params["creditId"] = credit_id
        with self._reset_credit_transaction():
            if expected_account_id is not None:
                active = self.account_pool.get_active_account(self.get_prefs().get("codex_accounts"))
                if active["id"] != expected_account_id:
                    raise ValueError("Active Codex account changed before reset credit redemption. Refresh and retry.")
            self.ensure_started()
            result = self._request("account/rateLimitResetCredit/consume", params, timeout_sec=15.0)
            if not isinstance(result, dict) or not isinstance(result.get("outcome"), str):
                raise RuntimeError(
                    f"Codex account/rateLimitResetCredit/consume returned unexpected payload: {result!r}"
                )
            outcome = result["outcome"]
            quota = self.get_rate_limits(force=True)
        return {
            "ok": outcome in ("reset", "alreadyRedeemed"),
            "outcome": outcome,
            "idempotency_key": key,
            "quota": quota,
        }

    @classmethod
    def _eval_reset_condition(cls, cond: dict[str, Any], quota: dict[str, Any], now: float) -> tuple[bool, str]:
        metric = cond["metric"]
        op = cond["op"]
        target = cond["value"]

        actual: float | None = None
        if metric == "primary_remaining_percent":
            val = (quota.get("primary") or {}).get("remaining_percent")
            if type(val) in (int, float) and math.isfinite(val):
                actual = float(val)
        elif metric == "secondary_remaining_percent":
            val = (quota.get("secondary") or {}).get("remaining_percent")
            if type(val) in (int, float) and math.isfinite(val):
                actual = float(val)
        elif metric == "hours_to_5h_reset":
            ts = cls._parse_reset_timestamp((quota.get("primary") or {}).get("resets_at"))
            if ts is not None:
                actual = max(0.0, (ts - now) / 3600.0)
        elif metric == "hours_to_weekly_reset":
            ts = cls._parse_reset_timestamp((quota.get("secondary") or {}).get("resets_at"))
            if ts is not None:
                actual = max(0.0, (ts - now) / 3600.0)
        elif metric == "reset_credits_available":
            val = quota.get("reset_credits_available")
            if type(val) is int:
                actual = float(val)
        elif metric == "ordinary_usage_blocked":
            allowed = quota.get("ordinary_usage_allowed")
            if type(allowed) is bool:
                actual = 1.0 if allowed is False else 0.0

        if actual is None:
            return False, f"{metric}:unavailable"

        if op == "lte":
            passed = actual <= target
        elif op == "lt":
            passed = actual < target
        elif op == "gte":
            passed = actual >= target
        elif op == "gt":
            passed = actual > target
        elif op == "eq":
            passed = actual == target
        else:
            passed = False
        return passed, f"{metric}({actual:g} {op} {target:g})"

    def use_reset_credit(
        self,
        *,
        dry_run: bool = False,
        reason: str | None = None,
        session_key: str | None = None,
    ) -> dict[str, Any]:
        """Check the user's policy (multi-scenario OR / multi-condition AND, or legacy flat) before redemption."""
        if type(dry_run) is not bool:
            raise ValueError("dry_run must be a boolean.")
        if reason is not None and not isinstance(reason, str):
            raise ValueError("reason must be a string.")

        with self._reset_credit_transaction():
            policy = self.get_prefs(session_key=session_key)["reset_credit_policy"]
            quota = (
                self.get_rate_limits(force=True)
                if session_key is None
                else self.get_rate_limits(force=True, session_key=session_key)
            )
            failed_checks: list[str] = []
            if not policy["allow_model_auto_use"]:
                failed_checks.append("allow_model_auto_use")
            if quota.get("available") is not True:
                failed_checks.append("quota.available")
            credits = quota.get("reset_credits_available")
            if type(credits) is not int or credits <= policy["min_reset_credits_reserve"]:
                failed_checks.append("reset_credits_available")

            scenarios = policy.get("scenarios") or []
            matched_scenario: dict[str, Any] | None = None
            scenario_results: list[dict[str, Any]] | None = None

            if scenarios:
                now = time.time()
                scenario_results = []
                indexed = sorted(
                    enumerate(scenarios),
                    key=lambda pair: (
                        int(pair[1].get("priority", 1))
                        if isinstance(pair[1].get("priority", 1), int) and not isinstance(pair[1].get("priority", 1), bool)
                        else 1,
                        pair[0],
                    ),
                )
                for idx, sc in indexed:
                    sc_id = sc.get("id") or f"scenario-{idx + 1}"
                    sc_name = sc.get("name") or f"Scenario {idx + 1}"
                    sc_priority = (
                        int(sc.get("priority", 1))
                        if isinstance(sc.get("priority", 1), int) and not isinstance(sc.get("priority", 1), bool)
                        else 1
                    )
                    enabled = sc.get("enabled", True) is not False
                    conditions = sc.get("conditions") or []
                    if not enabled:
                        scenario_results.append(
                            {
                                "id": sc_id,
                                "name": sc_name,
                                "priority": sc_priority,
                                "enabled": False,
                                "matched": False,
                                "failed_conditions": ["disabled"],
                            }
                        )
                        continue
                    if not conditions:
                        scenario_results.append(
                            {
                                "id": sc_id,
                                "name": sc_name,
                                "priority": sc_priority,
                                "enabled": True,
                                "matched": False,
                                "failed_conditions": ["empty_conditions"],
                            }
                        )
                        continue
                    # Group conditions by ascending priority (smaller number = higher priority; same priority = parallel peer group).
                    groups_map: dict[int, list[dict[str, Any]]] = {}
                    for cond in conditions:
                        c_pri = (
                            int(cond.get("priority", 1))
                            if isinstance(cond.get("priority", 1), int) and not isinstance(cond.get("priority", 1), bool)
                            else 1
                        )
                        groups_map.setdefault(c_pri, []).append(cond)
                    sc_failed: list[str] = []
                    priority_groups: list[dict[str, Any]] = []
                    blocking_priority: int | None = None
                    for pri_level in sorted(groups_map):
                        grp_failed: list[str] = []
                        for cond in groups_map[pri_level]:
                            ok_cond, desc = self._eval_reset_condition(cond, quota, now)
                            if not ok_cond:
                                grp_failed.append(f"P{pri_level}:{desc}")
                                sc_failed.append(f"P{pri_level}:{desc}")
                        grp_passed = not grp_failed
                        if not grp_passed and blocking_priority is None:
                            blocking_priority = pri_level
                        priority_groups.append(
                            {
                                "priority": pri_level,
                                "condition_count": len(groups_map[pri_level]),
                                "passed": grp_passed,
                                "failed_conditions": grp_failed,
                            }
                        )
                    sc_matched = not sc_failed
                    entry = {
                        "id": sc_id,
                        "name": sc_name,
                        "priority": sc_priority,
                        "enabled": True,
                        "matched": sc_matched,
                        "blocking_priority": blocking_priority,
                        "priority_groups": priority_groups,
                        "failed_conditions": sc_failed,
                    }
                    scenario_results.append(entry)
                    if sc_matched and matched_scenario is None:
                        matched_scenario = entry
                if matched_scenario is None:
                    failed_checks.append("no_matching_scenario")
            else:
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
                    parsed_resets = self._parse_reset_timestamp(resets_at)
                    if (
                        parsed_resets is None
                        or max(0, (parsed_resets - time.time()) / 3600) > max_hours
                    ):
                        failed_checks.append("max_hours_to_weekly_reset")

            eligible = not failed_checks
            extra: dict[str, Any] = {}
            if scenario_results is not None:
                extra["scenario_results"] = scenario_results
                extra["matched_scenario"] = matched_scenario
            if eligible and not dry_run:
                return {**self.consume_reset_credit(), "eligible": True, "policy": policy, **extra}
            return {
                "ok": False,
                "eligible": eligible,
                "dry_run": dry_run,
                "failed_checks": failed_checks,
                "policy": policy,
                "quota": quota,
                **extra,
            }
