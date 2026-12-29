"""Persistent official OpenAI Codex app-server client."""

from __future__ import annotations

import atexit
from collections import deque
from collections.abc import Callable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import logging
import math
import os
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Literal
import uuid

from codex_mcp.__version__ import __version__
from codex_mcp import client_browser_login as _browser_login
from codex_mcp import client_orchestration as _orchestration
from codex_mcp import client_reset_credits as _reset_credits
from codex_mcp.account_pool import (
    MANUAL_PIN_SEC,
    AccountPoolStore,
    _auth_file_for_home,
    _read_auth_identity,
    _decode_jwt_payload,
    _has_auth_file,
    is_usage_limit_error,
    parse_usage_limit_reset_hint,
)
from codex_mcp.account_routing import (
    DEFAULT_ACCOUNT_ID,
    ExecutionContext,
    compute_profile_fingerprint,
    resolve_account_by_id,
    resolve_session_account_binding,
    validate_codex_account_id,
)
from codex_mcp.account_runtime import AccountRuntime, AccountRuntimeRegistry
from codex_mcp.fs_utils import atomic_write_json
from codex_mcp.agy.host_api import create_conversation_with_prompt
from codex_mcp.agy_sessions import inspect_conversation_states, is_conversation_id, resolve_session_titles
from codex_mcp.codex_runtime import (
    default_codex_runtime_root,
    get_codex_install_metadata,
    remove_managed_codex_runtime,
    setup_codex_runtime,
)
from codex_mcp.context_pack import (
    format_context_pack_block,
    parse_cross_exam_response,
    validate_and_build_blind_plan_prompt,
    validate_and_build_cross_exam_prompt,
    validate_context_pack,
)
from codex_mcp.decision_cards import build_decision_card as _build_decision_card
from codex_mcp.discovery import _default_codex_home, find_codex_exe, read_codex_defaults
from codex_mcp.doctor import collect_config_warnings
from codex_mcp.engines.bindings import ResolvedStageBinding, resolve_stage_binding
from codex_mcp.engines.cli_runner import ExternalActiveTurn, resume_metadata, run_external_cli_turn
from codex_mcp.engines.management import EngineManagementService
from codex_mcp.engines.providers import (
    CODEX_POOL_PROVIDER_NAMES,
    CUSTOM_CODEX_RUNTIME_ID,
    CUSTOM_CODEX_RUNTIME_PREFIX,
    codex_all_provider_env_keys,
    codex_provider_env_key,
    custom_codex_runtime_id,
    discover_codex_custom_providers,
    is_custom_codex_runtime_id,
    is_custom_provider_model,
    split_provider_model,
)
from codex_mcp.engines.registry import EngineRegistry
from codex_mcp.engines.store import CustomEngineStore
from codex_mcp.engines.threads import ExternalThreadStore, is_external_thread_id, validate_external_thread_id
from codex_mcp.global_rules import manage_global_rules
from codex_mcp.pi_runner import (
    PiActiveTurn,
    PiThreadStore,
    is_pi_thread_id,
    run_pi_turn,
    validate_pi_thread_id,
)
from codex_mcp.pi_runtime import (
    _read_pkg_version,
    get_pi_status,
    inspect_codex_auth,
    remove_managed_pi_runtime,
    setup_pi_runtime,
    sync_codex_auth_to_pi,
)
from codex_mcp.git_audit import (
    _git_root,
    collect_artifact_context,
    collect_review_context,
    capture_git_baseline,
    compute_git_delta,
    get_git_status_map,
    normalize_rel_path,
    paths_overlap,
)
from codex_mcp.jobs import ExecutionJob, JobManager, execution_stage
from codex_mcp.playbook import PlaybookStore
from codex_mcp.profiles import (
    DEFAULT_ANTI_BLOAT_DIRECTIVE,
    DEFAULT_REVIEW_GATE_DIRECTIVE,
    REVIEWER_ROLES,
    ProfileStore,
    resolve_profile_two_stage,
)
from codex_mcp.quota_decisions import (
    QuotaDecisionStore,
    default_decisions_db_path,
    sanitize_resume_spec,
)
from codex_mcp.prefs import (
    DEFAULT_PRIMARY_MODEL,
    DEFAULT_PREFS,
    EXECUTION_ENGINES,
    adopt_session_override,
    clone_session_override,
    count_pinned_sessions_by_account,
    effective_codex_guard_threshold,
    _locked_prefs,
    _resolve_project_directory,
    normalize_project_key,
    read_prefs,
    validate_session_key,
    write_prefs,
)
from codex_mcp.routing import (
    EXECUTION_TRACKS,
    audit_track_compliance,
    compute_elastic_effort,
    decide_route,
    get_routing_policy,
    validate_direct_scope,
)
from codex_mcp import sidebar_state
from codex_mcp.sidebar_state import (
    normalize_sidebar_activation as _normalize_sidebar_activation,
    normalize_sidebar_sync as _normalize_sidebar_sync,
    permanent_session_key as _permanent_session_key,
)
from codex_mcp.progress import PROGRESS_FIELDS, TurnProgressTracker, initial_progress
from codex_mcp.task_continuity import (
    EvidenceCollector, build_continuation_prompt, find_codex_rollout_file, reconcile_workspace, redact_sensitive_text,
)
from codex_mcp.telemetry import TelemetryStore
from codex_mcp.tibo_monitor import TiboResetMonitor
from codex_mcp.tool_registry import public_name_for
from codex_mcp.warmup import DailyWarmupManager, normalize_daily_warmup_config
from codex_mcp.waves import WaveManager


DEFAULT_HIGH_COST_MODEL_TOKENS: tuple[str, ...] = ()
DEFAULT_QUOTA_WARN_PERCENT = 80
DEFAULT_IMAGE_VARIANTS = 2
DEFAULT_MCP_HANDOFF_SEC = 140.0
MAX_TASK_WAIT_SEC = 140.0
MCP_REQUEST_TIMEOUT_SEC = 180.0
TURN_START_RECOVERY_SEC = 20.0
_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".svg"}


_PROJECT_ROOT = Path(__file__).resolve().parent.parent


_HARD_QUOTA_REASONS = frozenset({"usage_limit_exceeded", "ordinary_usage_blocked", "weekly_quota_exhausted"})
QUOTA_RESET_RESUME_DELAY_SEC = 60
EXHAUSTED_QUOTA_PROBE_INTERVAL_SEC = 900


def _build_quota_disposition(
    prefs: dict[str, Any], guard_state: dict[str, Any], *, stage: str, reason: str,
    rotation_state: str, withdrawn_jobs: list[dict[str, Any]], agy_unavailable: bool = False,
    agy_availability: str | None = None,
) -> dict[str, Any]:
    policy = prefs.get("quota_exhausted_behavior", DEFAULT_PREFS["quota_exhausted_behavior"])
    if agy_availability is None:
        agy_state = "exhausted" if agy_unavailable else "usable"
    else:
        agy_state = agy_availability if agy_availability in ("usable", "exhausted") else "unknown"
    reason = {
        "weekly_quota_exhausted": "weekly_exhausted",
        "ordinary_usage_blocked": "usage_limit_exceeded",
    }.get(reason, reason)
    reset = guard_state.get("resets_at") if not guard_state.get("reset_estimated") else None
    seconds = None
    if type(reset) is int:
        remaining = guard_state.get("seconds_until_reset")
        seconds = max(0, remaining if type(remaining) is int else int(reset - time.time()))
    resume_wait = (
        max(QUOTA_RESET_RESUME_DELAY_SEC, seconds + QUOTA_RESET_RESUME_DELAY_SEC)
        if seconds is not None else None
    )
    auto_wait = policy == "wait_for_reset" and resume_wait is not None
    auto_handback = policy == "auto_handback" and agy_state == "usable"
    ask_user = not auto_wait and not auto_handback
    if auto_wait:
        action = "wait_for_reset"
        owner = "waiting_quota_reset"
    elif auto_handback:
        action = "handback_local"
        owner = "antigravity"
    else:
        action = "ask_user_choice"
        owner = "awaiting_user_choice"
    effective_weekly = (
        bool(guard_state.get("recovery_is_weekly"))
        if guard_state.get("reset_is_standby")
        else reason == "weekly_exhausted"
    )
    recommended = (
        "wait_for_reset" if auto_wait
        else ("handback_local" if seconds is None or seconds > 7200 or effective_weekly else "wait_for_reset")
    )
    choices = ["handback_local"] if resume_wait is None else ["handback_local", "wait_for_reset"]
    if rotation_state in {"waiting_drain", "ready_to_rotate", "waiting_cooldown"}:
        action = recommended = "wait_rotation"
        owner = "codex_rotating"
        choices = ["wait_rotation"]
    elif rotation_state == "rotated":
        action = recommended = "retry_on_rotated_account"
        owner = "codex"
        choices = [action]
    elif rotation_state == "none" and agy_state == "exhausted":
        choices = ["wait_for_reset", "manual_resume", "cancel_task"] if resume_wait is not None else ["manual_resume", "cancel_task"]
        recommended = (
            "wait_for_reset"
            if resume_wait is not None and (auto_wait or (seconds is not None and seconds <= 7200 and not effective_weekly))
            else "manual_resume"
        )
    elif rotation_state == "none" and auto_wait:
        choices = ["wait_for_reset", "handback_local", "manual_resume", "cancel_task"]
    elif rotation_state == "none" and ask_user:
        choices.extend(["manual_resume", "cancel_task"])
    result = {
        "source": "codex",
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
        "agy_availability": agy_state,
        "solo_antigravity_mode": rotation_state == "none" and agy_state == "usable",
        "withdrawn_jobs": withdrawn_jobs,
    }
    if guard_state.get("reset_is_standby"):
        result.update(
            reset_is_standby=True,
            reset_account_id=guard_state.get("reset_account_id"),
            reset_account_label=guard_state.get("reset_account_label"),
            active_resets_at=guard_state.get("active_resets_at"),
            active_resets_at_iso=guard_state.get("active_resets_at_iso"),
        )
    return result


_AGY_QUOTA_ALERTS = {"low_no_standby", "exhausted_no_standby"}


def _build_agy_quota_disposition(
    prefs: dict[str, Any], offload_advice: dict[str, Any], *, codex_healthy: bool,
) -> dict[str, Any] | None:
    status = offload_advice.get("status")
    if status not in _AGY_QUOTA_ALERTS:
        return None
    secondary_usable = offload_advice.get("secondaryPoolUsable") is True
    resume_wait = offload_advice.get("resumeWaitSec")
    resets_at_ms = offload_advice.get("resetsAtMs")
    choices = []
    if secondary_usable:
        choices.append("switch_secondary_pool")
    action = choices[0] if choices else "ask_user_choice"
    if resume_wait is not None:
        choices.append("wait_for_reset")
    choices.append("manual_resume")
    choices.append("cancel_task")
    return {
        "source": "agy",
        "policy": "default",
        "status": status,
        "action_required": action,
        "reason": "agy_quota_exhausted" if status == "exhausted_no_standby" else "agy_quota_low",
        "threshold_percent": offload_advice.get("thresholdPct", 10),
        "limiting_pool": offload_advice.get("limitingPool"),
        "limiting_window": offload_advice.get("limitingWindow"),
        "gemini_5h_remaining_percent": offload_advice.get("geminiFiveHourPct"),
        "gemini_weekly_remaining_percent": offload_advice.get("geminiWeeklyPct"),
        "secondary_5h_remaining_percent": offload_advice.get("secondaryFiveHourPct"),
        "secondary_weekly_remaining_percent": offload_advice.get("secondaryWeeklyPct"),
        "secondary_pool_usable": secondary_usable,
        "codex_healthy": codex_healthy,
        "resets_at": int(resets_at_ms / 1000) if resets_at_ms is not None else None,
        "resets_at_iso": offload_advice.get("resetsAtIso"),
        "seconds_until_reset": offload_advice.get("secondsUntilReset"),
        "resume_wait_sec": resume_wait,
        "recommended_choice": choices[0],
        "available_choices": choices,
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


class _JobCancelled(RuntimeError):
    """The current worker must stop; an in-flight turn still needs to drain."""


class _LateTurnStart(RuntimeError):
    def __init__(self, response: dict[str, Any], proc: subprocess.Popen[str] | None, timeout_sec: float) -> None:
        super().__init__(f"Codex turn/start timed out after {timeout_sec:.0f}s.")
        self.turn_id = ((response.get("result") or {}).get("turn") or {}).get("id")
        self.rejected = "error" in response
        self.proc = proc


class CodexAppServerClient:
    """Thread-safe persistent wrapper around official `codex app-server --stdio`."""

    def __init__(
        self, codex_exe: str | None = None, *,
        agy_quota_provider: Callable[[], dict[str, Any] | None] | None = None,
    ) -> None:
        self._explicit_exe = codex_exe
        self.agy_quota_provider = agy_quota_provider
        self._resolved_exe: str | None = None
        self._lifecycle_lock = threading.RLock()
        self._calibration_retry_at: dict[str, float] = {}
        self._calibration_inflight: dict[str, threading.Event] = {}
        self._write_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._thread_locks: dict[str, threading.RLock] = {}
        self._thread_lock_users: dict[str, int] = {}
        self._thread_account_index: dict[str, dict[str, str | None]] = {}
        self._active_write_scopes: dict[str, tuple[str, list[str] | None]] = {}
        self._active_continuity_ids: set[str] = set()
        self.job_manager = JobManager()
        self._jobs = self.job_manager.jobs
        self._job_context = threading.local()
        self._agy_restart_reservation: tuple[str, float] | None = None
        self._shutdown_signal: Future[None] = Future()
        self._ask_cwd_lock = threading.Lock()
        self._ask_cwd: str | None = None
        self._decision_store_lock = threading.Lock()
        self._decision_store_cache: tuple[Path, QuotaDecisionStore] | None = None
        self._recovery_thread_lock = threading.Lock()
        self._recovery_poke_seq = 0
        self._recovery_stop = threading.Event()
        self._recovery_wake = threading.Event()
        self._recovery_thread: threading.Thread | None = None
        self._recovery_poll_sec = 15.0
        self._turn_interrupt_drain_sec = TURN_START_RECOVERY_SEC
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
        self.telemetry = TelemetryStore()
        explicit_state = os.environ.get("CODEX_SIDEBAR_STATE_FILE", "").strip()
        self._sidebar_state_path = (
            sidebar_state.resolve_sidebar_state_path(explicit_state)
            if explicit_state
            else self._prefs_path.resolve().with_name("codex-mcp-sidebar-state.json")
        )
        self._quota_cache_path = self.telemetry.path.parent / "codex-mcp-quota-cache.json"
        self._quota_guard_path = self.telemetry.path.parent / "codex-mcp-quota-guard.json"
        self._thread_owners_path = self.telemetry.path.parent / "codex-mcp-thread-owners.json"
        self.account_pool = AccountPoolStore(self.telemetry.path.parent / "codex-mcp-account-pool.json")
        self.runtime_registry = AccountRuntimeRegistry(self.telemetry.path.parent)
        self.pi_thread_store = PiThreadStore(
            home_dir=self.telemetry.path.parent if os.environ.get("CODEX_TELEMETRY_FILE", "").strip() else None
        )
        self._pi_active_turns: dict[str, PiActiveTurn] = {}
        state_dir = self.telemetry.path.parent
        self.custom_engine_store = CustomEngineStore(state_dir / "codex-mcp-engines.json")
        self.external_thread_store = ExternalThreadStore(state_dir / "codex-mcp-engine-threads.json")
        self.engine_registry = EngineRegistry(self.custom_engine_store, probe_scope=self._probe_scope)
        self.engine_management = EngineManagementService(self)
        self._external_active_turns: dict[str, ExternalActiveTurn] = {}
        self.tibo_monitor = TiboResetMonitor(self.telemetry.path.parent / "codex-mcp-tibo-cache.json")
        self.profile_store = ProfileStore(self.telemetry.path.parent / "profiles")
        self.playbook_store = PlaybookStore(self.telemetry.path.parent / "codex-mcp-playbooks.json")
        self.wave_manager = WaveManager()
        self.warmup_manager = DailyWarmupManager(
            state_dir=self.telemetry.path.parent,
            codex_exe_provider=lambda: self.codex_exe,
            prefs_provider=self.get_prefs,
            account_pool=self.account_pool,
            active_quota_refresher=lambda: self.get_rate_limits(force=True),
            account_quota_refresher=lambda aid: self.get_rate_limits(force=True, account_id=aid),
        )
        self._load_thread_owners()
        self._load_quota_disk_cache()
        self._load_quota_guard_disk_state()
        self.warmup_manager.start_scheduler()
        atexit.register(self.shutdown)

    # ── Per-account runtime registry & legacy single-runtime compat properties ──

    def _global_account_id(self, prefs: dict[str, Any] | None = None) -> str:
        eff = prefs if prefs is not None else self.get_prefs()
        return str(self.account_pool.get_active_account(eff.get("codex_accounts"), persist=False)["id"])

    def _routing_revision(self) -> int:
        with self.account_pool._lock:
            return self.account_pool._state["routing_revision"]

    def _runtime_for(self, account_id: str | None = None) -> AccountRuntime:
        target_id = str(account_id) if account_id else self._global_account_id()
        rt = self.runtime_registry.get(target_id)
        if not rt.disk_loaded:
            self._load_runtime_disk_state(rt)
        return rt

    def _global_runtime(self) -> AccountRuntime:
        return self._runtime_for(None)

    def _load_runtime_disk_state(self, runtime: AccountRuntime) -> None:
        with runtime.state_lock:
            if runtime.disk_loaded:
                return
            runtime.disk_loaded = True
        self._load_quota_disk_cache(runtime=runtime)
        self._load_quota_guard_disk_state(runtime=runtime)

    def _make_runtime_prop(attr: str):  # type: ignore[misc]
        def _get(self: "CodexAppServerClient") -> Any:
            return getattr(self._global_runtime(), attr)

        def _set(self: "CodexAppServerClient", value: Any) -> None:
            setattr(self._global_runtime(), attr, value)

        return property(_get, _set)

    _proc = _make_runtime_prop("proc")
    _starting_proc = _make_runtime_prop("starting_proc")
    _pending_slim_restart = _make_runtime_prop("pending_slim_restart")
    _next_id = _make_runtime_prop("next_id")
    _pending = _make_runtime_prop("pending")
    _thread_queues = _make_runtime_prop("thread_queues")
    _threads = _make_runtime_prop("threads")
    _stderr_tail = _make_runtime_prop("stderr_tail")
    _stderr_thread = _make_runtime_prop("stderr_thread")
    _connection_generation = _make_runtime_prop("connection_generation")
    _job_connection_generation = _make_runtime_prop("job_connection_generation")
    _user_agent = _make_runtime_prop("user_agent")
    _account = _make_runtime_prop("account")
    _quota_cache = _make_runtime_prop("quota_cache")
    _live_quota_identity = _make_runtime_prop("live_quota_identity")
    _quota_refreshing = _make_runtime_prop("quota_refreshing")
    _quota_guard_state = _make_runtime_prop("quota_guard_state")
    _in_flight_turns = _make_runtime_prop("in_flight_turns")
    _pending_rotation_after_drain = _make_runtime_prop("pending_rotation_after_drain")
    _reset_credit_in_progress = _make_runtime_prop("reset_credit_in_progress")
    _reset_credit_redeemed_refresh = _make_runtime_prop("reset_credit_redeemed_refresh")
    del _make_runtime_prop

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
        out = {
            **prefs,
            "primary_model": primary,
            "effective_mode": prefs["mode"],
        }
        return out

    def get_prefs(self, session_key: str | None = None) -> dict[str, Any]:
        return self._with_effective_prefs(read_prefs(self._prefs_path, session_key=session_key))

    def manage_global_rules(self, *, action: str = "status", scope: str = "all") -> dict[str, Any]:
        accounts = self.account_pool.normalize_accounts(self.get_prefs().get("codex_accounts"))
        active = self.account_pool.get_active_account(accounts, persist=False)
        return manage_global_rules(accounts, active["id"], action=action, scope=scope)

    def get_account_binding(
        self,
        session_key: str | None = None,
        *,
        prefs: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        eff_prefs = prefs if prefs is not None else self.get_prefs(session_key=session_key)
        binding, _, _ = resolve_session_account_binding(
            eff_prefs,
            self.account_pool,
            session_key=session_key if session_key is not None else eff_prefs.get("session_key"),
            require_usable=False,
            allow_api_key=self._allow_api_key(),
        )
        return binding

    def _resolve_session_account(
        self,
        prefs: dict[str, Any] | None = None,
        *,
        session_key: str | None = None,
        require_usable: bool = False,
        account_id: str | None = None,
        persist_global: bool = False,
    ) -> tuple[dict[str, Any], dict[str, Any] | None, Path | None]:
        eff_prefs = prefs if prefs is not None else self.get_prefs(session_key=session_key)
        if account_id:
            accounts = self.account_pool.normalize_accounts(eff_prefs.get("codex_accounts"))
            global_active = self.account_pool.get_active_account(accounts, persist=persist_global)
            global_active_id = str(global_active["id"])
            global_active_label = str(global_active.get("label") or global_active_id)
            target = next((a for a in accounts if a["id"] == account_id), None)
            if target is None:
                binding = {
                    "mode": "pinned",
                    "pinned_account_id": account_id,
                    "effective_account_id": None,
                    "effective_account_label": account_id,
                    "global_active_account_id": global_active_id,
                    "global_active_account_label": global_active_label,
                    "status": "missing",
                }
                if require_usable:
                    raise RuntimeError(
                        f"CODEX_PINNED_ACCOUNT_UNAVAILABLE: Codex account {account_id!r} no longer exists."
                    )
                return binding, None, None
            home = _auth_file_for_home(target.get("codex_home")).parent
            has_auth = _has_auth_file(target.get("codex_home"))
            status = "disabled" if not target.get("enabled", True) else ("ready" if has_auth else "no_auth")
            binding = {
                "mode": "pinned",
                "pinned_account_id": account_id,
                "effective_account_id": str(target["id"]),
                "effective_account_label": str(target.get("label") or target["id"]),
                "global_active_account_id": global_active_id,
                "global_active_account_label": global_active_label,
                "status": status,
            }
            if require_usable and status != "ready":
                raise RuntimeError(
                    f"CODEX_PINNED_ACCOUNT_UNAVAILABLE: Codex account '{target['label']}' ({account_id}) is {status}."
                )
            return binding, target, home
        return resolve_session_account_binding(
            eff_prefs,
            self.account_pool,
            session_key=session_key if session_key is not None else eff_prefs.get("session_key"),
            require_usable=require_usable,
            allow_api_key=self._allow_api_key(),
            persist_global=persist_global,
        )

    def _codex_home_for_account(
        self,
        account_id: str | None = None,
        *,
        prefs: dict[str, Any] | None = None,
    ) -> Path | None:
        eff_prefs = prefs if prefs is not None else self.get_prefs()
        if account_id:
            accounts = self.account_pool.normalize_accounts(eff_prefs.get("codex_accounts"))
            target = next((a for a in accounts if a["id"] == account_id), None)
            if target is not None:
                return Path(target["codex_home"]) if target["codex_home"] else None
        active = self.account_pool.get_active_account(eff_prefs.get("codex_accounts"), persist=False)
        return Path(active["codex_home"]) if active["codex_home"] else None

    def _active_account_snapshot(
        self,
        prefs: dict[str, Any] | None = None,
        *,
        session_key: str | None = None,
        require_usable: bool = False,
        account_id: str | None = None,
    ) -> tuple[str, Path]:
        eff_prefs = prefs if prefs is not None else self.get_prefs(session_key=session_key)
        _, account, home = self._resolve_session_account(
            eff_prefs,
            session_key=session_key,
            require_usable=require_usable,
            account_id=account_id,
        )
        if account is None or home is None:
            # Unusable pinned account with require_usable=False: fallback only for non-executing metadata probes.
            fallback = self.account_pool.get_active_account(eff_prefs.get("codex_accounts"), persist=False)
            return str(fallback["id"]), _auth_file_for_home(fallback.get("codex_home")).parent
        return str(account["id"]), home

    def _active_account_id(
        self,
        prefs: dict[str, Any] | None = None,
        *,
        session_key: str | None = None,
    ) -> str:
        return self._active_account_snapshot(prefs, session_key=session_key)[0]

    def _stage_binding(self, prefs, stage, *, engine=None, model=None, effort=None, sandbox=None,
                       profile_id=None, cwd=None, allow_high_cost_model=False) -> ResolvedStageBinding:
        frozen = getattr(self._current_job(), "stage_binding", None)
        if frozen is not None:
            return frozen
        binding = resolve_stage_binding(
            self.engine_registry, prefs, stage, explicit_engine=engine, explicit_model=model,
            explicit_effort=effort, sandbox=sandbox,
        )
        if binding.account_policy == "independent" or prefs["mode"] == "manual":
            return binding
        model, effort = self._resolve_execution_options(
            binding.model, binding.reasoning_effort, stage=stage, prefs=prefs,
            allow_high_cost_model=allow_high_cost_model or binding.model_locked, profile_id=profile_id, cwd=cwd,
        )
        if binding.spec.id in ("codex", "pi") and is_custom_provider_model(model):
            prov, bare = split_provider_model(model)
            if prov and bare:
                return replace(
                    binding,
                    model=f"{prov}/{bare}",
                    reasoning_effort=effort,
                    account_policy="independent",
                    model_provider=prov,
                )
        return replace(binding, model=model, reasoning_effort=effort)

    @staticmethod
    def _engine_account_policy(engine_id: str) -> str:
        return "codex_pool" if engine_id in EXECUTION_ENGINES else "independent"

    def _execution_account(self, stage_binding, prefs, session_key, account_id):
        if stage_binding.model_provider:
            if stage_binding.engine_id == "codex":
                return custom_codex_runtime_id(stage_binding.model_provider), "custom_provider", {}
            if stage_binding.engine_id == "pi":
                return f"pi_provider:{stage_binding.model_provider}", "custom_provider", {}
        if stage_binding.account_policy == "independent":
            return None, None, {}
        binding, _, home = self._resolve_session_account(
            prefs, session_key=session_key, require_usable=False, account_id=account_id,
        )
        defaults = read_codex_defaults(home if home is not None else self._active_codex_home_path())
        return binding.get("effective_account_id"), binding.get("mode"), defaults

    def _execution_thread(self, stage_binding, thread_id, session_key, account_id):
        engine = stage_binding.engine_id
        if engine == "pi":
            return self._get_pi_thread_metadata(thread_id)
        if engine == "codex":
            if stage_binding.model_provider:
                prov = stage_binding.model_provider
                codex_home = _default_codex_home()
                rt = self._runtime_for(custom_codex_runtime_id(prov))
                return self._get_thread_metadata(
                    thread_id,
                    session_key,
                    runtime=rt,
                    codex_home=codex_home,
                    model_provider=prov,
                    profile_fingerprint=f"provider:{prov.lower()}",
                    allow_custom_provider=True,
                    provider_env_key=codex_provider_env_key(prov, codex_home),
                )
            return self._get_thread_metadata(thread_id, session_key, account_id=account_id)
        return resume_metadata(stage_binding.spec, self.external_thread_store, thread_id, session_key)

    @staticmethod
    def _validate_engine_thread_id(engine: str, thread_id: str | None) -> None:
        if not thread_id:
            return
        if engine not in EXECUTION_ENGINES:
            validate_external_thread_id(thread_id)
            return
        if is_external_thread_id(thread_id):
            raise ValueError(f"External thread '{thread_id}' cannot be resumed under {engine}.")
        if engine == "pi":
            if not is_pi_thread_id(thread_id):
                raise ValueError(f"Thread '{thread_id}' belongs to Codex engine and cannot be resumed under Pi Agent.")
            validate_pi_thread_id(thread_id)
        elif is_pi_thread_id(thread_id):
            raise ValueError(f"Thread '{thread_id}' belongs to Pi Agent and cannot be resumed under Codex engine.")

    def _get_pi_thread_metadata(self, thread_id: str) -> dict[str, Any]:
        meta = self.pi_thread_store.get(thread_id)
        if meta is None:
            raise ValueError(f"Pi thread '{thread_id}' not found.")
        return meta

    def get_codex_runtime_status(
        self,
        *,
        prefs: dict[str, Any] | None = None,
        account_id: str | None = None,
        codex_home: Path | None = None,
    ) -> dict[str, Any]:
        """Fast, read-only local readiness check for official Codex binary and auth state."""
        if account_id is None or codex_home is None:
            eff_prefs = prefs if prefs is not None else self.get_prefs()
            snap_id, snap_home = self._active_account_snapshot(eff_prefs)
            account_id = account_id or snap_id
            codex_home = codex_home or snap_home

        exe: str | None = None
        exe_error: str | None = None
        cached = self._resolved_exe
        if cached and os.path.isfile(cached):
            exe = os.path.normpath(cached)
        else:
            try:
                exe = find_codex_exe(self._explicit_exe)
            except (OSError, FileNotFoundError) as exc:
                exe_error = str(exc)

        version: str | None = None
        if self._user_agent:
            ua_match = re.search(r"codex_mcp/(\d+(?:\.\d+)+(?:[-+.\w]*)?)", self._user_agent)
            if ua_match:
                version = ua_match.group(1)
        if not version and exe:
            appx_match = re.search(r"OpenAI\.Codex_(\d+(?:\.\d+)+)_", exe, re.IGNORECASE)
            if appx_match:
                version = appx_match.group(1)

        metadata = get_codex_install_metadata(exe)
        if version is None and exe and metadata["source"] == "managed":
            version = _read_pkg_version(default_codex_runtime_root() / "node_modules" / "@openai" / "codex")

        # Read auth metadata only — never expose raw tokens or API keys.
        raw_auth = inspect_codex_auth(codex_home)
        raw_mode = str(raw_auth.get("mode") or "missing")
        allow_api_key = self._allow_api_key()
        auth_ready = False
        auth_mode = "missing"
        auth_error: str | None = None
        if raw_auth.get("available") and raw_mode == "oauth":
            auth_ready = True
            auth_mode = "chatgpt_official"
        elif raw_auth.get("available") and raw_mode == "api_key":
            auth_mode = "api_key"
            auth_ready = allow_api_key
            if not allow_api_key:
                auth_error = "auth.json contains OPENAI_API_KEY, but CODEX_ALLOW_API_KEY is not enabled."
        elif raw_mode == "error":
            auth_error = str(raw_auth.get("error") or "Invalid auth.json")

        ident = _read_auth_identity(str(codex_home))
        email = raw_auth.get("email") or ident.get("email")
        plan_type = ident.get("plan_type") or (
            str(self._account.get("planType")).strip().lower()
            if isinstance(self._account.get("planType"), str) and self._account.get("planType").strip()
            else None
        )
        installed = bool(exe)
        error = exe_error if not installed else (auth_error if not auth_ready else None)
        return {
            **metadata,
            "installed": installed,
            "codex_exe": exe,
            "version": version,
            "auth_ready": auth_ready,
            "auth_mode": auth_mode,
            "email": email,
            "plan_type": plan_type,
            "account_id": str(account_id),
            "codex_home": str(codex_home),
            "ready": bool(installed and auth_ready),
            "error": error,
        }

    def manage_agents(
        self, *, action="list", engine_id=None, engine=None, create_only=False, models=None,
        default_model=None, model_selection_mode=None, selected_models=None, sidebar_engine_visibility=None,
        refresh=False, expected_revision=None, cwd=None, session_key=None,
    ) -> dict:
        if action in ("list", "set_sidebar_visibility"):
            if action == "set_sidebar_visibility":
                self.set_prefs({"sidebar_engine_visibility": sidebar_engine_visibility}, session_key=None)
            prefs = self.get_prefs(session_key=session_key)
            return {"ok": True, "action": action, "sidebar_engine_visibility": prefs["sidebar_engine_visibility"],
                    **self.engine_registry.snapshot(prefs)}
        if action == "discover_models":
            engine_id = engine_id or self.get_prefs(session_key=session_key)["execution_engine"]
            self.engine_registry.resolve(engine_id)
            result = self.manage_pi_agent(action="engine_models", engine_id=engine_id, refresh=refresh,
                                          cwd=cwd, session_key=session_key)
        elif action == "save_agent":
            if not isinstance(engine, dict):
                raise ValueError("engine must be an object")
            sanitized = {**engine, "enabled": False}
            result = self.manage_pi_agent(action="engine_save", engine=sanitized, create_only=create_only,
                                          expected_revision=expected_revision, session_key=session_key)
        elif action == "set_models":
            if all(v is None for v in (models, default_model, model_selection_mode, selected_models)):
                raise ValueError("set_models requires a model or selection update")
            result = self.manage_pi_agent(action="engine_models", engine_id=engine_id, models=models,
                                          default_model=default_model, model_selection_mode=model_selection_mode,
                                          selected_models=selected_models, expected_revision=expected_revision,
                                          cwd=cwd, session_key=session_key)
        else:
            raise ValueError(f"Unknown agent action: {action!r}")
        return {**result, "action": action}

    def manage_pi_agent(
        self,
        *,
        action: str = "status",
        force_reinstall: bool = False,
        switch_to_pi: bool = False,
        session_key: str | None = None,
        engine_id: str | None = None,
        engine: dict | None = None,
        expected_revision: int | None = None,
        run_smoke_prompt: bool = False,
        cwd: str | None = None,
        force_probe: bool = False,
        create_only: bool = False,
        test_model: str | None = None,
        refresh: bool = False,
        models: list[str] | None = None,
        default_model: str | None = None,
        model_selection_mode: str | None = None,
        selected_models: list[str] | None = None,
        bundle: dict | None = None,
        conflict_policy: str = "skip",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        prefs = self.get_prefs(session_key=session_key)
        if action.startswith("engine_"):
            return self.engine_management.handle(
                action, prefs=prefs, session_key=session_key, engine_id=engine_id, engine=engine,
                expected_revision=expected_revision, run_smoke_prompt=run_smoke_prompt, cwd=cwd,
                force_probe=force_probe, create_only=create_only,
                test_model=test_model, refresh=refresh, models=models, default_model=default_model,
                model_selection_mode=model_selection_mode, selected_models=selected_models,
                bundle=bundle, conflict_policy=conflict_policy, dry_run=dry_run,
            )
        if action in {"setup", "sync_auth"} and session_key is not None:
            _pi_binding, pi_acc, pi_home = self._resolve_session_account(
                prefs, session_key=session_key, require_usable=True,
            )
            assert pi_acc is not None and pi_home is not None
            account_id, codex_home = str(pi_acc["id"]), pi_home
        else:
            account_id, codex_home = self._active_account_snapshot(prefs, session_key=session_key)
        current_engine = prefs.get("execution_engine", "codex")
        codex_result = None
        if action == "setup_codex":
            codex_result = setup_codex_runtime(explicit_exe=self._explicit_exe, force_reinstall=force_reinstall)
        elif action == "remove_managed_codex":
            codex_result = remove_managed_codex_runtime()
        if codex_result is not None and (action == "remove_managed_codex" or codex_result.get("ok")):
            self._resolved_exe = None
            self._user_agent = None

        codex_runtime = self.get_codex_runtime_status(prefs=prefs, account_id=account_id, codex_home=codex_home)
        if action == "status" or codex_result is not None:
            st = get_pi_status(codex_home, account_id, execution_engine=current_engine)
            st["codex_runtime"] = codex_runtime
            st["execution_engine"] = current_engine
            snap = self.engine_registry.snapshot(
                prefs, force_probe=codex_result is not None or force_probe,
                codex_runtime=codex_runtime, pi_status=st, cwd=cwd,
            )
            st.update(snap)
            if codex_result is None:
                return st
            return {
                **codex_result, "status": st, "codex_runtime": codex_runtime,
                "engines": snap["engines"], "engines_revision": snap["engines_revision"],
            }
        if action == "setup":
            res = setup_pi_runtime(codex_home, account_id, force_reinstall=force_reinstall)
            if switch_to_pi and res.get("ok") and res.get("status", {}).get("ready"):
                updated = self.set_prefs({"execution_engine": "pi"}, session_key=session_key)
                res["status"]["execution_engine"] = updated.get("execution_engine", "pi")
                res["switched_to_pi"] = True
            else:
                res["status"]["execution_engine"] = current_engine
                res["switched_to_pi"] = False
            if isinstance(res.get("status"), dict):
                res["status"]["codex_runtime"] = codex_runtime
            return res
        if action == "sync_auth":
            sync_res = sync_codex_auth_to_pi(codex_home, account_id)
            st = get_pi_status(codex_home, account_id, execution_engine=current_engine)
            st["codex_runtime"] = codex_runtime
            st["execution_engine"] = current_engine
            return {
                "ok": bool(sync_res["ok"]),
                "action": "sync_auth",
                "synced": bool(sync_res["synced"]),
                "email": sync_res.get("email"),
                "error": sync_res.get("error"),
                "status": st,
                "message": (
                    f"Synced Codex auth ({sync_res.get('email') or sync_res.get('provider')}) to Pi Agent."
                    if sync_res["ok"]
                    else (sync_res.get("error") or "Auth sync failed.")
                ),
            }
        if action == "remove_managed":
            res = remove_managed_pi_runtime(codex_home, account_id)
            if current_engine == "pi" and not res.get("status", {}).get("installed"):
                self.set_prefs({"execution_engine": "codex"}, session_key=session_key)
                res["status"]["execution_engine"] = "codex"
            else:
                res["status"]["execution_engine"] = current_engine
            if isinstance(res.get("status"), dict):
                res["status"]["codex_runtime"] = codex_runtime
            return res
        raise ValueError(f"Unsupported Pi Agent action: {action!r}")

    def adopt_session_override(self, source_key: str, target_key: str) -> dict[str, Any]:
        adopted = self._with_effective_prefs(adopt_session_override(
            self._prefs_path, source_key=source_key, target_key=target_key
        ))
        source_key, target_key = source_key.strip(), target_key.strip()
        if source_key != target_key:
            self._decision_store().adopt_session(source_key, target_key)
        return adopted

    def clone_session_override(self, source_key: str, target_key: str) -> bool:
        try:
            src = validate_session_key(source_key)
            dst = validate_session_key(target_key)
        except ValueError:
            return False
        return clone_session_override(self._prefs_path, source_key=src, target_key=dst)

    def _decision_store(self) -> QuotaDecisionStore:
        target = default_decisions_db_path(self._prefs_path.parent)
        with self._decision_store_lock:
            cached = self._decision_store_cache
            if cached is not None and cached[0] == target:
                return cached[1]
            store = QuotaDecisionStore(target)
            self._decision_store_cache = (target, store)
            return store

    @staticmethod
    def _extract_job_resume_spec(job: ExecutionJob | dict[str, Any] | None) -> dict[str, Any] | None:
        if job is None:
            return None
        explicit = getattr(job, "resume_spec", None)
        if isinstance(explicit, dict):
            cleaned = sanitize_resume_spec(explicit)
            if cleaned is not None:
                return cleaned
        tool = job.get("tool")
        if not isinstance(tool, str):
            return None
        args: dict[str, Any] = {}
        for key in (
            "cwd", "prompt", "thread_id", "allowed_paths", "forbidden_paths",
            "sandbox", "session_key", "model", "reasoning_effort", "execution_track",
        ):
            val = job.get(key)
            if val is not None and val != []:
                args[key] = list(val) if isinstance(val, list) else val
        if job.get("engine"):
            args["execution_engine"] = job["engine"]
        if tool == "codex_review" and args.get("prompt"):
            args.setdefault("acceptance_criteria", args.pop("prompt"))
        return sanitize_resume_spec({"tool": tool, "args": args})

    def _persist_codex_decision(
        self,
        disposition: dict[str, Any],
        *,
        session_key: str | None,
        stage: str,
        job: ExecutionJob | dict[str, Any] | None = None,
        resume_spec: dict[str, Any] | None = None,
        account_id: str | None = None,
        binding_mode: str | None = None,
        engine: str | None = None,
    ) -> None:
        if disposition.get("action_required") not in {"ask_user_choice", "wait_for_reset"}:
            return
        active_job = job if job is not None else self._current_job()
        spec = sanitize_resume_spec(resume_spec) or self._extract_job_resume_spec(active_job)
        job_id = active_job.get("job_id") if isinstance(active_job, dict) else None
        tool = (spec or {}).get("tool") or (active_job.get("tool") if isinstance(active_job, dict) else None)
        eff_account = (
            account_id
            or (active_job.get("account_id") if isinstance(active_job, dict) else None)
            or disposition.get("active_account_id")
        )
        eff_binding = (
            binding_mode
            or (active_job.get("binding_mode") if isinstance(active_job, dict) else None)
            or disposition.get("binding_mode")
        )
        eff_engine = (
            engine
            or (spec or {}).get("args", {}).get("execution_engine")
            or (active_job.get("engine") if isinstance(active_job, dict) else None)
        )
        thread_id = (
            (spec or {}).get("args", {}).get("thread_id")
            or (active_job.get("thread_id") if isinstance(active_job, dict) else None)
        )
        cwd = (
            (spec or {}).get("args", {}).get("cwd")
            or (active_job.get("cwd") if isinstance(active_job, dict) else None)
        )
        raw_prompt = (
            (spec or {}).get("args", {}).get("prompt")
            or (spec or {}).get("args", {}).get("user_request")
            or (spec or {}).get("args", {}).get("acceptance_criteria")
            or (active_job.get("prompt") if isinstance(active_job, dict) else "")
            or ""
        )
        resets_at = disposition.get("resets_at")
        prompt_str = str(raw_prompt)
        if prompt_str:
            # Hash the entire execution scope. The preview can be truncated, the identity cannot.
            scope = dict((spec or {}).get("args", {}))
            scope.pop("session_key", None)  # The outer key follows session adoption.
            for field in ("prompt", "acceptance_criteria", "user_request"):
                if field in scope:
                    scope[field] = hashlib.sha256(str(scope[field]).encode("utf-8")).hexdigest()
            if not spec:
                scope["prompt"] = hashlib.sha256(prompt_str.encode("utf-8")).hexdigest()
            scope.update(tool=tool or stage, cwd=cwd, thread_id=thread_id)
            for field in ("sandbox", "model", "reasoning_effort", "execution_track"):
                scope.setdefault(field, (active_job or {}).get(field))
            for field in ("allowed_paths", "forbidden_paths"):
                scope[field] = sorted(scope.get(field, (active_job or {}).get(field)) or [])
            if eff_binding == "pinned" and eff_account:
                scope["account_id"] = eff_account
            canonical = json.dumps(scope, sort_keys=True, separators=(",", ":"))
            task_sig = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        else:
            task_sig = job_id or stage
        dedupe_key = f"codex:{session_key or '__global__'}:{stage}:{task_sig}:{resets_at or 'unknown'}"
        if logical_id := disposition.get("logical_task_id"):
            dedupe_key += f":{logical_id}"
        advice = self._agy_offload_advice()
        try:
            rec = self._decision_store().record_pending(
                dedupe_key=dedupe_key,
                source="codex",
                session_key=session_key,
                stage=stage,
                reason=str(disposition.get("reason") or ""),
                tool=tool,
                job_id=job_id,
                thread_id=thread_id,
                cwd=cwd,
                prompt_preview=prompt_str,
                resets_at=resets_at if isinstance(resets_at, int) else None,
                resets_at_iso=disposition.get("resets_at_iso"),
                resume_wait_sec=disposition.get("resume_wait_sec"),
                available_choices=disposition.get("available_choices"),
                recommended_choice=disposition.get("recommended_choice"),
                secondary_pool_usable=advice.get("secondaryPoolUsable") is True,
                agy_exhausted=advice.get("status") == "exhausted_no_standby",
                resume_spec=spec,
                account_id=eff_account,
                binding_mode=eff_binding,
                engine=eff_engine,
            )
            if (
                disposition.get("action_required") == "wait_for_reset"
                and rec.get("state") == "pending"
                and "wait_for_reset" in (rec.get("available_choices") or [])
            ):
                resolved = self._decision_store().resolve(
                    rec["decision_id"],
                    "wait_for_reset",
                    expected_revision=rec["revision"],
                    resolved_by="policy",
                )
                if isinstance(resolved.get("decision"), dict):
                    rec = resolved["decision"]
                self._ensure_recovery_watcher()
                self._recovery_wake.set()
            disposition["decision_id"] = rec["decision_id"]
            disposition["decision_revision"] = rec["revision"]
        except Exception:
            pass

    def _persist_agy_decision(
        self, disposition: dict[str, Any], *, session_key: str | None,
    ) -> None:
        # Only create persistent offline cards for confirmed AGY 0% exhaustion (not 1-10% low warnings).
        # AGY quota is account-level, so store at global scope (session_key=None) to prevent duplicates
        # across unbound->bound transitions or sibling conversations.
        if disposition.get("status") != "exhausted_no_standby":
            return
        resets_at = disposition.get("resets_at")
        dedupe_key = f"agy:__global__:{resets_at or 'unknown'}"
        try:
            rec = self._decision_store().record_pending(
                dedupe_key=dedupe_key,
                source="agy",
                session_key=None,
                stage="other",
                reason=str(disposition.get("reason") or "agy_quota_exhausted"),
                resets_at=resets_at if isinstance(resets_at, int) else None,
                resets_at_iso=disposition.get("resets_at_iso"),
                resume_wait_sec=disposition.get("resume_wait_sec"),
                available_choices=disposition.get("available_choices"),
                recommended_choice=disposition.get("recommended_choice"),
                secondary_pool_usable=bool(disposition.get("secondary_pool_usable")),
                agy_exhausted=True,
            )
            disposition["decision_id"] = rec["decision_id"]
            disposition["decision_revision"] = rec["revision"]
        except Exception:
            pass

    def set_prefs(
        self,
        updates: dict[str, Any],
        session_key: str | None = None,
        reset_session_override: bool = False,
    ) -> dict[str, Any]:
        with self._lifecycle_lock:
            if "codex_account_id" in updates:
                if session_key is None:
                    raise ValueError("codex_account_id can only be set per conversation (session_key is required).")
                target_acc_id = validate_codex_account_id(updates["codex_account_id"])
                if target_acc_id is not None:
                    pool_accounts = self.account_pool.normalize_accounts(self.get_prefs().get("codex_accounts"))
                    candidate = next((a for a in pool_accounts if a["id"] == target_acc_id), None)
                    if candidate is None:
                        raise ValueError(f"Unknown Codex account id: {target_acc_id!r}")
                    if not candidate["enabled"]:
                        raise ValueError(
                            f"Codex account '{candidate['label']}' is disabled. Enable it before pinning."
                        )
            if "codex_accounts" in updates:
                proposed = updates["codex_accounts"]
                if isinstance(proposed, list) and not any(a["enabled"] for a in self.account_pool.normalize_accounts(proposed)):
                    raise ValueError("At least one Codex account must remain enabled.")
                previous = self.account_pool.normalize_accounts(self.get_prefs().get("codex_accounts"))
                prev_active_id = (
                    self.account_pool.get_active_account(previous)["id"] if any(a["enabled"] for a in previous) else None
                )
                if isinstance(proposed, list):
                    proposed_norm = self.account_pool.normalize_accounts(proposed)
                    prev_homes = {row["id"]: row["codex_home"] for row in previous}
                    next_homes = {row["id"]: row["codex_home"] for row in proposed_norm}
                    for aid, old_home in prev_homes.items():
                        if aid not in next_homes or next_homes[aid] != old_home:
                            rt_chk = self.runtime_registry.peek(aid)
                            if rt_chk is not None and rt_chk.is_busy():
                                raise RuntimeError(
                                    f"Cannot remove or modify Codex account '{aid}' while active work is still running."
                                )
            if "daily_warmup" in updates:
                updates = {**updates, "daily_warmup": normalize_daily_warmup_config(updates["daily_warmup"], strict=True)}
            prev_slim = bool(self.get_prefs().get("slim_codex_runtime", True)) if "slim_codex_runtime" in updates else None
            result = self._with_effective_prefs(write_prefs(
                self._prefs_path, updates, session_key=session_key, reset_session_override=reset_session_override
            ))
            if prev_slim is not None and bool(result.get("slim_codex_runtime", True)) != prev_slim:
                for rt in self.runtime_registry.all_runtimes():
                    with rt.lifecycle_lock:
                        busy = rt.is_busy()
                        if rt.proc is not None:
                            if not busy:
                                rt.pending_slim_restart = False
                                self._terminate_proc_locked(runtime=rt)
                            else:
                                rt.pending_slim_restart = True
                        else:
                            rt.pending_slim_restart = False
            if "daily_warmup" in updates:
                try:
                    self.warmup_manager.sync_schedule(result["daily_warmup"])
                except Exception:
                    pass
            if "codex_accounts" in updates:
                current = self.account_pool.normalize_accounts(result.get("codex_accounts"))
                next_active_id = self.account_pool.get_active_account(current)["id"]
                # Imports, removals and direct profile replacements all pass through here.
                before = {row["id"]: row["codex_home"] for row in previous}
                after = {row["id"]: row["codex_home"] for row in current}
                changed = {aid for aid in before.keys() | after.keys() if before.get(aid) != after.get(aid)}
                removed_ids = [aid for aid in before.keys() if aid not in after]
                for aid in removed_ids:
                    self._retire_account_id_if_referenced(aid)
                for aid in changed:
                    self._clear_tibo_baseline(aid)
                    rt = self.runtime_registry.peek(aid)
                    if rt is not None and not rt.is_busy():
                        with rt.lifecycle_lock:
                            if not rt.is_busy():
                                self._clear_account_connection_locked(runtime=rt)
                if next_active_id != prev_active_id and prev_active_id:
                    prev_rt = self.runtime_registry.peek(prev_active_id)
                    prev_pinned = count_pinned_sessions_by_account(self._prefs_path).get(prev_active_id, 0)
                    if prev_rt is not None and prev_active_id not in changed and not prev_rt.is_busy() and prev_pinned == 0:
                        with prev_rt.lifecycle_lock:
                            if not prev_rt.is_busy():
                                self._clear_account_connection_locked(runtime=prev_rt)
            if "quota_guard_5h_min_remaining_percent" in updates:
                new_threshold, _, _ = effective_codex_guard_threshold(result)
                active_acc = self.account_pool.get_active_account(result.get("codex_accounts"), persist=False)
                seen_ids: set[str] = set()
                for rt in (*self.runtime_registry.all_runtimes(), self._runtime_for(active_acc["id"])):
                    if rt.account_id in seen_ids:
                        continue
                    seen_ids.add(rt.account_id)
                    with rt.state_lock:
                        cur_pause = dict(rt.quota_guard_state) if rt.quota_guard_state else None
                    if (
                        cur_pause
                        and cur_pause.get("paused")
                        and cur_pause.get("account_id") in (None, rt.account_id)
                        and cur_pause.get("reason") == "5h_quota_low"
                        and type(cur_pause.get("primary_remaining_percent")) in (int, float)
                        and float(cur_pause["primary_remaining_percent"]) > new_threshold
                    ):
                        with rt.state_lock:
                            rt.pending_rotation_after_drain = None
                        self._set_quota_guard_state_locked(None, runtime=rt)
                        pool_rt = self.account_pool.get_runtime(rt.account_id)
                        if pool_rt.get("paused") and pool_rt.get("reason") == "5h_quota_low":
                            self.account_pool.update_runtime(rt.account_id, {"paused": False, "reason": None})
            return result

    def _clear_tibo_baseline(self, account_id: str) -> None:
        try:
            self.tibo_monitor.clear_account_baseline(account_id)
        except OSError:
            # An unavailable reminder cache must not interrupt an account change.
            pass

    def _quota_account_fingerprint(self, active: dict[str, Any]) -> str | None:
        """Hash stable account identifiers only, never tokens, labels or plan type."""
        keys = ("email", "user_id", "userId", "account_id", "accountId", "id")
        # A live login can keep its email while switching workspaces in auth.json.
        try:
            auth = json.loads(_auth_file_for_home(active.get("codex_home") or "").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            auth = {}
        if not isinstance(auth, dict):
            auth = {}
        tokens = auth.get("tokens")
        tokens = tokens if isinstance(tokens, dict) else {}
        token = tokens.get("id_token")
        claims = _decode_jwt_payload(token) if isinstance(token, str) else {}
        claims_identity = {"email": claims.get("email"), "user_id": claims.get("sub")}
        fields = {}
        for prefix, identity in (("", self._account), ("auth.", auth), ("tokens.", tokens), ("claims.", claims_identity)):
            for key in keys:
                if identity.get(key):
                    value = str(identity[key]).strip()
                    fields[prefix + key] = value.casefold() if key == "email" else value
        if not fields:
            return None
        return hashlib.sha256(json.dumps(fields, sort_keys=True).encode("utf-8")).hexdigest()

    def _quota_identity_locked(
        self,
        configured: Any,
        *,
        account_id: str | None = None,
        runtime: AccountRuntime | None = None,
    ) -> tuple[str, int]:
        if runtime is not None:
            return runtime.account_id, runtime.connection_generation
        target_id = str(account_id) if account_id else str(self.account_pool.get_active_account(configured)["id"])
        rt = self._runtime_for(target_id)
        return target_id, rt.connection_generation

    def _quota_identity_matches_locked(
        self,
        identity: tuple[str, int],
        configured: Any,
        *,
        account_id: str | None = None,
        runtime: AccountRuntime | None = None,
    ) -> bool:
        rt = runtime if runtime is not None else self._runtime_for(account_id or identity[0])
        if identity[1] != rt.connection_generation:
            return False
        if account_id is not None or runtime is not None:
            return identity[0] == rt.account_id
        return self._quota_identity_locked(configured) == identity

    def _agy_offload_advice(self) -> dict[str, Any]:
        provider = self.agy_quota_provider
        if provider is not None:
            try:
                advice = provider()
                if isinstance(advice, dict):
                    return advice
            except Exception:
                pass
        return {}

    def _agy_availability(self) -> str:
        status = self._agy_offload_advice().get("status")
        if status in ("healthy", "standby_available", "low_no_standby"):
            return "usable"
        if status == "exhausted_no_standby":
            return "exhausted"
        return "unknown"

    def agy_quota_disposition(
        self, session_key: str | None = None, *, prefs: dict[str, Any] | None = None,
        guard: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        advice = self._agy_offload_advice()
        if advice.get("status") not in _AGY_QUOTA_ALERTS:
            return None
        if prefs is None:
            prefs = self.get_prefs(session_key=session_key)
        raw_engine = str(prefs.get("execution_engine") or "codex").strip().lower()
        is_independent = raw_engine not in ("codex", "pi")
        if is_independent:
            codex_healthy = bool(prefs["codex_enabled"])
        else:
            if guard is None:
                guard = self.evaluate_quota_guard(prefs=prefs, session_key=session_key, _defer_withdrawal=True)
            codex_healthy = bool(prefs["codex_enabled"] and not guard.get("paused"))
        disposition = _build_agy_quota_disposition(
            prefs, advice, codex_healthy=codex_healthy,
        )
        if disposition is not None:
            self._persist_agy_decision(disposition, session_key=session_key)
        return disposition

    def _ensure_codex_enabled(
        self,
        prefs: dict[str, Any],
        session_key: str | None = None,
        *,
        allow_rotate: bool = True,
        stage: str = "other",
        resume_spec: dict[str, Any] | None = None,
        account_id: str | None = None,
    ) -> None:
        job = self._current_job()
        calibration_attempted = False
        while True:
            if prefs["codex_enabled"] is False:
                raise RuntimeError("CODEX_DISABLED: Codex is disabled for this session/global configuration.")
            if job is not None:
                self._check_job(job)
            configured = prefs.get("codex_accounts")
            binding, target_acc, _ = self._resolve_session_account(
                prefs, session_key=session_key, require_usable=True, account_id=account_id,
            )
            assert target_acc is not None
            is_pinned = binding["mode"] == "pinned"
            effective_pinned = is_pinned or bool(account_id)
            target_id = str(target_acc["id"])
            rt = self._runtime_for(target_id)
            with self._lifecycle_lock:
                identity = self._quota_identity_locked(
                    configured,
                    account_id=target_id if effective_pinned else None,
                    runtime=rt if effective_pinned else None,
                )
            guard = self.evaluate_quota_guard(
                prefs=prefs, session_key=session_key,
                account_id=target_id if effective_pinned else None,
                allow_live_refresh=True,
                _expected_identity=identity, _defer_withdrawal=True,
            )
            if (
                guard.get("paused") and not guard.get("can_rotate") and allow_rotate
                and not effective_pinned and not calibration_attempted and prefs.get("account_rotation_enabled", True)
                and self._calibrate_one_assumed_reset_standby_unlocked(
                    identity, session_key=session_key, threshold=guard["threshold_percent"],
                )
            ):
                calibration_attempted = True
                prefs = self.get_prefs(session_key=session_key)
                continue
            with self._lifecycle_lock:
                if not self._quota_identity_matches_locked(
                    identity, configured,
                    account_id=target_id if effective_pinned else None,
                    runtime=rt if effective_pinned else None,
                ):
                    continue
                if not guard.get("paused"):
                    return
                if not effective_pinned and allow_rotate and guard.get("can_rotate") and not guard.get("cooldown_active"):
                    if self._try_rotate_to_next_healthy_account(prefs=prefs) is not None:
                        return
                disposition = guard.get("disposition") or {}
                rotation = "none" if effective_pinned else disposition.get("rotation_state", "none")
                calibrating = (
                    not effective_pinned and allow_rotate
                    and self._has_inflight_calibration_locked(prefs, threshold=guard["threshold_percent"])
                )
                if job is None or job["claimed"] or effective_pinned or disposition.get("action_required") != "wait_rotation":
                    agy_state = disposition.get("agy_availability") or self._agy_availability()
                    withdrawn = [] if (rotation != "none" or calibrating) else self.withdraw_queued_jobs(
                        reason=guard.get("reason") or "5h_quota_low",
                        resets_at=guard.get("resets_at"), resets_at_iso=guard.get("resets_at_iso"),
                        reset_estimated=guard.get("reset_estimated", False),
                        account_id=identity[0], exclude_job=job, _agy_availability=agy_state,
                    )
                    break
            # Stay unclaimed through the rotation cooldown so cancellation can still wake this job.
            self.job_manager.update_progress(job, progress_note=f"Waiting for Codex rotation ({rotation})")
            # Check for cancellation and rotation readiness frequently, but avoid
            # re-persisting the same guard on every tick of a long cooldown or drain.
            for _ in range(8):
                signalled = job.done_event.wait(0.25)
                self._check_job(job)
                with rt.state_lock:
                    paused = (rt.quota_guard_state or {}).get("paused")
                if signalled or not paused:
                    break
                if rotation == "waiting_cooldown" and not self.account_pool.can_auto_rotate():
                    continue
                break
            prefs = self.get_prefs(session_key=session_key)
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
            agy_availability=agy_state,
        )
        eff_binding_mode = "pinned" if effective_pinned else binding["mode"]
        disposition["active_account_id"] = identity[0]
        disposition["binding_mode"] = eff_binding_mode
        self._persist_codex_decision(
            disposition, session_key=session_key, stage=stage, resume_spec=resume_spec,
            account_id=identity[0], binding_mode=eff_binding_mode, engine=prefs.get("execution_engine"),
        )
        if rotation == "waiting_cooldown":
            next_step = "A healthy Codex standby is waiting for the rotation cooldown to end."
        elif rotation == "ready_to_rotate":
            next_step = "A healthy Codex standby is ready for rotation."
        elif disposition["action_required"] == "wait_for_reset":
            next_step = "Auto-waiting for quota reset (+60s buffer); task will resume automatically once quota recovers."
        elif disposition["action_required"] == "ask_user_choice":
            next_step = "Ask the user how to proceed."
        else:
            next_step = "In-flight Codex tasks will finish; queued/new tasks are handed back to Antigravity to execute locally."
        reset_clause = (
            f"Earliest pool reset at {resets_iso} (resets_at={resets_at}) via standby account '{guard.get('reset_account_label')}'."
            if guard.get("reset_is_standby") and guard.get("reset_account_label")
            else f"Quota reset at {resets_iso} (resets_at={resets_at})."
        )
        raise QuotaBlockedError(
            f"CODEX_QUOTA_PAUSED: {limit_message} "
            f"{next_step} {reset_clause}{withdrawn_note}",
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
        profile_id: str | None = None,
        cwd: str | None = None,
    ) -> tuple[str | None, str | None]:
        """Apply Codex pool profile, cost and quota policy."""
        primary = prefs["primary_model"]
        if prefs["mode"] == "manual":
            return primary, prefs["manual_reasoning_effort"]

        overrides_map = prefs.get("profile_model_overrides") if isinstance(prefs.get("profile_model_overrides"), dict) else {}
        explicit_pid = (profile_id or "").strip()
        pref_pid = str(prefs.get("default_profile") or "auto").strip()
        resolved_pid = explicit_pid or (pref_pid if pref_pid and pref_pid != "auto" else "")
        use_profile_models = bool(resolved_pid) or bool(overrides_map.get("software_engineering"))
        profile_stage_model: str | None = None
        profile_stage_effort: str | None = None
        if use_profile_models:
            target_pid = resolved_pid or "software_engineering"
            prof_obj = self.profile_store.get_profile(target_pid, cwd=cwd)
            if prof_obj is not None:
                two_stage = resolve_profile_two_stage(prof_obj, overrides_map.get(prof_obj["id"]))
                if stage == "plan":
                    profile_stage_model = two_stage["design"]["codex_model"]
                    profile_stage_effort = two_stage["design"]["codex_effort"]
                elif stage == "execute":
                    profile_stage_model = two_stage["delivery"]["codex_model"]
                    profile_stage_effort = two_stage["delivery"]["codex_effort"]
                else:
                    profile_stage_model = two_stage["delivery"]["review_codex_model"]
                    profile_stage_effort = two_stage["delivery"]["review_codex_effort"]

        default_model = profile_stage_model or ((prefs["auto_review_model"].strip() or primary) if stage == "review" else primary)
        chosen = self._guard_auto_model(
            (model or "").strip() or default_model,
            prefs,
            allow_high_cost_model,
            profile_model=profile_stage_model,
        )
        if reasoning_effort is not None:
            return chosen, reasoning_effort

        base_efforts = dict(prefs["auto_effort_by_stage"])
        if profile_stage_effort:
            base_efforts[stage] = profile_stage_effort
        if is_custom_provider_model(chosen):
            return chosen, base_efforts[stage]
        elastic_cfg = prefs.get("quota_elasticity")
        if isinstance(elastic_cfg, dict) and elastic_cfg.get("enabled", False):
            cached_quota = self.get_cached_rate_limits(session_key=prefs.get("session_key"))
            codex_5h = None
            codex_weekly = None
            if isinstance(cached_quota, dict) and cached_quota.get("available"):
                p = cached_quota.get("primary")
                s = cached_quota.get("secondary")
                if isinstance(p, dict):
                    codex_5h = p.get("remaining_percent")
                if isinstance(s, dict):
                    codex_weekly = s.get("remaining_percent")
            if codex_5h is not None or codex_weekly is not None:
                budget = compute_elastic_effort(
                    base_efforts=base_efforts,
                    profile_effort_curve={},
                    risk_level="medium",
                    mode="auto",
                    quota_elasticity=elastic_cfg,
                    codex_5h_remaining=codex_5h,
                    codex_weekly_remaining=codex_weekly,
                )
                return chosen, budget["efforts"].get(stage) or base_efforts[stage]
        return chosen, base_efforts[stage]

    def _guard_auto_model(
        self,
        chosen: str,
        prefs: dict[str, Any],
        allow_high_cost_model: bool,
        *,
        profile_model: str | None = None,
    ) -> str:
        if is_custom_provider_model(chosen):
            return chosen
        user_models = {prefs["auto_primary_model"].strip(), prefs["auto_review_model"].strip()}
        if profile_model:
            user_models.add(profile_model.strip())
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

    def _build_quota_warning(self, *, session_key: str | None = None, account_id: str | None = None) -> dict[str, Any] | None:
        cached = self.get_cached_rate_limits(session_key=session_key, account_id=account_id)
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
        real_root = os.path.realpath(_git_root(cwd) or cwd)
        real_cwd = os.path.realpath(cwd)
        root = os.path.normcase(real_root)
        if not allowed_paths:
            return root, None
        norm_allowed: list[str] = []
        for raw in allowed_paths:
            norm_p = normalize_rel_path(raw)
            if not norm_p:
                continue
            if os.path.normcase(real_cwd) != root:
                try:
                    joined = os.path.realpath(os.path.join(real_cwd, norm_p))
                    rel_to_root = os.path.relpath(joined, real_root)
                    if not rel_to_root.startswith("..") and not os.path.isabs(rel_to_root):
                        norm_p = normalize_rel_path(rel_to_root) or norm_p
                except ValueError:
                    pass
            norm_allowed.append(norm_p)
        return root, (norm_allowed or None)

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
        return _orchestration.parse_review_response(text)

    def _active_codex_home_path(self, account_id: str | None = None) -> Path | None:
        return self._codex_home_for_account(account_id)

    def _build_env(
        self,
        *,
        codex_home: Path | None = None,
        account_id: str | None = None,
        is_pinned: bool = False,
        allow_custom_provider: bool = False,
        provider_env_key: str | None = None,
    ) -> dict[str, str]:
        resolved_home = codex_home if codex_home is not None else self._active_codex_home_path(account_id)
        all_provider_keys = codex_all_provider_env_keys(resolved_home)
        base_secret_keys = {"OPENAI_API_KEY", "CODEX_API_KEY"}
        if allow_custom_provider:
            keep_key = (provider_env_key or "").strip().upper()
            blocked = (base_secret_keys | all_provider_keys) - ({keep_key} if keep_key else set())
            env = {k: v for k, v in os.environ.items() if k.upper() not in blocked}
        elif self._allow_api_key() and not is_pinned:
            blocked = all_provider_keys - base_secret_keys
            env = {k: v for k, v in os.environ.items() if k.upper() not in blocked}
        else:
            blocked = base_secret_keys | all_provider_keys
            env = {k: v for k, v in os.environ.items() if k.upper() not in blocked}
        if resolved_home:
            env["CODEX_HOME"] = str(resolved_home)
        return env

    def _send_json(self, payload: dict[str, Any], *, runtime: AccountRuntime | None = None) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        line = json.dumps(payload, ensure_ascii=True)
        with rt.write_lock:
            proc = rt.proc
            if proc is None or proc.stdin is None or proc.poll() is not None:
                raise self._app_server_error("Codex app-server process is not running.", runtime=rt)
            try:
                proc.stdin.write(line + "\n")
                proc.stdin.flush()
            except (OSError, ValueError) as exc:
                raise self._app_server_error("Codex app-server connection closed while writing.", runtime=rt) from exc

    def _app_server_error(
        self,
        message: str,
        stderr_tail: deque[str] | None = None,
        *,
        runtime: AccountRuntime | None = None,
    ) -> RuntimeError:
        rt = runtime if runtime is not None else self._global_runtime()
        with rt.state_lock:
            tail = "\n".join(rt.stderr_tail if stderr_tail is None else stderr_tail)
        if tail:
            message += f"\nCodex app-server stderr:\n{tail}"
        return RuntimeError(message)

    def _read_stderr(
        self,
        proc: subprocess.Popen[str],
        tail: deque[str],
        *,
        runtime: AccountRuntime | None = None,
    ) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        assert proc.stderr is not None
        with proc.stderr:
            for line in proc.stderr:
                with rt.state_lock:
                    tail.append(line.rstrip())

    def _reader_loop(
        self,
        proc: subprocess.Popen[str],
        stderr_thread: threading.Thread,
        *,
        runtime: AccountRuntime | None = None,
    ) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                if rt.proc is not proc:
                    break
                raw_line = raw_line.strip()
                if not raw_line:
                    continue
                try:
                    event = json.loads(raw_line)
                except ValueError:
                    continue

                if not isinstance(event, dict):
                    continue
                if "method" in event and "id" in event:
                    try:
                        self._call_send_json(
                            {
                                "id": event["id"],
                                "error": {
                                    "code": -32601,
                                    "message": "Server requests are disabled.",
                                },
                            },
                            runtime=rt,
                        )
                    except RuntimeError:
                        break
                    continue

                if "id" in event and "method" not in event:
                    req_id = event["id"]
                    with rt.state_lock:
                        pending = rt.pending.get(req_id)
                        if rt.proc is proc and pending is not None:
                            pending.response = event
                            pending.event.set()
                    continue

                params = event.get("params") or {}
                thread_id = params.get("threadId") if isinstance(params, dict) else None
                if isinstance(thread_id, str) and thread_id:
                    with rt.state_lock:
                        if rt.proc is not proc:
                            break
                        if (event.get("method") == "turn/completed" and thread_id in rt.threads
                                and isinstance(params.get("turn"), dict)):
                            completed_turn_id = (params.get("turn") or {}).get("id")
                            active_tid = rt.threads[thread_id].get("active_turn_id")
                            if not completed_turn_id or active_tid in (True, completed_turn_id):
                                rt.threads[thread_id].pop("active_turn_id", None)
                        queue = rt.thread_queues.get(thread_id)
                        if queue is not None:
                            queue.put(event)
        finally:
            stderr_thread.join(timeout=0.5)
            with rt.state_lock:
                if rt.proc is proc:
                    self._notify_disconnected_locked(bump_job_gen=(proc is not rt.starting_proc), runtime=rt)

    def _notify_disconnected_locked(
        self,
        *,
        bump_job_gen: bool = True,
        runtime: AccountRuntime | None = None,
    ) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        rt.connection_generation += 1
        if bump_job_gen:
            rt.job_connection_generation += 1
        rt.live_quota_identity = None
        for meta in rt.threads.values():
            meta.pop("active_turn_id", None)
        for pending in rt.pending.values():
            pending.event.set()
        for queue in rt.thread_queues.values():
            queue.put(None)
        self.job_manager.wake_all_waiters(shutdown=False)

    def _call_send_json(
        self,
        payload: dict[str, Any],
        *,
        runtime: AccountRuntime | None = None,
    ) -> None:
        if runtime is None:
            self._send_json(payload)
            return
        if getattr(self._send_json, "__func__", None) is CodexAppServerClient._send_json:
            self._send_json(payload, runtime=runtime)
            return
        if runtime.account_id == self._global_account_id():
            self._send_json(payload)
            return
        self._send_json(payload, runtime=runtime)

    def _call_request(
        self,
        method: str,
        params: dict[str, Any],
        timeout_sec: float = 30.0,
        *,
        runtime: AccountRuntime | None = None,
    ) -> dict[str, Any]:
        if runtime is None:
            return self._request(method, params, timeout_sec=timeout_sec)
        if getattr(self._request, "__func__", None) is CodexAppServerClient._request:
            return self._request(method, params, timeout_sec=timeout_sec, runtime=runtime)
        if runtime.account_id == self._global_account_id():
            return self._request(method, params, timeout_sec=timeout_sec)
        return self._request(method, params, timeout_sec=timeout_sec, runtime=runtime)

    def _ensure_runtime_started(
        self,
        runtime: AccountRuntime,
        *,
        codex_home: Path | None = None,
        is_pinned: bool = False,
        allow_custom_provider: bool = False,
        provider_env_key: str | None = None,
    ) -> None:
        if getattr(self.ensure_started, "__func__", None) is CodexAppServerClient.ensure_started:
            self.ensure_started(
                runtime=runtime,
                codex_home=codex_home,
                is_pinned=is_pinned,
                allow_custom_provider=allow_custom_provider,
                provider_env_key=provider_env_key,
            )
            return
        if runtime.account_id == self._global_account_id():
            self.ensure_started()
            return
        self.ensure_started(runtime=runtime, codex_home=codex_home, is_pinned=is_pinned)

    def _request(
        self,
        method: str,
        params: dict[str, Any],
        timeout_sec: float = 30.0,
        *,
        runtime: AccountRuntime | None = None,
    ) -> dict[str, Any]:
        rt = runtime if runtime is not None else self._global_runtime()
        rt.touch()
        with rt.state_lock:
            req_id = rt.next_id
            rt.next_id += 1
            pending = _PendingRequest()
            rt.pending[req_id] = pending
            stderr_tail = rt.stderr_tail

        try:
            payload = {"id": req_id, "method": method, "params": params}
            job = self._current_job()
            proc = None
            if method == "turn/start" or (job is not None and method in {"thread/start", "thread/resume"}):
                with rt.lifecycle_lock:
                    self._check_job_connection(runtime=rt)
                    if job is not None:
                        self._check_job(job)
                        if method == "turn/start" and not self.job_manager.begin_turn(job):
                            raise RuntimeError("Codex job was cancelled before dispatch.")
                    proc = rt.proc
                    self._call_send_json(payload, runtime=rt)
            else:
                self._call_send_json(payload, runtime=rt)
            if not pending.event.wait(timeout=timeout_sec):
                if method == "turn/start":
                    # Keep the request registered and the worker's execution locks held.
                    # The reader can deliver a late reply without blocking on interrupt RPC.
                    pending.event.wait(TURN_START_RECOVERY_SEC)
                    with rt.state_lock:
                        response = pending.response
                    if response is not None:
                        raise _LateTurnStart(response, proc, timeout_sec)
                    self._reset_uncertain_turn(proc, runtime=rt)
                raise RuntimeError(f"Codex {method} timed out after {timeout_sec:.0f}s.")
            if pending.response is None:
                if method == "turn/start":
                    self._reset_uncertain_turn(proc, runtime=rt)
                raise self._app_server_error(
                    f"Codex app-server closed while waiting for {method}.", stderr_tail, runtime=rt
                )
            if "error" in pending.response:
                err = pending.response["error"]
                message = err.get("message", err) if isinstance(err, dict) else err
                failure = _QuotaExhaustedRPCError if _looks_like_quota_exhausted_error(err) else RuntimeError
                raise failure(f"Codex {method} failed: {message}")
            return pending.response.get("result") or {}
        finally:
            with rt.state_lock:
                rt.pending.pop(req_id, None)

    def _reset_uncertain_turn(
        self,
        proc: subprocess.Popen[str] | None,
        *,
        runtime: AccountRuntime | None = None,
    ) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        with rt.lifecycle_lock:
            if proc is not None and rt.proc is proc:
                self._reset_connection_locked(runtime=rt)

    def _apply_pending_slim_restart(self, *, runtime: AccountRuntime | None = None) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        with rt.lifecycle_lock:
            with rt.state_lock:
                pending = rt.pending_slim_restart
                in_flight = rt.in_flight_turns
            if not pending or in_flight != 0:
                return
            rt.pending_slim_restart = False
            if rt.proc is not None:
                self._terminate_proc_locked(runtime=rt)

    def _maybe_evict_idle_runtimes(self, *, exclude_account_id: str | None = None) -> None:
        try:
            exclude = {self._global_account_id()}
            if exclude_account_id:
                exclude.add(exclude_account_id)
            self.runtime_registry.evict_idle(
                lambda ev_rt: self._terminate_proc_locked(bump_job_gen=False, runtime=ev_rt),
                exclude_account_ids=exclude,
            )
        except Exception:
            pass

    def ensure_started(
        self,
        *,
        runtime: AccountRuntime | None = None,
        codex_home: Path | None = None,
        is_pinned: bool = False,
        allow_custom_provider: bool = False,
        provider_env_key: str | None = None,
    ) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        rt.touch()
        norm_env_key = (provider_env_key or "").strip().upper() or None if allow_custom_provider else None
        with rt.lifecycle_lock:
            self._check_job_connection(runtime=rt)
            with rt.state_lock:
                pending_slim = rt.pending_slim_restart
                in_flight = rt.in_flight_turns
            busy = rt.is_busy()
            if pending_slim and not busy and rt.proc is not None:
                rt.pending_slim_restart = False
                self._terminate_proc_locked(bump_job_gen=False, runtime=rt)
            if (
                rt.proc is not None
                and rt.proc.poll() is None
                and is_pinned
                and rt.started_allow_api_key
                and rt.account.get("type") != "chatgpt"
            ):
                if in_flight == 0 and not busy:
                    self._terminate_proc_locked(bump_job_gen=False, runtime=rt)
                else:
                    raise RuntimeError(
                        "CODEX_PINNED_ACCOUNT_UNAVAILABLE: Active app-server process uses API key auth "
                        "and cannot be reused by a pinned ChatGPT account."
                    )
            if (
                rt.proc is not None
                and rt.proc.poll() is None
                and (allow_custom_provider or is_custom_codex_runtime_id(rt.account_id))
                and (
                    rt.started_allow_custom_provider != bool(allow_custom_provider)
                    or rt.started_provider_env_key != norm_env_key
                )
            ):
                if not busy:
                    self._terminate_proc_locked(bump_job_gen=False, runtime=rt)
                else:
                    raise RuntimeError(
                        "CODEX_CUSTOM_PROVIDER_ENV_CHANGED: Active custom provider app-server process "
                        "uses a different credential authorization while turns are still in flight."
                    )
            if rt.proc is None or rt.proc.poll() is not None:
                self._start_locked(
                    runtime=rt,
                    codex_home=codex_home,
                    is_pinned=is_pinned,
                    allow_custom_provider=allow_custom_provider,
                    provider_env_key=provider_env_key,
                )
        self._maybe_evict_idle_runtimes(exclude_account_id=rt.account_id)

    def _slim_runtime_enabled(self) -> bool:
        env_override = os.environ.get("CODEX_SLIM_RUNTIME", "").strip().lower()
        if env_override in {"0", "false", "no", "off"}:
            return False
        if env_override in {"1", "true", "yes", "on"}:
            return True
        try:
            return bool(self.get_prefs().get("slim_codex_runtime", True))
        except Exception:
            return True

    def _build_app_server_extra_args(
        self,
        *,
        slim: bool,
        codex_home: Path | None = None,
        account_id: str | None = None,
    ) -> list[str]:
        if not slim:
            return []
        extra: list[str] = [
            "-c", "model_verbosity=low",
            "-c", "memories.use_memories=false",
            "-c", "memories.generate_memories=false",
            "--disable", "memories",
            "--disable", "plugins",
        ]
        try:
            resolved_home = codex_home if codex_home is not None else self._active_codex_home_path(account_id)
            defaults = read_codex_defaults(resolved_home)
            for server_name in defaults.get("mcp_server_names") or []:
                if not isinstance(server_name, str) or not server_name.strip():
                    continue
                if re.fullmatch(r"[A-Za-z0-9_-]+", server_name):
                    key_expr = f"mcp_servers.{server_name}.enabled=false"
                else:
                    escaped = server_name.replace("\\", "\\\\").replace('"', '\\"')
                    key_expr = f'mcp_servers."{escaped}".enabled=false'
                extra.extend(["-c", key_expr])
        except Exception:
            pass
        return extra

    def _start_locked(
        self,
        *,
        runtime: AccountRuntime | None = None,
        codex_home: Path | None = None,
        is_pinned: bool = False,
        allow_custom_provider: bool = False,
        provider_env_key: str | None = None,
    ) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        want_slim = self._slim_runtime_enabled()
        attempts = [True, False] if want_slim else [False]
        last_exc: Exception | None = None
        for idx, use_slim in enumerate(attempts):
            has_fallback = use_slim and (idx + 1 < len(attempts))
            try:
                self._start_once_locked(
                    use_slim=use_slim,
                    preserve_job_gen_on_fail=has_fallback,
                    runtime=rt,
                    codex_home=codex_home,
                    is_pinned=is_pinned,
                    allow_custom_provider=allow_custom_provider,
                    provider_env_key=provider_env_key,
                )
                return
            except Exception as exc:
                last_exc = exc
                if has_fallback:
                    logging.warning(
                        "Slim Codex app-server launch failed (%s); falling back to standard launch.",
                        str(exc).splitlines()[0][:200],
                    )
                    continue
                raise
        if last_exc is not None:
            raise last_exc

    def _start_once_locked(
        self,
        *,
        use_slim: bool,
        preserve_job_gen_on_fail: bool = False,
        runtime: AccountRuntime | None = None,
        codex_home: Path | None = None,
        is_pinned: bool = False,
        allow_custom_provider: bool = False,
        provider_env_key: str | None = None,
    ) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        self._terminate_proc_locked(bump_job_gen=not preserve_job_gen_on_fail, runtime=rt)
        with rt.state_lock:
            rt.connection_generation += 1
            rt.live_quota_identity = None
            self._clear_threads_locked(runtime=rt)
            rt.thread_queues.clear()
            rt.stderr_tail = deque(maxlen=60)
        rt.user_agent = None
        rt.account = {}
        exe = self.codex_exe
        target_home = codex_home if codex_home is not None else self._active_codex_home_path(rt.account_id)
        env = self._build_env(
            codex_home=target_home,
            account_id=rt.account_id,
            is_pinned=is_pinned,
            allow_custom_provider=allow_custom_provider,
            provider_env_key=provider_env_key,
        )
        extra_args = self._build_app_server_extra_args(slim=use_slim, codex_home=target_home, account_id=rt.account_id)
        try:
            proc = subprocess.Popen(
                [exe, "app-server", "--stdio", *extra_args],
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
            raise self._app_server_error(f"Could not start Codex app-server: {exc}", runtime=rt) from exc
        with rt.state_lock:
            rt.proc = proc
            rt.starting_proc = proc if preserve_job_gen_on_fail else None
        stderr_thread = threading.Thread(
            target=self._read_stderr, args=(proc, rt.stderr_tail), kwargs={"runtime": rt}, daemon=True
        )
        rt.stderr_thread = stderr_thread
        stderr_thread.start()
        threading.Thread(
            target=self._reader_loop, args=(proc, stderr_thread), kwargs={"runtime": rt}, daemon=True
        ).start()

        try:
            init_res = self._call_request(
                "initialize",
                {"clientInfo": {"name": "codex_mcp", "version": __version__}},
                timeout_sec=20.0,
                runtime=rt,
            )
            rt.user_agent = init_res.get("userAgent")
            self._call_send_json({"method": "initialized"}, runtime=rt)

            acct_res = self._call_request("account/read", {"refreshToken": False}, timeout_sec=15.0, runtime=rt)
            account = acct_res.get("account") or {}
            if not allow_custom_provider and (is_pinned or not self._allow_api_key()) and account.get("type") != "chatgpt":
                raise RuntimeError(
                    "Codex app-server did not report an active ChatGPT login. Run `codex login` first."
                )
            rt.account = account
            rt.started_allow_api_key = bool(allow_custom_provider or (self._allow_api_key() and not is_pinned))
            rt.started_allow_custom_provider = bool(allow_custom_provider)
            rt.started_provider_env_key = (
                (provider_env_key or "").strip().upper() or None if allow_custom_provider else None
            )
            with rt.state_lock:
                if rt.starting_proc is proc:
                    rt.starting_proc = None
                rt.pending_slim_restart = False
        except Exception as exc:
            self._terminate_proc_locked(bump_job_gen=not preserve_job_gen_on_fail, runtime=rt)
            with rt.state_lock:
                if rt.starting_proc is proc:
                    rt.starting_proc = None
            message = str(exc).partition("\nCodex app-server stderr:\n")[0]
            raise self._app_server_error(message, runtime=rt) from exc

    def _terminate_proc_locked(
        self,
        *,
        bump_job_gen: bool = True,
        runtime: AccountRuntime | None = None,
    ) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        with rt.state_lock:
            proc = rt.proc
            rt.proc = None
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
            if rt.stderr_thread is not None:
                rt.stderr_thread.join(timeout=0.5)
                rt.stderr_thread = None
            with rt.state_lock:
                self._notify_disconnected_locked(bump_job_gen=bump_job_gen, runtime=rt)
            for stream in (proc.stdin, proc.stdout):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass

    def _reset_connection_locked(self, *, runtime: AccountRuntime | None = None) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        with rt.state_lock:
            rt.connection_generation += 1
            rt.job_connection_generation += 1
            rt.live_quota_identity = None
        self._terminate_proc_locked(runtime=rt)
        self.job_manager.wake_all_waiters(shutdown=False)

    def shutdown(self) -> None:
        self._recovery_stop.set()
        self._recovery_wake.set()
        try:
            self.warmup_manager.stop_scheduler()
        except Exception:
            pass
        with self._recovery_thread_lock:
            recovery = self._recovery_thread
        if recovery is not None and recovery.is_alive() and recovery is not threading.current_thread():
            recovery.join(timeout=2.0)
        with self._state_lock:
            if self._shutdown_signal.done():
                return
            self._shutdown_signal.set_result(None)
        self.job_manager.wake_all_waiters(shutdown=True)
        try:
            self.wave_manager.shutdown()
        except Exception:
            pass
        try:
            self.cancel_browser_account_login()
        except Exception:
            pass
        with self._state_lock:
            pi_turns = list(self._pi_active_turns.values())
            external_turns = list(self._external_active_turns.values())
        for active in external_turns:
            active.request_abort()
        for active in pi_turns:
            try:
                active.request_abort()
                active.shutdown_process(grace_sec=1.0)
            except Exception:
                pass
        with self._lifecycle_lock:
            for rt in self.runtime_registry.all_runtimes():
                with rt.lifecycle_lock:
                    self._reset_connection_locked(runtime=rt)
                    with rt.state_lock:
                        self._clear_threads_locked(runtime=rt)
            self.release_agy_restart_window()
        with self._ask_cwd_lock:
            if self._ask_cwd and os.path.isdir(self._ask_cwd):
                shutil.rmtree(self._ask_cwd, ignore_errors=True)
                self._ask_cwd = None

    def list_models(
        self, session_key: str | None = None, *, policy_only: bool = False, _ignore_disabled: bool = False,
    ) -> dict[str, Any]:
        prefs = self.get_prefs(session_key=session_key)
        binding, target_acc, target_home = self._resolve_session_account(
            prefs, session_key=session_key, require_usable=False,
        )
        defaults = read_codex_defaults(target_home if target_home is not None else self._active_codex_home_path())
        rt = self._runtime_for(binding.get("effective_account_id"))
        guard = (
            self._read_cached_quota_guard(prefs) if policy_only
            else self.evaluate_quota_guard(prefs=prefs, session_key=session_key, allow_live_refresh=True)
        )
        configured = {
            "configured_default_model": defaults.get("default_model"),
            "configured_default_reasoning_effort": defaults.get("default_reasoning_effort"),
            "user_prefs": prefs,
            "routing_policy": get_routing_policy(),
            "codex_enabled": prefs["codex_enabled"],
            "quota_guard": guard,
            **({"account_binding": binding} if session_key is not None else {}),
        }
        if "disposition" in guard:
            configured["quota_disposition"] = guard["disposition"]
        if policy_only:
            configured["policy_only"] = True
        elif (agy_disposition := self.agy_quota_disposition(session_key, prefs=prefs, guard=guard)) is not None:
            configured["agy_quota_disposition"] = agy_disposition
        cached = defaults.get("cached_models") or {}
        offline = policy_only or (prefs["codex_enabled"] is False and not _ignore_disabled)
        if offline:
            entries = [] if policy_only else [
                {"id": slug, "isDefault": slug == defaults.get("default_model")}
                for slug, meta in sorted(cached.items(), key=lambda pair: pair[1].get("priority", 999))
                if meta.get("visibility") != "hide"
            ]
        else:
            if binding["mode"] == "pinned" and binding["status"] != "ready":
                self._resolve_session_account(prefs, session_key=session_key, require_usable=True)
            self._ensure_runtime_started(rt, codex_home=target_home, is_pinned=(binding["mode"] == "pinned"))
            generation = rt.connection_generation
            routing_revision = self._routing_revision()
            try:
                live = self._call_request("model/list", {}, timeout_sec=15.0, runtime=rt)
            except RuntimeError as exc:
                if not _looks_like_quota_exhausted_error(exc):
                    raise
                raise self._handle_usage_limit_error(
                    exc, admitted=True, connection_generation=generation, session_key=session_key,
                    runtime=rt, binding_mode=binding["mode"], routing_revision=routing_revision,
                ) from exc
            entries = live.get("data") or []

        models: list[dict[str, Any]] = []
        for entry in entries:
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
            "codex_exe": self._resolved_exe if offline else self.codex_exe,
            "user_agent": rt.user_agent,
            "account": {
                "type": rt.account.get("type"),
                "plan_type": rt.account.get("planType"),
            },
            "models": models,
        }

    def run_doctor(self) -> dict[str, Any]:
        defaults = read_codex_defaults(self._active_codex_home_path())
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
            models = self.list_models(_ignore_disabled=True)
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
                    if is_external_thread_id(thread_id) or thread_id not in self._threads:
                        self._thread_locks.pop(thread_id, None)

    def _load_thread_owners(self) -> None:
        try:
            raw = json.loads(self._thread_owners_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        entries = raw.get("threads") if isinstance(raw.get("threads"), dict) else raw
        loaded: dict[str, dict[str, str | None]] = {}
        for tid, val in entries.items():
            if not isinstance(tid, str) or not tid:
                continue
            if isinstance(val, str) and val:
                loaded[tid] = {"account_id": val, "profile_fingerprint": None, "session_key": None}
            elif isinstance(val, dict) and isinstance(val.get("account_id"), str) and val["account_id"]:
                fp = val.get("profile_fingerprint")
                sk = val.get("session_key")
                loaded[tid] = {
                    "account_id": val["account_id"],
                    "profile_fingerprint": fp if isinstance(fp, str) and fp else None,
                    "session_key": sk if isinstance(sk, str) and sk else None,
                }
        with self._state_lock:
            self._thread_account_index.update(loaded)

    def _persist_thread_owners_locked(self) -> None:
        # Cap persisted index size to avoid unbounded growth.
        while len(self._thread_account_index) > 500:
            oldest = next(iter(self._thread_account_index))
            self._thread_account_index.pop(oldest, None)
        payload = {"version": 1, "threads": dict(self._thread_account_index)}
        try:
            atomic_write_json(self._thread_owners_path, payload)
        except OSError:
            pass

    def _record_thread_owner(
        self,
        thread_id: str,
        account_id: str,
        *,
        profile_fingerprint: str | None = None,
        session_key: str | None = None,
    ) -> None:
        with self._state_lock:
            existing = self._thread_account_index.get(thread_id)
            prev_fp = existing.get("profile_fingerprint") if isinstance(existing, dict) else None
            prev_sk = existing.get("session_key") if isinstance(existing, dict) else None
            entry = {
                "account_id": account_id,
                "profile_fingerprint": profile_fingerprint or prev_fp,
                "session_key": session_key if session_key is not None else prev_sk,
            }
            if existing == entry:
                return
            self._thread_account_index.pop(thread_id, None)
            self._thread_account_index[thread_id] = entry
            self._persist_thread_owners_locked()

    def _get_thread_owner_entry(self, thread_id: str) -> dict[str, str | None] | None:
        with self._state_lock:
            entry = self._thread_account_index.get(thread_id)
        if isinstance(entry, dict):
            return dict(entry)
        if isinstance(entry, str) and entry:
            return {"account_id": entry, "profile_fingerprint": None, "session_key": None}
        return None

    def _get_thread_owner_account(self, thread_id: str) -> str | None:
        entry = self._get_thread_owner_entry(thread_id)
        if entry is None:
            return None
        acc = entry.get("account_id")
        return acc if isinstance(acc, str) and acc else None
        return entry if isinstance(entry, str) and entry else None

    def _clear_threads_locked(self, *, runtime: AccountRuntime | None = None) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        cleared_ids = set(rt.threads.keys())
        rt.threads.clear()
        with self._state_lock:
            # Preserve _thread_account_index across process restarts/evictions so cross-account
            # thread resumption is still rejected with THREAD_ACCOUNT_MISMATCH.
            for thread_id in self._thread_locks.keys() - self._thread_lock_users.keys():
                if thread_id in cleared_ids:
                    del self._thread_locks[thread_id]

    @staticmethod
    def _thread_sandbox(response: dict[str, Any]) -> str | None:
        sandbox = response.get("sandbox")
        if isinstance(sandbox, dict):
            sandbox = sandbox.get("type")
        return sandbox if isinstance(sandbox, str) else None

    def _check_thread_account_ownership(
        self,
        thread_id: str,
        account_id: str,
        *,
        profile_fingerprint: str | None = None,
    ) -> None:
        with self._state_lock:
            entry = self._thread_account_index.get(thread_id)
        if isinstance(entry, dict):
            owner = entry.get("account_id")
            owner_fp = entry.get("profile_fingerprint")
        else:
            owner = entry
            owner_fp = None
        if owner is not None and owner != account_id:
            raise ValueError(
                f"THREAD_ACCOUNT_MISMATCH: Codex thread '{thread_id}' belongs to account '{owner}', "
                f"not '{account_id}'. Switch back to '{owner}' or start a new thread."
            )
        if owner_fp and profile_fingerprint and owner_fp != profile_fingerprint:
            raise ValueError(
                f"THREAD_ACCOUNT_MISMATCH: Codex thread '{thread_id}' belongs to a different account identity. "
                "Start a new thread on the active account."
            )

    @staticmethod
    def _validate_resumed_thread_provider(
        thread_id: str,
        resumed_provider: Any,
        *,
        runtime_account_id: str,
        model_provider: str | None = None,
        allow_custom_provider: bool = False,
    ) -> None:
        prov_str = str(resumed_provider or "").strip()
        is_custom_rt = bool(allow_custom_provider or model_provider or is_custom_codex_runtime_id(runtime_account_id))
        if is_custom_rt:
            expected = (model_provider or "").strip()
            if not expected and runtime_account_id.startswith(CUSTOM_CODEX_RUNTIME_PREFIX):
                expected = runtime_account_id[len(CUSTOM_CODEX_RUNTIME_PREFIX):].strip()
            if not prov_str or prov_str.lower() in CODEX_POOL_PROVIDER_NAMES:
                raise ValueError(
                    f"THREAD_PROVIDER_MISMATCH: Codex thread '{thread_id}' belongs to Codex pool provider "
                    f"'{prov_str or 'openai'}', not custom provider '{expected or 'custom'}'. Start a new thread."
                )
            if expected and prov_str.lower() != expected.lower():
                raise ValueError(
                    f"THREAD_PROVIDER_MISMATCH: Codex thread '{thread_id}' belongs to model provider "
                    f"'{prov_str}', not '{expected}'. Start a new thread."
                )
        elif prov_str and prov_str.lower() not in CODEX_POOL_PROVIDER_NAMES:
            raise ValueError(
                f"THREAD_PROVIDER_MISMATCH: Codex thread '{thread_id}' belongs to custom model provider "
                f"'{prov_str}' and cannot be resumed under Codex pool account '{runtime_account_id}'. Start a new thread."
            )

    def _resume_thread(
        self,
        thread_id: str,
        session_key: str | None = None,
        *,
        runtime: AccountRuntime | None = None,
        codex_home: Path | None = None,
        profile_fingerprint: str | None = None,
        is_pinned: bool = False,
        model_provider: str | None = None,
        allow_custom_provider: bool = False,
        provider_env_key: str | None = None,
    ) -> dict[str, Any]:
        rt = runtime if runtime is not None else self._global_runtime()
        self._check_thread_account_ownership(
            thread_id, rt.account_id, profile_fingerprint=profile_fingerprint,
        )
        with rt.state_lock:
            tracked = rt.threads.get(thread_id)
            if tracked is not None:
                self._validate_resumed_thread_provider(
                    thread_id,
                    tracked.get("model_provider"),
                    runtime_account_id=rt.account_id,
                    model_provider=model_provider,
                    allow_custom_provider=allow_custom_provider,
                )
                return dict(tracked)
        self._ensure_runtime_started(
            rt,
            codex_home=codex_home,
            is_pinned=is_pinned,
            allow_custom_provider=allow_custom_provider,
            provider_env_key=provider_env_key,
        )
        try:
            resumed = self._call_request("thread/resume", {"threadId": thread_id}, timeout_sec=15.0, runtime=rt)
        except RuntimeError as exc:
            raise RuntimeError(
                f"Thread '{thread_id}' is not active or could not be resumed: {exc}"
            ) from exc
        self._validate_resumed_thread_provider(
            thread_id,
            resumed.get("modelProvider"),
            runtime_account_id=rt.account_id,
            model_provider=model_provider,
            allow_custom_provider=allow_custom_provider,
        )
        meta = {
            "thread_id": thread_id,
            "session_key": session_key,
            "account_id": rt.account_id,
            "model": resumed.get("model"),
            "reasoning_effort": resumed.get("reasoningEffort"),
            "model_provider": resumed.get("modelProvider"),
            "sandbox": self._thread_sandbox(resumed),
            "cwd": resumed.get("cwd") or (resumed.get("thread") or {}).get("cwd"),
            "created_at": time.time(),
            "last_used": time.time(),
            "turn_count": 0,
        }
        with rt.state_lock:
            rt.threads[thread_id] = meta
        self._record_thread_owner(
            thread_id, rt.account_id, profile_fingerprint=profile_fingerprint, session_key=session_key,
        )
        return dict(meta)

    def _get_thread_metadata(
        self,
        thread_id: str,
        session_key: str | None = None,
        *,
        runtime: AccountRuntime | None = None,
        codex_home: Path | None = None,
        account_id: str | None = None,
        model_provider: str | None = None,
        profile_fingerprint: str | None = None,
        allow_custom_provider: bool = False,
        provider_env_key: str | None = None,
    ) -> dict[str, Any]:
        profile_fp: str | None = profile_fingerprint
        is_pinned = False
        if runtime is None and is_custom_codex_runtime_id(account_id):
            rt = self._runtime_for(account_id)
            codex_home = codex_home or _default_codex_home()
            allow_custom_provider = True
            if not model_provider and account_id and account_id.startswith(CUSTOM_CODEX_RUNTIME_PREFIX):
                model_provider = account_id[len(CUSTOM_CODEX_RUNTIME_PREFIX):]
            if not profile_fp and model_provider:
                profile_fp = f"provider:{model_provider.lower()}"
            if provider_env_key is None and model_provider:
                provider_env_key = codex_provider_env_key(model_provider, codex_home)
        elif runtime is None and (session_key is not None or account_id is not None):
            prefs = self.get_prefs(session_key=session_key)
            binding, target_acc, resolved_home = self._resolve_session_account(
                prefs, session_key=session_key, require_usable=True, account_id=account_id,
            )
            rt = self._runtime_for(target_acc["id"] if target_acc else None)
            codex_home = codex_home or resolved_home
            profile_fp = compute_profile_fingerprint(target_acc) if target_acc else None
            is_pinned = binding.get("mode") == "pinned"
        else:
            rt = runtime if runtime is not None else self._global_runtime()
        self._check_thread_account_ownership(
            thread_id, rt.account_id, profile_fingerprint=profile_fp,
        )
        with rt.state_lock:
            tracked = rt.threads.get(thread_id)
            if tracked is not None:
                self._validate_resumed_thread_provider(
                    thread_id,
                    tracked.get("model_provider"),
                    runtime_account_id=rt.account_id,
                    model_provider=model_provider,
                    allow_custom_provider=allow_custom_provider,
                )
                return dict(tracked)
        with self._thread_turn_lock(thread_id):
            return self._resume_thread(
                thread_id, session_key, runtime=rt, codex_home=codex_home,
                profile_fingerprint=profile_fp, is_pinned=is_pinned,
                model_provider=model_provider, allow_custom_provider=allow_custom_provider,
                provider_env_key=provider_env_key,
            )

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

    def discover_codex_provider_models(self, *, refresh: bool = False) -> list[str]:
        """Discover models from configured custom [model_providers.*] in default ~/.codex/config.toml."""
        default_home = _default_codex_home()
        meta = discover_codex_custom_providers(default_home)
        models: list[str] = list(meta.get("models") or [])
        providers = meta.get("providers") or []
        if not refresh or not providers:
            return models
        for prov in providers:
            pid = str(prov.get("id") or "").strip()
            if not pid:
                continue
            rt = self._runtime_for(custom_codex_runtime_id(pid))
            prov_env_key = str(prov.get("env_key") or "").strip() or None
            try:
                self._ensure_runtime_started(
                    rt,
                    codex_home=default_home,
                    allow_custom_provider=True,
                    provider_env_key=prov_env_key,
                )
                res = self._call_request("model/list", {"modelProvider": pid}, timeout_sec=5.0, runtime=rt)
                for entry in (res.get("data") or []):
                    mid = entry.get("id") or entry.get("model") if isinstance(entry, dict) else None
                    if isinstance(mid, str) and mid.strip():
                        full_id = mid.strip() if mid.strip().lower().startswith(f"{pid.lower()}/") else f"{pid}/{mid.strip()}"
                        if full_id not in models:
                            models.append(full_id)
            except Exception:
                continue
        return models[:120]

    def _start_or_resume_thread(
        self,
        *,
        cwd: str,
        sandbox: str,
        model: str | None,
        reasoning_effort: str | None,
        thread_id: str | None,
        session_key: str | None,
        runtime: AccountRuntime | None = None,
        codex_home: Path | None = None,
        profile_fingerprint: str | None = None,
        is_pinned: bool = False,
        model_provider: str | None = None,
        allow_custom_provider: bool = False,
        provider_env_key: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        rt = runtime if runtime is not None else self._global_runtime()
        if thread_id:
            meta = self._resume_thread(
                thread_id, session_key, runtime=rt, codex_home=codex_home,
                profile_fingerprint=profile_fingerprint, is_pinned=is_pinned,
                model_provider=model_provider, allow_custom_provider=allow_custom_provider,
                provider_env_key=provider_env_key,
            )
            return thread_id, meta

        params: dict[str, Any] = {
            "cwd": cwd,
            "sandbox": sandbox,
            "approvalPolicy": "never",
            "ephemeral": False,
        }
        if model:
            params["model"] = model
        if model_provider:
            params["modelProvider"] = model_provider
        if reasoning_effort:
            params["config"] = {"model_reasoning_effort": reasoning_effort}

        started = self._call_request("thread/start", params, timeout_sec=20.0, runtime=rt)
        new_tid = (started.get("thread") or {}).get("id")
        if not new_tid:
            raise RuntimeError("Codex thread/start did not return a thread id.")

        if "modelProvider" in started and started.get("modelProvider") is not None:
            self._validate_resumed_thread_provider(
                new_tid,
                started.get("modelProvider"),
                runtime_account_id=rt.account_id,
                model_provider=model_provider,
                allow_custom_provider=allow_custom_provider,
            )

        reported_sandbox = self._thread_sandbox(started)
        meta = {
            "thread_id": new_tid,
            "session_key": session_key,
            "account_id": rt.account_id,
            "model": started.get("model"),
            "reasoning_effort": started.get("reasoningEffort"),
            "model_provider": started.get("modelProvider") or model_provider,
            "sandbox": reported_sandbox,
            "cwd": started.get("cwd") or (started.get("thread") or {}).get("cwd") or cwd,
            "created_at": time.time(),
            "last_used": time.time(),
            "turn_count": 0,
        }
        return new_tid, meta

    def _resolve_turn_target(
        self,
        prefs: dict[str, Any],
        *,
        session_key: str | None,
        account_id: str | None = None,
    ) -> tuple[AccountRuntime, dict[str, Any], dict[str, Any], Path]:
        job = self._current_job()
        frozen_acc = account_id or (job.get("account_id") if job is not None and job.get("claimed") else None)
        frozen_mode = job.get("binding_mode") if job is not None and job.get("claimed") else None
        if getattr(self._job_context, "attempt", None):
            frozen_mode = "follow_global"
        binding, target_acc, target_home = self._resolve_session_account(
            prefs,
            session_key=session_key,
            require_usable=True,
            account_id=frozen_acc,
        )
        assert target_acc is not None and target_home is not None
        if frozen_mode in {"pinned", "follow_global"}:
            binding = {**binding, "mode": frozen_mode}
        rt = self._runtime_for(str(target_acc["id"]))
        return rt, binding, target_acc, target_home

    def _execute_pi_turn(
        self,
        *,
        prompt: str,
        cwd: str,
        sandbox: str,
        model: str | None = None,
        reasoning_effort: str | None = None,
        thread_id: str | None = None,
        allow_tools: bool = True,
        timeout_sec: float = 600.0,
        progress_cb: Any = None,
        milestone_cb: Any = None,
        progress_snapshot_cb: Any = None,
        before_turn: Callable[[], None] | None = None,
        session_key: str | None = None,
        stage: str = "other",
        account_id: str | None = None,
        custom_provider: str | None = None,
    ) -> dict[str, Any]:
        if before_turn is not None:
            before_turn()

        prefs = self.get_prefs(session_key=session_key)
        raw_model = (model or "").strip()
        prov_from_model, bare_from_model = split_provider_model(raw_model)
        eff_custom_provider = custom_provider or (prov_from_model if is_custom_provider_model(raw_model) else None)
        if eff_custom_provider:
            bare_model = bare_from_model if prov_from_model and prov_from_model.lower() == eff_custom_provider.lower() else raw_model
            if not bare_model:
                raise ValueError(f"Custom Pi provider '{eff_custom_provider}' requires a non-empty model id.")
            account_id_at_start = f"pi_provider:{eff_custom_provider}"
            binding_mode = "custom_provider"
            profile_fp = account_id_at_start
            codex_home = _default_codex_home()
            rt = None
            connection_generation = 0
            routing_revision = 0
            effective_model = bare_model
            turn_entered = False
            job = self._current_job()
        else:
            rt, binding, target_acc, codex_home = self._resolve_turn_target(
                prefs, session_key=session_key, account_id=account_id,
            )
            routing_revision = self._routing_revision()
            account_id_at_start = str(target_acc["id"])
            binding_mode = str(binding.get("mode") or "follow_global")
            profile_fp = compute_profile_fingerprint(target_acc)
            defaults = read_codex_defaults(codex_home)
            effective_model = bare_from_model if prov_from_model else (raw_model or prefs.get("primary_model") or defaults.get("default_model") or DEFAULT_PRIMARY_MODEL)

            job = self._current_job()
            turn_entered = False
            with rt.lifecycle_lock:
                self._check_job_connection(runtime=rt)
                connection_generation = rt.connection_generation
                if job is not None:
                    self._check_job(job)
                else:
                    self._check_agy_restart_window_locked()
                    with rt.state_lock:
                        rt.in_flight_turns += 1
                        turn_entered = True

        attempt = getattr(self._job_context, "attempt", None)

        def _on_evidence(event: dict[str, Any]) -> None:
            collector = attempt["evidence"]
            if event["type"] == "message_end":
                collector.on_assistant_text(event["text"])
            elif event["type"] == "tool_execution_start":
                collector.on_tool_start(event["toolCallId"], event["toolName"], event.get("args"))
            elif event["type"] == "tool_execution_end":
                collector.on_tool_end(event["toolCallId"], event["toolName"], event.get("args"),
                                      event.get("result_text"), event.get("isError"), event.get("durationMs"))

        def _on_register(turn_id: str, active: PiActiveTurn) -> None:
            with self._state_lock:
                self._pi_active_turns[turn_id] = active
            if job is not None:
                if not self.job_manager.begin_turn(job):
                    active.request_abort()
                    return
                if self.job_manager.update_progress(job, thread_id=thread_id, turn_id=turn_id, engine="pi"):
                    active.request_abort()

        def _on_unregister(turn_id: str) -> None:
            with self._state_lock:
                self._pi_active_turns.pop(turn_id, None)

        def _check_cancelled() -> bool:
            if self._shutdown_signal.done():
                return True
            if job is not None and (job.get("cancel_requested") or job.get("status") != "running"):
                return True
            return False

        try:
            res = run_pi_turn(
                prompt=prompt,
                cwd=cwd,
                sandbox=sandbox,
                model=effective_model,
                reasoning_effort=reasoning_effort,
                codex_home=codex_home,
                account_id=account_id_at_start,
                thread_store=self.pi_thread_store,
                thread_id=thread_id,
                allow_tools=allow_tools,
                timeout_sec=timeout_sec,
                session_key=session_key,
                progress_cb=progress_cb,
                milestone_cb=milestone_cb,
                progress_snapshot_cb=progress_snapshot_cb,
                check_cancelled=_check_cancelled,
                evidence_cb=_on_evidence if attempt else None,
                on_thread_ready=attempt["on_thread_ready"] if attempt else None,
                on_register_active=_on_register,
                on_unregister_active=_on_unregister,
                profile_fingerprint=profile_fp,
                allow_api_key=(self._allow_api_key() and binding_mode != "pinned"),
                custom_provider=eff_custom_provider,
            )
            res["account_id"] = account_id_at_start
            res["binding_mode"] = binding_mode
            if eff_custom_provider:
                res["account_policy"] = "independent"
            return res
        except RuntimeError as exc:
            if _check_cancelled() or "PI_TURN_CANCELLED" in str(exc):
                raise _JobCancelled("Job cancelled by user.") from exc
            if not eff_custom_provider and rt is not None and _looks_like_quota_exhausted_error(exc):
                partial = getattr(exc, "partial_output", "")
                if attempt:
                    attempt["evidence"].on_assistant_text(partial)
                    if not attempt["thread_id"] and getattr(exc, "pi_thread_id", None):
                        attempt["on_thread_ready"](exc.pi_thread_id, getattr(exc, "pi_session_file", None))
                raise self._handle_usage_limit_error(
                    exc, partial_output=partial,
                    admitted=job is not None,
                    connection_generation=connection_generation,
                    session_key=session_key,
                    stage=stage,
                    runtime=rt, binding_mode=binding_mode, routing_revision=routing_revision,
                ) from exc
            raise
        finally:
            if turn_entered and rt is not None:
                rot_gen = self._release_turn(runtime=rt)
                if binding_mode != "pinned":
                    self._rotate_after_drain(rot_gen, runtime=rt)
                self._apply_pending_slim_restart(runtime=rt)
                if binding_mode != "pinned":
                    self._maybe_proactive_rotate_earliest_reset()

    @contextmanager
    def _probe_scope(self, probe):
        key = uuid.uuid4().hex
        with self._state_lock:
            if self._shutdown_signal.done():
                raise RuntimeError("Client is shutting down.")
            self._external_active_turns[key] = probe
        try:
            yield probe
        finally:
            with self._state_lock:
                del self._external_active_turns[key]

    def _execute_external_turn(self, spec, *, persist=True, **kwargs):
        job = self._current_job()

        def register(turn_id, active):
            with self._state_lock:
                self._external_active_turns[turn_id] = active
            if job is not None and not self.job_manager.begin_turn(job):
                active.request_abort()

        def unregister(turn_id):
            with self._state_lock:
                self._external_active_turns.pop(turn_id, None)

        def cancelled():
            return self._shutdown_signal.done() or (job is not None and job["cancel_requested"])

        return run_external_cli_turn(
            spec=spec, thread_store=self.external_thread_store if persist else None,
            check_cancelled=cancelled, on_register_active=register, on_unregister_active=unregister, **kwargs,
        )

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
        progress_snapshot_cb: Any = None,
        before_turn: Callable[[], None] | None = None,
        session_key: str | None = None,
        stage: str = "other",
        engine: str = "codex",
        stage_binding: ResolvedStageBinding | None = None,
        allow_tools: bool = True,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        if not os.path.isdir(cwd):
            raise ValueError(f"Working directory does not exist: {cwd}")
        if (
            stage_binding is not None
            and stage_binding.account_policy == "independent"
            and stage_binding.spec.kind not in ("codex", "pi")
        ):
            if before_turn is not None:
                before_turn()
            return self._execute_external_turn(
                stage_binding.spec, prompt=prompt, cwd=cwd, sandbox=sandbox, model=model,
                reasoning_effort=reasoning_effort, thread_id=thread_id, timeout_sec=timeout_sec,
                progress_cb=progress_cb, milestone_cb=milestone_cb, progress_snapshot_cb=progress_snapshot_cb,
                session_key=session_key,
            )
        custom_provider = stage_binding.model_provider if stage_binding is not None else None
        if not custom_provider and is_custom_provider_model(model):
            custom_provider, _ = split_provider_model(model)
        if engine == "pi":
            return self._execute_pi_turn(
                prompt=prompt,
                cwd=cwd,
                sandbox=sandbox,
                model=model,
                reasoning_effort=reasoning_effort,
                thread_id=thread_id,
                allow_tools=allow_tools,
                timeout_sec=timeout_sec,
                progress_cb=progress_cb,
                milestone_cb=milestone_cb,
                progress_snapshot_cb=progress_snapshot_cb,
                before_turn=before_turn,
                session_key=session_key,
                stage=stage,
                account_id=account_id,
                custom_provider=custom_provider,
            )

        if before_turn is not None:
            before_turn()
        prefs = self.get_prefs(session_key=session_key)
        if custom_provider:
            prov_from_model, bare_from_model = split_provider_model(model)
            bare_model = bare_from_model if prov_from_model and prov_from_model.lower() == custom_provider.lower() else (model or "").strip()
            if not bare_model:
                raise ValueError(f"Custom Codex provider '{custom_provider}' requires a non-empty model id.")
            codex_home = _default_codex_home()
            custom_rt_id = custom_codex_runtime_id(custom_provider)
            rt = self._runtime_for(custom_rt_id)
            binding_mode = "custom_provider"
            routing_revision = 0
            profile_fp = f"provider:{custom_provider.lower()}"
            prov_env_key = codex_provider_env_key(custom_provider, codex_home)
            self._ensure_runtime_started(
                rt,
                codex_home=codex_home,
                is_pinned=False,
                allow_custom_provider=True,
                provider_env_key=prov_env_key,
            )
            t0 = time.monotonic()
            tid, meta = self._start_or_resume_thread(
                cwd=cwd,
                sandbox=sandbox,
                model=bare_model,
                reasoning_effort=reasoning_effort,
                thread_id=thread_id,
                session_key=session_key,
                runtime=rt,
                codex_home=codex_home,
                profile_fingerprint=profile_fp,
                is_pinned=False,
                model_provider=custom_provider,
                allow_custom_provider=True,
                provider_env_key=prov_env_key,
            )
            if thread_id:
                self._check_thread_workspace(thread_id, meta.get("cwd"), cwd)
                if sandbox == "read-only":
                    self._check_read_only_thread(thread_id, meta)
            job_stack = getattr(self._job_context, "locks", None)
            if job_stack is not None and not thread_id:
                job_stack.enter_context(self._thread_turn_lock(tid))
            with self._thread_turn_lock(tid if not thread_id and job_stack is None else None):
                with rt.state_lock:
                    if not thread_id:
                        rt.threads[tid] = dict(meta)
                    elif session_key is not None:
                        tracked = rt.threads.get(tid)
                        if tracked is not None and tracked.get("session_key") != session_key:
                            rt.threads[tid] = {**tracked, "session_key": session_key}
                self._record_thread_owner(
                    tid, custom_rt_id, profile_fingerprint=profile_fp, session_key=session_key,
                )
                res = self._run_turn(
                    tid, meta, prompt, cwd, sandbox, bare_model, reasoning_effort, timeout_sec, t0, progress_cb, milestone_cb,
                    before_turn=before_turn, progress_snapshot_cb=progress_snapshot_cb,
                    thread_reused=bool(thread_id), session_key=session_key, stage=stage,
                    runtime=rt, binding_mode=binding_mode, routing_revision=routing_revision,
                )
                rep_model = str(res.get("model") or bare_model).strip()
                if rep_model and not rep_model.lower().startswith(f"{custom_provider.lower()}/"):
                    res["model"] = f"{custom_provider}/{rep_model}"
                res["model_provider"] = custom_provider
                res["account_policy"] = "independent"
                return res

        rt, binding, target_acc, codex_home = self._resolve_turn_target(
            prefs, session_key=session_key, account_id=account_id,
        )
        binding_mode = str(binding.get("mode") or "follow_global")
        is_pinned = binding_mode == "pinned"
        routing_revision = self._routing_revision()
        profile_fp = compute_profile_fingerprint(target_acc)
        self._ensure_runtime_started(rt, codex_home=codex_home, is_pinned=is_pinned)
        t0 = time.monotonic()
        generation = rt.connection_generation
        try:
            tid, meta = self._start_or_resume_thread(
                cwd=cwd,
                sandbox=sandbox,
                model=model,
                reasoning_effort=reasoning_effort,
                thread_id=thread_id,
                session_key=session_key,
                runtime=rt,
                codex_home=codex_home,
                profile_fingerprint=profile_fp,
                is_pinned=is_pinned,
            )
        except RuntimeError as exc:
            if not _looks_like_quota_exhausted_error(exc):
                raise
            raise self._handle_usage_limit_error(
                exc, admitted=self._current_job() is not None, connection_generation=generation,
                session_key=session_key, stage=stage, runtime=rt, binding_mode=binding_mode, routing_revision=routing_revision,
            ) from exc
        if thread_id:
            self._check_thread_workspace(thread_id, meta.get("cwd"), cwd)
            if sandbox == "read-only":
                self._check_read_only_thread(thread_id, meta)

        job_stack = getattr(self._job_context, "locks", None)
        if job_stack is not None and not thread_id:
            job_stack.enter_context(self._thread_turn_lock(tid))
        with self._thread_turn_lock(tid if not thread_id and job_stack is None else None):
            with rt.state_lock:
                if not thread_id:
                    rt.threads[tid] = dict(meta)
                elif session_key is not None:
                    tracked = rt.threads.get(tid)
                    if tracked is not None and tracked.get("session_key") != session_key:
                        rt.threads[tid] = {**tracked, "session_key": session_key}
            self._record_thread_owner(
                tid, rt.account_id, profile_fingerprint=profile_fp, session_key=session_key,
            )
            return self._run_turn(
                tid, meta, prompt, cwd, sandbox, model, reasoning_effort, timeout_sec, t0, progress_cb, milestone_cb,
                before_turn=before_turn, progress_snapshot_cb=progress_snapshot_cb,
                thread_reused=bool(thread_id), session_key=session_key, stage=stage,
                runtime=rt, binding_mode=binding_mode, routing_revision=routing_revision,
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
        progress_snapshot_cb: Any = None,
        thread_reused: bool = False,
        before_turn: Callable[[], None] | None = None,
        session_key: str | None = None,
        stage: str = "other",
        runtime: AccountRuntime | None = None,
        binding_mode: str = "follow_global",
        routing_revision: int | None = None,
    ) -> dict[str, Any]:
        rt = runtime if runtime is not None else self._global_runtime()
        attempt = getattr(self._job_context, "attempt", None)
        evidence = attempt["evidence"] if attempt else None
        if attempt:
            attempt["on_thread_ready"](tid)
        effective_model = model or meta.get("model")
        effective_effort = reasoning_effort or meta.get("reasoning_effort")

        event_queue: Queue[dict[str, Any] | None] = Queue()
        with rt.state_lock:
            rt.thread_queues[tid] = event_queue
            stderr_tail = rt.stderr_tail

        turn_id: str | None = None
        turn_proc: subprocess.Popen[str] | None = None
        connection_generation: int | None = None
        remote_turn_active = False
        already_interrupted = False
        tracker = None
        try:
            tracker = TurnProgressTracker(cwd=cwd)
            if thread_reused:
                tracker.set_token_baseline(meta.get("_token_total"))
        except Exception:
            logging.debug("Cannot initialize turn progress", exc_info=True)
        token_usage = token_scope = thread_total = None
        last_publish = 0.0
        turn_entered = False
        final_messages: list[str] = []
        all_messages: list[str] = []

        def publish_progress(*, best_effort: bool = False) -> str | None:
            nonlocal last_publish, token_usage, token_scope, thread_total
            if tracker is None:
                return None
            try:
                snap = tracker.snapshot()
                token_usage = dict(snap["token_usage"]) if snap["token_usage"] is not None else None
                token_scope = snap["token_usage_scope"]
                thread_total = tracker.thread_total
            except Exception:
                logging.debug("Cannot snapshot turn progress", exc_info=True)
                return None
            last_publish = time.monotonic()
            note = snap["progress_note"]
            if progress_snapshot_cb:
                if best_effort:
                    try:
                        progress_snapshot_cb(snap)
                    except Exception:
                        logging.debug("Cannot publish final progress snapshot", exc_info=True)
                else:
                    progress_snapshot_cb(snap)
            return note

        def report_progress(note: str) -> None:
            if not progress_cb:
                return
            try:
                progress_cb(tid, turn_id, effective_model, effective_effort, "inProgress", note)
            except _JobCancelled:
                if not turn_id:
                    raise
                # cancel_task sent turn/interrupt. Hold execution locks until
                # turn/completed confirms the remote turn has stopped.

        try:
            report_progress("thread ready")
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
            is_custom_rt = binding_mode == "custom_provider" or is_custom_codex_runtime_id(rt.account_id)
            job_owns_turn_slot = (
                job is not None
                and job.get("account_policy") == "codex_pool"
                and bool(job.get("claimed"))
                and job.get("account_id") == rt.account_id
            )
            with rt.lifecycle_lock:
                self._check_job_connection(runtime=rt)
                connection_generation = rt.connection_generation
                if job is not None:
                    self._check_job(job)
                if not job_owns_turn_slot:
                    self._check_agy_restart_window_locked()
                    with rt.state_lock:
                        rt.in_flight_turns += 1
                        turn_entered = True
                with rt.state_lock:
                    turn_proc = rt.proc
            try:
                turn_res = self._call_request("turn/start", turn_params, timeout_sec=20.0, runtime=rt)
            except _LateTurnStart as exc:
                self._finish_late_turn(tid, exc, event_queue, job, runtime=rt)
                raise
            except RuntimeError as exc:
                if not is_custom_rt and _looks_like_quota_exhausted_error(exc):
                    raise self._handle_usage_limit_error(
                        exc, admitted=job is not None, connection_generation=connection_generation,
                        session_key=session_key, stage=stage, runtime=rt, binding_mode=binding_mode, routing_revision=routing_revision,
                    ) from exc
                raise
            turn_id = (turn_res.get("turn") or {}).get("id")
            remote_turn_active = True
            with rt.state_lock:
                if tid in rt.threads and rt.connection_generation == connection_generation:
                    rt.threads[tid]["active_turn_id"] = turn_id or True
                    rt.threads[tid].pop("_token_total", None)
            if job is not None and self.job_manager.update_progress(job, thread_id=tid, turn_id=turn_id):
                self._call_try_interrupt(tid, turn_id, runtime=rt)
                already_interrupted = True
            report_progress("running")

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
                    self._call_try_interrupt(tid, turn_id, runtime=rt)
                    already_interrupted = True
                    reason = (
                        f"Codex turn exceeded hard limit of {hard_cap:.0f}s"
                        if hard_remaining <= 0
                        else f"Codex turn timed out after {idle_timeout:.0f}s without progress"
                    )
                    raise RuntimeError(f"{reason} (thread_id={tid}, last_step={last_step}).")
                try:
                    event = event_queue.get(timeout=remaining)
                except Empty:
                    self._call_try_interrupt(tid, turn_id, runtime=rt)
                    already_interrupted = True
                    now = time.monotonic()
                    reason = (
                        f"Codex turn exceeded hard limit of {hard_cap:.0f}s"
                        if (turn_started + hard_cap) - now <= 0
                        else f"Codex turn timed out after {idle_timeout:.0f}s without progress"
                    )
                    raise RuntimeError(f"{reason} (thread_id={tid}, last_step={last_step}).") from None

                if event is None:
                    remote_turn_active = False
                    with rt.state_lock:
                        if tid in rt.threads:
                            rt.threads[tid].pop("active_turn_id", None)
                    raise self._app_server_error("Codex app-server connection closed during turn.", stderr_tail, runtime=rt)

                if not isinstance(event, dict):
                    continue
                method = event.get("method")
                params = event.get("params")
                if not isinstance(method, str) or not isinstance(params, dict):
                    continue
                if turn_id and params.get("turnId", turn_id) != turn_id:
                    continue

                if method in ("item/started", "item/completed"):
                    item = params.get("item")
                    if not isinstance(item, dict) or not isinstance(item.get("type"), str):
                        continue
                    last_activity = time.monotonic()
                    kind = item["type"]
                    completed = method == "item/completed"
                    if evidence and kind in ("commandExecution", "fileChange"):
                        cid = item.get("id") or kind
                        name = "exec_command" if kind == "commandExecution" else "apply_patch"
                        evidence.on_tool_start(cid, name, item)
                        if completed:
                            code = item.get("exitCode")
                            failed = bool(code) or item.get("status") in ("failed", "declined")
                            output = item.get("aggregatedOutput") or ""
                            evidence.on_tool_end(cid, name, result_text=f"Exit code: {code}\n{output}" if code is not None else output,
                                                 is_error=failed, duration_ms=item.get("durationMs"))
                            if kind == "fileChange" and not failed:
                                for change in item.get("changes") or []:
                                    evidence.on_file_change(change["path"], change.get("kind", "update"))
                    if completed and kind == "agentMessage":
                        text = item.get("text") or ""
                        if isinstance(text, str) and text:
                            all_messages.append(text)
                            if evidence:
                                evidence.on_assistant_text(text)
                            if item.get("phase") == "final_answer":
                                final_messages.append(text)
                    if tracker is not None:
                        try:
                            if completed:
                                tracker.on_item_completed(item)
                            else:
                                tracker.on_item_started(item)
                        except Exception:
                            logging.debug("Cannot track turn item", exc_info=True)
                    label = publish_progress() or "running"
                    last_step = label[:120]
                    report_progress(label)
                    if milestone_cb:
                        milestone_cb(kind, label)
                elif method == "turn/completed":
                    turn = params.get("turn")
                    if not isinstance(turn, dict):
                        continue
                    if turn_id and turn.get("id") and turn.get("id") != turn_id:
                        continue
                    remote_turn_active = False
                    with rt.state_lock:
                        if tid in rt.threads:
                            rt.threads[tid].pop("active_turn_id", None)
                    if job is not None and job.quota_decision_id:
                        self._check_job(job, in_turn=True)
                    status = turn.get("status")
                    if status != "completed":
                        err = turn.get("error") or status
                        if not is_custom_rt and _looks_like_quota_exhausted_error(err):
                            partial = "\n\n".join(final_messages or all_messages).strip()
                            raise self._handle_usage_limit_error(
                                err, partial_output=partial, admitted=job is not None,
                                connection_generation=connection_generation,
                                session_key=session_key, stage=stage,
                                runtime=rt, binding_mode=binding_mode, routing_revision=routing_revision,
                            )
                        raise RuntimeError(f"Codex turn did not complete cleanly: {err}")

                    output_text = "\n\n".join(final_messages or all_messages).strip()
                    if not output_text:
                        raise RuntimeError("Codex completed the turn without returning any text.")

                    with rt.state_lock:
                        if tid in rt.threads:
                            rt.threads[tid]["model"] = effective_model
                            rt.threads[tid]["reasoning_effort"] = effective_effort
                            rt.threads[tid]["last_used"] = time.time()
                            rt.threads[tid]["turn_count"] = rt.threads[tid].get("turn_count", 0) + 1
                            if thread_total is not None:
                                rt.threads[tid]["_token_total"] = thread_total

                    return {
                        "status": "completed",
                        "engine": "codex",
                        "account_id": rt.account_id,
                        "binding_mode": binding_mode,
                        "thread_id": tid,
                        "turn_id": turn.get("id") or turn_id,
                        "model": effective_model,
                        "reasoning_effort": effective_effort,
                        "sandbox": meta.get("sandbox") or sandbox,
                        "cwd": cwd,
                        "duration_ms": int((time.monotonic() - t0) * 1000),
                        "token_usage": token_usage,
                        "token_usage_scope": token_scope,
                        "text": output_text,
                    }
                elif method in (
                    "turn/plan/updated", "thread/tokenUsage/updated", "thread/compacted",
                    "item/reasoning/summaryTextDelta", "item/agentMessage/delta", "item/mcpToolCall/progress",
                ):
                    streaming = method.startswith("item/")
                    if streaming and not (params.get("delta") or params.get("message")):
                        continue
                    last_activity = time.monotonic()
                    if tracker is None:
                        continue
                    try:
                        if method == "turn/plan/updated":
                            tracker.on_plan_updated(params["plan"], params.get("explanation"))
                        elif method == "thread/tokenUsage/updated":
                            if not tracker.on_token_usage(params["tokenUsage"], thread_reused):
                                continue
                        elif method == "thread/compacted":
                            tracker.on_thread_compacted()
                        elif method == "item/reasoning/summaryTextDelta":
                            tracker.on_reasoning_summary_delta(params["itemId"], params["summaryIndex"], params["delta"])
                        elif method == "item/agentMessage/delta":
                            tracker.on_agent_message_delta(params["itemId"], params["delta"])
                        else:
                            tracker.on_mcp_progress(params["itemId"], params["message"])
                    except Exception:
                        logging.debug("Cannot track turn notification %s", method, exc_info=True)
                        continue
                    if not streaming or last_activity - last_publish >= 0.25:
                        publish_progress()
        finally:
            if remote_turn_active:
                self._drain_or_reset_turn(
                    tid,
                    turn_id,
                    turn_proc,
                    event_queue,
                    already_interrupted=already_interrupted,
                    connection_generation=connection_generation,
                    runtime=rt,
                )
            with rt.state_lock:
                if rt.thread_queues.get(tid) is event_queue:
                    rt.thread_queues.pop(tid)
            if turn_entered:
                rot_gen = self._release_turn(runtime=rt)
                if not is_custom_rt and binding_mode != "pinned":
                    self._rotate_after_drain(rot_gen, runtime=rt)
                self._apply_pending_slim_restart(runtime=rt)
                if not is_custom_rt and binding_mode != "pinned":
                    self._maybe_proactive_rotate_earliest_reset()
            publish_progress(best_effort=True)

    def _release_turn(self, *, runtime: AccountRuntime | None = None) -> int | None:
        rt = runtime if runtime is not None else self._global_runtime()
        with rt.state_lock:
            rt.in_flight_turns = max(0, rt.in_flight_turns - 1)
            if rt.in_flight_turns:
                return None
            pending_rot = rt.pending_rotation_after_drain
        rt.touch()
        self._maybe_evict_idle_runtimes()
        return pending_rot

    def _drain_or_reset_turn(
        self,
        tid: str,
        turn_id: str | None,
        proc: subprocess.Popen[str] | None,
        queue: Queue[dict[str, Any] | None],
        *,
        already_interrupted: bool = False,
        connection_generation: int | None = None,
        runtime: AccountRuntime | None = None,
    ) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        confirmed_stopped = False
        with rt.state_lock:
            same_conn = (
                rt.proc is proc
                if proc is not None
                else (connection_generation is None or rt.connection_generation == connection_generation)
            )
        if not same_conn:
            confirmed_stopped = True
        elif turn_id:
            interrupted_ok = True if already_interrupted else self._call_try_interrupt(tid, turn_id, runtime=rt)
            if interrupted_ok:
                drain_sec = (
                    self._turn_interrupt_drain_sec
                    if proc is not None
                    else min(self._turn_interrupt_drain_sec, 0.1)
                )
                deadline = time.monotonic() + drain_sec
                while (remaining := deadline - time.monotonic()) > 0:
                    try:
                        event = queue.get(timeout=remaining)
                    except Empty:
                        break
                    if event is None:
                        confirmed_stopped = True
                        break
                    if event.get("method") == "turn/completed":
                        turn = (event.get("params") or {}).get("turn") or {}
                        if not turn.get("id") or turn.get("id") == turn_id:
                            confirmed_stopped = True
                            break
        with rt.state_lock:
            if tid in rt.threads:
                rt.threads[tid].pop("active_turn_id", None)
        if not confirmed_stopped:
            if proc is not None:
                self._reset_uncertain_turn(proc, runtime=rt)
            elif connection_generation is not None:
                with rt.lifecycle_lock:
                    if rt.connection_generation == connection_generation:
                        self._reset_connection_locked(runtime=rt)

    def _finish_late_turn(
        self,
        tid: str,
        error: _LateTurnStart,
        queue: Queue[dict[str, Any] | None],
        job: ExecutionJob | None,
        *,
        runtime: AccountRuntime | None = None,
    ) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        if error.rejected:
            return
        if error.turn_id and rt.proc is error.proc and job is not None:
            self.job_manager.update_progress(job, thread_id=tid, turn_id=error.turn_id)
        self._drain_or_reset_turn(tid, error.turn_id, error.proc, queue, runtime=rt)

    def _rotate_after_drain(
        self,
        connection_generation: int | None,
        *,
        runtime: AccountRuntime | None = None,
    ) -> None:
        if connection_generation is not None:
            try:
                rt = runtime if runtime is not None else self._global_runtime()
                with self._lifecycle_lock:
                    if rt.account_id != self._global_account_id():
                        return
                    with rt.state_lock:
                        if (
                            connection_generation != rt.connection_generation
                            or connection_generation != rt.pending_rotation_after_drain
                        ):
                            return
                        rt.pending_rotation_after_drain = None
                    self._try_rotate_to_next_healthy_account()
            except Exception:
                pass

    def _current_job(self) -> ExecutionJob | None:
        return getattr(self._job_context, "job", None)

    def _check_job_connection(self, *, runtime: AccountRuntime | None = None) -> None:
        if self._shutdown_signal.done():
            raise RuntimeError("Codex client is shutting down.")
        rt = runtime if runtime is not None else self._global_runtime()
        generation = rt.job_connection_generation
        if getattr(self._job_context, "generation", generation) != generation:
            raise RuntimeError("Codex connection changed during thread setup.")

    def _reconcile_resumed_cancellations(
        self, jobs: list[ExecutionJob], *, best_effort: bool = False,
    ) -> None:
        pending = {
            job.quota_decision_id: job.job_id for job in jobs
            if job.quota_decision_id and not job["cancel_requested"]
        }
        if pending:
            try:
                cancelled = self._decision_store().cancelled_decision_ids(list(pending))
            except (sqlite3.Error, OSError) as exc:
                if best_effort:
                    logging.warning("Transient quota decision DB read failure during active job check: %s", exc)
                    return
                raise
            self._cancel_known_jobs(*(pending[key] for key in cancelled))

    def _check_job(self, job: ExecutionJob, *, in_turn: bool = False) -> None:
        if self._shutdown_signal.done():
            raise RuntimeError("Codex client is shutting down.")
        if job.quota_decision_id:
            self._reconcile_resumed_cancellations([job], best_effort=in_turn or bool(job.get("turn_started")))
        snapshot = self.job_manager.snapshot(job)
        if snapshot.get("quota_disposition"):
            raise QuotaBlockedError(snapshot["error"], snapshot["quota_disposition"])
        if snapshot["handback_to_antigravity"]:
            raise RuntimeError(snapshot["error"])
        if snapshot["cancel_requested"]:
            if snapshot["turn_started"]:
                raise _JobCancelled("Codex job was cancelled during execution.")
            raise _JobCancelled("Codex job was cancelled before dispatch.")

    def _check_job_enabled(self, session_key: str | None) -> None:
        job = self._current_job()
        if job is not None:
            self._check_job(job)
            if not self.get_prefs(session_key=session_key)["codex_enabled"]:
                raise RuntimeError("CODEX_DISABLED: Codex is disabled for this session/global configuration.")

    def _admit_job(self, prefs: dict[str, Any], *, account_id: str | None = None, **metadata: Any) -> None:
        job = self._current_job()
        if job is None:
            with self._lifecycle_lock:
                self._check_agy_restart_window_locked()
            return
        self._check_job(job)
        self.job_manager.update_progress(job, session_key=prefs.get("session_key"), **metadata)
        if job["claimed"]:
            return
        if job["account_policy"] == "independent":
            if not self.job_manager.claim(job, account_policy="independent"):
                self._check_job(job)
                raise RuntimeError("External job could not be admitted.")
            return
        frozen_account_id = account_id or (
            job.get("account_id") if job.get("binding_mode") == "pinned" and job.get("account_id") else None
        )
        while True:
            binding, target_acc, _ = self._resolve_session_account(
                prefs, session_key=prefs.get("session_key"), require_usable=True, account_id=frozen_account_id,
            )
            assert target_acc is not None
            resolved_account_id = str(target_acc["id"])
            binding_mode = "pinned" if job.get("binding_mode") == "pinned" else str(binding.get("mode") or "follow_global")
            rt = self._runtime_for(resolved_account_id)
            with self._lifecycle_lock:
                self._check_agy_restart_window_locked()
                with rt.lifecycle_lock:
                    self._check_job_connection(runtime=rt)
                    with rt.state_lock:
                        guard = rt.quota_guard_state or {}
                        reset_at = self._parse_reset_timestamp(guard.get("resets_at"))
                        paused = (
                            guard.get("paused") and guard.get("account_id") in (None, resolved_account_id)
                            and (guard.get("reason") in _HARD_QUOTA_REASONS or reset_at is None or reset_at > time.time())
                        )
                        if not paused:
                            if self.job_manager.claim(job, account_id=resolved_account_id, binding_mode=binding_mode):
                                self._job_context.routing_revision = self._routing_revision()
                                self._job_context.generation = rt.job_connection_generation
                                self._job_context.account_id = resolved_account_id
                                self._job_context.binding_mode = binding_mode
                                rt.in_flight_turns += 1
                                return
                            break
            self._check_job(job)
            self._ensure_codex_enabled(
                prefs, prefs.get("session_key"),
                stage=execution_stage(job["tool"]),
                account_id=frozen_account_id,
            )
        self._check_job(job)
        raise RuntimeError("Codex job could not be admitted.")

    def _hold_job_thread(self, thread_id: str) -> None:
        if self._current_job() is not None:
            self._job_context.locks.enter_context(self._thread_turn_lock(thread_id))

    def _job_progress(self, **fields: Any) -> None:
        job = self._current_job()
        if job is not None:
            if self.job_manager.update_progress(job, **fields):
                job_acc = job.get("account_id")
                rt = self._runtime_for(job_acc) if job_acc else None
                self._call_try_interrupt(job["thread_id"], job["turn_id"], runtime=rt)
            if job.quota_decision_id:
                self._check_job(job, in_turn=True)

    def _job_step(self, call_id: str, snap: dict[str, Any]) -> None:
        self.telemetry.apply_progress_snapshot(call_id, snap)
        job = self._current_job()
        if job is not None:
            self.job_manager.apply_progress_snapshot(job, snap)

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
                        if job.quota_decision_id:
                            self._check_job(job)
                        ready.set_result(None)
                    result = runner()
                    if job.quota_decision_id:
                        self._check_job(job)
            except BaseException as exc:
                error = exc
                if job["tool"] != "codex_start_task":
                    errors.append(exc)
            finally:
                claimed = job["claimed"] and job["account_policy"] == "codex_pool"
                claimed_account_id = job.get("account_id")
                claimed_binding_mode = job.get("binding_mode")
                job_rt = self._runtime_for(claimed_account_id) if claimed else None
                self._job_context.__dict__.clear()
                rotation_generation = self._release_turn(runtime=job_rt) if claimed and job_rt is not None else None
                if claimed and job_rt is not None:
                    self._apply_pending_slim_restart(runtime=job_rt)
                if job.quota_decision_id and not self._shutdown_signal.done():
                    try:
                        self._decision_store().mark_resume_finished(
                            job.quota_decision_id, resumed_job_id=job.job_id,
                        )
                    except Exception:
                        logging.warning("Could not clear resume_active for decision %s", job.quota_decision_id)
                if error is not None:
                    message = str(error)
                    disposition = getattr(error, "quota_disposition", None)
                    self.job_manager.fail(
                        job, message,
                        handback=message.startswith(("CODEX_QUOTA_PAUSED:", "CODEX_QUOTA_HANDBACK:"))
                        and (disposition is None or (
                            disposition["action_required"] == "handback_local"
                        )),
                        quota_disposition=disposition,
                    )
                    if ready is not None and not ready.done():
                        self.job_manager.discard_unsubmitted_failure(job, preflight=True)
                        ready.set_exception(error)
                else:
                    self.job_manager.complete(job, result)
                if job["account_policy"] == "codex_pool" and claimed_binding_mode != "pinned":
                    self._rotate_after_drain(rotation_generation, runtime=job_rt)

        def worker() -> None:
            try:
                execute()
            finally:
                with self._lifecycle_lock:
                    self.job_manager.release_worker(job)
                    if job["account_policy"] == "codex_pool" and job.get("binding_mode") != "pinned":
                        self._maybe_proactive_rotate_earliest_reset()

        try:
            threading.Thread(target=worker, name=f"codex-job-{job.job_id}", daemon=True).start()
        except RuntimeError as exc:
            with self._lifecycle_lock:
                self.job_manager.release_worker(job)
                self.job_manager.fail(job, str(exc))
                self.job_manager.discard_unsubmitted_failure(job)
                if job["account_policy"] == "codex_pool":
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
        job_meta = dict(metadata or {})
        meta_sk = job_meta.get("session_key")
        eff_prefs = self.get_prefs(session_key=meta_sk)
        stage = execution_stage(tool_name)
        stage_binding = None
        if tool_name == "codex_generate_image":
            engine, policy = "codex", "codex_pool"
        else:
            args = (job_meta.get("resume_spec") or {}).get("args", {})
            if args.get("profile_id") is not None and not isinstance(args["profile_id"], str):
                raise ValueError("Parameter 'profile_id' must be a string.")
            stage_binding = self._stage_binding(
                eff_prefs, stage, engine=job_meta.get("engine"), model=job_meta.get("model"),
                effort=job_meta.get("reasoning_effort"), sandbox=job_meta.get("sandbox"),
                profile_id=args.get("profile_id"), cwd=job_meta.get("cwd"),
                allow_high_cost_model=args.get("allow_high_cost_model", False),
            )
            engine, policy = stage_binding.engine_id, stage_binding.account_policy
            job_meta.update(model=stage_binding.model, reasoning_effort=stage_binding.reasoning_effort)
            if job_meta.get("resume_spec"):
                saved = dict(args, execution_engine=engine)
                if eff_prefs["stage_bindings"].get(stage):
                    saved.update(model=stage_binding.model, reasoning_effort=stage_binding.reasoning_effort)
                job_meta["resume_spec"] = {**job_meta["resume_spec"], "args": saved}
        job_meta.update(engine=engine, account_policy=policy)
        if policy == "independent":
            job_meta.update(account_id=None, binding_mode=None)
        elif "account_id" not in job_meta or "binding_mode" not in job_meta:
            binding, _, _ = self._resolve_session_account(eff_prefs, session_key=meta_sk, require_usable=False)
            job_meta.setdefault("account_id", binding.get("effective_account_id") or binding.get("pinned_account_id"))
            job_meta.setdefault("binding_mode", binding.get("mode"))
        with self._lifecycle_lock:
            self._check_agy_restart_window_locked()
            job = self.job_manager.create_job(tool_name, for_worker=True, **{**job_meta, "started_at": started_at})
            job.stage_binding = stage_binding
        errors = self._start_job_worker(job, runner)
        remaining = None if budget <= 0 else max(0.0, budget - (time.monotonic() - started_at))
        self.job_manager.wait(job, remaining, until_terminal=True)
        snapshot = self.job_manager.mark_handed_off(job)
        if snapshot["status"] == "completed":
            return job["result"]
        if snapshot["status"] != "running":
            self.job_manager.discard_unsubmitted_failure(job)
            if errors:
                raise errors[0]
            if snapshot.get("quota_disposition"):
                raise QuotaBlockedError(snapshot["error"], snapshot["quota_disposition"])
            raise RuntimeError(snapshot["error"] or f"Codex job {job.job_id} was {snapshot['status']}.")
        return {
            **{key: snapshot[key] for key in (
                "status", "handed_off", "job_id", "tool", "engine", "account_policy", "thread_id", "model", "reasoning_effort",
                "elapsed_ms", "continuity", *PROGRESS_FIELDS,
            ) if key in snapshot},
            "engine_revision": stage_binding.engine_revision if stage_binding else 0,
            "next_action": (
                f"Task is still running in background. Call {public_name_for('codex_task_status')}(job_id={job.job_id!r}, "
                "wait_sec=120) to wait for completion without hitting the 180s MCP timeout."
            ),
        }

    def _call_try_interrupt(
        self,
        thread_id: str,
        turn_id: str | None,
        *,
        runtime: AccountRuntime | None = None,
    ) -> bool:
        if runtime is None:
            return self._try_interrupt(thread_id, turn_id)
        if getattr(self._try_interrupt, "__func__", None) is CodexAppServerClient._try_interrupt:
            return self._try_interrupt(thread_id, turn_id, runtime=runtime)
        if runtime.account_id == self._global_account_id():
            return self._try_interrupt(thread_id, turn_id)
        return self._try_interrupt(thread_id, turn_id, runtime=runtime)

    def _try_interrupt(
        self,
        thread_id: str,
        turn_id: str | None,
        *,
        runtime: AccountRuntime | None = None,
    ) -> bool:
        if not turn_id:
            return False
        with self._state_lock:
            pi_active = self._pi_active_turns.get(turn_id)
            external = self._external_active_turns.get(turn_id)
        if is_external_thread_id(thread_id):
            if external:
                external.request_abort()
            return external is not None
        owner_acc = self._get_thread_owner_account(thread_id)
        if pi_active is not None:
            pi_active.request_abort()
            return True
        rt = runtime if runtime is not None else (self._runtime_for(owner_acc) if owner_acc else self._global_runtime())
        try:
            self._call_request("turn/interrupt", {"threadId": thread_id, "turnId": turn_id}, timeout_sec=5.0, runtime=rt)
            return True
        except RuntimeError:
            return False

    def route_task(
        self,
        *,
        task_summary: str = "",
        session_key: str | None = None,
        cwd: str | None = None,
        profile_hint: str | None = None,
        target_paths: list[str] | None = None,
        estimated_files: int = 0,
        estimated_lines: int = 0,
        subtask_count: int = 1,
        risk_level: str = "low",
        risk_signals: list[str] | None = None,
        needs_agy_capabilities: list[str] | None = None,
        needs_codex_capabilities: list[str] | None = None,
        explicit_pattern: str | None = None,
        explicit_codex_direct: bool = False,
    ) -> dict[str, Any]:
        return _orchestration.route_task(
            self,
            task_summary=task_summary,
            session_key=session_key,
            cwd=cwd,
            profile_hint=profile_hint,
            target_paths=target_paths,
            estimated_files=estimated_files,
            estimated_lines=estimated_lines,
            subtask_count=subtask_count,
            risk_level=risk_level,
            risk_signals=risk_signals,
            needs_agy_capabilities=needs_agy_capabilities,
            needs_codex_capabilities=needs_codex_capabilities,
            explicit_pattern=explicit_pattern,
            explicit_codex_direct=explicit_codex_direct,
            decide_route_fn=decide_route,
        )

    def list_profiles(self, *, cwd: str | None = None) -> dict[str, Any]:
        return _orchestration.list_profiles(self, cwd=cwd)

    def save_custom_profile(self, profile: dict[str, Any]) -> dict[str, Any]:
        return _orchestration.save_custom_profile(self, profile)

    def delete_custom_profile(self, profile_id: str, *, session_key: str | None = None) -> dict[str, Any]:
        return _orchestration.delete_custom_profile(self, profile_id, session_key=session_key)

    def manage_profiles(
        self,
        *,
        action: str = "list",
        profile: dict[str, Any] | None = None,
        profile_id: str | None = None,
        query: str | None = None,
        scope: str | None = None,
        enable_codex: bool = False,
        session_key: str | None = None,
        cwd: str | None = None,
    ) -> dict[str, Any]:
        return _orchestration.manage_profiles(
            self,
            action=action,
            profile=profile,
            profile_id=profile_id,
            query=query,
            scope=scope,
            enable_codex=enable_codex,
            session_key=session_key,
            cwd=cwd,
        )

    def _find_profile(
        self,
        *,
        profile_id: str | None = None,
        query: str | None = None,
        cwd: str | None = None,
        allow_ambiguous: bool = True,
    ) -> dict[str, Any] | None:
        return _orchestration.find_profile(
            self, profile_id=profile_id, query=query, cwd=cwd, allow_ambiguous=allow_ambiguous,
        )

    def launch_profile_skill(
        self,
        *,
        name: str | None = None,
        source_text: str | None = None,
        template_mode: str | None = None,
        base_profile_id: str | None = None,
        skill_command: str = "/codex-profile",
    ) -> dict[str, Any]:
        return _orchestration.launch_profile_skill(
            self,
            name=name,
            source_text=source_text,
            template_mode=template_mode,
            base_profile_id=base_profile_id,
            skill_command=skill_command,
            create_conv_fn=create_conversation_with_prompt,
        )

    def get_playbook_overview(self, *, cwd: str | None = None, profile_id: str | None = None) -> dict[str, Any]:
        return _orchestration.get_playbook_overview(self, cwd=cwd, profile_id=profile_id)

    def update_playbook(
        self,
        *,
        cwd: str,
        preferred_profile: str | None = ...,  # type: ignore[assignment]
        conventions: list[str] | None = None,
        known_pitfalls: list[str] | None = None,
        effort_floor_by_profile: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        return _orchestration.update_playbook(
            self,
            cwd=cwd,
            preferred_profile=preferred_profile,
            conventions=conventions,
            known_pitfalls=known_pitfalls,
            effort_floor_by_profile=effort_floor_by_profile,
        )

    def build_decision_card(
        self,
        *,
        goal: str,
        profile_id: str = "general_auto",
        consensus_points: list[str] | None = None,
        forks: list[dict[str, Any]] | None = None,
        ambiguity_questions: list[dict[str, Any] | str] | None = None,
        cross_exam_result: dict[str, Any] | None = None,
        session_key: str | None = None,
    ) -> dict[str, Any]:
        return _orchestration.build_decision_card(
            goal=goal,
            profile_id=profile_id,
            consensus_points=consensus_points,
            forks=forks,
            ambiguity_questions=ambiguity_questions,
            cross_exam_result=cross_exam_result,
            session_key=session_key,
            build_decision_card_fn=_build_decision_card,
        )

    def dispatch_wave(
        self,
        *,
        cwd: str,
        contract_lock: str,
        subtasks: list[dict[str, Any]],
        context_pack: dict[str, Any] | None = None,
        profile_id: str | None = None,
        session_key: str | None = None,
        failure_policy: str = "best_effort",
        max_parallel: int = 3,
        allow_high_cost_model: bool = False,
        timeout_sec: float | None = None,
    ) -> dict[str, Any]:
        return _orchestration.dispatch_wave(
            self,
            cwd=cwd,
            contract_lock=contract_lock,
            subtasks=subtasks,
            context_pack=context_pack,
            profile_id=profile_id,
            session_key=session_key,
            failure_policy=failure_policy,
            max_parallel=max_parallel,
            allow_high_cost_model=allow_high_cost_model,
            timeout_sec=timeout_sec,
        )

    def wave_status(
        self,
        *,
        wave_id: str,
        wait_sec: float = 0.0,
        cancel: bool = False,
    ) -> dict[str, Any]:
        return self.wave_manager.get_status(wave_id, wait_sec=wait_sec, cancel=cancel)

    def _ensure_task_enabled(self, prefs, session_key, *, stage, account_id, resume_spec=None):
        """Pass an already-rotated admission failure to the same loop as a mid-turn failure."""
        try:
            self._ensure_codex_enabled(prefs, session_key, stage=stage, account_id=account_id, resume_spec=resume_spec)
        except QuotaBlockedError as exc:
            if (exc.quota_disposition.get("action_required") != "retry_on_rotated_account" or account_id
                    or prefs.get("codex_account_id") or not prefs.get("account_auto_resume_after_switch", True)):
                raise
            return exc
        return None

    def _thread_handoff(self, prefs, engine, thread_id, account_id, binding_mode):
        if not thread_id or not account_id:
            return None
        if engine == "pi":
            owner = self._get_pi_thread_metadata(thread_id).get("account_id") or "default"
        else:
            owner = self._get_thread_owner_account(thread_id)
        if not owner or owner == account_id:
            return None
        if (
            is_custom_codex_runtime_id(owner)
            or is_custom_codex_runtime_id(account_id)
            or str(owner).startswith("pi_provider:")
            or str(account_id).startswith("pi_provider:")
        ):
            raise ValueError(
                f"THREAD_PROVIDER_MISMATCH: Thread '{thread_id}' belongs to '{owner}' and cannot be resumed under '{account_id}'."
            )
        if binding_mode != "follow_global" or not prefs.get("account_auto_resume_after_switch", True):
            raise ValueError(f"THREAD_ACCOUNT_MISMATCH: Thread '{thread_id}' belongs to '{owner}', not '{account_id}'.")
        return {"mode": "cross_account_handoff", "continued_from_thread_id": thread_id,
                "from_account_id": owner, "to_account_id": account_id}

    def _resolve_handoff_thread_cwd(self, engine: str, owner_account_id: str | None, thread_id: str | None) -> str | None:
        if not thread_id:
            return None
        if engine == "pi":
            meta = self._get_pi_thread_metadata(thread_id)
            return meta.get("cwd") if isinstance(meta, dict) else None
        if owner_account_id:
            owner_rt = self.runtime_registry.peek(owner_account_id)
            if owner_rt is not None:
                with owner_rt.state_lock:
                    tracked = owner_rt.threads.get(thread_id)
                    if isinstance(tracked, dict) and tracked.get("cwd"):
                        return str(tracked["cwd"])
            try:
                _, _, home = self._resolve_session_account(account_id=owner_account_id, require_usable=False)
                if home and (rollout := find_codex_rollout_file(home, thread_id)):
                    with rollout.open(encoding="utf-8-sig", errors="replace") as stream:
                        for idx, line in enumerate(stream):
                            if idx > 40:
                                break
                            try:
                                row = json.loads(line)
                            except ValueError:
                                continue
                            payload = row.get("payload") if isinstance(row, dict) else None
                            if isinstance(payload, dict) and isinstance(payload.get("cwd"), str) and payload["cwd"].strip():
                                return payload["cwd"].strip()
            except Exception:
                pass
        return None

    def _merge_thread_evidence(self, evidence, engine, account_id, tid, session_file=None):
        if not tid:
            return
        if engine == "pi":
            evidence.merge_pi_jsonl(session_file or self.pi_thread_store.session_file_for(tid))
        else:
            _, _, home = self._resolve_session_account(account_id=account_id)
            if home and (path := find_codex_rollout_file(home, tid)):
                evidence.merge_codex_rollout(path)

    @staticmethod
    def _reconcile_checkpoint(cp):
        return reconcile_workspace(
            cp["cwd"], cp["baseline_status_map"], cp["checkpoint_status_map"], allowed_paths=cp["allowed_paths"],
            task_files_modified=cp["files_modified"], uncertain_commands=cp["uncertain_commands"],
        )

    def _continuity_target(self, prefs, task):
        if task["attempt_count"] >= task["max_attempts"] or not prefs.get("account_auto_resume_after_switch", True):
            return None
        tried = set(task["tried_accounts"])
        threshold, _, _ = effective_codex_guard_threshold(prefs)
        pool = self.account_pool
        configured = prefs.get("codex_accounts")
        with pool._lock:
            active = pool.get_active_account(configured, persist=False)["id"]
            if active not in tried:
                # A manual switch wins over standby ranking, but must still have usable quota.
                ranked = pool._classify_accounts_locked(pool.normalize_accounts(configured), time.time(), threshold, tried)
                return next((item["id"] for _, tier, item in ranked if item["is_active"] and tier), None)
            if prefs.get("account_rotation_enabled", True):
                candidate = pool.pick_auto_switch_candidate(
                    configured, exclude_ids=tried, min_remaining_percent=threshold, allow_tail_fallback=True,
                )
                return candidate["id"] if candidate else None
        return None

    def _retarget_job(self, job: ExecutionJob, target: str, continuity: dict[str, Any]) -> None:
        # The worker finally block releases exactly one reservation, on job.account_id.
        with self._lifecycle_lock:
            prev_rt, next_rt = self._runtime_for(job["account_id"]), self._runtime_for(target)
            with next_rt.lifecycle_lock, next_rt.state_lock:
                if not self.job_manager.retarget(job, target, continuity):
                    raise _JobCancelled("Job cancelled during account handoff.")
                next_rt.in_flight_turns += 1
                self._job_context.generation = next_rt.job_connection_generation
                self._job_context.account_id = target
                self._job_context.routing_revision = self._routing_revision()
            self._release_turn(runtime=prev_rt)
            self._apply_pending_slim_restart(runtime=prev_rt)

    def _execute_with_continuity(
        self, *, call_id, prefs, tool, eff_account_id, binding_mode, handoff=None,
        baseline=None, allowed_paths=None, forbidden_paths=None, execution_track=None, rotation_error=None, **turn,
    ):
        job = self._current_job()
        if job is not None:
            binding_mode, eff_account_id = job.get("binding_mode"), job.get("account_id")
        if (turn["stage_binding"].account_policy != "codex_pool" or binding_mode == "pinned"
                or not prefs.get("account_auto_resume_after_switch", True)):
            return self._execute_turn(**turn)

        store = self._decision_store()
        recovery = getattr(job, "recovery_task", None)
        handoff = handoff or getattr(job, "recovery_handoff", None)
        logical_id = recovery["logical_task_id"] if recovery else f"lt_{uuid.uuid4().hex[:12]}"
        job_id = job.job_id if job else call_id
        engine, cwd, session_key = turn["engine"], turn["cwd"], prefs.get("session_key")
        prior = recovery["checkpoint"] if recovery else None
        evidence = EvidenceCollector(
            logical_id, state_dir=self.telemetry.path.parent, cwd=cwd, sandbox=turn["sandbox"],
            original_prompt=prior["original_prompt"] if prior else turn["prompt"],
            allowed_paths=allowed_paths, forbidden_paths=forbidden_paths,
            baseline_status_map=prior["baseline_status_map"] if prior else getattr(baseline, "status_map", baseline),
        )
        spec = self._extract_job_resume_spec(job) or sanitize_resume_spec({"tool": tool, "args": {
            **turn, "execution_engine": engine, "allowed_paths": allowed_paths,
            "forbidden_paths": forbidden_paths, "execution_track": execution_track,
        }})
        if spec:
            for field in ("prompt", "user_request"):
                if field in spec["args"]:
                    spec["args"][field] = redact_sensitive_text(spec["args"][field])[:12000]
        account = eff_account_id
        if rotation_error:
            account = rotation_error.quota_disposition.get("active_account_id", account)
        token = None
        if recovery:
            task = recovery
            attempt_id = None
        else:
            task = store.upsert_continuity_task(
                logical_id, job_id=job_id, session_key=session_key, tool=tool, engine=engine,
                current_account_id=account, resume_spec=spec, max_attempts=3,
            )
            attempt_id = store.record_continuity_attempt(
                logical_id, account_id=account, thread_id=turn["thread_id"],
            )["attempt_id"]
        info = {"logical_task_id": logical_id, "max_attempts": task["max_attempts"], **(handoff or {})}

        def publish(state, **fields):
            nonlocal info
            info = self.telemetry.compact_continuity({
                **info, **fields, "attempt": task["attempt_count"], "state": state, "tried_accounts": task["tried_accounts"],
            })
            if state == "resuming" and job and job["account_id"] != account:
                self._retarget_job(job, account, info)
            else:
                self._job_progress(continuity=info)
            self.telemetry.update_call(call_id, account_id=account, continuity=info,
                                       **({"thread_id": None} if state == "resuming" else {}))

        def on_thread_ready(tid, session_file=None):
            attempt.update(thread_id=tid, session_file=session_file)
            self._job_progress(thread_id=tid)
            self.telemetry.update_call(call_id, thread_id=tid)
            if attempt_id:
                store.record_continuity_attempt(logical_id, account_id=account, attempt_id=attempt_id,
                                                attempt_no=task["attempt_count"], owner_token=token, thread_id=tid)

        def resume(cp, target):
            nonlocal account, task, token, attempt_id
            rec = self._reconcile_checkpoint(cp)
            source = cp["account_id"]
            fields = dict(from_account_id=source, to_account_id=target, handoff_mode="evidence_checkpoint",
                          handoff_summary=cp["handoff_summary"], external_conflicts=rec["external_conflicts"],
                          uncertain_commands=rec["uncertain_commands"])
            if rec["external_conflicts"] or rec["uncertain_commands"]:
                if not store.transition_continuity_task(logical_id, "needs_confirmation", expected_revision=task["revision"],
                                                        checkpoint={**cp, **rec, "to_account_id": target}):
                    raise _JobCancelled("Continuity claim no longer available.")
                publish("needs_confirmation", **fields)
                raise QuotaBlockedError(
                    "CONTINUITY_NEEDS_CONFIRMATION: Check workspace conflicts and unfinished commands before resuming.",
                    {"action_required": "needs_confirmation", "continuity": info, "logical_task_id": logical_id},
                )
            if job:
                self._check_job(job)
            if target != source:
                token = uuid.uuid4().hex
                claimed = store.claim_next_continuity_attempt(
                    logical_id, expected_revision=task["revision"], owner_token=token, next_account_id=target,
                )
            else:
                # Same-account reset recovery does not spend a cross-account attempt.
                claimed = store.transition_continuity_task(logical_id, "running", expected_revision=task["revision"])
            if not claimed:
                raise _JobCancelled("Continuity claim no longer available.")
            task, attempt_id = claimed, claimed.get("attempt_id")
            account = target
            turn["thread_id"] = None
            publish("resuming", **fields)
            turn["prompt"] = build_continuation_prompt(cp, rec, from_account=source, to_account=target)

        with self._state_lock:
            self._active_continuity_ids.add(logical_id)
        try:
            if prior:
                resume(prior, account)
            else:
                publish("running")
                if handoff:
                    source = handoff["from_account_id"]
                    self._merge_thread_evidence(evidence, engine, source, handoff["continued_from_thread_id"])
                    cp = evidence.build_checkpoint(account_id=source)
                    rec = self._reconcile_checkpoint(cp)
                    if rec["external_conflicts"] or rec["uncertain_commands"]:
                        if not store.transition_continuity_task(
                            logical_id, "needs_confirmation", expected_revision=task["revision"],
                            checkpoint={**cp, **rec, "from_account_id": source, "to_account_id": account,
                                        "handoff_mode": "cross_account_handoff"},
                        ):
                            raise _JobCancelled("Continuity claim no longer available.")
                        publish(
                            "needs_confirmation", from_account_id=source, to_account_id=account,
                            handoff_mode="cross_account_handoff",
                            external_conflicts=rec["external_conflicts"],
                            uncertain_commands=rec["uncertain_commands"],
                        )
                        raise QuotaBlockedError(
                            "CONTINUITY_NEEDS_CONFIRMATION: Check workspace conflicts and unfinished commands before resuming.",
                            {"action_required": "needs_confirmation", "continuity": info, "logical_task_id": logical_id},
                        )
                    turn["prompt"] = build_continuation_prompt(cp, rec, from_account=source, to_account=account)
            while True:
                if job:
                    self._check_job(job)
                attempt = {"evidence": evidence, "on_thread_ready": on_thread_ready, "thread_id": turn["thread_id"],
                           "routing_revision": self._job_context.routing_revision if job else self._routing_revision(),
                           "tried_accounts": task["tried_accounts"]}
                self._job_context.attempt = attempt
                turn["account_id"] = account if job or not self._allow_api_key() else None
                try:
                    if rotation_error is not None:
                        raise rotation_error
                    result = self._execute_turn(**turn)
                    if job:
                        self._check_job(job)
                except _JobCancelled:
                    raise
                except RuntimeError as exc:
                    if job:
                        self._check_job(job)
                    if isinstance(exc, QuotaBlockedError):
                        rotation_error = None
                        blocked = exc
                    elif _looks_like_quota_exhausted_error(exc):
                        blocked = self._handle_usage_limit_error(
                            exc, runtime=self._runtime_for(account), binding_mode=binding_mode,
                            admitted=job is not None, stage=turn["stage"], session_key=session_key,
                        )
                    else:
                        raise
                    tid = attempt["thread_id"]
                    self._merge_thread_evidence(evidence, engine, account, tid, attempt.get("session_file"))
                    cp = evidence.build_checkpoint(
                        attempt=task["attempt_count"], attempt_id=attempt_id, job_id=job_id, session_key=session_key,
                        tool=tool, engine=engine, account_id=account, thread_id=tid, failed_or_aborted_reason=str(blocked),
                    )
                    if baseline and turn["sandbox"] == "workspace-write":
                        delta = compute_git_delta(cwd, baseline, allowed_paths=allowed_paths, forbidden_paths=forbidden_paths,
                                                  exact_allowed_files=execution_track == "direct")
                        seen_paths = {
                            normalize_rel_path(item["path"])
                            for item in cp["files_modified"]
                            if isinstance(item, dict) and item.get("path")
                        }
                        for f in delta["changed_files"]:
                            norm = normalize_rel_path(f["path"])
                            if norm not in seen_paths:
                                cp["files_modified"].append({"path": f["path"], "kind": f["status"]})
                                seen_paths.add(norm)
                    if prior:
                        for key in ("files_read", "searches_run", "commands_run", "files_modified", "assistant_findings"):
                            cp[key] = prior[key] + cp[key]
                        cp["overflow_ledger_path"] = cp["overflow_ledger_path"] or prior.get("overflow_ledger_path")
                    cp["handoff_summary"] = (f"{len(cp['files_modified'])} files modified, {len(cp['files_read'])} read, "
                                             f"{len(cp['searches_run'])} searches, {len(cp['commands_run'])} commands")
                    if attempt_id:
                        store.finish_continuity_attempt(attempt_id, status="failed", owner_token=token,
                                                        thread_id=tid, error=cp["failed_or_aborted_reason"])
                    saved = store.save_continuity_checkpoint(logical_id, cp, expected_revision=task["revision"],
                                                             owner_token=token, last_error=cp["failed_or_aborted_reason"])
                    if not saved:
                        raise _JobCancelled("Continuity checkpoint no longer owned.")
                    task, token = saved, None
                    target = self._continuity_target(self.get_prefs(session_key=session_key), task)
                    if target:
                        resume(cp, target)
                        continue
                    disp = blocked.quota_disposition
                    action = disp["action_required"]
                    state = {"ask_user_choice": "pending", "wait_for_reset": "waiting_reset"}.get(action, "failed")
                    if task["attempt_count"] >= task["max_attempts"]:
                        state = "failed"
                    if not store.transition_continuity_task(logical_id, state, expected_revision=task["revision"]):
                        raise _JobCancelled("Continuity task cancelled.")
                    publish(state, handoff_summary=cp["handoff_summary"])
                    disp.update(continuity=info, logical_task_id=logical_id)
                    if state in ("pending", "waiting_reset"):
                        self._persist_codex_decision(disp, session_key=session_key, stage=turn["stage"],
                                                     resume_spec=spec, account_id=account, binding_mode=binding_mode, engine=engine)
                    raise blocked
                finally:
                    del self._job_context.attempt
                if attempt_id:
                    store.finish_continuity_attempt(attempt_id, status="completed", owner_token=token,
                                                    thread_id=result.get("thread_id"))
                if not store.transition_continuity_task(logical_id, "completed", expected_revision=task["revision"], owner_token=token):
                    raise _JobCancelled("Continuity task cancelled.")
                publish("completed")
                if handoff or prior or task["attempt_count"] > 1:
                    result["continuity"] = info
                return result
        except _JobCancelled:
            # Losing a revision race is not authorization to cancel the winning worker.
            if (job and job["cancel_requested"]) or store.get_continuity_task(logical_id)["revision"] == task["revision"]:
                store.cancel_continuity_task(logical_id)
            publish("cancelled")
            raise
        except QuotaBlockedError:
            raise
        except Exception as exc:
            error = redact_sensitive_text(str(exc))
            if attempt_id:
                store.finish_continuity_attempt(attempt_id, status="failed", error=error, owner_token=token)
            store.transition_continuity_task(logical_id, "failed", owner_token=token, expected_revision=task["revision"], last_error=error)
            publish("failed")
            raise
        finally:
            with self._state_lock:
                self._active_continuity_ids.discard(logical_id)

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
        mode: str | None = None,
        user_request: str | None = None,
        context_paths: list[str] | None = None,
        constraints: list[str] | None = None,
        context_pack: dict[str, Any] | None = None,
        profile_id: str | None = None,
        dispute_points: list[dict[str, Any]] | None = None,
        consensus_summary: str | None = None,
        _execution_engine: str | None = None,
        _account_id: str | None = None,
    ) -> dict[str, Any]:
        effective_mode = (mode or ("blind_plan" if blind_plan else "normal")).strip().lower()
        if effective_mode not in {"normal", "blind_plan", "cross_exam"}:
            raise ValueError("Parameter 'mode' must be one of 'normal', 'blind_plan', 'cross_exam'.")
        if blind_plan and effective_mode == "cross_exam":
            raise ValueError("Cannot combine blind_plan=True with mode='cross_exam'.")
        is_blind = effective_mode == "blind_plan" or blind_plan
        is_cross_exam = effective_mode == "cross_exam"
        profile = self.profile_store.get_profile(profile_id, cwd=cwd) if profile_id else None
        dispute_count = 0

        effective_prompt = prompt
        if is_blind:
            if cwd is None and context_paths:
                cwd = os.getcwd()
            prompt, source = validate_and_build_blind_plan_prompt(
                prompt=prompt, thread_id=thread_id, user_request=user_request, context_paths=context_paths,
                constraints=constraints, context_pack=context_pack, profile=profile,
                session_key=session_key, cwd=cwd,
            )
            effective_prompt = prompt
            thread_id = None
        elif is_cross_exam:
            if cwd is None and context_paths:
                cwd = os.getcwd()
            prompt, dispute_count = validate_and_build_cross_exam_prompt(
                dispute_points=dispute_points,
                consensus_summary=consensus_summary,
                context_pack=context_pack,
                context_paths=context_paths,
                profile=profile,
                cwd=cwd,
            )
            effective_prompt = prompt
        else:
            if not isinstance(prompt, str) or not prompt.strip():
                raise ValueError("Parameter 'prompt' must be a non-empty string.")
            validated_pack = validate_context_pack(context_pack, blind_mode=False)
            if validated_pack is not None:
                prompt = prompt.rstrip() + format_context_pack_block(validated_pack)
            effective_prompt = prompt
            if profile and profile.get("id") == "research_writing":
                wf = profile.get("two_stage_workflow") or {}
                audit_focus = ((wf.get("design") or {}).get("audit_task_zh") or "").strip()
                gate_dir = (wf.get("review_gate_directive") or "").strip()
                audit_parts = [p for p in (f"聚焦：{audit_focus}" if audit_focus else "", gate_dir) if p]
                if audit_parts:
                    effective_prompt = (
                        f"{effective_prompt.rstrip()}\n\n[Research Audit Focus]\n"
                        + "；".join(audit_parts)
                    )

        prefs = self.get_prefs(session_key=session_key)
        stage_binding = self._stage_binding(
            prefs, "plan", engine=_execution_engine, model=model, effort=reasoning_effort, sandbox="read-only",
            profile_id=profile_id, cwd=cwd, allow_high_cost_model=allow_high_cost_model,
        )
        engine = stage_binding.engine_id
        prefs = {**prefs, "execution_engine": engine}
        guarded_model, reasoning_effort = stage_binding.model, stage_binding.reasoning_effort
        pool = stage_binding.account_policy == "codex_pool"
        rotation_error = None
        if pool:
            rotation_error = self._ensure_task_enabled(prefs, session_key, stage="plan", account_id=_account_id)
        elif prefs["codex_enabled"] is False:
            raise RuntimeError("CODEX_DISABLED: Codex is disabled for this session/global configuration.")
        self._validate_engine_thread_id(engine, thread_id)
        eff_account_id, eff_binding_mode, defaults = self._execution_account(stage_binding, prefs, session_key, _account_id)
        handoff = self._thread_handoff(prefs, engine, thread_id, eff_account_id, eff_binding_mode)
        if handoff:
            old_cwd = self._resolve_handoff_thread_cwd(engine, handoff["from_account_id"], thread_id)
            if old_cwd:
                if cwd is not None and _resolve_project_directory(cwd) != _resolve_project_directory(old_cwd):
                    raise ValueError(f"cwd conflicts with thread '{thread_id}' working directory: {old_cwd}")
                cwd = old_cwd
            thread_id = None
        if thread_id:
            self._hold_job_thread(thread_id)
            self._admit_job(prefs, account_id=_account_id, engine=engine)
            tracked = self._execution_thread(stage_binding, thread_id, session_key, _account_id)
            self._check_read_only_thread(thread_id, tracked)
            thread_cwd = tracked.get("cwd")
            if not thread_cwd:
                raise RuntimeError(f"Thread '{thread_id}' did not report a working directory.")
            if cwd is not None and _resolve_project_directory(cwd) != _resolve_project_directory(thread_cwd):
                raise ValueError(f"cwd conflicts with thread '{thread_id}' working directory: {thread_cwd}")
            cwd = thread_cwd

        effective_timeout = _resolve_timeout(timeout_sec, 600.0)
        target_cwd = cwd or self._get_ask_cwd()
        call_id = self.telemetry.start_call(
            tool="codex_ask",
            job_id=(self._current_job() or {}).get("job_id"),
            session_key=prefs["session_key"],
            model=guarded_model,
            reasoning_effort=reasoning_effort or defaults.get("default_reasoning_effort"),
            sandbox="read-only",
            cwd=target_cwd,
            prompt=prompt,
            thread_id=thread_id,
            profile_id=profile["id"] if profile else profile_id,
            autonomy_level=prefs.get("default_autonomy"),
            engine=engine,
            account_id=eff_account_id,
            binding_mode=eff_binding_mode,
        )
        t0 = time.monotonic()

        def _on_progress(tid: str, _turn_id: str | None, m: str | None, e: str | None, _st: str, note: str | None) -> None:
            self._job_progress(thread_id=tid, turn_id=_turn_id, model=m, reasoning_effort=e, progress_note=note)
            self.telemetry.update_call(call_id, thread_id=tid, model=m, reasoning_effort=e, progress_note=note)

        try:
            with self._thread_turn_lock(thread_id):
                self._admit_job(
                    prefs, account_id=_account_id, cwd=target_cwd, sandbox="read-only", model=guarded_model,
                    reasoning_effort=reasoning_effort or defaults.get("default_reasoning_effort"),
                    engine=engine,
                )
                res = self._execute_with_continuity(
                    call_id=call_id, prefs=prefs, tool="codex_ask", eff_account_id=eff_account_id,
                    binding_mode=eff_binding_mode, handoff=handoff, rotation_error=rotation_error,
                    prompt=effective_prompt,
                    cwd=target_cwd,
                    sandbox="read-only",
                    model=guarded_model,
                    reasoning_effort=reasoning_effort,
                    thread_id=thread_id,
                    timeout_sec=effective_timeout,
                    progress_cb=_on_progress,
                    progress_snapshot_cb=lambda snap: self._job_step(call_id, snap),
                    before_turn=lambda: self._check_job_enabled(session_key),
                    session_key=session_key, stage="plan",
                    engine=engine, stage_binding=stage_binding,
                    account_id=_account_id,
                )
            if is_blind:
                res["blind_plan"] = {
                    "enforced": True, "source": source, "fresh_thread": True,
                    "context_paths_count": len(context_paths or []),
                    "has_context_pack": context_pack is not None,
                }
            elif is_cross_exam:
                parsed_ce = parse_cross_exam_response(res.get("text", ""))
                res["cross_exam"] = {
                    **parsed_ce,
                    "dispute_count": dispute_count,
                }
            quota_warning = self._build_quota_warning(
                session_key=session_key, account_id=res.get("account_id") or eff_account_id,
            ) if pool else None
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
                profile_id=profile["id"] if profile else profile_id,
                engine=res.get("engine") or engine,
                account_id=res.get("account_id") or eff_account_id,
                binding_mode=res.get("binding_mode") or eff_binding_mode,
            )
            return res
        except Exception as exc:
            self._finish_failed_or_quota_call(
                call_id,
                exc=exc,
                duration_ms=int((time.monotonic() - t0) * 1000),
                prefs=prefs,
                cwd=target_cwd,
                thread_id=thread_id,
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
        context_pack: dict[str, Any] | None = None,
        profile_id: str | None = None,
        wave_id: str | None = None,
        progress_cb: Any = None,
        milestone_cb: Any = None,
        progress_snapshot_cb: Any = None,
        _telemetry_tool: str = "codex_run_task",
        _job_id: str | None = None,
        _rotation_error: QuotaBlockedError | None = None,
        _execution_engine: str | None = None,
        _account_id: str | None = None,
    ) -> dict[str, Any]:
        prefs = self.get_prefs(session_key=session_key)
        stage_binding = self._stage_binding(
            prefs, "execute", engine=_execution_engine, model=model, effort=reasoning_effort, sandbox=sandbox,
            profile_id=profile_id, cwd=cwd, allow_high_cost_model=allow_high_cost_model,
        )
        engine = stage_binding.engine_id
        prefs = {**prefs, "execution_engine": engine}
        guarded_model, reasoning_effort = stage_binding.model, stage_binding.reasoning_effort
        pool = stage_binding.account_policy == "codex_pool"
        if (job := self._current_job()) is not None and job["claimed"]:
            self._check_job_enabled(session_key)
        elif pool:
            _rotation_error = _rotation_error or self._ensure_task_enabled(prefs, session_key, stage="execute", account_id=_account_id)
        elif prefs["codex_enabled"] is False:
            raise RuntimeError("CODEX_DISABLED: Codex is disabled for this session/global configuration.")
        self._validate_engine_thread_id(engine, thread_id)
        if sandbox not in {"read-only", "workspace-write"}:
            raise ValueError("sandbox must be 'read-only' or 'workspace-write'.")
        if execution_track is not None and execution_track not in EXECUTION_TRACKS:
            raise ValueError(f"Invalid execution_track: {execution_track!r}")
        if execution_track == "direct" and allowed_paths:
            validate_direct_scope(cwd, allowed_paths)
        if task_tier not in {"simple", "medium", "complex"}:
            raise ValueError("task_tier must be 'simple', 'medium', or 'complex'.")
        validated_pack = validate_context_pack(context_pack, blind_mode=False)
        eff_account_id, eff_binding_mode, defaults = self._execution_account(stage_binding, prefs, session_key, _account_id)
        handoff = self._thread_handoff(prefs, engine, thread_id, eff_account_id, eff_binding_mode)
        if handoff:
            old_cwd = self._resolve_handoff_thread_cwd(engine, handoff["from_account_id"], thread_id)
            if old_cwd:
                self._check_thread_workspace(thread_id, old_cwd, cwd)
            thread_id = None
        if thread_id:
            self._hold_job_thread(thread_id)
            self._admit_job(prefs, account_id=_account_id, engine=engine)
            tracked = self._execution_thread(stage_binding, thread_id, session_key, _account_id)
            self._check_thread_workspace(thread_id, tracked.get("cwd"), cwd)
        effective_timeout = _resolve_timeout(timeout_sec, 900.0)
        prompt_with_pack = prompt.rstrip() + format_context_pack_block(validated_pack) if validated_pack else prompt
        if sandbox == "workspace-write":
            prof_obj = self.profile_store.get_profile(profile_id, cwd=cwd) if profile_id else None
            anti_bloat = ((prof_obj or {}).get("two_stage_workflow") or {}).get("anti_bloat_directive") or DEFAULT_ANTI_BLOAT_DIRECTIVE
            prompt_with_pack = f"{prompt_with_pack.rstrip()}\n\n[Execution Discipline]\n{anti_bloat}"
        effective_prompt = self._augment_scoped_prompt(prompt_with_pack, allowed_paths, forbidden_paths)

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
            profile_id=profile_id,
            wave_id=wave_id,
            autonomy_level=prefs.get("default_autonomy"),
            engine=engine,
            account_id=eff_account_id,
            binding_mode=eff_binding_mode,
        )
        t0 = time.monotonic()

        def _combined_progress(tid: str, turn_id: str | None, m: str | None, e: str | None, st: str, note: str | None) -> None:
            self._job_progress(thread_id=tid, turn_id=turn_id, model=m, reasoning_effort=e, progress_note=note)
            self.telemetry.update_call(call_id, thread_id=tid, model=m, reasoning_effort=e, progress_note=note)
            if progress_cb:
                progress_cb(tid, turn_id, m, e, st, note)

        def _combined_snapshot(snap: dict[str, Any]) -> None:
            self._job_step(call_id, snap)
            if progress_snapshot_cb:
                progress_snapshot_cb(snap)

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
                        prefs, account_id=_account_id, cwd=cwd, sandbox=sandbox, model=guarded_model,
                        reasoning_effort=reasoning_effort or defaults.get("default_reasoning_effort"),
                        engine=engine,
                    )
                    result = self._execute_with_continuity(
                        call_id=call_id, prefs=prefs, tool=_telemetry_tool, eff_account_id=eff_account_id,
                        binding_mode=eff_binding_mode, handoff=handoff, baseline=before_map or {}, rotation_error=_rotation_error,
                        allowed_paths=allowed_paths, forbidden_paths=forbidden_paths, execution_track=execution_track,
                        prompt=effective_prompt,
                        cwd=cwd,
                        sandbox=sandbox,
                        model=guarded_model,
                        reasoning_effort=reasoning_effort,
                        thread_id=thread_id,
                        timeout_sec=effective_timeout,
                        progress_cb=_combined_progress,
                        milestone_cb=milestone_cb,
                        progress_snapshot_cb=_combined_snapshot,
                        before_turn=lambda: self._check_job_enabled(session_key),
                        session_key=session_key, stage="execute",
                        engine=engine, stage_binding=stage_binding,
                        account_id=_account_id,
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
            quota_warning = self._build_quota_warning(
                session_key=session_key, account_id=result.get("account_id") or eff_account_id,
            ) if pool else None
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
                engine=result.get("engine") or engine,
                account_id=result.get("account_id") or eff_account_id,
                binding_mode=result.get("binding_mode") or eff_binding_mode,
            )
            return result
        except Exception as exc:
            failed_audit: dict[str, Any] = {}
            if execution_track is not None and delta:
                try:
                    failed_audit = audit_track_compliance(execution_track, delta)
                except Exception:
                    pass  # Preserve the original task error if auditing also fails.
            self._finish_failed_or_quota_call(
                call_id,
                exc=exc,
                duration_ms=int((time.monotonic() - t0) * 1000),
                prefs=prefs,
                cwd=cwd,
                thread_id=thread_id,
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
        context_pack: dict[str, Any] | None = None,
        profile_id: str | None = None,
        wave_id: str | None = None,
        _resume_claim: dict[str, Any] | None = None,
        _stage_binding: ResolvedStageBinding | None = None,
        _execution_engine: str | None = None,
        _account_id: str | None = None,
    ) -> dict[str, Any]:
        prefs = self.get_prefs(session_key=session_key)
        stage_binding = _stage_binding or self._stage_binding(
            prefs, "execute", engine=_execution_engine, model=model, effort=reasoning_effort, sandbox=sandbox,
            profile_id=profile_id, cwd=cwd, allow_high_cost_model=allow_high_cost_model,
        )
        engine = stage_binding.engine_id
        prefs = {**prefs, "execution_engine": engine}
        self._validate_engine_thread_id(engine, thread_id)
        policy = stage_binding.account_policy
        pool = policy == "codex_pool"
        if prefs["stage_bindings"].get("execute") or _stage_binding is not None:
            model, reasoning_effort = stage_binding.model, stage_binding.reasoning_effort
        start_resume_spec = {
            "tool": "codex_start_task",
            "args": {
                "prompt": prompt, "cwd": cwd, "sandbox": sandbox, "thread_id": thread_id,
                "allowed_paths": allowed_paths, "forbidden_paths": forbidden_paths,
                "model": model, "reasoning_effort": reasoning_effort, "execution_engine": engine,
                "allow_high_cost_model": allow_high_cost_model, "timeout_sec": timeout_sec,
                "session_key": session_key, "execution_track": execution_track,
                "profile_id": profile_id, "wave_id": wave_id,
            },
        }
        waiting_for_rotation = False
        rotation_error = None
        if pool:
            try:
                rotation_error = self._ensure_task_enabled(
                    prefs, session_key, stage="execute", resume_spec=start_resume_spec, account_id=_account_id,
                )
            except QuotaBlockedError as exc:
                if exc.quota_disposition.get("action_required") != "wait_rotation":
                    raise
                waiting_for_rotation = True
        elif prefs["codex_enabled"] is False:
            raise RuntimeError("CODEX_DISABLED: Codex is disabled for this session/global configuration.")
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
        eff_account_id, eff_binding_mode, defaults = self._execution_account(stage_binding, prefs, session_key, _account_id)
        frozen_task_account = _account_id or (eff_account_id if eff_binding_mode == "pinned" and eff_account_id else None)
        handoff = self._thread_handoff(prefs, engine, thread_id, eff_account_id, eff_binding_mode)
        if engine != "codex":
            tracked = self._execution_thread(stage_binding, thread_id, session_key, frozen_task_account) if thread_id else None
            thread_cwd = tracked.get("cwd") if tracked is not None else None
        else:
            tracked = None
            if thread_id:
                target_rt = self._runtime_for(eff_account_id) if eff_account_id else self._global_runtime()
                with target_rt.state_lock:
                    tracked = target_rt.threads.get(thread_id)
            thread_cwd = tracked.get("cwd") if tracked is not None else None
        if handoff:
            old_cwd = self._resolve_handoff_thread_cwd(engine, handoff["from_account_id"], thread_id)
            if old_cwd:
                self._check_thread_workspace(thread_id, old_cwd, cwd)
        elif thread_id and tracked is not None:
            self._check_thread_workspace(thread_id, thread_cwd, cwd)
        if sandbox == "workspace-write":
            root, norm_allowed = self._workspace_write_scope(cwd, allowed_paths)
            with self._state_lock:
                self._check_write_scope_locked(root, norm_allowed)
        effective_timeout = _resolve_timeout(timeout_sec, 1800.0)

        expected_model = stage_binding.model
        expected_effort = stage_binding.reasoning_effort or defaults.get("default_reasoning_effort")
        with self._lifecycle_lock:
            self._check_agy_restart_window_locked()
            job = self.job_manager.create_job(
                "codex_start_task", for_worker=True,
                cwd=cwd, sandbox=sandbox, model=expected_model, reasoning_effort=expected_effort,
                engine=engine, account_policy=policy, thread_id=None if handoff else thread_id, prompt=prompt, allowed_paths=allowed_paths,
                forbidden_paths=forbidden_paths, session_key=prefs["session_key"],
                account_id=eff_account_id, binding_mode=eff_binding_mode,
                resume_spec=start_resume_spec,
            )
            job.stage_binding = stage_binding

        def validate_saved_thread() -> None:
            self._hold_job_thread(thread_id)
            self._admit_job(prefs, account_id=frozen_task_account, engine=engine)
            self._check_job_enabled(session_key)
            tracked_meta = self._execution_thread(stage_binding, thread_id, session_key, frozen_task_account)
            self._check_thread_workspace(thread_id, tracked_meta.get("cwd"), cwd)

        def runner() -> dict[str, Any]:
            return self.run_task(
                prompt=prompt,
                cwd=cwd,
                sandbox=sandbox,
                thread_id=thread_id,
                allowed_paths=allowed_paths,
                forbidden_paths=forbidden_paths,
                timeout_sec=effective_timeout,
                session_key=session_key,
                execution_track=execution_track,
                context_pack=context_pack,
                profile_id=profile_id,
                wave_id=wave_id,
                _telemetry_tool="codex_start_task",
                _job_id=job.job_id,
                _rotation_error=rotation_error,
                _account_id=frozen_task_account,
            )

        preflight = validate_saved_thread if thread_id and tracked is None and not handoff and not waiting_for_rotation else None
        if _resume_claim is not None:
            return self._start_resumed_worker(_resume_claim, job, runner, preflight=preflight) or {}
        self._start_job_worker(job, runner, preflight=preflight)
        response: dict[str, Any] = {
            "job_id": job.job_id,
            "status": "running",
            "engine": engine,
            "engine_revision": stage_binding.engine_revision,
            "account_policy": policy,
            "account_id": eff_account_id,
            "binding_mode": eff_binding_mode,
            "model": expected_model,
            "reasoning_effort": expected_effort,
            "sandbox": sandbox,
            "thread_id": None if handoff else thread_id,
            "cwd": cwd,
            "allowed_paths": list(allowed_paths or []),
            "forbidden_paths": list(forbidden_paths or []),
            **initial_progress(),
            "progress_note": "starting",
        }
        quota_warning = self._build_quota_warning(session_key=session_key, account_id=eff_account_id) if pool else None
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
        review_mode: str = "code_diff",
        profile_id: str | None = None,
        reviewer_role: str | None = None,
        evidence: dict[str, Any] | None = None,
        artifact_paths: list[str] | None = None,
        artifact_text: str | None = None,
        producer_model: str | None = None,
        _execution_engine: str | None = None,
        _account_id: str | None = None,
    ) -> dict[str, Any]:
        """Run an isolated read-only evidence-backed review (code_diff or non-git artifact_rubric)."""
        prefs = self.get_prefs(session_key=session_key)
        stage_binding = self._stage_binding(
            prefs, "review", engine=_execution_engine, model=model, effort=reasoning_effort, sandbox="read-only",
            profile_id=profile_id, cwd=cwd, allow_high_cost_model=allow_high_cost_model,
        )
        engine = stage_binding.engine_id
        prefs = {**prefs, "execution_engine": engine}
        guarded_model, reasoning_effort = stage_binding.model, stage_binding.reasoning_effort
        pool = stage_binding.account_policy == "codex_pool"
        if pool:
            self._ensure_codex_enabled(prefs, session_key, stage="review", account_id=_account_id)
        elif prefs["codex_enabled"] is False:
            raise RuntimeError("CODEX_DISABLED: Codex is disabled for this session/global configuration.")
        if not os.path.isdir(cwd):
            raise ValueError(f"Working directory does not exist: {cwd}")
        if review_round < 1 or review_round > 2:
            raise ValueError("review_round must be 1 or 2 (max 2 review rounds; escalate to user/Planner if still failing).")
        if review_mode not in ("code_diff", "artifact_rubric"):
            raise ValueError("review_mode must be 'code_diff' or 'artifact_rubric'.")
        if reviewer_role is not None and reviewer_role not in REVIEWER_ROLES:
            raise ValueError(f"reviewer_role must be one of {', '.join(REVIEWER_ROLES)}.")
        if evidence is not None and not isinstance(evidence, dict):
            raise ValueError("evidence must be a JSON object.")

        pref_pid = str(prefs.get("default_profile") or "").strip()
        resolved_profile_id = (profile_id or "").strip() or (pref_pid if pref_pid not in ("", "auto") else "")
        profile = self.profile_store.get_profile(resolved_profile_id, cwd=cwd) if resolved_profile_id else None
        effective_profile_id = profile["id"] if profile else (resolved_profile_id or "software_engineering")
        ver_cfg = (profile or {}).get("verification") or {}
        effective_role = reviewer_role or ver_cfg.get("reviewer_role") or "skeptic"
        rubric_items = list(ver_cfg.get("blocker_rubric") or [])

        effective_timeout = _resolve_timeout(timeout_sec, 600.0)

        evidence_block = (
            json.dumps(evidence, ensure_ascii=False, indent=2)[:8000]
            if isinstance(evidence, dict) and evidence
            else "(none provided — call out missing verification evidence if critical)"
        )
        rubric_block = (
            "\n".join(f"- {item}" for item in rubric_items)
            if rubric_items
            else "- 会导致算错钱、丢数据、越权、破坏约定接口、发错消息、功能明显未满足验收标准或引发发布事故"
        )
        role_desc = {
            "skeptic": "独立只读终审专家（持怀疑态度，用事实和触发条件说话）",
            "security_redteam": "红队安全审计专家（优先寻找越权、注入、路径逃逸、fail-open 与敏感泄露）",
            "peer_reviewer": "顶会/专业领域审稿人（Reviewer #2，严格核验逻辑闭环、声明与证据一致性、引用与实验设计）",
            "verifier_test_author": "对抗测试与验证专家（核验根因消除、边界反例、并发竞态与可复现回归证据）",
            "architecture_critic": "系统架构评审专家（核验模块边界、接口契约演进、耦合风险与不可逆决策）",
        }.get(effective_role, "独立只读终审专家")

        if review_mode == "artifact_rubric":
            art_ctx = collect_artifact_context(
                cwd, artifact_paths=artifact_paths or paths, artifact_text=artifact_text,
            )
            artifact_sections = [
                f"### Artifact: {item['path']}\n```\n{item['preview']}\n```"
                for item in art_ctx["artifacts"]
            ]
            if art_ctx["inline_text"]:
                artifact_sections.append(f"### Inline Artifact\n```\n{art_ctx['inline_text']}\n```")
            subject_block = "\n\n".join(artifact_sections) if artifact_sections else "(no artifact content supplied)"
            context = {
                "is_git_repo": False,
                "status_lines": [item["path"] for item in art_ctx["artifacts"]],
                "untracked_files": [],
                "truncated": art_ctx["truncated"],
                "diff_budget_meta": None,
            }
            subject_section = f"## 审查产物（artifact_rubric）\n{subject_block}\n"
        else:
            context = collect_review_context(cwd, base_ref=base_ref, paths=paths)
            status_block = "\n".join(context["status_lines"]) or "(working tree clean or non-git directory)"
            untracked_sections: list[str] = []
            for item in context["untracked_files"]:
                untracked_sections.append(f"### Untracked: {item['path']}\n```\n{item['preview']}\n```")
            untracked_block = "\n\n".join(untracked_sections) if untracked_sections else "(none)"
            subject_section = (
                f"## 审查范围（paths）\n{', '.join(paths) if paths else '全量工作区改动'}\n\n"
                f"## Git Status\n{status_block}\n\n"
                f"## Git Diff Stat\n{context['diff_stat'] or '(empty)'}\n\n"
                f"## Git Diff\n```diff\n{context['diff_text'] or '(empty)'}\n```\n\n"
                f"## 未跟踪新文件预览\n{untracked_block}\n"
            )

        review_gate_directive = (
            ((profile or {}).get("two_stage_workflow") or {}).get("review_gate_directive")
            or DEFAULT_REVIEW_GATE_DIRECTIVE
        )
        review_prompt = (
            f"你是{role_desc}（只看不改，严禁修改任何文件；领域画像：`{effective_profile_id}`，角色：`{effective_role}`）。\n"
            f"当前为第 {review_round}/2 轮终审。请对照下方验收标准、领域阻断标准与执行实证，逐条审查提交产物，"
            "必要时可在只读模式下检查相关源码或文件以确认事实。\n"
            f"【终审放行纪律】{review_gate_directive}\n\n"
            "问题严格分为两级：\n"
            "1. blockers（【挡上线】）：满足下方领域阻断标准或明显未满足验收标准，必须讲清触发条件与具体位置。\n"
            "2. suggestions（【建议】）：代码风格、可维护性或锦上添花的优化项，不挡上线。\n\n"
            "请务必输出一个合法 JSON 代码块（```json ... ```），结构严格如下：\n"
            "{\n"
            '  "verdict": "pass" | "fail",\n'
            '  "summary": "一句话中文结论",\n'
            '  "blockers": [{"title": "...", "file": "...", "trigger": "...", "detail": "..."}],\n'
            '  "suggestions": [{"title": "...", "file": "...", "detail": "..."}],\n'
            '  "blocker_categories": ["contract_break" | "logic_bug" | "edge_case" | "security" | "missing_evidence" | "claim_mismatch"],\n'
            '  "missing_evidence": ["缺失的关键实证项（如有）"]\n'
            "}\n"
            "规则：只要 blockers 非空，verdict 必须为 \"fail\"；若无 blockers，verdict 必须为 \"pass\"。\n\n"
            f"## 验收标准\n{acceptance_criteria.strip()}\n\n"
            f"## 领域阻断标准（Blocker Rubric）\n{rubric_block}\n\n"
            f"## 执行与实证证据（Evidence Packet）\n```json\n{evidence_block}\n```\n\n"
            f"{subject_section}"
        )

        cross_model_verified = bool(
            isinstance(producer_model, str) and producer_model.strip() and producer_model.strip().lower() != "codex"
        )
        eff_account_id, eff_binding_mode, defaults = self._execution_account(stage_binding, prefs, session_key, _account_id)
        call_id = self.telemetry.start_call(
            tool="codex_review",
            job_id=(self._current_job() or {}).get("job_id"),
            session_key=prefs["session_key"],
            model=guarded_model,
            reasoning_effort=reasoning_effort or defaults.get("default_reasoning_effort"),
            sandbox="read-only",
            cwd=cwd,
            prompt=f"[Review round {review_round}/2 | {effective_profile_id} | {review_mode}] {acceptance_criteria}",
            thread_id=None,
            profile_id=effective_profile_id,
            autonomy_level=prefs.get("default_autonomy"),
            review_round=review_round,
            engine=engine,
            account_id=eff_account_id,
            binding_mode=eff_binding_mode,
        )
        t0 = time.monotonic()

        def _on_progress(tid: str, _turn_id: str | None, m: str | None, e: str | None, _st: str, note: str | None) -> None:
            self._job_progress(thread_id=tid, turn_id=_turn_id, model=m, reasoning_effort=e, progress_note=note)
            self.telemetry.update_call(call_id, thread_id=tid, model=m, reasoning_effort=e, progress_note=note)

        try:
            self._admit_job(
                prefs, account_id=_account_id, cwd=cwd, sandbox="read-only", model=guarded_model,
                reasoning_effort=reasoning_effort or defaults.get("default_reasoning_effort"),
                engine=engine,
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
                progress_snapshot_cb=lambda snap: self._job_step(call_id, snap),
                before_turn=lambda: self._check_job_enabled(session_key),
                session_key=session_key, stage="review",
                engine=engine, stage_binding=stage_binding,
                account_id=_account_id,
            )
            parsed = self._parse_review_response(res.get("text", ""))
            prod_norm = producer_model.strip().lower() if isinstance(producer_model, str) else ""
            reviewer_engine = (res.get("engine") or engine or "codex").strip().lower()
            reviewer_model = str(res.get("model") or "").strip().lower()
            if not prod_norm:
                cross_model_verified = False
            elif reviewer_engine in ("codex", "pi"):
                cross_model_verified = prod_norm not in ("codex", "pi", reviewer_model)
            elif not reviewer_model:
                cross_model_verified = False
            else:
                cross_model_verified = prod_norm != reviewer_model and prod_norm != reviewer_engine
            res.update(
                {
                    "verdict": parsed["verdict"],
                    "blockers": parsed["blockers"],
                    "suggestions": parsed["suggestions"],
                    "blocker_categories": parsed.get("blocker_categories", []),
                    "missing_evidence": parsed.get("missing_evidence", []),
                    "review_summary": parsed["summary"],
                    "structured_review": parsed["structured"],
                    "review_round": review_round,
                    "max_rounds": 2,
                    "review_mode": review_mode,
                    "profile_id": effective_profile_id,
                    "reviewer_role": effective_role,
                    "has_evidence": bool(evidence),
                    "cross_model_verified": cross_model_verified,
                    "is_git_repo": context["is_git_repo"],
                    "reviewed_status_count": len(context["status_lines"]),
                    "untracked_files_count": len(context["untracked_files"]),
                    "context_truncated": context["truncated"],
                }
            )
            if context.get("diff_budget_meta") is not None:
                res["diff_budget_meta"] = context["diff_budget_meta"]
            quota_warning = self._build_quota_warning(
                session_key=session_key, account_id=res.get("account_id") or eff_account_id,
            ) if pool else None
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
                profile_id=effective_profile_id,
                review_verdict=parsed["verdict"],
                blocker_count=len(parsed["blockers"]),
                blocker_categories=parsed.get("blocker_categories", []),
                review_round=review_round,
                cross_model_verified=cross_model_verified,
                engine=res.get("engine") or engine,
                account_id=res.get("account_id") or eff_account_id,
                binding_mode=res.get("binding_mode") or eff_binding_mode,
            )
            return res
        except Exception as exc:
            self._finish_failed_or_quota_call(
                call_id,
                exc=exc,
                duration_ms=int((time.monotonic() - t0) * 1000),
                prefs=prefs,
                cwd=cwd,
                thread_id=None,
            )
            raise

    def generate_image(
        self,
        *,
        prompt: str,
        cwd: str,
        output_dir: str = "images",
        variants: int = DEFAULT_IMAGE_VARIANTS,
        purpose: str = "illustration",
        model: str | None = None,
        reasoning_effort: str | None = None,
        allow_high_cost_model: bool = False,
        timeout_sec: float | None = None,
        session_key: str | None = None,
        _account_id: str | None = None,
    ) -> dict[str, Any]:
        """Optional Codex image generation wrapper for Step 3 (reference) and Step 7 (illustration)."""
        prefs = {**self.get_prefs(session_key=session_key), "execution_engine": "codex"}
        self._ensure_codex_enabled(prefs, session_key, account_id=_account_id)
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

        binding, _target_acc, target_home = self._resolve_session_account(
            prefs, session_key=session_key, require_usable=False, account_id=_account_id,
        )
        eff_account_id = binding.get("effective_account_id")
        eff_binding_mode = binding.get("mode")
        defaults = read_codex_defaults(target_home if target_home is not None else self._active_codex_home_path())
        call_id = self.telemetry.start_call(
            tool="codex_generate_image",
            job_id=(self._current_job() or {}).get("job_id"),
            session_key=prefs["session_key"],
            model=guarded_model,
            reasoning_effort=reasoning_effort or defaults.get("default_reasoning_effort"),
            sandbox="workspace-write",
            cwd=cwd,
            prompt=f"[{purpose}] {prompt}",
            thread_id=None,
            account_id=eff_account_id,
            binding_mode=eff_binding_mode,
        )
        t0 = time.monotonic()

        def _on_progress(tid: str, _turn_id: str | None, m: str | None, e: str | None, _st: str, note: str | None) -> None:
            self._job_progress(thread_id=tid, turn_id=_turn_id, model=m, reasoning_effort=e, progress_note=note)
            self.telemetry.update_call(call_id, thread_id=tid, model=m, reasoning_effort=e, progress_note=note)

        try:
            with self._write_scope_guard(cwd, "workspace-write", [norm_out]):
                self._admit_job(
                    prefs, account_id=_account_id, cwd=cwd, sandbox="workspace-write", model=guarded_model,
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
                    progress_snapshot_cb=lambda snap: self._job_step(call_id, snap),
                    before_turn=lambda: self._check_job_enabled(session_key),
                    session_key=session_key, stage="other",
                    engine="codex",
                    account_id=_account_id,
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
            quota_warning = self._build_quota_warning(session_key=session_key, account_id=res.get("account_id") or eff_account_id)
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
                account_id=res.get("account_id") or eff_account_id,
                binding_mode=res.get("binding_mode") or eff_binding_mode,
            )
            return res
        except Exception as exc:
            self._finish_failed_or_quota_call(
                call_id,
                exc=exc,
                duration_ms=int((time.monotonic() - t0) * 1000),
                prefs=prefs,
                cwd=cwd,
                thread_id=None,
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

    def _cancel_known_jobs(self, *job_ids: str | None) -> bool:
        cancelled = False
        for job_id in dict.fromkeys(job_ids):
            if not job_id:
                continue
            try:
                self.cancel_task(job_id)
            except ValueError:
                # Persisted jobs may have expired or belong to a previous server.
                continue
            cancelled = True
        return cancelled

    def cancel_task(self, job_id: str) -> dict[str, Any]:
        tid, turn_id, already_terminal = self.job_manager.request_cancel(job_id)
        # Once cancellation is requested, retarget() cannot move the interrupt to another runtime.
        snapshot = self.job_manager.snapshot(job_id)
        if info := snapshot.get("continuity"):
            store = self._decision_store()
            if store.cancel_continuity_task(info["logical_task_id"], reason="Cancelled by user"):
                self.job_manager.update_progress(job_id, continuity={**info, "state": "cancelled"})
                if decision_id := (snapshot.get("quota_disposition") or {}).get("decision_id"):
                    store.resolve(decision_id, "cancel_task", resolved_by="policy")
                    self._recovery_wake.set()
        if not already_terminal and tid and turn_id:
            owner_acc = snapshot.get("account_id")
            rt = self._runtime_for(owner_acc) if owner_acc else None
            self._call_try_interrupt(tid, turn_id, runtime=rt)
        return self.job_manager.snapshot(job_id)

    def manage_threads(
        self,
        action: str,
        thread_id: str | None = None,
        *,
        session_key: str | None = None,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        if action in ("list", "prune_archived"):
            pi_threads = self.pi_thread_store.list_all()
            external_threads = {} if account_id else self.external_thread_store.list_all()
            runtimes = self.runtime_registry.all_runtimes()
            inspected_by_rt: list[tuple[AccountRuntime, dict[str, dict[str, Any]]]] = []
            session_keys: set[str] = set()
            for rt in runtimes:
                if account_id and rt.account_id != account_id:
                    continue
                with rt.state_lock:
                    snap_threads = dict(rt.threads)
                inspected_by_rt.append((rt, snap_threads))
                for meta in snap_threads.values():
                    if is_conversation_id(meta.get("session_key")):
                        session_keys.add(meta["session_key"])
            for meta in pi_threads.values():
                if account_id and str(meta.get("account_id") or DEFAULT_ACCOUNT_ID) != account_id:
                    continue
                if is_conversation_id(meta.get("session_key")):
                    session_keys.add(meta["session_key"])
            for meta in external_threads.values():
                if is_conversation_id(meta.get("session_key")):
                    session_keys.add(meta["session_key"])
            states = inspect_conversation_states(session_keys)
            prune_states = {"archived", "deleted"} if action == "prune_archived" else {"deleted"}
            pruned: list[str] = []
            codex_threads: list[dict[str, Any]] = []
            with self._state_lock:
                active_lock_users = set(self._thread_lock_users)
            for rt, snap_threads in inspected_by_rt:
                with rt.state_lock:
                    for tid, meta in snap_threads.items():
                        if session_key and meta.get("session_key") != session_key:
                            continue
                        if (
                            rt.threads.get(tid) is not meta
                            or tid in active_lock_users
                            or meta.get("active_turn_id")
                        ):
                            continue
                        if states.get(meta.get("session_key"), {}).get("state") in prune_states:
                            del rt.threads[tid]
                            pruned.append(tid)
                            with self._state_lock:
                                if self._thread_account_index.pop(tid, None) is not None:
                                    self._persist_thread_owners_locked()
                                if tid not in self._thread_lock_users:
                                    self._thread_locks.pop(tid, None)
                    for meta in rt.threads.values():
                        if session_key and meta.get("session_key") != session_key:
                            continue
                        codex_threads.append(
                            {
                                "engine": "codex",
                                "account_id": meta.get("account_id") or rt.account_id,
                                **{k: v for k, v in meta.items() if k not in ("active_turn_id", "_token_total")},
                            }
                        )
            remaining_pi: list[dict[str, Any]] = []
            for tid, meta in pi_threads.items():
                if account_id and str(meta.get("account_id") or DEFAULT_ACCOUNT_ID) != account_id:
                    continue
                if session_key and meta.get("session_key") != session_key:
                    continue
                if tid not in active_lock_users and states.get(meta.get("session_key"), {}).get("state") in prune_states:
                    self.pi_thread_store.remove(tid, delete_session=True)
                    pruned.append(tid)
                else:
                    remaining_pi.append({"engine": "pi", **{k: v for k, v in meta.items() if k != "session_file"}})
            remaining_external = []
            for tid, meta in external_threads.items():
                if session_key and meta.get("session_key") != session_key:
                    continue
                if tid not in active_lock_users and states.get(meta.get("session_key"), {}).get("state") in prune_states:
                    self.external_thread_store.remove(tid)
                    pruned.append(tid)
                else:
                    remaining_external.append({"engine": meta["engine_id"], **meta})
            if action == "prune_archived":
                return {"action": action, "pruned_count": len(pruned), "pruned_thread_ids": sorted(pruned)}
            threads = [*codex_threads, *remaining_pi, *remaining_external]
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
            if is_external_thread_id(thread_id):
                meta = self.external_thread_store.get(thread_id)
                if account_id or (meta and session_key and meta["session_key"] != session_key):
                    raise ValueError("THREAD_SCOPE_MISMATCH: external thread outside requested scope")
                with self._state_lock:
                    if thread_id in self._thread_lock_users:
                        raise ValueError("Cannot close a running external thread")
                return {"action": "close", "thread_id": thread_id, "closed": self.external_thread_store.remove(thread_id)}
            if is_pi_thread_id(thread_id):
                meta = self.pi_thread_store.get(thread_id)
                if meta is not None:
                    owner_acc = str(meta.get("account_id") or DEFAULT_ACCOUNT_ID)
                    if account_id and owner_acc != account_id:
                        raise ValueError(
                            f"THREAD_SCOPE_MISMATCH: Pi thread '{thread_id}' belongs to account '{owner_acc}', not '{account_id}'."
                        )
                    if session_key and meta.get("session_key") != session_key:
                        raise ValueError(
                            f"THREAD_SCOPE_MISMATCH: Pi thread '{thread_id}' does not belong to session '{session_key}'."
                        )
                removed_pi = self.pi_thread_store.remove(thread_id, delete_session=True)
                with self._state_lock:
                    if thread_id not in self._thread_lock_users:
                        self._thread_locks.pop(thread_id, None)
                return {"action": "close", "thread_id": thread_id, "closed": removed_pi}
            found_rt: AccountRuntime | None = None
            found_meta: dict[str, Any] | None = None
            for rt in self.runtime_registry.all_runtimes():
                with rt.state_lock:
                    meta = rt.threads.get(thread_id)
                if meta is not None:
                    found_rt = rt
                    found_meta = dict(meta)
                    break
            owner_entry = self._get_thread_owner_entry(thread_id)
            owner_acc = (
                (found_meta.get("account_id") if found_meta else None)
                or (owner_entry.get("account_id") if owner_entry else None)
                or (found_rt.account_id if found_rt else None)
            )
            owner_sk = (
                (found_meta.get("session_key") if found_meta else None)
                or (owner_entry.get("session_key") if owner_entry else None)
            )
            if account_id and owner_acc and owner_acc != account_id:
                raise ValueError(
                    f"THREAD_SCOPE_MISMATCH: Codex thread '{thread_id}' belongs to account '{owner_acc}', not '{account_id}'."
                )
            if session_key:
                if owner_sk is not None and owner_sk != session_key:
                    raise ValueError(
                        f"THREAD_SCOPE_MISMATCH: Codex thread '{thread_id}' does not belong to session '{session_key}'."
                    )
                if found_meta is None and owner_entry is not None and owner_sk is None:
                    raise ValueError(
                        f"THREAD_SCOPE_MISMATCH: Codex thread '{thread_id}' has persisted ownership with unknown session scope."
                    )
            removed = None
            if found_rt is not None:
                with found_rt.state_lock:
                    removed = found_rt.threads.pop(thread_id, None)
            should_clear_owner = (
                removed is not None
                or (session_key is None and (not account_id or owner_acc == account_id))
                or (session_key is not None and owner_sk == session_key)
            )
            with self._state_lock:
                if should_clear_owner and self._thread_account_index.pop(thread_id, None) is not None:
                    self._persist_thread_owners_locked()
                if thread_id not in self._thread_lock_users:
                    self._thread_locks.pop(thread_id, None)
            return {
                "action": "close",
                "thread_id": thread_id,
                "closed": removed is not None,
            }

        if action == "reset":
            cleared = 0
            if session_key:
                with self._state_lock:
                    active_lock_users = set(self._thread_lock_users)
                removed_codex_ids: list[str] = []
                for rt in self.runtime_registry.all_runtimes():
                    if account_id and rt.account_id != account_id:
                        continue
                    with rt.state_lock:
                        to_del = [
                            tid for tid, meta in rt.threads.items()
                            if meta.get("session_key") == session_key
                            and tid not in active_lock_users
                            and not meta.get("active_turn_id")
                        ]
                        for tid in to_del:
                            rt.threads.pop(tid, None)
                            removed_codex_ids.append(tid)
                            cleared += 1
                if removed_codex_ids:
                    with self._state_lock:
                        changed = False
                        for tid in removed_codex_ids:
                            if self._thread_account_index.pop(tid, None) is not None:
                                changed = True
                            if tid not in self._thread_lock_users:
                                self._thread_locks.pop(tid, None)
                        if changed:
                            self._persist_thread_owners_locked()
                for tid, meta in self.pi_thread_store.list_all().items():
                    owner_acc = str(meta.get("account_id") or DEFAULT_ACCOUNT_ID)
                    if account_id and owner_acc != account_id:
                        continue
                    if meta.get("session_key") == session_key and tid not in active_lock_users:
                        if self.pi_thread_store.remove(tid, delete_session=True):
                            cleared += 1
                if not account_id:
                    for tid, meta in self.external_thread_store.list_all().items():
                        if meta["session_key"] == session_key and tid not in active_lock_users:
                            cleared += self.external_thread_store.remove(tid)
                res_reset: dict[str, Any] = {"action": "reset", "session_key": session_key, "cleared_threads": cleared}
                if account_id:
                    res_reset["account_id"] = account_id
                return res_reset
            if account_id:
                rt = self.runtime_registry.peek(account_id)
                if rt is not None:
                    with rt.lifecycle_lock:
                        with rt.state_lock:
                            running_turns = rt.in_flight_turns
                            if running_turns > 0:
                                raise RuntimeError(
                                    f"Cannot reset Codex account '{account_id}' while {running_turns} turn(s) are still running."
                                )
                            cleared += len(rt.threads)
                        self._reset_connection_locked(runtime=rt)
                        with rt.state_lock:
                            self._clear_threads_locked(runtime=rt)
                with self._state_lock:
                    owned_tids = [
                        tid for tid, entry in self._thread_account_index.items()
                        if (entry.get("account_id") if isinstance(entry, dict) else entry) == account_id
                    ]
                    if owned_tids:
                        for tid in owned_tids:
                            self._thread_account_index.pop(tid, None)
                        self._persist_thread_owners_locked()
                for tid, meta in self.pi_thread_store.list_all().items():
                    owner_acc = str(meta.get("account_id") or DEFAULT_ACCOUNT_ID)
                    if owner_acc == account_id:
                        if self.pi_thread_store.remove(tid, delete_session=True):
                            cleared += 1
                return {"action": "reset", "account_id": account_id, "cleared_threads": cleared}
            with self._lifecycle_lock:
                for rt in self.runtime_registry.all_runtimes():
                    with rt.lifecycle_lock:
                        with rt.state_lock:
                            cleared += len(rt.threads)
                        self._reset_connection_locked(runtime=rt)
                        with rt.state_lock:
                            self._clear_threads_locked(runtime=rt)
            with self._state_lock:
                if self._thread_account_index:
                    self._thread_account_index.clear()
                    self._persist_thread_owners_locked()
            cleared += self.pi_thread_store.clear_all()
            cleared += self.external_thread_store.clear_all()
            return {"action": "reset", "cleared_threads": cleared}

        raise ValueError("action must be one of: 'list', 'close', 'reset', 'prune_archived'.")

    # ── Phase 2: Persisted Quota-Interrupt Decisions & Auto-Resume Watcher ──

    def _dynamic_choices_for_decision(
        self, rec: dict[str, Any], *, advice: dict[str, Any],
    ) -> list[str]:
        if rec["state"] != "pending":
            return list(rec["available_choices"])
        agy_exhausted = advice.get("status") == "exhausted_no_standby"
        secondary_usable = advice.get("secondaryPoolUsable") is True
        filtered: list[str] = []
        for choice in rec["available_choices"]:
            if choice == "handback_local" and agy_exhausted:
                continue
            if choice == "offload_to_codex":
                continue
            if choice == "switch_secondary_pool" and not secondary_usable:
                continue
            filtered.append(choice)
        if "cancel_task" not in filtered:
            filtered.append("cancel_task")
        return filtered

    @staticmethod
    def _is_codex_quota_verified_healthy(guard: dict[str, Any]) -> bool:
        if guard.get("paused"):
            return False
        if guard.get("strategy_tier") == "unknown":
            return False
        rem = guard.get("primary_remaining_percent")
        return type(rem) in (int, float)

    def list_quota_decisions(
        self, session_key: str | None = None, *, include_resolved: bool = False,
    ) -> dict[str, Any]:
        prefs = self.get_prefs(session_key=session_key)
        guard = self.evaluate_quota_guard(prefs=prefs, session_key=session_key, allow_live_refresh=False, _defer_withdrawal=True)
        codex_verified_healthy = bool(prefs["codex_enabled"]) and self._is_codex_quota_verified_healthy(guard)
        codex_healthy = bool(prefs["codex_enabled"]) and not bool(guard.get("paused"))
        advice = self._agy_offload_advice()
        agy_status = str(advice.get("status") or "unknown")
        store = self._decision_store()

        if agy_status == "exhausted_no_standby":
            self.agy_quota_disposition(session_key=session_key, prefs=prefs, guard=guard)
        elif agy_status in {"healthy", "standby_available"}:
            store.supersede_pending("agy", session_key=session_key, note="AGY quota recovered")
        if codex_verified_healthy:
            store.supersede_pending(
                "codex",
                session_key=session_key,
                account_id=guard.get("active_account_id"),
                note="Codex quota recovered",
            )

        try:
            # Only check AGY recovery inline on fast-lane sidebar polls; Codex recovery requires live verification
            # inside the background recovery watcher.
            self.check_waiting_decisions(allow_live_refresh=False, sources={"agy"})
        except Exception:
            pass

        items = store.list_decisions(session_key=session_key, include_resolved=include_resolved)
        enriched: list[dict[str, Any]] = []
        active_count = 0
        for item in items:
            updated = {
                **item,
                "available_choices": self._dynamic_choices_for_decision(item, advice=advice),
            }
            if updated["state"] == "pending" and updated.get("recommended_choice") not in updated["available_choices"]:
                updated["recommended_choice"] = updated["available_choices"][0]
            if updated["state"] in {"pending", "waiting_reset", "resuming", "ready_to_resume", "action_failed"}:
                active_count += 1
            enriched.append(updated)
        return {
            "decisions": enriched,
            "active_count": active_count,
            "codex_healthy": codex_healthy,
            "agy_status": agy_status,
        }

    def resolve_quota_decision(
        self,
        decision_id: str,
        action: str,
        *,
        expected_revision: int | None = None,
        resolved_by: str = "sidebar",
        session_key: str | None = None,
    ) -> dict[str, Any]:
        store = self._decision_store()
        current = store.get(decision_id)
        if current is None:
            return {"outcome": "not_found", "decision": None, "cancelled_job": False, "updated_prefs": False, "next_hint": None}
        if session_key and current.get("session_key") and current.get("session_key") != session_key:
            return {"outcome": "not_found", "decision": None, "cancelled_job": False, "updated_prefs": False, "next_hint": None}

        advice = self._agy_offload_advice()
        if current["state"] == "pending":
            if action == "handback_local" and advice.get("status") == "exhausted_no_standby":
                return {
                    "outcome": "unavailable", "reason": "agy_exhausted", "decision": current,
                    "cancelled_job": False, "updated_prefs": False,
                    "next_hint": "AGY Gemini pool is currently exhausted; choose waiting, secondary pool, or cancel.",
                }
            if action == "offload_to_codex":
                return {
                    "outcome": "unavailable", "reason": "offload_disabled", "decision": current,
                    "cancelled_job": False, "updated_prefs": False,
                    "next_hint": "Choose an available AGY pool, wait for reset, or cancel.",
                }
            if action == "switch_secondary_pool" and advice.get("secondaryPoolUsable") is not True:
                return {
                    "outcome": "unavailable", "reason": "secondary_pool_unavailable", "decision": current,
                    "cancelled_job": False, "updated_prefs": False,
                    "next_hint": "Secondary AGY pool (Claude / GPT) has no usable quota.",
                }

        res = store.resolve(
            decision_id, action, expected_revision=expected_revision, resolved_by=resolved_by,
        )
        outcome = res["outcome"]
        decision = res["decision"]
        cancelled_job = False
        updated_prefs = False
        next_hint: str | None = None

        if decision is not None and action in {"cancel_task", "handback_local", "manual_resume"}:
            if outcome == "accepted" or (
                outcome == "already_resolved" and (decision["state"] == "cancelled" or decision["choice"] == action)
            ):
                if task := self._decision_continuity(decision):
                    store.cancel_continuity_task(task["logical_task_id"], reason=action)
                cancelled_job = self._cancel_known_jobs(decision.get("job_id"), decision.get("resumed_job_id"))

        wrapup_payload: dict[str, Any] | None = None
        if outcome == "accepted" and decision is not None:
            is_codex_decision = decision.get("source") == "codex"
            if action == "handback_local":
                if is_codex_decision:
                    dec_session = decision.get("session_key") or session_key
                    eff_prefs = self.get_prefs(session_key=dec_session)
                    wrapup_payload = self._perform_handback_wrapup(
                        prefs=eff_prefs,
                        cwd=decision.get("cwd"),
                        thread_id=decision.get("thread_id"),
                        job_id=decision.get("job_id"),
                        session_key=dec_session,
                    )
                    self.telemetry.transition_call_status(
                        status="handed_back",
                        job_id=decision.get("job_id"),
                        session_key=dec_session,
                        thread_id=decision.get("thread_id"),
                        wrapup_summary=wrapup_payload["summary"],
                        wrapup_owner=wrapup_payload["owner"],
                        resets_at=decision.get("resets_at"),
                        resets_at_iso=decision.get("resets_at_iso"),
                    )
                next_hint = (
                    "Task wrapped up and handed back to Antigravity; review wrapup.summary and git diff to confirm completed Codex progress before continuing locally."
                    if wrapup_payload
                    else "Cancelled Codex call; Antigravity can continue locally after inspecting git diff."
                )
            elif action == "switch_secondary_pool":
                next_hint = "Committed choice: switch the Antigravity model selector to Claude / GPT to continue."
            elif action == "manual_resume":
                next_hint = (
                    "Paused for manual reply; auto-resume revoked and workspace edits preserved. Do NOT call schedule or hand back locally — wait until the user replies in chat (e.g. after switching Codex account, redeeming reset credit, or quota recovery) to continue."
                    if is_codex_decision
                    else "Paused for manual reply; auto-resume revoked. Do NOT call schedule — wait until the user replies in chat (e.g. after switching account or quota recovery) to continue."
                )
            elif action == "cancel_task":
                next_hint = "Task cancelled; auto-resume revoked and existing workspace edits preserved."
            elif action == "wait_for_reset":
                if is_codex_decision:
                    dec_session = decision.get("session_key") or session_key
                    self.telemetry.transition_call_status(
                        status="waiting_reset",
                        job_id=decision.get("job_id"),
                        session_key=dec_session,
                        thread_id=decision.get("thread_id"),
                        resets_at=decision.get("resets_at"),
                        resets_at_iso=decision.get("resets_at_iso"),
                    )
                self._ensure_recovery_watcher()
                self._recovery_wake.set()
                next_hint = (
                    "Waiting for quota reset; server will automatically resume execution once verified healthy."
                    if decision.get("can_auto_resume")
                    else "Waiting for quota reset; server is monitoring recovery."
                )

        response: dict[str, Any] = {
            "outcome": outcome,
            "decision": decision,
            "cancelled_job": cancelled_job,
            "updated_prefs": updated_prefs,
            "next_hint": next_hint,
        }
        if wrapup_payload is not None:
            response["wrapup"] = wrapup_payload
        return response

    def _active_continuity_snapshot(self) -> tuple[set[str], set[str]]:
        with self._state_lock:
            logical_ids = set(self._active_continuity_ids)
        return set(self._jobs.keys()), logical_ids

    def wake_recovery_watcher_if_waiting(self) -> None:
        """Runtime-safe wakeup when quota recovers; never performs startup stale_after_sec=0 sweeps."""
        try:
            store = self._decision_store()
            if (
                store.has_waiting_decisions()
                or store.list_recoverable_continuity_tasks()
                or self.job_manager.active_resumed_jobs()
            ):
                self._ensure_recovery_watcher()
                self._recovery_wake.set()
        except Exception:
            logging.exception("Could not wake quota recovery watcher")

    def start_recovery_watcher_if_needed(self) -> None:
        try:
            store = self._decision_store()
            store.reconcile_orphaned_resuming(stale_after_sec=0.0)
            active_jobs, active_logical = self._active_continuity_snapshot()
            store.reconcile_orphaned_continuity_tasks(
                stale_after_sec=0.0, active_job_ids=active_jobs, active_logical_ids=active_logical,
            )
            if (
                store.has_waiting_decisions()
                or store.list_recoverable_continuity_tasks()
                or self.job_manager.active_resumed_jobs()
            ):
                self._ensure_recovery_watcher()
        except Exception:
            logging.exception("Could not start quota recovery watcher")

    def _ensure_recovery_watcher(self) -> None:
        with self._recovery_thread_lock:
            if self._recovery_stop.is_set() or self._shutdown_signal.done():
                return
            self._recovery_poke_seq += 1
            if self._recovery_thread is not None and self._recovery_thread.is_alive():
                if self._recovery_thread is not threading.current_thread():
                    self._recovery_wake.set()
                return
            thread = threading.Thread(target=self._recovery_watcher_loop, name="codex-quota-recovery", daemon=True)
            self._recovery_thread = thread
            thread.start()

    def _recovery_watcher_loop(self) -> None:
        next_refresh = 0.0
        while not self._recovery_stop.is_set() and not self._shutdown_signal.done():
            with self._recovery_thread_lock:
                observed_seq = self._recovery_poke_seq
            # Local cancellation checks must not force a live quota poll or invert locks.
            delay = min(self._recovery_poll_sec, 0.5)
            try:
                self._reconcile_resumed_cancellations(
                    self.job_manager.active_resumed_jobs(), best_effort=True,
                )
                if time.monotonic() >= next_refresh:
                    self.check_waiting_decisions(allow_live_refresh=True)
                    next_refresh = time.monotonic() + self._recovery_poll_sec
                has_active_resumed = bool(self.job_manager.active_resumed_jobs())
                if not has_active_resumed:
                    has_waiting = self._decision_store().has_waiting_decisions()
                    if not has_waiting:
                        with self._recovery_thread_lock:
                            if self._recovery_poke_seq == observed_seq and not self._recovery_wake.is_set():
                                if self._recovery_thread is threading.current_thread():
                                    self._recovery_thread = None
                                return
                        self._recovery_wake.clear()
                        next_refresh = 0.0
                        continue
                    delay = max(0, next_refresh - time.monotonic())
            except Exception:
                logging.exception("Quota recovery check failed")
            if self._recovery_wake.wait(timeout=delay):
                self._recovery_wake.clear()
                next_refresh = 0.0
        with self._recovery_thread_lock:
            if self._recovery_thread is threading.current_thread():
                self._recovery_thread = None

    def _start_resumed_worker(
        self, decision: dict[str, Any], job: ExecutionJob, runner: Callable[[], dict[str, Any]],
        *, preflight: Callable[[], None] | None = None,
    ) -> dict[str, Any] | None:
        # Publish the cancellable job ID before a worker can perform any work.
        committed = None
        try:
            store = self._decision_store()
            committed = store.mark_resumed(
                decision["decision_id"], expected_revision=decision["revision"], resumed_job_id=job.job_id,
                note=f"Automatically resumed Codex task (job_id={job.job_id}) after quota reset.",
            )
        finally:
            if committed is None:
                self.job_manager.cancel_reservation(job)
        if committed is None:
            return None
        job.quota_decision_id = decision["decision_id"]
        job.recovery_task = decision.get("continuity_task")
        job.recovery_handoff = decision.get("handoff")
        if job.recovery_task:
            self.job_manager.update_progress(job, continuity=self.telemetry.compact_continuity({
                **job.recovery_task, "attempt": job.recovery_task["attempt_count"],
            }))
        try:
            try:
                self._ensure_recovery_watcher()
                self._reconcile_resumed_cancellations([job])
            except Exception:
                self.job_manager.cancel_reservation(job)
                raise
            if job["cancel_requested"]:
                self.job_manager.release_worker(job)
                return store.get(decision["decision_id"])
            self._start_job_worker(job, runner, preflight=preflight)
        except Exception as exc:
            return store.mark_action_failed(
                decision["decision_id"], expected_revision=committed["revision"],
                resumed_job_id=job.job_id, note=str(exc),
            )
        return committed

    def _dispatch_resumed_codex_spec(
        self, decision: dict[str, Any], resume_spec: dict[str, Any],
    ) -> dict[str, Any] | None:
        tool = resume_spec["tool"]
        args = dict(resume_spec["args"])
        # Always prefer the decision's current (possibly session-adopted) session_key.
        session_key = decision.get("session_key") or args.get("session_key")
        dec_account = decision.get("account_id")
        dec_binding = decision.get("binding_mode")
        prefs = self.get_prefs(session_key=session_key)
        if dec_binding == "pinned" and dec_account:
            cur_binding = self.get_account_binding(session_key=session_key, prefs=prefs)
            if cur_binding.get("pinned_account_id") != dec_account:
                raise ValueError(
                    f"Session Codex account binding changed from {dec_account!r} to "
                    f"{cur_binding.get('effective_account_id')!r}; re-submit on the new account if desired."
                )
            if cur_binding.get("status") != "ready":
                raise ValueError(
                    f"Pinned Codex account {dec_account!r} is unavailable ({cur_binding.get('status')}); aborting auto-resume."
                )
        frozen_resume_account = dec_account if (dec_binding == "pinned" and dec_account) else None
        engine = args.get("execution_engine") or "codex"
        prefs = {**prefs, "execution_engine": engine, "stage_bindings": {}}
        stage_binding = None
        if tool != "codex_generate_image":
            stage_binding = self._stage_binding(
                prefs, execution_stage(tool), engine=engine, model=args.get("model"), effort=args.get("reasoning_effort"),
                sandbox=args.get("sandbox") or ("workspace-write" if execution_stage(tool) == "execute" else "read-only"),
                cwd=args.get("cwd"), allow_high_cost_model=args.get("allow_high_cost_model", False),
            )
        if tool in {"codex_start_task", "codex_run_task"}:
            return self.start_task(
                prompt=args["prompt"],
                cwd=args["cwd"],
                model=args.get("model"),
                reasoning_effort=args.get("reasoning_effort"),
                sandbox=args.get("sandbox") or "workspace-write",
                thread_id=args.get("thread_id"),
                allowed_paths=args.get("allowed_paths"),
                forbidden_paths=args.get("forbidden_paths"),
                allow_high_cost_model=bool(args.get("allow_high_cost_model", False)),
                timeout_sec=args.get("timeout_sec"),
                session_key=session_key,
                execution_track=args.get("execution_track"),
                _resume_claim=decision,
                _stage_binding=stage_binding,
                _account_id=frozen_resume_account,
            )

        # Validate admission before reserving a worker slot.
        self._ensure_codex_enabled(
            prefs, session_key, stage=execution_stage(tool), resume_spec=resume_spec,
            account_id=frozen_resume_account,
        )

        with self._lifecycle_lock:
            self._check_agy_restart_window_locked()
            job = self.job_manager.create_job(
                tool, for_worker=True,
                cwd=args.get("cwd"), sandbox="workspace-write" if tool == "codex_generate_image" else "read-only",
                engine=engine, account_policy="codex_pool",
                model=stage_binding.model if stage_binding else args.get("model"),
                reasoning_effort=stage_binding.reasoning_effort if stage_binding else args.get("reasoning_effort"),
                thread_id=args.get("thread_id"),
                prompt=args.get("prompt") or args.get("user_request") or args.get("acceptance_criteria"),
                session_key=session_key,
                account_id=frozen_resume_account,
                binding_mode=dec_binding,
                resume_spec=resume_spec,
            )
            job.stage_binding = stage_binding

        def runner() -> dict[str, Any]:
            if tool == "codex_ask":
                return self.ask(
                    prompt=args.get("prompt"),
                    cwd=args.get("cwd"),
                    model=args.get("model"),
                    reasoning_effort=args.get("reasoning_effort"),
                    thread_id=args.get("thread_id"),
                    allow_high_cost_model=bool(args.get("allow_high_cost_model", False)),
                    timeout_sec=args.get("timeout_sec"),
                    session_key=session_key,
                    blind_plan=bool(args.get("blind_plan", False)),
                    user_request=args.get("user_request"),
                    context_paths=args.get("context_paths"),
                    constraints=args.get("constraints"),
                    _execution_engine=args.get("execution_engine"),
                    _account_id=frozen_resume_account,
                )
            if tool == "codex_review":
                return self.review(
                    cwd=args["cwd"],
                    acceptance_criteria=args["acceptance_criteria"],
                    model=args.get("model"),
                    reasoning_effort=args.get("reasoning_effort"),
                    review_round=int(args.get("review_round") or 1),
                    paths=args.get("paths"),
                    base_ref=args.get("base_ref"),
                    allow_high_cost_model=bool(args.get("allow_high_cost_model", False)),
                    timeout_sec=args.get("timeout_sec"),
                    session_key=session_key,
                    _execution_engine=args.get("execution_engine"),
                    _account_id=frozen_resume_account,
                )
            return self.generate_image(
                prompt=args["prompt"],
                cwd=args["cwd"],
                output_dir=args.get("output_dir") or "images",
                variants=args.get("variants", DEFAULT_IMAGE_VARIANTS),
                purpose=args.get("purpose") or "illustration",
                model=args.get("model"),
                reasoning_effort=args.get("reasoning_effort"),
                allow_high_cost_model=bool(args.get("allow_high_cost_model", False)),
                timeout_sec=args.get("timeout_sec"),
                session_key=session_key,
                _account_id=frozen_resume_account,
            )

        return self._start_resumed_worker(decision, job, runner)

    def _decision_continuity(self, decision):
        logical_id = decision["dedupe_key"].rsplit(":", 1)[-1]
        if logical_id.startswith("lt_"):
            return self._decision_store().get_continuity_task(logical_id)
        return None

    def _account_reset_credit_woke_decision(self, row: dict[str, Any]) -> bool:
        if row.get("source") != "codex":
            return False
        target_id = row.get("account_id") or self._global_account_id()
        if not target_id:
            return False
        created_at = float(row.get("created_at") or 0.0)
        with self.account_pool._lock:
            rt_state = dict(self.account_pool._state.get("runtime", {}).get(target_id) or {})
        redeemed_at = rt_state.get("last_reset_credit_redeemed_at")
        if isinstance(redeemed_at, (int, float)) and float(redeemed_at) >= created_at:
            return True
        last_checked = rt_state.get("last_checked_at")
        if (
            not rt_state.get("paused")
            and isinstance(last_checked, (int, float))
            and float(last_checked) >= created_at
            and rt_state.get("primary_remaining_percent") is not None
        ):
            return True
        return False

    def _recover_orphaned_continuity_tasks(
        self, store: QuotaDecisionStore, *, allow_live_refresh: bool,
    ) -> list[dict[str, Any]]:
        progressed: list[dict[str, Any]] = []
        recoverable = store.list_recoverable_continuity_tasks()
        if not recoverable:
            return progressed
        existing_decisions = store.list_decisions(include_resolved=False)
        tracked_logical_ids = {
            str(d.get("dedupe_key") or "").rsplit(":", 1)[-1]
            for d in existing_decisions
            if str(d.get("dedupe_key") or "").rsplit(":", 1)[-1].startswith("lt_")
        }
        for task in recoverable:
            lid = task["logical_task_id"]
            if lid in tracked_logical_ids:
                continue
            cp = task.get("checkpoint")
            resume_spec = task.get("resume_spec")
            if not isinstance(cp, dict) or not isinstance(resume_spec, dict):
                store.transition_continuity_task(lid, "needs_confirmation", expected_revision=task["revision"])
                continue
            rec = self._reconcile_checkpoint(cp)
            if rec["external_conflicts"] or rec["uncertain_commands"]:
                store.transition_continuity_task(
                    lid, "needs_confirmation", expected_revision=task["revision"],
                    checkpoint={**cp, **rec},
                )
                continue
            if not allow_live_refresh:
                continue
            session_key = task.get("session_key")
            prefs = self.get_prefs(session_key=session_key)
            if not prefs.get("codex_enabled", True) or not prefs.get("account_auto_resume_after_switch", True):
                continue
            target = self._continuity_target(prefs, task)
            if not target:
                # Park into a waiting_reset decision so recovery resumes automatically once quota recovers.
                disp = {
                    "action_required": "wait_for_reset",
                    "available_choices": ["wait_for_reset"],
                    "logical_task_id": lid,
                    "reason": "Recovered orphaned continuity checkpoint; waiting for healthy Codex account.",
                    "resets_at": None,
                }
                if store.transition_continuity_task(lid, "waiting_reset", expected_revision=task["revision"]):
                    self._persist_codex_decision(
                        disp, session_key=session_key, stage=execution_stage(resume_spec.get("tool") or ""),
                        resume_spec=resume_spec, account_id=task.get("current_account_id"),
                        binding_mode=task.get("binding_mode") or "follow_global", engine=task.get("engine") or "codex",
                    )
                continue
            # Dispatch via a due waiting_reset decision so check_waiting_decisions immediately resumes it
            # with the exact same worker lifecycle, atomic claim, and cancellation fence.
            disp = {
                "action_required": "wait_for_reset",
                "available_choices": ["wait_for_reset"],
                "logical_task_id": lid,
                "reason": "Recovered orphaned continuity checkpoint after process restart.",
                "resets_at": int(time.time()),
            }
            if not store.transition_continuity_task(lid, "waiting_reset", expected_revision=task["revision"]):
                continue
            self._persist_codex_decision(
                disp, session_key=session_key, stage=execution_stage(resume_spec.get("tool") or ""),
                resume_spec=resume_spec, account_id=task.get("current_account_id"),
                binding_mode=task.get("binding_mode") or "follow_global", engine=task.get("engine") or "codex",
            )
        return progressed

    def check_waiting_decisions(
        self, *, allow_live_refresh: bool = True, sources: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        store = self._decision_store()
        store.reconcile_orphaned_resuming(stale_after_sec=300.0)
        active_jobs, active_logical = self._active_continuity_snapshot()
        store.reconcile_orphaned_continuity_tasks(
            stale_after_sec=300.0, active_job_ids=active_jobs, active_logical_ids=active_logical,
        )
        progressed: list[dict[str, Any]] = []
        if sources is None or "codex" in sources:
            progressed.extend(self._recover_orphaned_continuity_tasks(store, allow_live_refresh=allow_live_refresh))
        now = time.time()
        waiting = [row for row in store.list_due_waiting_decisions(math.inf)
                   if not row["resets_at"] or row["resets_at"] <= now
                   or self._account_reset_credit_woke_decision(row)
                   or (
                       row["source"] == "codex" and row["binding_mode"] == "follow_global"
                       and row["account_id"] and row["account_id"] != self._global_account_id()
                   )]
        if not waiting:
            return progressed
        advice = self._agy_offload_advice()
        agy_recovered = advice.get("status") in {"healthy", "standby_available"}

        for row in waiting:
            try:
                source = row["source"]
                if sources is not None and source not in sources:
                    continue
                if source == "codex":
                    if not allow_live_refresh:
                        continue
                    prefs = self.get_prefs(session_key=row.get("session_key"))
                    if not prefs.get("codex_enabled", True):
                        continue
                    dec_account = row.get("account_id")
                    dec_binding = row.get("binding_mode")
                    cur_binding = self.get_account_binding(session_key=row.get("session_key"), prefs=prefs)
                    switched = dec_account and dec_account != cur_binding.get("effective_account_id")
                    if dec_binding == "follow_global" and (cur_binding["mode"] != "follow_global" or (
                        switched and not prefs.get("account_auto_resume_after_switch", True)
                    )):
                        continue
                    task = self._decision_continuity(row)
                    if task and (task["state"] not in ("waiting_reset", "pending") or (
                        switched and cur_binding["effective_account_id"] in task["tried_accounts"]
                    )):
                        continue
                    if dec_binding == "pinned" and dec_account:
                        if cur_binding.get("pinned_account_id") != dec_account or cur_binding.get("status") != "ready":
                            claimed = store.claim_for_resume(row["decision_id"], expected_revision=row["revision"])
                            if claimed is not None:
                                reason_note = (
                                    f"Session Codex account binding changed from {dec_account!r} to "
                                    f"{cur_binding.get('effective_account_id')!r}; re-submit on the new account if desired."
                                    if cur_binding.get("pinned_account_id") != dec_account
                                    else f"Pinned Codex account {dec_account!r} is unavailable ({cur_binding.get('status')}); re-bind or re-submit."
                                )
                                failed = store.mark_action_failed(
                                    claimed["decision_id"], expected_revision=claimed["revision"],
                                    note=reason_note,
                                )
                                if failed:
                                    progressed.append(failed)
                            continue
                    probe_account = dec_account if dec_binding == "pinned" and dec_account else None
                    guard = self.evaluate_quota_guard(
                        prefs=prefs, session_key=row.get("session_key"), account_id=probe_account,
                        allow_live_refresh=True, _defer_withdrawal=True,
                    )
                    if (
                        guard.get("paused")
                        and dec_binding != "pinned"
                        and prefs.get("account_rotation_enabled", True)
                    ):
                        if not guard.get("can_rotate"):
                            with self._lifecycle_lock:
                                cur_active_id = self.account_pool.get_active_account(
                                    prefs.get("codex_accounts"), persist=False,
                                )["id"]
                                cur_rt = self._runtime_for(cur_active_id)
                                cur_identity = (cur_active_id, cur_rt.connection_generation)
                            cal_threshold = (
                                guard["threshold_percent"]
                                if isinstance(guard.get("threshold_percent"), (int, float))
                                else effective_codex_guard_threshold(prefs)[0]
                            )
                            self._calibrate_one_assumed_reset_standby_unlocked(
                                cur_identity,
                                session_key=row.get("session_key"),
                                threshold=cal_threshold,
                            )
                        rotated = self._try_rotate_to_next_healthy_account(prefs=prefs)
                        if rotated is not None:
                            cur_binding = self.get_account_binding(session_key=row.get("session_key"), prefs=prefs)
                            switched = bool(dec_account and dec_account != cur_binding.get("effective_account_id"))
                            guard = self.evaluate_quota_guard(
                                prefs=prefs, session_key=row.get("session_key"), account_id=None,
                                allow_live_refresh=True, _defer_withdrawal=True,
                            )
                    if not self._is_codex_quota_verified_healthy(guard):
                        # Try a live rate-limit refresh when cached state is unknown after reset/restart.
                        if not guard.get("paused") and guard.get("strategy_tier") == "unknown":
                            try:
                                live = self._fetch_rate_limits_live(
                                    _defer_withdrawal=True,
                                    session_key=row.get("session_key"),
                                    account_id=probe_account,
                                    binding_mode=dec_binding,
                                )
                                if live.get("available"):
                                    guard = self.evaluate_quota_guard(
                                        prefs=prefs, session_key=row.get("session_key"), account_id=probe_account,
                                        allow_live_refresh=False, _defer_withdrawal=True,
                                    )
                            except Exception:
                                pass
                    if not self._is_codex_quota_verified_healthy(guard):
                        continue
                    if (
                        switched
                        and dec_binding == "follow_global"
                        and not prefs.get("account_auto_resume_after_switch", True)
                    ):
                        ready = store.mark_ready_to_resume(
                            row["decision_id"], expected_revision=row["revision"],
                            note=(
                                f"Switched to recovered Codex account '{cur_binding.get('effective_account_label') or cur_binding.get('effective_account_id')}' — ready to continue."
                            ),
                        )
                        if ready:
                            progressed.append(ready)
                        continue
                    resume_spec = store.get_resume_spec(row["decision_id"])
                    if resume_spec is None:
                        ready = store.mark_ready_to_resume(
                            row["decision_id"], expected_revision=row["revision"],
                            note="Codex quota recovered — ready to continue.",
                        )
                        if ready:
                            progressed.append(ready)
                        continue
                    claimed = store.claim_for_resume(row["decision_id"], expected_revision=row["revision"])
                    if claimed is None:
                        continue
                    try:
                        if task:
                            claimed["continuity_task"] = task
                        if switched and dec_binding == "follow_global":
                            old_tid = resume_spec["args"].pop("thread_id", None) or row.get("thread_id")
                            if old_tid and not task:
                                claimed["handoff"] = {
                                    "mode": "cross_account_handoff", "continued_from_thread_id": old_tid,
                                    "from_account_id": dec_account, "to_account_id": cur_binding["effective_account_id"],
                                }
                        done = self._dispatch_resumed_codex_spec(claimed, resume_spec)
                        if done:
                            progressed.append(done)
                    except Exception as exc:
                        msg = str(exc)
                        if "Workspace write conflict" in msg or msg.startswith("CODEX_QUOTA_"):
                            store.release_resume_claim(
                                claimed["decision_id"], expected_revision=claimed["revision"], note=msg,
                            )
                        else:
                            failed = store.mark_action_failed(
                                claimed["decision_id"], expected_revision=claimed["revision"], note=msg,
                            )
                            if failed:
                                progressed.append(failed)
                elif source == "agy":
                    if not agy_recovered:
                        continue
                    ready = store.mark_ready_to_resume(
                        row["decision_id"], expected_revision=row["revision"],
                        note="AGY quota recovered — copy resume prompt or continue in chat.",
                    )
                    if ready:
                        progressed.append(ready)
            except Exception as exc:
                logging.warning(
                    "Skipping waiting quota decision %s due to unexpected error: %s",
                    row.get("decision_id"), exc,
                )
        return progressed

    def _read_sidebar_state(self) -> dict[str, Any] | None:
        return sidebar_state.read_sidebar_state(self._sidebar_state_path)

    def record_last_bound_session(self, session_key: str) -> None:
        sidebar_state.record_last_bound_session(self._sidebar_state_path, session_key)

    def record_sidebar_activation(self, session_key: str, codex_enabled: bool) -> dict[str, Any] | None:
        return sidebar_state.record_sidebar_activation(self._sidebar_state_path, session_key, codex_enabled)

    def apply_sidebar_codex_activation(
        self, session_key: str, codex_enabled: bool,
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """Atomically persist session codex_enabled and its monotonic sidebar activation under one lock."""
        with self._lifecycle_lock:
            prefs = self.set_prefs({"codex_enabled": bool(codex_enabled)}, session_key=session_key)
            activation = self.record_sidebar_activation(session_key, bool(codex_enabled))
            return prefs, activation

    def get_last_sidebar_activation(self) -> dict[str, Any] | None:
        return sidebar_state.get_last_sidebar_activation(self._sidebar_state_path)

    def record_sidebar_sync(self, session_key: str) -> dict[str, Any] | None:
        return sidebar_state.record_sidebar_sync(self._sidebar_state_path, session_key)

    def get_last_sidebar_sync(self) -> dict[str, Any] | None:
        return sidebar_state.get_last_sidebar_sync(self._sidebar_state_path)

    def record_sidebar_invocation(
        self, session_key: str, *, started_at_ms: int | None = None, timeout_sec: float = 0.35,
    ) -> dict[str, Any] | None:
        return sidebar_state.record_sidebar_invocation(
            self._sidebar_state_path, session_key, started_at_ms=started_at_ms, timeout_sec=timeout_sec,
        )

    def get_last_sidebar_invocation(self) -> dict[str, Any] | None:
        return sidebar_state.get_last_sidebar_invocation(self._sidebar_state_path)

    def _last_bound_session(self) -> str | None:
        return sidebar_state.get_last_bound_session(self._sidebar_state_path)

    def resolve_sidebar_session(self) -> tuple[str | None, str]:
        snapshot = self.telemetry.get_snapshot(limit=50, session_only=False)
        for call in snapshot["active_calls"]:
            if key := _permanent_session_key(call.get("session_key")):
                return key, "active_call"

        last = self._last_bound_session()
        if last and inspect_conversation_states([last]).get(last, {}).get("state") not in {"deleted", "archived"}:
            return last, "last_bound"

        # History is newest first. Never infer a binding from unrelated files or preferences.
        candidates = dict.fromkeys(
            key for call in snapshot["history"]
            if (key := _permanent_session_key(call.get("session_key"))) and key != last
        )
        states = inspect_conversation_states(candidates)
        for key in candidates:
            if states.get(key, {}).get("state") not in {"deleted", "archived"}:
                return key, "recent_telemetry"
        return None, "unbound"

    def list_recent_sidebar_sessions(
        self, *, limit: int = 8, include_key: str | None = None,
    ) -> list[dict[str, Any]]:
        return _orchestration.list_recent_sidebar_sessions(
            self,
            limit=limit,
            include_key=include_key,
            inspect_states_fn=inspect_conversation_states,
        )

    def _telemetry_revision(
        self,
        *,
        base_rev: str,
        active_waves: list[dict[str, Any]],
        session_key: str | None,
        session_only: bool,
        cached_quota: dict[str, Any] | None,
        extra_rev: Any = None,
    ) -> str:
        waves_fp = [
            (
                w.get("wave_id"),
                w.get("status"),
                (w.get("aggregated") or {}).get("completed_count"),
                (w.get("aggregated") or {}).get("total_count"),
            )
            for w in active_waves
        ]
        decisions_fp: list[tuple[Any, ...]] = []
        try:
            decs = self._decision_store().list_decisions(
                session_key=session_key if session_only else None,
                include_resolved=True,
            )
            decisions_fp = [
                (d.get("decision_id"), d.get("revision"), d.get("status"), d.get("action"))
                for d in decs[:12]
                if d.get("source") == "codex"
            ]
        except sqlite3.Error:
            pass
        quota_fp = None
        if isinstance(cached_quota, dict):
            guard = cached_quota.get("quota_guard") or {}
            quota_fp = (
                cached_quota.get("account_id"),
                (cached_quota.get("primary") or {}).get("remaining_percent"),
                (cached_quota.get("secondary") or {}).get("remaining_percent"),
                guard.get("paused"),
                guard.get("reason"),
            )
        pool_fp = None
        binding_fp = None
        try:
            pool_state = self.get_accounts_status(session_key=session_key)
            pool_fp = (
                pool_state.get("active_account_id"), pool_state.get("routing_revision"),
                pool_state.get("healthy_accounts"),
                pool_state.get("total_accounts"),
                (pool_state.get("pending_login") or {}).get("active"),
                tuple((a.get("id"), a.get("auto_switch_enabled", True)) for a in pool_state.get("accounts") or ()),
            )
            ab = pool_state.get("account_binding")
            if isinstance(ab, dict):
                binding_fp = (ab.get("mode"), ab.get("pinned_account_id"), ab.get("effective_account_id"), ab.get("status"))
        except Exception:
            pass
        raw = json.dumps(
            {
                "b": base_rev,
                "w": waves_fp,
                "dec": decisions_fp,
                "q": quota_fp,
                "p": pool_fp,
                "ab": binding_fp,
                "x": extra_rev,
            },
            sort_keys=True,
            default=str,
            separators=(",", ":"),
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def get_telemetry(
        self,
        limit: int = 50,
        *,
        session_key: str | None = None,
        session_only: bool = False,
        revision: str | None = None,
        extra_rev: Any = None,
    ) -> dict[str, Any]:
        binding, _target_acc, target_home = self._resolve_session_account(
            session_key=session_key, require_usable=False,
        )
        eff_acc_id = binding.get("effective_account_id")
        rt = self._runtime_for(eff_acc_id) if eff_acc_id else self._global_runtime()
        defaults = read_codex_defaults(target_home if target_home is not None else self._active_codex_home_path())
        defaults_payload = {
            "default_model": defaults.get("default_model"),
            "default_reasoning_effort": defaults.get("default_reasoning_effort"),
            "codex_exe": self._resolved_exe,
        }
        active_waves = self.wave_manager.list_active_waves(
            session_key=session_key, session_only=session_only,
        )
        if self._lifecycle_lock.acquire(blocking=False):
            try:
                cached_quota = self.get_cached_rate_limits(session_key=session_key)
                if cached_quota is not None:
                    cached_quota["quota_guard"] = self.evaluate_quota_guard(
                        quota=cached_quota, session_key=session_key,
                    )
                    self._attach_quota_refresh_hint(cached_quota)
            finally:
                self._lifecycle_lock.release()
        else:
            with rt.state_lock:
                cached_quota = dict(rt.quota_cache[1]) if rt.quota_cache else None
                if cached_quota is not None:
                    cached_quota["quota_guard"] = dict(rt.quota_guard_state or {})
                    self._attach_quota_refresh_hint(cached_quota)

        tasks = [] if session_only and not session_key else self._decision_store().list_continuity_tasks(
            session_key=session_key if session_only else None,
        )
        active_continuities = []
        for task in tasks:
            cp = task.get("checkpoint") or {}
            active_continuities.append(self.telemetry.compact_continuity({
                **task, "attempt": task["attempt_count"], "handoff_summary": cp.get("handoff_summary"),
                "from_account_id": cp.get("from_account_id") or cp.get("account_id"),
                "to_account_id": cp.get("to_account_id", task["current_account_id"]),
                "handoff_mode": cp.get("handoff_mode") or ("evidence_checkpoint" if cp else None),
                "external_conflicts": cp.get("external_conflicts", []), "uncertain_commands": cp.get("uncertain_commands", []),
            }))
        base_rev, has_active = self.telemetry.compute_revision(
            limit=limit,
            defaults=defaults_payload,
            session_key=session_key,
            session_only=session_only,
        )
        full_rev = (
            self._telemetry_revision(
                base_rev=base_rev,
                active_waves=active_waves,
                session_key=session_key,
                session_only=session_only,
                cached_quota=cached_quota,
                extra_rev=(extra_rev, [(t["logical_task_id"], t["revision"]) for t in tasks]),
            )
            if base_rev is not None
            else None
        )
        if revision and full_rev is not None and not has_active and revision == full_rev:
            return {"unchanged": True, "revision": full_rev}

        snap = self.telemetry.get_snapshot(
            limit=limit,
            session_key=session_key,
            session_only=session_only,
            defaults=defaults_payload,
        )
        session_keys = {
            key
            for section in ("active_calls", "history")
            for entry in snap.get(section, ())
            if isinstance(key := entry.get("session_key"), str) and key
        }
        snap["session_titles"] = resolve_session_titles(session_keys)
        snap["active_waves"] = active_waves
        snap["active_continuities"] = active_continuities
        self._project_quota_decisions_onto_history(
            snap.get("history") or [],
            session_key=session_key if session_only else None,
        )
        if cached_quota is not None:
            snap["quota"] = cached_quota
        if full_rev is not None and snap.get("revision") is not None:
            snap["revision"] = full_rev
        else:
            snap["revision"] = None
        return snap

    def _project_quota_decisions_onto_history(
        self, history: list[dict[str, Any]], *, session_key: str | None = None,
    ) -> None:
        candidates = [
            rec for rec in history
            if rec.get("status") == "failed" and str(rec.get("error") or "").startswith("CODEX_QUOTA_")
        ]
        if not candidates:
            return
        try:
            decisions = self._decision_store().list_decisions(
                session_key=session_key, include_resolved=True,
            )
        except sqlite3.Error:
            return
        codex_decisions = [d for d in decisions if d.get("source") == "codex"]
        if not codex_decisions:
            return
        by_job: dict[str, dict[str, Any]] = {}
        by_session: dict[str, dict[str, Any]] = {}
        for dec in codex_decisions:
            jid = dec.get("job_id")
            if isinstance(jid, str) and jid and jid not in by_job:
                by_job[jid] = dec
            skey = dec.get("session_key")
            if isinstance(skey, str) and skey and skey not in by_session:
                by_session[skey] = dec
        for rec in candidates:
            jid = rec.get("job_id")
            skey = rec.get("session_key")
            dec = (by_job.get(jid) if isinstance(jid, str) and jid else None) or (
                by_session.get(skey) if isinstance(skey, str) and skey else None
            )
            if not dec:
                continue
            d_state = dec.get("state")
            d_choice = dec.get("choice")
            if d_state == "waiting_reset":
                rec["status"] = "waiting_reset"
                if dec.get("resets_at") is not None:
                    rec.setdefault("resets_at", dec.get("resets_at"))
                if dec.get("resets_at_iso"):
                    rec.setdefault("resets_at_iso", dec.get("resets_at_iso"))
            elif d_state == "resolved" and d_choice == "handback_local":
                rec["status"] = "handed_back"
                rec.setdefault("wrapup_owner", "antigravity")
                if not rec.get("wrapup_summary"):
                    rec["wrapup_summary"] = self._build_local_wrapup_summary(
                        cwd=None,
                        thread_id=rec.get("thread_id"),
                        steps=rec.get("steps"),
                        changed_files=rec.get("changed_files"),
                    )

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

    def _load_quota_guard_disk_state(self, *, runtime: AccountRuntime | None = None) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        paths = [rt.quota_guard_path]
        if rt.account_id == self._global_account_id():
            paths.append(self._quota_guard_path)
        for path in paths:
            try:
                if not path.is_file():
                    continue
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("paused") is True:
                    if data.get("account_id") in (None, rt.account_id):
                        rt.quota_guard_state = data
                        return
            except (OSError, ValueError):
                pass

    def _save_quota_guard_disk_state(
        self,
        state: dict[str, Any] | None,
        *,
        runtime: AccountRuntime | None = None,
    ) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        targets = [rt.quota_guard_path]
        if rt.account_id == self._global_account_id():
            targets.append(self._quota_guard_path)
        for path in targets:
            try:
                if state is None:
                    path.unlink(missing_ok=True)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass

    def has_active_codex_work(self) -> bool:
        """Return whether any Codex job or turn is still active."""
        if self.runtime_registry.total_in_flight() > 0:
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
        _agy_availability: str | None = None,
    ) -> list[dict[str, Any]]:
        agy_state = self._agy_availability() if _agy_availability is None else _agy_availability

        def build_disposition(job: dict[str, Any]) -> dict[str, Any]:
            try:
                prefs = self.get_prefs(session_key=job.get("session_key"))
            except ValueError:
                prefs = self.get_prefs()
            job_binding = job.get("binding_mode") or ("pinned" if prefs.get("codex_account_id") else "follow_global")
            eff_threshold, _, _ = effective_codex_guard_threshold(prefs)
            job_state = self._apply_pool_recovery_reset(
                prefs,
                {"resets_at": resets_at, "resets_at_iso": resets_at_iso, "reset_estimated": reset_estimated},
                active_account_id=account_id or self._global_account_id(prefs),
                binding_mode=job_binding,
                threshold=eff_threshold,
            )
            disposition = _build_quota_disposition(
                prefs, job_state,
                stage=execution_stage(job.get("tool")), reason=reason, rotation_state="none",
                withdrawn_jobs=[], agy_availability=agy_state,
            )
            self._persist_codex_decision(
                disposition, session_key=job.get("session_key"),
                stage=execution_stage(job.get("tool")), job=job,
            )
            return disposition

        return self.job_manager.withdraw_queued(
            reason, resets_at=resets_at, resets_at_iso=resets_at_iso, account_id=account_id,
            exclude_job=exclude_job, build_disposition=build_disposition,
        )

    def _handle_usage_limit_error(
        self, err: Any, *, partial_output: str = "", admitted: bool = False,
        connection_generation: int | None = None,
        session_key: str | None = None, stage: str = "other",
        runtime: AccountRuntime | None = None,
        binding_mode: str | None = None,
        routing_revision: int | None = None,
    ) -> RuntimeError:
        """Record exhaustion on the reporting runtime; rotate only the route that started the turn."""
        attempt = getattr(self._job_context, "attempt", None)
        if attempt:
            routing_revision = attempt["routing_revision"]
        elif routing_revision is None:
            routing_revision = self._routing_revision()
        now = time.time()
        err_text = str(err)
        prefs = self.get_prefs(session_key=session_key)
        configured = prefs.get("codex_accounts")
        agy_state = self._agy_availability()
        stale = QuotaBlockedError(
            f"CODEX_QUOTA_EXCEEDED: Codex usage limit reported on a closed connection ({err_text}).",
            _build_quota_disposition(
                prefs, {}, stage=stage, reason="usage_limit_exceeded", rotation_state="none", withdrawn_jobs=[],
                agy_availability=agy_state,
            ),
        )
        with self._lifecycle_lock:
            rt = runtime if runtime is not None else self._global_runtime()
            if connection_generation is not None and connection_generation != rt.connection_generation:
                return stale
            accounts = self.account_pool.normalize_accounts(configured)
            active = next((a for a in accounts if a["id"] == rt.account_id), None) or self.account_pool.get_active_account(configured)
            eff_binding_mode = binding_mode or ("pinned" if prefs.get("codex_account_id") == active["id"] else "follow_global")
            is_pinned = eff_binding_mode == "pinned"
            if not is_pinned and routing_revision != self._routing_revision():
                return stale
            identity = (active["id"], rt.connection_generation)

        resets_at = parse_usage_limit_reset_hint(err_text, now_ts=now)
        weekly = {}
        weekly_reset = None
        weekly_blocked = False
        try:
            live_quota = self._fetch_rate_limits_live(
                _defer_withdrawal=True,
                session_key=session_key,
                runtime=rt,
                account_id=active["id"],
                binding_mode=eff_binding_mode,
            )
            if live_quota.get("available"):
                live_resets = self._parse_reset_timestamp((live_quota.get("primary") or {}).get("resets_at"))
                if live_resets is not None and live_resets > now:
                    resets_at = int(live_resets)
                weekly = live_quota.get("secondary") or {}
                reset = self._parse_reset_timestamp(weekly.get("resets_at"))
                remaining = weekly.get("remaining_percent")
                weekly_blocked = type(remaining) in (int, float) and remaining <= 0
                if weekly_blocked and reset is not None and reset > now:
                    weekly_reset = int(reset)
        except Exception:
            pass
        primary_reset_trusted = resets_at is not None
        if resets_at is None:
            resets_at = int(now + 5 * 3600)
        guard_reset = weekly_reset if weekly_blocked else resets_at
        reason = "weekly_quota_exhausted" if weekly_blocked else "usage_limit_exceeded"
        resets_iso = datetime.fromtimestamp(guard_reset, tz=timezone.utc).isoformat() if guard_reset is not None else None

        new_state = {
            "paused": True,
            "account_id": active["id"],
            "triggered_at": int(now),
            "resets_at": guard_reset,
            "resets_at_iso": resets_iso,
            "reset_estimated": guard_reset is None or (not weekly_blocked and not primary_reset_trusted),
            "primary_remaining_percent": 0,
            "primary_used_percent": 100,
            "reason": reason,
        }
        with self._lifecycle_lock:
            if not is_pinned and routing_revision != self._routing_revision():
                return stale
            if not self._quota_identity_matches_locked(
                identity, configured, account_id=active["id"] if is_pinned else None, runtime=rt,
            ):
                return stale
            prefs = self.get_prefs(session_key=session_key)
            eff_threshold, _, _ = effective_codex_guard_threshold(prefs)
            new_state["threshold_percent"] = eff_threshold
            agy_state = self._agy_availability()
            self._set_quota_guard_state_locked(new_state, runtime=rt)
            self.account_pool.record_account_quota(
                active["id"],
                primary_remaining=0,
                primary_used=100,
                secondary_remaining=weekly.get("remaining_percent"),
                secondary_resets_at=weekly_reset,
                resets_at=resets_at,
                plan_type=rt.account.get("planType"),
                paused=True,
                reason=reason,
                triggered_at=int(now),
                primary_reset_trusted=primary_reset_trusted,
            )
            is_global = not is_pinned and active["id"] == self._global_account_id(prefs)

        rotated = None
        for retry in (False, True):
            if retry:
                self._calibrate_one_assumed_reset_standby_unlocked(
                    identity, session_key=session_key, threshold=eff_threshold,
                )
            with self._lifecycle_lock:
                current_prefs = self.get_prefs(session_key=session_key)
                configured = current_prefs.get("codex_accounts")
                if is_global and routing_revision != self._routing_revision():
                    return stale
                if self._shutdown_signal.done() or not self._quota_identity_matches_locked(
                    identity, configured, runtime=None if is_global else rt,
                ):
                    return stale
                if current_prefs != prefs:
                    prefs = current_prefs
                    eff_threshold, _, _ = effective_codex_guard_threshold(prefs)
                can_rotate = (
                    is_global and prefs["codex_enabled"] and not prefs.get("codex_account_id")
                    and prefs.get("account_rotation_enabled", True)
                )
                next_acc = self._find_quota_rotation(
                    prefs, min_remaining_percent=eff_threshold, allow_tail_fallback=True,
                ) if can_rotate else None
                if can_rotate and next_acc is None and not retry:
                    continue
                if next_acc is not None and not next_acc.get("cooldown_active"):
                    rotated = self._commit_auto_switch_locked(
                        active, next_acc, configured, "quota_blocked", routing_revision=routing_revision,
                    )
                    if rotated is None:
                        next_acc = None
                if next_acc is not None:
                    withdrawn = []
                elif can_rotate and self._has_inflight_calibration_locked(prefs, threshold=eff_threshold):
                    withdrawn = []
                else:
                    with rt.state_lock:
                        rt.pending_rotation_after_drain = None
                    withdrawn = self.withdraw_queued_jobs(
                        reason=reason, resets_at=guard_reset, resets_at_iso=resets_iso, account_id=identity[0],
                        reset_estimated=new_state["reset_estimated"],
                        exclude_job=self._current_job(),
                        _agy_availability=agy_state,
                    )
                break
        if rotated is not None:
            rotation = "rotated"
        elif next_acc is not None:
            rotation = "waiting_cooldown"
        else:
            rotation = "none"
        withdrawn = _withdrawn_jobs_for_session(withdrawn, session_key)
        disp_state = (
            self._apply_pool_recovery_reset(
                prefs, new_state, active_account_id=active["id"],
                binding_mode=eff_binding_mode, threshold=eff_threshold, now_ts=now,
            )
            if rotation == "none"
            else new_state
        )
        disposition = _build_quota_disposition(
            prefs, disp_state, stage=stage, reason=reason, rotation_state=rotation, withdrawn_jobs=withdrawn,
            agy_availability=agy_state,
        )
        disposition["active_account_id"] = active["id"]
        disposition["binding_mode"] = eff_binding_mode
        if attempt is None:
            self._persist_codex_decision(
                disposition, session_key=session_key, stage=stage,
                account_id=active["id"], binding_mode=eff_binding_mode, engine=prefs.get("execution_engine"),
            )
        if rotated is not None:
            rotate_note = f" Auto-rotated to Codex account '{next_acc['label']}' ({next_acc['id']})."
        elif rotation == "waiting_cooldown":
            rotate_note = f" Codex standby '{next_acc['label']}' is waiting for the rotation cooldown to end."
        elif disposition["action_required"] == "ask_user_choice":
            rotate_note = " No alternative healthy Codex account is available. Ask the user how to proceed."
        elif not admitted:
            rotate_note = (
                f" No alternative healthy Codex account available. Antigravity should take over and complete the task locally until {disp_state.get('resets_at_iso') or 'Codex recovers'}."
            )
        else:
            rotate_note = " No alternative healthy Codex account is available."
        withdrawn_note = f" Withdrawn queued jobs: {len(withdrawn)}." if withdrawn else ""
        partial_note = f" Partial output preserved ({len(partial_output)} chars)." if partial_output else ""
        error_code = "CODEX_QUOTA_EXCEEDED" if admitted else "CODEX_QUOTA_HANDBACK"
        window = "weekly" if weekly_blocked else "5h"
        if disp_state.get("reset_is_standby") and disp_state.get("reset_account_label"):
            reset_note = (
                f"Earliest pool reset at {disp_state['resets_at_iso']} (resets_at={disp_state['resets_at']}) "
                f"via standby account '{disp_state['reset_account_label']}' "
                f"(active account {window} resets at {resets_iso or 'unknown'})."
            )
        elif guard_reset is not None:
            reset_note = f"Recorded {window} reset at {resets_iso} (resets_at={guard_reset})."
        else:
            reset_note = f"The {window} reset time is unknown."
        return QuotaBlockedError(
            f"{error_code}: Codex account '{active['label']}' hit usage limit ({err_text}). "
            f"{reset_note}{rotate_note}{withdrawn_note}{partial_note}",
            disposition,
        )

    @staticmethod
    def _allows_tail_fallback(guard: dict[str, Any]) -> bool:
        remaining = guard.get("primary_remaining_percent")
        return guard.get("reason") in _HARD_QUOTA_REASONS or (
            type(remaining) in (int, float) and remaining <= 0
        )

    def _has_inflight_calibration_locked(
        self, prefs: dict[str, Any], *, threshold: float,
    ) -> bool:
        if not self._calibration_inflight or not prefs.get("account_rotation_enabled", True):
            return False
        candidates = self.account_pool.calibration_candidate_ids(
            prefs.get("codex_accounts"), min_remaining_percent=threshold,
        )
        return bool(candidates & set(self._calibration_inflight))

    def _calibrate_one_assumed_reset_standby_unlocked(
        self, identity: tuple[str, int], *, session_key: str | None, threshold: float,
    ) -> bool:
        """Probe at most one standby; return whether admission should recheck the guard."""
        from codex_mcp.warmup import probe_account_rate_limits_oneshot

        def still_global(prefs: dict[str, Any]) -> bool:
            return (
                not self._shutdown_signal.done() and prefs["codex_enabled"]
                and prefs.get("account_rotation_enabled", True) and not prefs.get("codex_account_id")
                and self._quota_identity_matches_locked(identity, prefs.get("codex_accounts"))
            )

        with self._lifecycle_lock:
            prefs = self.get_prefs(session_key=session_key)
            if not still_global(prefs):
                return False
            now = time.monotonic()
            target = self.account_pool.pick_calibration_candidate(
                prefs.get("codex_accounts"), min_remaining_percent=threshold,
                exclude_ids={aid for aid, retry in self._calibration_retry_at.items() if retry > now},
            )
            if target is None:
                return False
            aid = target["id"]
            fingerprint = compute_profile_fingerprint(target)
            before_rt = self.account_pool.get_runtime(aid) or {}
            before_obs = (
                before_rt.get("obs_seq"),
                before_rt.get("last_checked_at"),
                before_rt.get("secondary_last_checked_at"),
            )
            ev = threading.Event()
            self._calibration_inflight[aid] = ev
            self._calibration_retry_at[aid] = math.inf  # In flight until the probe finishes.

        try:
            probed = probe_account_rate_limits_oneshot(
                codex_exe=self.codex_exe, codex_home=target["codex_home"], timeout_sec=8.0,
            )
        except Exception:
            probed = None
        with self._lifecycle_lock:
            self._calibration_retry_at[aid] = time.monotonic() + 60
            self._calibration_inflight.pop(aid, None)
            try:
                prefs = self.get_prefs(session_key=session_key)
                if not probed or not probed.get("available") or not still_global(prefs):
                    return True
                accounts = self.account_pool.normalize_accounts(prefs.get("codex_accounts"))
                current = next((a for a in accounts if a["id"] == aid), None)
                after_rt = self.account_pool.get_runtime(aid) or {}
                after_obs = (
                    after_rt.get("obs_seq"),
                    after_rt.get("last_checked_at"),
                    after_rt.get("secondary_last_checked_at"),
                )
                if (
                    current and current["enabled"] and current["auto_switch_enabled"]
                    and _has_auth_file(current["codex_home"]) and compute_profile_fingerprint(current) == fingerprint
                    and after_obs == before_obs
                ):
                    eff_threshold, _, _ = effective_codex_guard_threshold(prefs)
                    self._record_probed_account_quota_locked(aid, probed, threshold=eff_threshold)
            finally:
                ev.set()
        return True

    def _find_quota_rotation(
        self, prefs: dict[str, Any], *, min_remaining_percent: float, allow_tail_fallback: bool = False,
    ) -> dict[str, Any] | None:
        if not prefs.get("account_rotation_enabled", True):
            return None
        attempt = getattr(self._job_context, "attempt", None)
        candidate = self.account_pool.pick_auto_switch_candidate(
            prefs.get("codex_accounts"), exclude_ids=set(attempt["tried_accounts"]) if attempt else None,
            min_remaining_percent=min_remaining_percent,
            allow_tail_fallback=allow_tail_fallback,
        )
        if candidate is None:
            self.account_pool.record_auto_switch_event("quota_blocked", "blocked", "no_eligible_candidates")
        elif not self.account_pool.can_auto_rotate():
            self.account_pool.record_auto_switch_event("quota_blocked", "blocked", "cooldown_active", candidate)
            return {**candidate, "cooldown_active": True}
        return candidate

    def _commit_auto_switch_locked(
        self, active: dict[str, Any], candidate: dict[str, Any],
        configured: list[dict[str, Any]] | None, trigger: str, *, routing_revision: int | None = None,
    ) -> dict[str, Any] | None:
        if (routing_revision is not None and routing_revision != self._routing_revision()) or (
            self.account_pool.get_active_account(configured, persist=False)["id"] != active["id"]
        ):
            return None
        prev_rt = self._runtime_for(active["id"])
        prev_pinned = count_pinned_sessions_by_account(self._prefs_path).get(active["id"], 0)
        try:
            if prev_pinned == 0:
                with prev_rt.lifecycle_lock:
                    with prev_rt.state_lock:
                        prev_busy = prev_rt.in_flight_turns > 0
                    if not prev_busy:
                        self._reset_connection_locked(runtime=prev_rt)
            self.account_pool.set_active_account(candidate["id"], configured)
            self._recovery_wake.set()
        except Exception:
            self.account_pool.record_auto_switch_event(trigger, "failed", "switch_failed", candidate)
            return None
        next_rt = self._runtime_for(candidate["id"])
        with next_rt.state_lock:
            next_rt.live_quota_identity = None
            next_rt.pending_rotation_after_drain = None
        self.account_pool.mark_auto_rotated()
        self.account_pool.record_auto_switch_event(trigger, "switched", candidate["selection_reason"], candidate)
        return {
            "rotated": True,
            "from_account_id": active["id"],
            "to_account_id": candidate["id"],
            "to_account_label": candidate["label"],
        }

    def _try_rotate_to_next_healthy_account(self, *, prefs: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Change default routing without disturbing turns on the old runtime."""
        with self._lifecycle_lock:
            eff_prefs = self.get_prefs(session_key=prefs.get("session_key")) if prefs is not None else self.get_prefs()
            configured = eff_prefs.get("codex_accounts")
            active = self.account_pool.get_active_account(configured)
            active_rt = self._runtime_for(active["id"])
            if self._shutdown_signal.done() or active_rt.reset_credit_in_progress:
                return None
            with active_rt.state_lock:
                guard = active_rt.quota_guard_state or {}
                emergency = guard.get("account_id") == active["id"] and self._allows_tail_fallback(guard)
            eff_threshold, _, _ = effective_codex_guard_threshold(eff_prefs)
            candidate = self._find_quota_rotation(
                eff_prefs, min_remaining_percent=eff_threshold, allow_tail_fallback=emergency,
            )
            if candidate is None or candidate.get("cooldown_active"):
                return None
            return self._commit_auto_switch_locked(active, candidate, configured, "quota_blocked")

    def _fresh_active_quota_snapshot_locked(
        self,
        identity: tuple[str, int],
        *,
        runtime: AccountRuntime | None = None,
    ) -> dict[str, Any] | None:
        rt = runtime if runtime is not None else self._runtime_for(identity[0])
        if self._allow_api_key() or rt.account.get("type") != "chatgpt":
            return None
        with rt.state_lock:
            cached = rt.quota_cache
            guard = rt.quota_guard_state or {}
            if guard.get("paused") and guard.get("account_id") in (None, identity[0]):
                return None
            if (
                rt.live_quota_identity != identity or identity[1] != rt.connection_generation
                or cached is None or rt.proc is None or rt.proc.poll() is not None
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
            global_rt = self._global_runtime()
            if self._shutdown_signal.done() or global_rt.reset_credit_in_progress:
                return None
            prefs = self.get_prefs()
            if (
                not prefs.get("account_rotation_enabled", True)
                or not prefs.get("account_proactive_earliest_reset", False)
                or not prefs["codex_enabled"]
                or self.has_active_codex_work()
                or not self.account_pool.can_auto_rotate()
                or self.account_pool.manual_pin_until() is not None
            ):
                return None
            configured = prefs.get("codex_accounts")
            active = self.account_pool.get_active_account(configured)
            active_rt = self._runtime_for(active["id"])
            snap_identity = (active["id"], active_rt.connection_generation)
            snapshot = self._fresh_active_quota_snapshot_locked(snap_identity, runtime=active_rt)
            if snapshot is None or not active["enabled"] or not active.get("auto_switch_enabled", True):
                return None
            now = time.time()
            threshold, _, _ = effective_codex_guard_threshold(prefs)
            if threshold <= 0:
                return None
            candidate = self.account_pool.pick_auto_switch_candidate(
                configured, now_ts=now, min_remaining_percent=threshold,
            )
            if not self.account_pool.proactive_switch_ready(
                active["id"], snapshot, candidate, min_remaining_percent=threshold, now_ts=now,
            ):
                return None
            if self._fresh_active_quota_snapshot_locked(snap_identity, runtime=active_rt) is None:
                return None
            return self._commit_auto_switch_locked(active, candidate, configured, "proactive_earliest_reset")

    def get_pending_login_status(self) -> dict[str, Any]:
        return _browser_login.get_pending_login_status(self)

    def cancel_browser_account_login(self) -> dict[str, Any]:
        return _browser_login.cancel_browser_account_login(self)

    def start_browser_account_login(self, *, label: str | None = None, timeout_sec: int = 300) -> dict[str, Any]:
        return _browser_login.start_browser_account_login(
            self,
            label=label,
            timeout_sec=timeout_sec,
            popen_fn=subprocess.Popen,
            now_fn=time.time,
            thread_cls=threading.Thread,
        )

    def get_accounts_status(self, *, session_key: str | None = None) -> dict[str, Any]:
        with self._lifecycle_lock:
            prefs = self.get_prefs()
            configured = prefs.get("codex_accounts")
            identity = self._quota_identity_locked(configured)
            active_rt = self._runtime_for(identity[0])
            with active_rt.state_lock:
                in_flight = active_rt.in_flight_turns
                pending_rotation = active_rt.pending_rotation_after_drain == identity[1]
            eff_threshold, base_threshold, _ = effective_codex_guard_threshold(prefs)
            status = self.account_pool.build_status(
                configured,
                rotation_enabled=bool(prefs.get("account_rotation_enabled", True)),
                auto_resume_after_switch=bool(prefs.get("account_auto_resume_after_switch", True)),
                proactive_earliest_reset=bool(prefs.get("account_proactive_earliest_reset", False)),
                min_remaining_percent=base_threshold,
                effective_min_remaining_percent=eff_threshold,
                pending_rotation=pending_rotation,
                in_flight_turns=in_flight,
                active_quota_snapshot=self._fresh_active_quota_snapshot_locked(identity, runtime=active_rt),
                active_jobs=self.has_active_codex_work(),
            )
        in_flight_map = self.runtime_registry.in_flight_by_account()
        pinned_map = count_pinned_sessions_by_account(self._prefs_path)
        for acc in status.get("accounts") or []:
            aid = acc.get("id")
            if isinstance(aid, str):
                acc["in_flight_turns"] = in_flight_map.get(aid, 0)
                acc["pinned_session_count"] = pinned_map.get(aid, 0)
        status["total_in_flight_turns"] = sum(in_flight_map.values())
        status["pending_login"] = self.get_pending_login_status()
        status["warmup"] = self.get_warmup_status(prefs=prefs)
        if session_key is not None:
            status["account_binding"] = self.get_account_binding(session_key=session_key)
        return status

    def get_warmup_status(self, *, prefs: dict[str, Any] | None = None) -> dict[str, Any]:
        cur = prefs if prefs is not None else self.get_prefs()
        return self.warmup_manager.get_status(
            config=cur.get("daily_warmup"),
            configured_accounts=cur.get("codex_accounts"),
        )

    def configure_daily_warmup(self, config: dict[str, Any]) -> dict[str, Any]:
        normalized = normalize_daily_warmup_config(config, strict=True)
        prefs = self.set_prefs({"daily_warmup": normalized})
        return {
            "ok": True,
            "warmup": self.get_warmup_status(prefs=prefs),
            "pool": self.get_accounts_status(),
        }

    def run_warmup_now(
        self,
        *,
        account_ids: list[str] | None = None,
        slot: str | None = None,
    ) -> dict[str, Any]:
        prefs = self.get_prefs()
        run_res = self.warmup_manager.run_warmup(
            slot=slot,
            manual=True,
            account_ids=account_ids,
            config_override=prefs.get("daily_warmup"),
            configured_accounts=prefs.get("codex_accounts"),
        )
        return {
            **run_res,
            "warmup": self.get_warmup_status(prefs=prefs),
            "pool": self.get_accounts_status(),
        }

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
        try:
            self.refresh_account_quota(new_entry["id"], best_effort=True)
        except Exception:
            pass
        return {
            "ok": True,
            "account": new_entry,
            "pool": self.get_accounts_status(),
        }

    def _probe_and_record_standby_quota(
        self, target: dict[str, Any], prefs: dict[str, Any],
    ) -> dict[str, Any] | None:
        from codex_mcp.warmup import probe_account_rate_limits_oneshot

        aid = target["id"]
        with self._lifecycle_lock:
            fingerprint = compute_profile_fingerprint(target)
            before_rt = self.account_pool.get_runtime(aid) or {}
            before_obs = (
                before_rt.get("obs_seq"),
                before_rt.get("last_checked_at"),
                before_rt.get("secondary_last_checked_at"),
            )
        probed = probe_account_rate_limits_oneshot(codex_exe=self.codex_exe, codex_home=target["codex_home"])
        if probed and probed.get("available"):
            with self._lifecycle_lock:
                cur_prefs = self.get_prefs()
                accounts = self.account_pool.normalize_accounts(cur_prefs.get("codex_accounts"))
                current = next((a for a in accounts if a["id"] == aid), None)
                after_rt = self.account_pool.get_runtime(aid) or {}
                after_obs = (
                    after_rt.get("obs_seq"),
                    after_rt.get("last_checked_at"),
                    after_rt.get("secondary_last_checked_at"),
                )
                if (
                    current and current["enabled"] and _has_auth_file(current["codex_home"])
                    and compute_profile_fingerprint(current) == fingerprint
                    and after_obs == before_obs
                ):
                    threshold, _, _ = effective_codex_guard_threshold(cur_prefs)
                    self._record_probed_account_quota_locked(aid, probed, threshold=threshold)
        return probed

    def refresh_all_accounts_quota(self, session_key: str | None = None) -> dict[str, Any]:
        prefs = self.get_prefs(session_key=session_key)
        accounts = self.account_pool.normalize_accounts(prefs.get("codex_accounts"))
        active_id = self.account_pool.get_active_account(accounts, persist=False)["id"]
        failed = []
        with ThreadPoolExecutor(max_workers=3) as executor:
            probes = {
                active_id: executor.submit(
                    self.get_rate_limits, force=True, _defer_withdrawal=True, auto_switch=False,
                )
            }
            for target in accounts:
                if target["id"] != active_id and target["enabled"] and _has_auth_file(target["codex_home"]):
                    probes[target["id"]] = executor.submit(self._probe_and_record_standby_quota, target, prefs)
            for aid, future in probes.items():
                try:
                    result = future.result()
                except Exception:
                    result = None
                if not result or not result.get("available"):
                    failed.append(aid)
        refreshed = len(probes) - len(failed)
        status = self.get_accounts_status(session_key=session_key)
        status.update(refreshed_count=refreshed, failed_accounts=failed, quota_refreshed=refreshed > 0)
        return status

    def refresh_account_quota(
        self,
        account_id: str,
        *,
        session_key: str | None = None,
        best_effort: bool = False,
    ) -> dict[str, Any]:
        """Refresh 5h/7d quota for one Codex account without switching the active global account."""
        prefs = self.get_prefs(session_key=session_key)
        accounts = self.account_pool.normalize_accounts(prefs.get("codex_accounts"))
        target = next((a for a in accounts if a["id"] == account_id), None)
        if target is None:
            raise ValueError(f"Unknown Codex account id: {account_id!r}")
        active = self.account_pool.get_active_account(accounts, persist=False)
        refreshed = False
        error: str | None = None
        if target["id"] == active["id"]:
            try:
                live = self.get_rate_limits(force=True, _defer_withdrawal=True, auto_switch=False)
                refreshed = bool(isinstance(live, dict) and live.get("available"))
            except Exception as exc:
                if not best_effort:
                    error = str(exc)[:200]
        else:
            codex_home = str(target.get("codex_home") or "")
            if not _has_auth_file(codex_home):
                if not best_effort:
                    raise RuntimeError(f"Codex account '{target['label']}' has no valid auth.json credentials.")
            else:
                probed = self._probe_and_record_standby_quota(target, prefs)
                refreshed = bool(probed and probed.get("available"))
                if not refreshed and not best_effort:
                    error = "Unable to read rate limits for this Codex account right now."
        status = self.get_accounts_status(session_key=session_key)
        status["refreshed_account_id"] = target["id"]
        status["quota_refreshed"] = refreshed
        if error:
            status["refresh_error"] = error
        return status

    def switch_account(
        self,
        account_id: str,
        *,
        force: bool = False,
        require_auth: bool = False,
        manual_pin: bool = False,
    ) -> dict[str, Any]:
        with self._lifecycle_lock:
            prefs = self.get_prefs()
            configured = prefs.get("codex_accounts")
            prev_active = self.account_pool.get_active_account(configured, persist=False)
            prev_rt = self._runtime_for(prev_active["id"])
            with prev_rt.state_lock:
                prev_in_flight = prev_rt.in_flight_turns
            accounts = self.account_pool.normalize_accounts(configured)
            candidate = next((a for a in accounts if a["id"] == account_id), None)
            if candidate is None:
                raise ValueError(f"Unknown Codex account id: {account_id!r}")
            if not candidate["enabled"]:
                raise ValueError(f"Codex account '{candidate['label']}' is disabled. Enable it before switching.")
            if require_auth and not self._allow_api_key() and not _has_auth_file(candidate["codex_home"]):
                raise RuntimeError(
                    f"Codex account '{candidate['label']}' has no valid auth.json credentials. Sign in or import auth.json first."
                )
            target = self.account_pool.set_active_account(
                account_id,
                configured,
                manual_pin_sec=MANUAL_PIN_SEC if manual_pin else None,
            )
            self._recovery_wake.set()
            prev_pinned_count = count_pinned_sessions_by_account(self._prefs_path).get(prev_active["id"], 0)
            if prev_in_flight == 0 and prev_pinned_count == 0:
                with prev_rt.lifecycle_lock:
                    with prev_rt.state_lock:
                        still_idle = prev_rt.in_flight_turns == 0
                    if still_idle:
                        self._clear_account_connection_locked(runtime=prev_rt)
            next_rt = self._runtime_for(target["id"])
            if next_rt is not prev_rt:
                # Preserve next_rt's own per-account quota pause state & cache; only force fresh live identity check.
                with next_rt.state_lock:
                    next_rt.live_quota_identity = None
                    next_rt.pending_rotation_after_drain = None
        return {
            "ok": True,
            "active_account": target,
            "pool": self.get_accounts_status(),
        }

    def _set_quota_guard_state_locked(
        self,
        state: dict[str, Any] | None,
        *,
        runtime: AccountRuntime | None = None,
    ) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        with rt.state_lock:
            rt.quota_guard_state = state
        self._save_quota_guard_disk_state(state, runtime=rt)

    def _clear_account_connection_locked(self, *, runtime: AccountRuntime | None = None) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        self._reset_connection_locked(runtime=rt)
        self._clear_account_quota_locked(runtime=rt)

    def _clear_account_quota_locked(self, *, runtime: AccountRuntime | None = None) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        with rt.state_lock:
            rt.quota_cache = None
            rt.live_quota_identity = None
            rt.pending_rotation_after_drain = None
        self._set_quota_guard_state_locked(None, runtime=rt)

    def _retire_account_id_if_referenced(self, account_id: str) -> None:
        pinned_counts = count_pinned_sessions_by_account(self._prefs_path)
        has_open_decision = False
        try:
            has_open_decision = self._decision_store().has_open_decision_for_account(account_id)
        except Exception:
            pass
        if pinned_counts.get(account_id, 0) > 0 or has_open_decision:
            self.account_pool.retire_account_id(account_id)

    def remove_account(self, account_id: str) -> dict[str, Any]:
        with self._lifecycle_lock:
            rt = self.runtime_registry.peek(account_id)
            if rt is not None:
                with rt.state_lock:
                    running_turns = rt.in_flight_turns
                if running_turns > 0:
                    raise RuntimeError(
                        f"Cannot remove Codex account '{account_id}' while {running_turns} turn(s) are still running."
                    )
            prefs = self.get_prefs()
            existing = self.account_pool.normalize_accounts(prefs.get("codex_accounts"))
            if len(existing) <= 1:
                raise ValueError("Cannot remove the last remaining Codex account.")
            remaining = [a for a in existing if a["id"] != account_id]
            if len(remaining) == len(existing):
                raise ValueError(f"Unknown Codex account id: {account_id!r}")
            self.set_prefs({"codex_accounts": remaining})
            self._retire_account_id_if_referenced(account_id)
            if rt is not None:
                with rt.lifecycle_lock:
                    self._clear_account_connection_locked(runtime=rt)
        return {"ok": True, "removed_id": account_id, "pool": self.get_accounts_status()}

    def update_account_config(
        self,
        account_id: str,
        *,
        enabled: bool | None = None,
        priority: int | None = None,
        auto_switch_enabled: bool | None = None,
    ) -> dict[str, Any]:
        with self._lifecycle_lock:
            prefs = self.get_prefs()
            existing = self.account_pool.normalize_accounts(prefs.get("codex_accounts"))
            found = False
            updated = []
            for acc in existing:
                if acc["id"] == account_id:
                    found = True
                    next_acc = dict(acc)
                    if enabled is not None:
                        if not isinstance(enabled, bool):
                            raise ValueError("enabled must be a boolean.")
                        next_acc["enabled"] = enabled
                    if priority is not None:
                        if type(priority) is not int or not 1 <= priority <= 99:
                            raise ValueError("priority must be an integer between 1 and 99.")
                        next_acc["priority"] = priority
                    if auto_switch_enabled is not None:
                        if not isinstance(auto_switch_enabled, bool):
                            raise ValueError("auto_switch_enabled must be a boolean.")
                        next_acc["auto_switch_enabled"] = auto_switch_enabled
                    updated.append(next_acc)
                else:
                    updated.append(acc)
            if not found:
                raise ValueError(f"Unknown Codex account id: {account_id!r}")
            self.set_prefs({"codex_accounts": updated})
        return {"ok": True, "pool": self.get_accounts_status()}

    def set_account_enabled(self, account_id: str, enabled: bool) -> dict[str, Any]:
        return self.update_account_config(account_id, enabled=enabled)

    def rotate_next_account(
        self,
        *,
        force: bool = False,
        prefer_highest_quota: bool = False,
        require_auth: bool = False,
        manual_pin: bool = False,
    ) -> dict[str, Any]:
        prefs = self.get_prefs()
        configured = prefs.get("codex_accounts")
        threshold, _, _ = effective_codex_guard_threshold(prefs)
        active = self.account_pool.get_active_account(configured)
        next_acc = self.account_pool.pick_next_available_account(
            configured,
            exclude_ids={active["id"]},
            prefer_highest_quota=prefer_highest_quota,
            min_remaining_percent=threshold,
        )
        if next_acc is None:
            raise RuntimeError("No other healthy enabled Codex account is currently available to rotate to.")
        return self.switch_account(
            next_acc["id"], force=force, require_auth=require_auth, manual_pin=manual_pin,
        )

    def switch_to_best_account(
        self,
        *,
        force: bool = False,
        require_auth: bool = False,
        manual_pin: bool = False,
    ) -> dict[str, Any]:
        return self.rotate_next_account(
            force=force, prefer_highest_quota=True, require_auth=require_auth, manual_pin=manual_pin,
        )

    def _build_local_wrapup_summary(
        self,
        *,
        cwd: str | None,
        thread_id: str | None,
        steps: list[dict[str, Any]] | None,
        changed_files: list[dict[str, str]] | None,
        prompt_preview: str = "",
    ) -> str:
        files_list = [f.get("path") for f in (changed_files or []) if isinstance(f, dict) and f.get("path")]
        if not files_list and cwd and os.path.isdir(cwd):
            try:
                status_map = get_git_status_map(cwd) or {}
                files_list = sorted(status_map.keys())
            except Exception:
                files_list = []
        step_items = [str(s.get("label") or "").strip() for s in (steps or []) if isinstance(s, dict) and s.get("label")]
        parts: list[str] = []
        if step_items:
            parts.append(f"已完成 {len(step_items)} 步（最近：{step_items[-1][:80]}）")
        else:
            parts.append("在派发前或首步前触发额度退回（尚无已完成步骤）")
        if files_list:
            shown = ", ".join(files_list[:6])
            more = f" 等 {len(files_list)} 个文件" if len(files_list) > 6 else f"（共 {len(files_list)} 个文件）"
            parts.append(f"工作区变更：{shown}{more}")
        else:
            parts.append("工作区暂无未提交文件改动")
        if thread_id:
            parts.append(f"线程：{thread_id}")
        return "；".join(parts) + "。由反重力接手总结收尾并继续剩余任务。"

    def _can_run_reserved_codex_wrapup(self, prefs: dict[str, Any]) -> bool:
        if getattr(self._job_context, "in_wrapup", False) or self._shutdown_signal.done():
            return False
        _, _, reserve = effective_codex_guard_threshold(prefs)
        if reserve <= 0:
            return False
        with self._lifecycle_lock:
            active = self.account_pool.get_active_account(prefs.get("codex_accounts"), persist=False)
            with self._state_lock:
                pause = dict(self._quota_guard_state or {})
                quota = dict(self._quota_cache[1]) if self._quota_cache else {}
        if pause.get("reason") in _HARD_QUOTA_REASONS:
            return False
        if quota.get("available") is True and quota.get("account_id", active["id"]) == active["id"]:
            if quota.get("ordinary_usage_allowed") is False:
                return False
            p5h = (quota.get("primary") or {}).get("remaining_percent")
            p7d = (quota.get("secondary") or {}).get("remaining_percent")
            if type(p7d) in (int, float) and p7d <= 0:
                return False
            if type(p5h) in (int, float) and p5h > 0:
                return True
        return False

    def _perform_handback_wrapup(
        self,
        *,
        prefs: dict[str, Any],
        cwd: str | None = None,
        thread_id: str | None = None,
        call_id: str | None = None,
        job_id: str | None = None,
        session_key: str | None = None,
        steps: list[dict[str, Any]] | None = None,
        changed_files: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        prior = (
            self.telemetry.get_active_call(call_id)
            if call_id
            else None
        ) or self.telemetry.find_latest_call(call_id=call_id, job_id=job_id, session_key=session_key) or {}
        eff_cwd = cwd or prior.get("cwd") or None
        eff_tid = thread_id or prior.get("thread_id") or None
        eff_steps = steps if steps is not None else (prior.get("steps") or [])
        eff_files = changed_files if changed_files is not None else (prior.get("changed_files") or [])
        local_summary = self._build_local_wrapup_summary(
            cwd=eff_cwd,
            thread_id=eff_tid,
            steps=eff_steps,
            changed_files=eff_files,
            prompt_preview=str(prior.get("prompt_preview") or ""),
        )
        requested_owner = "codex" if prefs.get("handback_wrapup_owner") == "codex" else "antigravity"
        _, _, reserve_pct = effective_codex_guard_threshold(prefs)
        if requested_owner == "antigravity":
            return {
                "owner": "antigravity",
                "requested_owner": "antigravity",
                "used_reserved_quota": False,
                "reserve_percent": 0.0,
                "summary": local_summary,
                "directive": "Inspect git status/diff and confirm wrap-up of Codex's completed work before continuing remaining tasks locally in Antigravity (0% Codex reserve required).",
            }

        if eff_cwd and not is_external_thread_id(eff_tid) and os.path.isdir(eff_cwd) and self._can_run_reserved_codex_wrapup(prefs):
            prev_flag = getattr(self._job_context, "in_wrapup", False)
            self._job_context.in_wrapup = True
            try:
                wrap_model, _ = self._resolve_execution_options(
                    None, "low", stage="review", prefs=prefs, allow_high_cost_model=False,
                )
                wrap_prompt = (
                    "当前任务因触及常规额度护栏即将交回 Antigravity 继续执行。"
                    "请仅基于当前上下文做极简只读收尾总结（不超过 4 句中文，禁止修改任何文件）："
                    "1) 已完成的改动/结论；2) 已修改或涉及的文件；3) 需由 Antigravity 接手继续的剩余事项。"
                )
                turn_res = self._execute_turn(
                    prompt=wrap_prompt,
                    cwd=eff_cwd,
                    sandbox="read-only",
                    model=wrap_model,
                    reasoning_effort="low",
                    thread_id=eff_tid,
                    timeout_sec=35.0,
                    session_key=session_key or prefs.get("session_key"),
                    stage="review",
                )
                codex_text = str(turn_res.get("text") or "").strip()
                if codex_text:
                    return {
                        "owner": "codex",
                        "requested_owner": "codex",
                        "used_reserved_quota": True,
                        "reserve_percent": reserve_pct,
                        "summary": codex_text[:1200],
                        "directive": "Codex completed read-only wrap-up using reserved quota; continue remaining work locally in Antigravity from this summary.",
                    }
            except Exception as wrap_exc:
                logging.warning("Reserved Codex wrap-up degraded to local Antigravity wrap-up: %s", wrap_exc)
            finally:
                self._job_context.in_wrapup = prev_flag

        return {
            "owner": "antigravity",
            "requested_owner": "codex",
            "fallback_reason": "no_remaining_wrapup_quota",
            "used_reserved_quota": False,
            "reserve_percent": reserve_pct,
            "summary": local_summary,
            "directive": "Reserved Codex wrap-up quota was unavailable (hard limit); Antigravity must summarize completed work from git status/diff before continuing locally.",
        }

    def _finish_failed_or_quota_call(
        self,
        call_id: str,
        *,
        exc: BaseException,
        duration_ms: int,
        prefs: dict[str, Any],
        cwd: str | None = None,
        thread_id: str | None = None,
        changed_files: list[dict[str, str]] | None = None,
        diff_stat: str = "",
        execution_track: str | None = None,
        track_reasons: list[str] | None = None,
    ) -> dict[str, Any]:
        disp = getattr(exc, "quota_disposition", None)
        active_snap = self.telemetry.get_active_call(call_id) or {}
        eff_tid = thread_id or active_snap.get("thread_id")
        eff_cwd = cwd or active_snap.get("cwd")
        status = "failed"
        wrapup_summary = ""
        wrapup_owner: str | None = None
        resets_at: int | None = None
        resets_at_iso: str | None = None
        if isinstance(disp, dict):
            raw_reset = disp.get("resets_at")
            resets_at = raw_reset if type(raw_reset) is int else None
            resets_at_iso = disp.get("resets_at_iso") if isinstance(disp.get("resets_at_iso"), str) else None
            action = disp.get("action_required")
            if action == "handback_local":
                status = "handed_back"
                wrapup = self._perform_handback_wrapup(
                    prefs=prefs,
                    cwd=eff_cwd,
                    thread_id=eff_tid,
                    call_id=call_id,
                    steps=active_snap.get("steps"),
                    changed_files=changed_files,
                )
                disp["wrapup"] = wrapup
                wrapup_summary = wrapup["summary"]
                wrapup_owner = wrapup["owner"]
            elif action == "wait_for_reset":
                status = "waiting_reset"
            elif action == "needs_confirmation":
                status = "needs_confirmation"
        return self.telemetry.finish_call(
            call_id,
            status=status,
            duration_ms=duration_ms,
            error=str(exc),
            changed_files=changed_files,
            diff_stat=diff_stat,
            execution_track=execution_track,
            track_reasons=track_reasons,
            wrapup_summary=wrapup_summary,
            wrapup_owner=wrapup_owner,
            resets_at=resets_at,
            resets_at_iso=resets_at_iso,
        )

    @staticmethod
    def _quota_guard_base(
        eff_prefs: dict[str, Any], active_account: dict[str, Any], in_flight: int, threshold: float,
        *, base_threshold: float | None = None, wrapup_reserve: float = 0.0,
    ) -> dict[str, Any]:
        return {
            "active": False,
            "paused": False,
            "strategy_tier": "disabled",
            "threshold_percent": threshold,
            "base_threshold_percent": threshold if base_threshold is None else base_threshold,
            "wrapup_reserve_percent": wrapup_reserve,
            "wrapup_owner": eff_prefs.get("handback_wrapup_owner", DEFAULT_PREFS["handback_wrapup_owner"]),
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
            "cooldown_active": False,
            "next_available_account": None,
            "in_flight_turns": in_flight,
            "exhausted_behavior": eff_prefs.get("quota_exhausted_behavior", DEFAULT_PREFS["quota_exhausted_behavior"]),
        }

    @staticmethod
    def _is_snapshot_recovered_from_pause(
        snapshot: dict[str, Any] | None,
        pause: dict[str, Any] | None,
        threshold: float,
    ) -> bool:
        if not snapshot or snapshot.get("available") is not True or snapshot.get("ordinary_usage_allowed") is False:
            return False
        primary = (snapshot.get("primary") or {}).get("remaining_percent")
        weekly = (snapshot.get("secondary") or {}).get("remaining_percent")
        reason = (pause or {}).get("reason")
        return (
            type(primary) in (int, float) and primary > threshold
            and (reason not in _HARD_QUOTA_REASONS or (type(weekly) in (int, float) and weekly > 0))
        )

    @staticmethod
    def _is_snapshot_fresher_than_pause(
        snapshot: dict[str, Any] | None,
        pause: dict[str, Any] | None,
        *,
        allow_equal_or_unfetched: bool = False,
    ) -> bool:
        if not isinstance(snapshot, dict) or snapshot.get("available") is not True:
            return False
        triggered_at = float((pause or {}).get("triggered_at") or 0)
        fetched_at = float(snapshot.get("fetched_at") or 0)
        if fetched_at > triggered_at:
            return True
        return allow_equal_or_unfetched and (not fetched_at or fetched_at >= triggered_at)

    def _reconcile_persisted_pause_locked(
        self,
        account_id: str,
        snapshot: dict[str, Any] | None,
        *,
        threshold: float,
        runtime: AccountRuntime | None = None,
    ) -> bool:
        """Clear a stale persisted pause when a fresh live snapshot proves the account recovered."""
        rt = runtime if runtime is not None else self._runtime_for(account_id)
        with rt.state_lock:
            pause = dict(rt.quota_guard_state) if rt.quota_guard_state else None
        if not pause or not pause.get("paused") or pause.get("account_id") not in (None, account_id):
            return False
        if (
            self._is_snapshot_fresher_than_pause(snapshot, pause, allow_equal_or_unfetched=True)
            and self._is_snapshot_recovered_from_pause(snapshot, pause, threshold)
        ):
            with rt.state_lock:
                rt.pending_rotation_after_drain = None
            self._set_quota_guard_state_locked(None, runtime=rt)
            return True
        return False

    def is_codex_quota_known_unavailable(self, prefs: dict[str, Any] | None = None, *, session_key: str | None = None) -> bool:
        """Return True only when all enabled Codex accounts are freshly known to have no usable quota."""
        eff_prefs = prefs if prefs is not None else self.get_prefs(session_key=session_key)
        default_engine = eff_prefs.get("execution_engine", "codex")
        bindings = eff_prefs.get("stage_bindings") or {}
        stage_engines = {
            (bindings.get(stage) or {}).get("engine_id") or default_engine
            for stage in ("plan", "execute", "review")
        }
        if not stage_engines.issubset(EXECUTION_ENGINES):
            return False
        threshold, base_threshold, _ = effective_codex_guard_threshold(eff_prefs)
        configured = eff_prefs.get("codex_accounts")
        now = time.time()

        def reset_active(resets_at: Any) -> bool:
            ts = self._parse_reset_timestamp(resets_at)
            return ts is None or ts > now

        def snapshot_exhausted(
            p5h: Any, p7d: Any, r5h: Any, r7d: Any, ordinary_allowed: Any = None,
        ) -> bool:
            if ordinary_allowed is False and reset_active(r7d if r7d is not None else r5h):
                return True
            if type(p7d) in (int, float) and p7d <= 0 and reset_active(r7d):
                return True
            if type(p5h) in (int, float) and p5h <= threshold and reset_active(r5h):
                return True
            return False

        binding, target_account, _ = self._resolve_session_account(
            eff_prefs,
            session_key=session_key or eff_prefs.get("session_key"),
            require_usable=False,
        )
        is_pinned = binding["mode"] == "pinned"
        if self._allow_api_key() and not is_pinned:
            return False
        if is_pinned and (target_account is None or binding["status"] != "ready"):
            return False

        with self._lifecycle_lock:
            pool_status = self.account_pool.build_status(
                configured,
                rotation_enabled=bool(eff_prefs.get("account_rotation_enabled", False)),
                min_remaining_percent=base_threshold,
                effective_min_remaining_percent=threshold,
            )
            active_id = pool_status.get("active_account_id")
            if is_pinned and target_account is not None:
                pinned_id = str(target_account["id"])
                rt = self._runtime_for(pinned_id)
                with rt.state_lock:
                    pause = dict(rt.quota_guard_state or {})
                    quota = dict(rt.quota_cache[1]) if rt.quota_cache else {}
            else:
                pinned_id = None
                with self._state_lock:
                    pause = dict(self._quota_guard_state or {})
                    quota = dict(self._quota_cache[1]) if self._quota_cache else {}

        all_enabled = [
            acc for acc in (pool_status.get("accounts") or [])
            if acc.get("enabled", True) is not False
        ]
        if is_pinned and pinned_id is not None:
            enabled_accounts = [acc for acc in all_enabled if acc.get("id") == pinned_id]
            if not enabled_accounts:
                return False
            focus_id = pinned_id
        else:
            enabled_accounts = all_enabled
            focus_id = active_id

        matched_focus_live = (
            quota.get("available") is True
            and quota.get("account_id", focus_id) == focus_id
        )
        pause_superseded = bool(
            pause.get("paused")
            and pause.get("account_id") in (None, focus_id)
            and matched_focus_live
            and self._is_snapshot_fresher_than_pause(quota, pause)
            and self._is_snapshot_recovered_from_pause(quota, pause, threshold)
        )
        pause_active = bool(
            pause.get("paused")
            and pause.get("account_id") in (None, focus_id)
            and not pause_superseded
            and reset_active(pause.get("resets_at"))
        )
        if not enabled_accounts:
            return pause_active

        for acc in enabled_accounts:
            is_focus = bool(
                (is_pinned and acc.get("id") == pinned_id)
                or (not is_pinned and (acc.get("is_active") or acc.get("id") == active_id))
            )
            if is_focus and pause_active:
                continue
            matched_live = (
                is_focus
                and quota.get("available") is True
                and quota.get("account_id", focus_id) == acc.get("id")
            )
            if matched_live:
                primary = quota.get("primary") or {}
                secondary = quota.get("secondary") or {}
                p5h, r5h = primary.get("remaining_percent"), primary.get("resets_at")
                p7d, r7d = secondary.get("remaining_percent"), secondary.get("resets_at")
                ordinary = quota.get("ordinary_usage_allowed")
            else:
                p5h, r5h = acc.get("primary_remaining_percent"), acc.get("resets_at")
                p7d, r7d = acc.get("secondary_remaining_percent"), acc.get("secondary_resets_at")
                ordinary = None
            if not snapshot_exhausted(p5h, p7d, r5h, r7d, ordinary):
                return False
        return True

    def _read_cached_quota_guard(self, prefs: dict[str, Any]) -> dict[str, Any]:
        """Describe cached quota without refreshing, reconciling accounts or enforcing a pause."""
        threshold, base_threshold, wrapup_reserve = effective_codex_guard_threshold(prefs)
        binding, target_account, _ = self._resolve_session_account(
            prefs, session_key=prefs.get("session_key"), require_usable=False,
        )
        is_pinned = binding["mode"] == "pinned"
        if is_pinned and (target_account is None or binding["status"] != "ready"):
            acc_id = binding.get("pinned_account_id") or "unknown"
            acc_label = binding.get("effective_account_label") or acc_id
            base = self._quota_guard_base(
                prefs, {"id": acc_id, "label": acc_label}, 0, threshold,
                base_threshold=base_threshold, wrapup_reserve=wrapup_reserve,
            )
            base.update(
                active=True,
                paused=True,
                strategy_tier="paused_antigravity_only",
                reason="pinned_account_unavailable",
                binding_mode="pinned",
                account_binding=binding,
                message=f"Pinned Codex account '{acc_id}' is unavailable ({binding['status']}).",
            )
            return base
        with self._lifecycle_lock:
            account = target_account or self.account_pool.get_active_account(prefs.get("codex_accounts"), persist=False)
            rt = self._runtime_for(str(account["id"]))
            with rt.state_lock:
                in_flight = rt.in_flight_turns
                pause = dict(rt.quota_guard_state or {})
                quota = rt.quota_cache[1] if rt.quota_cache else {}

        guard = self._quota_guard_base(
            prefs, account, in_flight, threshold,
            base_threshold=base_threshold, wrapup_reserve=wrapup_reserve,
        )
        guard["binding_mode"] = binding["mode"]
        guard["account_binding"] = binding
        if not prefs["codex_enabled"]:
            guard["reason"] = "codex_disabled"
            return guard
        if self._allow_api_key() and not is_pinned:
            guard.update(strategy_tier="api_key", reason="api_key")
            return guard

        guard.update(active=True, strategy_tier="unknown")
        now = time.time()
        matched_live = quota.get("available") is True and quota.get("account_id", account["id"]) == account["id"]
        pause_superseded = bool(
            pause.get("paused")
            and pause.get("account_id") in (None, account["id"])
            and matched_live
            and self._is_snapshot_fresher_than_pause(quota, pause)
            and self._is_snapshot_recovered_from_pause(quota, pause, threshold)
        )
        if pause.get("paused") and pause.get("account_id") in (None, account["id"]) and not pause_superseded:
            guard.update(
                paused=True, reason=pause.get("reason") or "5h_quota_low",
                primary_remaining_percent=pause.get("primary_remaining_percent"),
                primary_used_percent=pause.get("primary_used_percent"),
                triggered_at=pause.get("triggered_at"), reset_estimated=pause.get("reset_estimated", False),
            )
            reset = self._parse_reset_timestamp(pause.get("resets_at"))
        elif matched_live:
            primary = quota.get("primary") or {}
            secondary = quota.get("secondary") or {}
            remaining = primary.get("remaining_percent")
            used = primary.get("used_percent")
            weekly = secondary.get("remaining_percent")
            reset = self._parse_reset_timestamp(primary.get("resets_at"))
            weekly_reset = self._parse_reset_timestamp(secondary.get("resets_at"))
            guard.update(
                strategy_tier="normal",
                primary_remaining_percent=remaining if type(remaining) in (int, float) else None,
                primary_used_percent=used if type(used) in (int, float) else None,
            )
            if type(weekly) in (int, float) and weekly <= 0 and (weekly_reset is None or weekly_reset > now):
                guard.update(paused=True, reason="weekly_quota_exhausted")
                reset = weekly_reset
            elif quota.get("ordinary_usage_allowed") is False:
                guard.update(paused=True, reason="ordinary_usage_blocked")
            elif type(remaining) in (int, float) and remaining <= threshold:
                guard.update(paused=True, reason="5h_quota_low")
        else:
            return guard

        if guard["paused"]:
            guard["strategy_tier"] = "paused_antigravity_only"
        if reset is not None:
            guard.update(
                resets_at=int(reset), resets_at_iso=datetime.fromtimestamp(int(reset), tz=timezone.utc).isoformat(),
                seconds_until_reset=max(0, int(reset - now)),
            )
        if guard["paused"] and not is_pinned:
            guard = self._apply_pool_recovery_reset(
                prefs, guard, active_account_id=str(account["id"]),
                binding_mode=binding["mode"], threshold=threshold, now_ts=now,
            )
        return guard

    def _apply_pool_recovery_reset(
        self,
        prefs: dict[str, Any],
        state: dict[str, Any],
        *,
        active_account_id: str,
        binding_mode: str,
        threshold: float,
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        """Use the earliest auto-switchable standby reset when it recovers before the active account."""
        if binding_mode == "pinned" or not prefs.get("account_rotation_enabled", True):
            return state
        now = time.time() if now_ts is None else now_ts
        earliest = self.account_pool.earliest_recoverable_reset(
            prefs.get("codex_accounts"),
            active_account_id=active_account_id,
            min_remaining_percent=threshold,
            now_ts=now,
        )
        if not earliest or not earliest.get("is_standby"):
            return state
        active_ts = self._parse_reset_timestamp(state.get("resets_at"))
        active_trusted = active_ts is not None and not state.get("reset_estimated", False) and active_ts > now
        if active_trusted and earliest["resets_at"] >= int(active_ts):
            return state
        updated = dict(state)
        updated.update(
            active_resets_at=int(active_ts) if active_ts is not None else state.get("resets_at"),
            active_resets_at_iso=state.get("resets_at_iso"),
            resets_at=earliest["resets_at"],
            resets_at_iso=earliest["resets_at_iso"],
            seconds_until_reset=max(0, int(earliest["resets_at"] - now)),
            reset_estimated=False,
            reset_account_id=earliest["account_id"],
            reset_account_label=earliest["label"],
            reset_is_standby=True,
            recovery_is_weekly=bool(earliest.get("is_weekly")),
        )
        return updated

    def evaluate_quota_guard(
        self,
        *,
        prefs: dict[str, Any] | None = None,
        quota: dict[str, Any] | None = None,
        session_key: str | None = None,
        account_id: str | None = None,
        allow_live_refresh: bool = False,
        _expected_identity: tuple[str, int] | None = None,
        _defer_withdrawal: bool = False,
    ) -> dict[str, Any]:
        """Dynamically evaluate 5h quota boundary; keep running turns finishing, withdraw queued, rotate or pause until 5h reset."""
        eff_prefs = prefs if prefs is not None else self.get_prefs(session_key=session_key)
        in_wrapup = bool(getattr(self._job_context, "in_wrapup", False))
        threshold, base_threshold, wrapup_reserve = effective_codex_guard_threshold(
            eff_prefs, include_wrapup_reserve=not in_wrapup,
        )
        if in_wrapup:
            threshold = 0.0
        configured_accounts = eff_prefs.get("codex_accounts")
        binding, target_account, _target_home = self._resolve_session_account(
            eff_prefs, session_key=session_key, require_usable=False, account_id=account_id, persist_global=True,
        )
        is_pinned = binding["mode"] == "pinned"
        if is_pinned and target_account is None:
            missing_acc = {"id": binding.get("pinned_account_id") or "unknown", "label": binding.get("effective_account_label") or "unknown"}
            base = self._quota_guard_base(
                eff_prefs, missing_acc, 0, threshold,
                base_threshold=base_threshold, wrapup_reserve=wrapup_reserve,
            )
            base.update(
                active=True,
                paused=True,
                strategy_tier="paused_antigravity_only",
                reason="pinned_account_unavailable",
                binding_mode="pinned",
                account_binding=binding,
                message=f"Pinned Codex account '{missing_acc['id']}' is unavailable ({binding['status']}).",
            )
            return base
        assert target_account is not None
        active_account = target_account
        rt = self._runtime_for(active_account["id"])
        with self._lifecycle_lock:
            if _expected_identity is not None and _expected_identity[1] != rt.connection_generation:
                return {"active": False, "paused": False, "strategy_tier": "unknown", "reason": "account_changed"}
            identity = (active_account["id"], rt.connection_generation)
            with rt.state_lock:
                in_flight = rt.in_flight_turns
                persisted = dict(rt.quota_guard_state) if rt.quota_guard_state else None
            current_quota = quota if quota is not None else self.get_cached_rate_limits(
                session_key=session_key, account_id=active_account["id"],
            )
        base = self._quota_guard_base(
            eff_prefs, active_account, in_flight, threshold,
            base_threshold=base_threshold, wrapup_reserve=wrapup_reserve,
        )
        base["binding_mode"] = binding["mode"]
        agy_state = self._agy_availability()
        next_step = (
            "Waiting for quota reset (+60s buffer) to auto-resume."
            if base["exhausted_behavior"] == "wait_for_reset"
            else "Ask the user how to proceed."
            if agy_state != "usable" or base["exhausted_behavior"] == "ask_user"
            else "Antigravity handles tasks locally."
        )

        def paused_view(withdrawn: list[dict[str, Any]] | None = None) -> dict[str, Any]:
            with rt.state_lock:
                base["in_flight_turns"] = rt.in_flight_turns
            rotation = "none"
            if not is_pinned:
                if base["cooldown_active"]:
                    rotation = "waiting_cooldown"
                    base["message"] = "A healthy Codex standby is waiting for the rotation cooldown to end."
                elif base["can_rotate"]:
                    rotation = "ready_to_rotate"
            if rotation == "none":
                pool_resolved = self._apply_pool_recovery_reset(
                    eff_prefs, base, active_account_id=active_account["id"],
                    binding_mode=binding["mode"], threshold=threshold, now_ts=now,
                )
                if pool_resolved is not base:
                    base.update(pool_resolved)
                    base["message"] = (
                        f"Codex quota paused; earliest pool reset at {base['resets_at_iso']} "
                        f"via standby '{base['reset_account_label']}'. {next_step}"
                    )
            base["disposition"] = _build_quota_disposition(
                eff_prefs, base, stage="other", reason=base["reason"],
                rotation_state=rotation, withdrawn_jobs=_withdrawn_jobs_for_session(withdrawn or [], session_key),
                agy_availability=agy_state,
            )
            base["disposition"]["active_account_id"] = active_account["id"]
            base["disposition"]["binding_mode"] = binding["mode"]
            return base

        if _expected_identity is not None and _expected_identity != identity:
            base.update(strategy_tier="unknown", reason="account_changed")
            return base
        if eff_prefs.get("codex_enabled") is False:
            base["reason"] = "codex_disabled"
            return base
        if self._allow_api_key() and not (is_pinned or account_id is not None):
            base["strategy_tier"] = "api_key"
            base["reason"] = "api_key"
            return base

        base["active"] = True
        now = time.time()
        auto_resumed = False

        if persisted and persisted.get("account_id") not in (None, identity[0]):
            persisted = None

        def _identity_matches() -> bool:
            return self._quota_identity_matches_locked(
                identity, configured_accounts,
                account_id=active_account["id"] if (is_pinned or account_id is not None) else None,
                runtime=rt,
            )

        def clear_pause() -> None:
            with self._lifecycle_lock:
                if _identity_matches():
                    with rt.state_lock:
                        rt.pending_rotation_after_drain = None
                    self._set_quota_guard_state_locked(None, runtime=rt)

        def find_rotation(pause: dict[str, Any]) -> dict[str, Any] | None:
            if is_pinned or active_account["id"] != self._global_account_id(eff_prefs):
                return None
            with self._lifecycle_lock:
                if not _identity_matches():
                    return None
                current_prefs = self.get_prefs(session_key=session_key)
                candidate = self._find_quota_rotation(
                    current_prefs, min_remaining_percent=threshold,
                    allow_tail_fallback=self._allows_tail_fallback(pause),
                )
                if candidate is not None:
                    base.update(
                        can_rotate=True, next_available_account=candidate["id"],
                        cooldown_active=bool(candidate.get("cooldown_active")),
                    )
                return candidate

        def quota_recovered(snapshot: dict[str, Any] | None, pause: dict[str, Any]) -> bool:
            return self._is_snapshot_recovered_from_pause(snapshot, pause, threshold)

        def persisted_view(pause: dict[str, Any]) -> dict[str, Any]:
            next_acc = find_rotation(pause)
            reset = self._parse_reset_timestamp(pause.get("resets_at"))
            reset_ts = int(reset) if reset is not None and reset > now else None
            resets_iso = datetime.fromtimestamp(reset_ts, tz=timezone.utc).isoformat() if reset_ts is not None else None
            base.update(
                paused=True, strategy_tier="paused_antigravity_only",
                primary_remaining_percent=pause.get("primary_remaining_percent", base["primary_remaining_percent"]),
                primary_used_percent=pause.get("primary_used_percent", base["primary_used_percent"]),
                resets_at=reset_ts, resets_at_iso=resets_iso, reset_estimated=pause.get("reset_estimated", False),
                seconds_until_reset=max(0, int(reset_ts - now)) if reset_ts is not None else None,
                triggered_at=pause.get("triggered_at"), reason=pause.get("reason") or "5h_quota_low",
                message=(
                    f"Next healthy account '{next_acc['label']}' ready for rotation."
                    if next_acc else f"Codex quota paused until {resets_iso or 'unknown'}. {next_step}"
                ),
            )
            return paused_view()

        # Reset timestamps may prompt a refresh. Only a new usable reading clears a hard block.
        if persisted and persisted.get("paused"):
            rec_resets = self._parse_reset_timestamp(persisted.get("resets_at"))
            triggered_at = float(persisted.get("triggered_at") or 0)
            expired = rec_resets is not None and now >= rec_resets
            hard_block = persisted.get("reason") in _HARD_QUOTA_REASONS
            fetched_at = float((current_quota or {}).get("fetched_at") or 0)
            fresh = fetched_at > triggered_at or (quota is not None and (not fetched_at or fetched_at >= triggered_at))
            threshold_lowered_unlock = (
                persisted.get("reason") == "5h_quota_low"
                and type(persisted.get("primary_remaining_percent")) in (int, float)
                and float(persisted["primary_remaining_percent"]) > threshold
            )
            recovered = threshold_lowered_unlock or (fresh and quota_recovered(current_quota, persisted))
            if not recovered and expired and allow_live_refresh:
                refreshed = self._fetch_rate_limits_live(
                    _defer_withdrawal=_defer_withdrawal,
                    session_key=session_key,
                    runtime=rt,
                    account_id=active_account["id"],
                    binding_mode=binding["mode"],
                )
                if refreshed.get("available"):
                    current_quota = refreshed
                    recovered = quota_recovered(refreshed, persisted)
            if recovered or (expired and not hard_block and not allow_live_refresh):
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
            low_weekly = type(sec_rem) in (int, float) and sec_rem <= 0 and (sec_resets is None or sec_resets > now)
            prior_reason = persisted.get("reason") if persisted and persisted.get("paused") else None
            if prior_reason in _HARD_QUOTA_REASONS and not low_weekly:
                # A fresh credit inventory is valid even when a partial window cannot clear a hard pause.
                if quota is not None and "reset_credits" in current_quota:
                    self.account_pool.update_runtime(identity[0], {
                        "reset_credits_available": current_quota.get("reset_credits_available"),
                        "reset_credits": current_quota["reset_credits"],
                        "reset_eligible_hint": current_quota.get("reset_eligible_hint"),
                        "credits_checked_at": current_quota.get("credits_checked_at", current_quota.get("fetched_at")),
                    })
                return persisted_view(persisted)
            if low_5h or low_weekly or ordinary_blocked:
                effective_resets = int(resets_ts) if resets_ts is not None else int(now + 5 * 3600)
                reset_estimated = resets_ts is None
                if persisted and persisted.get("resets_at") and (resets_ts is None or resets_ts <= now):
                    rec_ts = self._parse_reset_timestamp(persisted.get("resets_at"))
                    if rec_ts is not None and rec_ts > now and persisted.get("reason") != "weekly_quota_exhausted":
                        effective_resets = int(rec_ts)
                        reset_estimated = persisted.get("reset_estimated", False)
                guard_resets = (
                    (int(sec_resets) if sec_resets is not None else None)
                    if low_weekly
                    else effective_resets
                )
                reset_estimated = (reset_estimated and not low_weekly) if guard_resets is not None else True
                resets_iso = datetime.fromtimestamp(guard_resets, tz=timezone.utc).isoformat() if guard_resets is not None else None
                triggered_ts = int(persisted.get("triggered_at") or now) if persisted else int(now)
                reason = "weekly_quota_exhausted" if low_weekly else "ordinary_usage_blocked" if ordinary_blocked else "5h_quota_low"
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
                    if not _identity_matches():
                        base.update(strategy_tier="unknown", reason="account_changed")
                        return base
                    self._set_quota_guard_state_locked(new_state, runtime=rt)
                    self.account_pool.record_account_quota(
                        identity[0],
                        primary_remaining=base["primary_remaining_percent"],
                        primary_used=base["primary_used_percent"],
                        secondary_remaining=sec_win.get("remaining_percent"),
                        secondary_used=sec_win.get("used_percent"),
                        secondary_resets_at=int(sec_resets) if sec_resets is not None else None,
                        reset_credits_available=current_quota.get("reset_credits_available"),
                        reset_credits=current_quota.get("reset_credits"),
                        reset_eligible_hint=current_quota.get("reset_eligible_hint"),
                        credits_checked_at=current_quota.get("credits_checked_at", current_quota.get("fetched_at")),
                        resets_at=effective_resets,
                        plan_type=current_quota.get("plan_type"),
                        paused=True,
                        reason=reason,
                        triggered_at=triggered_ts,
                        primary_reset_trusted=resets_ts is not None and effective_resets == int(resets_ts),
                    )
                    next_acc = find_rotation(new_state)
                    if next_acc is None:
                        calibrating = (
                            not is_pinned
                            and active_account["id"] == self._global_account_id(eff_prefs)
                            and self._has_inflight_calibration_locked(eff_prefs, threshold=threshold)
                        )
                        if not calibrating:
                            with rt.state_lock:
                                rt.pending_rotation_after_drain = None
                        if not _defer_withdrawal and not calibrating:
                            withdrawn = self.withdraw_queued_jobs(
                                reason=reason, resets_at=guard_resets, resets_at_iso=resets_iso, account_id=identity[0],
                                reset_estimated=reset_estimated,
                                _agy_availability=agy_state,
                            )
                base.update(
                    {
                        "paused": True,
                        "strategy_tier": "paused_antigravity_only",
                        "resets_at": guard_resets,
                        "resets_at_iso": resets_iso,
                        "reset_estimated": reset_estimated,
                        "seconds_until_reset": max(0, int(guard_resets - now)) if guard_resets is not None else None,
                        "triggered_at": triggered_ts,
                        "reason": reason,
                        "message": (
                            ("Codex weekly quota exhausted. " if low_weekly else
                             f"Codex 5h quota remaining {base['primary_remaining_percent']}% (<= {threshold:g}%). ")
                            + (
                                f"Next healthy account '{next_acc['label']}' ready for rotation."
                                if next_acc
                                else f"Codex calls paused until reset ({resets_iso or 'unknown'}). {next_step}"
                            )
                        ),
                    }
                )
                return paused_view(withdrawn)

            if persisted and persisted.get("paused"):
                return persisted_view(persisted)

            # Active and above stop threshold.
            resets_int = int(resets_ts) if resets_ts is not None else None
            resets_iso = datetime.fromtimestamp(resets_int, tz=timezone.utc).isoformat() if resets_int is not None else None
            sec_used = sec_win.get("used_percent")
            with self._lifecycle_lock:
                if not _identity_matches():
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
                    reset_credits=current_quota.get("reset_credits"),
                    reset_eligible_hint=current_quota.get("reset_eligible_hint"),
                    credits_checked_at=current_quota.get("credits_checked_at", current_quota.get("fetched_at")),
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

        if persisted and persisted.get("paused"):
            return persisted_view(persisted)

        base["strategy_tier"] = "unknown"
        base["auto_resumed"] = auto_resumed
        return base

    def _load_quota_disk_cache(self, *, runtime: AccountRuntime | None = None) -> None:
        rt = runtime if runtime is not None else self._global_runtime()
        paths = [rt.quota_cache_path]
        if rt.account_id == self._global_account_id():
            paths.append(self._quota_cache_path)
        for path in paths:
            try:
                if not path.is_file():
                    continue
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("available"):
                    if not isinstance(data.get("account_id"), str) or data.get("account_id") != rt.account_id:
                        continue
                    age = max(0.0, time.time() - float(data.get("fetched_at") or 0))
                    rt.quota_cache = (time.monotonic() - age, data)
                    return
            except (OSError, ValueError):
                pass

    def _save_quota_disk_cache(
        self,
        payload: dict[str, Any],
        *,
        runtime: AccountRuntime | None = None,
    ) -> None:
        if not payload.get("available"):
            return
        rt = runtime if runtime is not None else self._global_runtime()
        targets = [rt.quota_cache_path]
        if rt.account_id == self._global_account_id():
            targets.append(self._quota_cache_path)
        for path in targets:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass

    def get_cached_rate_limits(
        self,
        *,
        session_key: str | None = None,
        account_id: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lifecycle_lock:
            prefs = self.get_prefs(session_key=session_key)
            binding, target_acc, _ = self._resolve_session_account(
                prefs, session_key=session_key, require_usable=False, account_id=account_id,
            )
            if binding["mode"] == "pinned" and target_acc is None:
                return None
            eff_id = str(target_acc["id"]) if target_acc is not None else self._global_account_id(prefs)
            if self._allow_api_key() and binding["mode"] != "pinned":
                return {
                    "available": False,
                    "mode": "api_key",
                    "reason": "API Key billing mode has no 5h/weekly subscription window.",
                    "primary": None,
                    "secondary": None,
                    "plan_type": None,
                    "reset_credits_available": 0,
                    "account_id": eff_id,
                }
            rt = self._runtime_for(eff_id)
            with rt.state_lock:
                cached = rt.quota_cache
            if cached is not None and cached[1].get("account_id", eff_id) == eff_id:
                return {**cached[1], "account_id": eff_id}
            return None

    def _exhausted_quota_wait_until(
        self, payload: dict[str, Any] | None, now_ts: float | None = None
    ) -> float | None:
        """Return the recorded reset timestamp if quota is exhausted and reset has not arrived yet."""
        if not isinstance(payload, dict) or not payload.get("available"):
            return None
        now = time.time() if now_ts is None else now_ts
        secondary = payload.get("secondary") if isinstance(payload.get("secondary"), dict) else {}
        primary = payload.get("primary") if isinstance(payload.get("primary"), dict) else {}
        guard = payload.get("quota_guard") if isinstance(payload.get("quota_guard"), dict) else {}

        sec_rem = secondary.get("remaining_percent")
        sec_resets = self._parse_reset_timestamp(secondary.get("resets_at"))
        guard_resets = self._parse_reset_timestamp(
            guard.get("active_resets_at") if guard.get("reset_is_standby") else guard.get("resets_at")
        )
        if type(sec_rem) in (int, float) and sec_rem <= 0:
            ref_resets = sec_resets if sec_resets is not None else (
                guard_resets if guard.get("reason") == "weekly_quota_exhausted" else None
            )
            if ref_resets is not None and now < ref_resets:
                return ref_resets
            return None

        pri_rem = primary.get("remaining_percent")
        pri_resets = self._parse_reset_timestamp(primary.get("resets_at"))
        if type(pri_rem) in (int, float) and pri_rem <= 0:
            if pri_resets is not None and now < pri_resets:
                return pri_resets
            return None

        if payload.get("ordinary_usage_allowed") is False:
            ref_resets = guard_resets or sec_resets or pri_resets
            if ref_resets is not None and now < ref_resets:
                return ref_resets
        return None

    def _exhausted_quota_next_probe_at(
        self, payload: dict[str, Any] | None, now_ts: float | None = None
    ) -> float | None:
        """Return the next automatic probe timestamp while quota is exhausted before its reset.

        Throttles exhausted polling to EXHAUSTED_QUOTA_PROBE_INTERVAL_SEC (15m) so background
        polling stays quiet without blinding unannounced silent-reset detection, while still
        refreshing immediately once the recorded reset timestamp arrives.
        """
        wait_until = self._exhausted_quota_wait_until(payload, now_ts=now_ts)
        if wait_until is None:
            return None
        fetched_at = payload.get("fetched_at") if isinstance(payload, dict) else None
        fetched_ts = float(fetched_at) if isinstance(fetched_at, (int, float)) else None
        if fetched_ts is None or fetched_ts <= 0:
            return None
        return min(wait_until, fetched_ts + EXHAUSTED_QUOTA_PROBE_INTERVAL_SEC)

    def _attach_quota_refresh_hint(
        self, payload: dict[str, Any], now_ts: float | None = None
    ) -> dict[str, Any]:
        next_probe = self._exhausted_quota_next_probe_at(payload, now_ts=now_ts)
        if next_probe is not None:
            payload["next_auto_refresh_at"] = int(math.ceil(next_probe))
        else:
            payload.pop("next_auto_refresh_at", None)
        return payload

    def _is_quota_window_expired(self, payload: dict[str, Any] | None, now_ts: float | None = None) -> bool:
        """Return True if a cached 5h or weekly window has passed its reset timestamp since fetched_at."""
        if not isinstance(payload, dict) or not payload.get("available"):
            return False
        now = time.time() if now_ts is None else now_ts
        if self._exhausted_quota_wait_until(payload, now_ts=now) is not None:
            return False
        fetched_at = payload.get("fetched_at")
        fetched_ts = float(fetched_at) if isinstance(fetched_at, (int, float)) else None
        for key in ("primary", "secondary"):
            win = payload.get(key)
            if not isinstance(win, dict):
                continue
            resets_ts = self._parse_reset_timestamp(win.get("resets_at"))
            if resets_ts is not None and now >= resets_ts:
                if fetched_ts is None or fetched_ts <= resets_ts:
                    return True
        return False

    def _record_probed_account_quota_locked(
        self,
        account_id: str,
        payload: dict[str, Any],
        *,
        threshold: float,
    ) -> None:
        """Apply the same pause rules to live and one-shot quota observations."""
        if not payload.get("available"):
            return
        primary = payload.get("primary") or {}
        sec_win = payload.get("secondary") or {}
        rem = primary.get("remaining_percent")
        used = primary.get("used_percent")
        resets_ts = self._parse_reset_timestamp(primary.get("resets_at"))
        sec_rem = sec_win.get("remaining_percent")
        sec_used = sec_win.get("used_percent")
        sec_resets = self._parse_reset_timestamp(sec_win.get("resets_at"))
        ordinary_blocked = payload.get("ordinary_usage_allowed") is False
        now = time.time()
        low_5h = type(rem) in (int, float) and rem <= threshold
        low_weekly = type(sec_rem) in (int, float) and sec_rem <= 0 and (sec_resets is None or sec_resets > now)
        paused = bool(low_5h or low_weekly or ordinary_blocked)
        reason = (
            "weekly_quota_exhausted"
            if low_weekly
            else "ordinary_usage_blocked"
            if ordinary_blocked
            else "5h_quota_low"
            if low_5h
            else None
        )
        resets_int = int(resets_ts) if resets_ts is not None else None
        recorded = self.account_pool.record_account_quota(
            account_id,
            primary_remaining=rem if type(rem) in (int, float) else None,
            primary_used=used if type(used) in (int, float) else None,
            secondary_remaining=sec_rem if type(sec_rem) in (int, float) else None,
            secondary_used=sec_used if type(sec_used) in (int, float) else None,
            secondary_resets_at=int(sec_resets) if sec_resets is not None else None,
            reset_credits_available=payload.get("reset_credits_available"),
            reset_credits=payload.get("reset_credits"),
            reset_eligible_hint=payload.get("reset_eligible_hint"),
            credits_checked_at=payload.get("credits_checked_at", payload.get("fetched_at")),
            resets_at=resets_int,
            plan_type=payload.get("plan_type"),
            paused=paused,
            reason=reason,
            triggered_at=int(now) if paused else None,
            primary_reset_trusted=resets_int is not None,
        )
        ordinary_allowed = payload.get("ordinary_usage_allowed")
        if recorded.get("ordinary_usage_allowed") != ordinary_allowed:
            self.account_pool.update_runtime(account_id, {"ordinary_usage_allowed": ordinary_allowed})
        if resets_int is not None and hasattr(self, "warmup_manager"):
            try:
                self.warmup_manager.reconcile_observed_reset(
                    account_id,
                    resets_at=resets_int,
                    primary_remaining=rem if type(rem) in (int, float) else None,
                    primary_used=used if type(used) in (int, float) else None,
                    observed_at=int(now),
                    primary_reset_trusted=True,
                )
            except Exception:
                pass

    def _fetch_rate_limits_live(
        self,
        *,
        auto_switch: bool = False,
        _defer_withdrawal: bool = False,
        session_key: str | None = None,
        runtime: AccountRuntime | None = None,
        account_id: str | None = None,
        binding_mode: str | None = None,
    ) -> dict[str, Any]:
        eff_prefs_init = self.get_prefs(session_key=session_key)
        binding, target_acc, target_home = self._resolve_session_account(
            eff_prefs_init,
            session_key=session_key,
            require_usable=False,
            account_id=account_id or (runtime.account_id if runtime is not None else None),
        )
        eff_binding_mode = binding_mode or binding["mode"]
        is_pinned = eff_binding_mode == "pinned"
        if is_pinned and (target_acc is None or binding["status"] != "ready"):
            return {
                "available": False,
                "mode": "unavailable",
                "reason": f"Pinned Codex account '{binding.get('pinned_account_id')}' is {binding['status']}.",
                "primary": None,
                "secondary": None,
                "plan_type": None,
                "reset_credits_available": 0,
                "reset_credits": [],
                "account_id": binding.get("pinned_account_id"),
                "account_binding": binding,
            }
        assert target_acc is not None
        target_id = str(target_acc["id"])
        rt = runtime if runtime is not None else self._runtime_for(target_id)
        identity = None
        refresh_active = False
        with rt.state_lock:
            prev_quota_refreshing = rt.quota_refreshing
            rt.quota_refreshing = True
            refresh_active = True
        try:
            try:
                with rt.lifecycle_lock:
                    self._ensure_runtime_started(rt, codex_home=target_home, is_pinned=is_pinned)
                    identity = (rt.account_id, rt.connection_generation)
                raw = self._call_request("account/rateLimits/read", {}, timeout_sec=15.0, runtime=rt)
                rl = raw.get("rateLimits") or {}
                primary = rl.get("primary")
                secondary = rl.get("secondary")

                def _percent(value: Decimal) -> int | float:
                    return int(value) if value == int(value) else float(value)

                def _fmt_window(win: dict[str, Any] | None) -> dict[str, Any] | None:
                    if not isinstance(win, dict):
                        return None
                    raw_used = win.get("usedPercent")
                    try:
                        value = Decimal(str(raw_used)) if raw_used is not None else None
                    except InvalidOperation:
                        value = None
                    used = None
                    if value is not None and value.is_finite():
                        used = max(Decimal("0"), min(Decimal("100"), value))
                    return {
                        "used_percent": _percent(used) if used is not None else None,
                        "remaining_percent": _percent(Decimal("100") - used) if used is not None else None,
                        "window_minutes": int(win.get("windowDurationMins") or 0),
                        "resets_at": win.get("resetsAt"),
                    }

                fmt_primary = _fmt_window(primary)
                fmt_secondary = _fmt_window(secondary)

                payload: dict[str, Any] = {
                    "available": bool(primary or secondary),
                    "mode": "chatgpt_official",
                    **_reset_credits.parse_rate_limit_reset_credits(
                        raw, primary_used=(fmt_primary or {}).get("used_percent"),
                        secondary_used=(fmt_secondary or {}).get("used_percent"),
                    ),
                    "plan_type": rl.get("planType") or rt.account.get("planType"),
                    "primary": fmt_primary,
                    "secondary": fmt_secondary,
                    "fetched_at": int(time.time()),
                }
            except (OSError, RuntimeError) as exc:
                payload = {
                    "available": False,
                    "mode": "unavailable",
                    "reason": str(exc),
                    "primary": None,
                    "secondary": None,
                    "plan_type": rt.account.get("planType"),
                    "reset_credits_available": 0,
                    "reset_credits": [],
                }

            with self._lifecycle_lock:
                cur_prefs = self.get_prefs(session_key=session_key)
                active_identity = self._quota_identity_locked(
                    cur_prefs.get("codex_accounts"),
                    account_id=target_id if (is_pinned or account_id is not None or runtime is not None) else None,
                    runtime=rt if (is_pinned or account_id is not None or runtime is not None) else None,
                )
                with rt.state_lock:
                    rt.quota_refreshing = prev_quota_refreshing
                    refresh_active = False
                    if identity is not None and (
                        identity != active_identity or identity[1] != rt.connection_generation
                    ):
                        return {
                            "available": False, "mode": "unavailable",
                            "reason": "Codex account changed during quota refresh.",
                            "primary": None, "secondary": None, "reset_credits_available": 0,
                            "account_id": active_identity[0],
                        }
                    payload["account_id"] = active_identity[0]
                    if payload.get("available") or rt.quota_cache is None:
                        rt.quota_cache = (time.monotonic(), payload)
                        rt.live_quota_identity = identity if payload.get("available") else None
        finally:
            if refresh_active:
                with rt.state_lock:
                    rt.quota_refreshing = prev_quota_refreshing

        with self._lifecycle_lock:
            self._save_quota_disk_cache(payload, runtime=rt)
            if payload.get("available"):
                try:
                    accounts = self.account_pool.normalize_accounts(cur_prefs.get("codex_accounts"))
                    acc_row = next((a for a in accounts if a["id"] == active_identity[0]), target_acc)
                    self.tibo_monitor.observe_quota(
                        account_id=active_identity[0],
                        account_fingerprint=self._quota_account_fingerprint(acc_row),
                        account_label=acc_row.get("label"),
                        secondary=payload.get("secondary"),
                        reset_credits_available=payload.get("reset_credits_available"),
                        observed_at=payload.get("fetched_at"),
                        was_manual_reset_credit=bool(rt.reset_credit_redeemed_refresh),
                    )
                except Exception:
                    # Reminder persistence must never interrupt live quota reads or rotation.
                    pass
            guard = self.evaluate_quota_guard(
                prefs=cur_prefs, quota=payload,
                session_key=session_key,
                account_id=active_identity[0] if (is_pinned or account_id is not None) else None,
                _expected_identity=identity,
                _defer_withdrawal=_defer_withdrawal,
            )
            if payload.get("available") and guard.get("reason") == "codex_disabled":
                # Keep persisted pause & active account pool runtime freshly synced even when Codex is disabled.
                eff_threshold = guard["threshold_percent"]
                self._reconcile_persisted_pause_locked(
                    active_identity[0],
                    payload,
                    threshold=eff_threshold,
                    runtime=rt,
                )
                self._record_probed_account_quota_locked(
                    active_identity[0],
                    payload,
                    threshold=eff_threshold,
                )
            rotated_to: str | None = None
            allow_global_switch = (
                auto_switch
                and not is_pinned
                and account_id is None
                and not rt.reset_credit_in_progress
                and active_identity[0] == self._global_account_id(cur_prefs)
            )
            if allow_global_switch:
                if guard.get("paused") and guard.get("can_rotate") and not guard.get("cooldown_active"):
                    if self._try_rotate_to_next_healthy_account():
                        rotated_to = self.account_pool.get_active_account(self.get_prefs().get("codex_accounts"))["id"]
                elif payload.get("available"):
                    if self._maybe_proactive_rotate_earliest_reset():
                        rotated_to = self.account_pool.get_active_account(self.get_prefs().get("codex_accounts"))["id"]
            result_payload = {**payload, "quota_guard": guard}
            self._attach_quota_refresh_hint(result_payload)
            if rotated_to and rotated_to != payload.get("account_id"):
                result_payload["rotated_to_account_id"] = rotated_to
            return result_payload

    def get_rate_limits(
        self,
        *,
        force: bool = False,
        session_key: str | None = None,
        account_id: str | None = None,
        _defer_withdrawal: bool = False,
        auto_switch: bool | None = None,
    ) -> dict[str, Any]:
        """Read official 5h/weekly rate limits with real-time post-reset calibration and SWR cache."""
        now = time.monotonic()
        prefs = self.get_prefs(session_key=session_key)
        binding, target_acc, _ = self._resolve_session_account(
            prefs, session_key=session_key, require_usable=False, account_id=account_id,
        )
        is_pinned = binding["mode"] == "pinned"
        eff_auto_switch = (not is_pinned) if auto_switch is None else bool(auto_switch and not is_pinned)
        if self._allow_api_key() and not is_pinned:
            return self.get_cached_rate_limits(session_key=session_key, account_id=account_id) or {}
        if is_pinned and (target_acc is None or binding["status"] != "ready"):
            return {
                "available": False,
                "mode": "unavailable",
                "reason": f"Pinned Codex account '{binding.get('pinned_account_id')}' is {binding['status']}.",
                "primary": None,
                "secondary": None,
                "plan_type": None,
                "reset_credits_available": 0,
                "reset_credits": [],
                "account_id": binding.get("pinned_account_id"),
                "account_binding": binding,
            }
        assert target_acc is not None
        target_id = str(target_acc["id"])
        rt = self._runtime_for(target_id)
        with self._lifecycle_lock:
            identity = (target_id, rt.connection_generation)
            with rt.state_lock:
                cached = rt.quota_cache

        if not force and cached is not None and cached[1].get("account_id", identity[0]) == identity[0]:
            age = now - cached[0]
            cached_payload = {**cached[1], "account_id": identity[0]}
            now_wall = time.time()
            if self._exhausted_quota_wait_until(cached_payload, now_ts=now_wall) is not None:
                next_probe = self._exhausted_quota_next_probe_at(cached_payload, now_ts=now_wall)
                if next_probe is not None and now_wall < next_probe and age < EXHAUSTED_QUOTA_PROBE_INTERVAL_SEC:
                    cached_payload["quota_guard"] = self.evaluate_quota_guard(
                        quota=cached_payload, prefs=prefs, session_key=session_key,
                        account_id=target_id if (is_pinned or account_id is not None) else None,
                        _expected_identity=identity,
                        _defer_withdrawal=_defer_withdrawal,
                    )
                    self._attach_quota_refresh_hint(cached_payload, now_ts=now_wall)
                    return cached_payload
                return self._fetch_rate_limits_live(
                    auto_switch=eff_auto_switch, _defer_withdrawal=_defer_withdrawal,
                    session_key=session_key, runtime=rt,
                    account_id=target_id if (is_pinned or account_id is not None) else None,
                    binding_mode=binding["mode"],
                )
            window_expired = self._is_quota_window_expired(cached_payload, now_ts=now_wall)
            if not window_expired and age < 120.0:
                cached_payload["quota_guard"] = self.evaluate_quota_guard(
                    quota=cached_payload, prefs=prefs, session_key=session_key,
                    account_id=target_id if (is_pinned or account_id is not None) else None,
                    _expected_identity=identity,
                    _defer_withdrawal=_defer_withdrawal,
                )
                self._attach_quota_refresh_hint(cached_payload, now_ts=now_wall)
                if age < 25.0:
                    return cached_payload
                # Stale-While-Revalidate (25s–120s): return cached immediately and refresh asynchronously
                with rt.state_lock:
                    start_refresh = not rt.quota_refreshing
                    if start_refresh:
                        rt.quota_refreshing = True

                if start_refresh:
                    def _bg_refresh() -> None:
                        try:
                            self._fetch_rate_limits_live(
                                auto_switch=eff_auto_switch, _defer_withdrawal=_defer_withdrawal,
                                session_key=session_key, runtime=rt,
                                account_id=target_id if (is_pinned or account_id is not None) else None,
                                binding_mode=binding["mode"],
                            )
                        finally:
                            with rt.state_lock:
                                rt.quota_refreshing = False

                    try:
                        threading.Thread(target=_bg_refresh, daemon=True).start()
                    except RuntimeError:
                        with rt.state_lock:
                            rt.quota_refreshing = False
                return cached_payload

        return self._fetch_rate_limits_live(
            auto_switch=eff_auto_switch, _defer_withdrawal=_defer_withdrawal,
            session_key=session_key, runtime=rt,
            account_id=target_id if (is_pinned or account_id is not None) else None,
            binding_mode=binding["mode"],
        )

    @contextmanager
    def _reset_credit_transaction(self, *, runtime: AccountRuntime | None = None) -> Iterator[None]:
        # Policy checks, redemption and the resulting quota must use the same account.
        rt = runtime if runtime is not None else self._global_runtime()
        with self._lifecycle_lock, rt.lifecycle_lock:
            already_started = rt.reset_credit_in_progress
            rt.reset_credit_in_progress = True
            try:
                yield
            finally:
                rt.reset_credit_in_progress = already_started

    def consume_reset_credit(
        self, *, account_id: str | None = None, credit_id: str | None = None, idempotency_key: str | None = None,
        expected_account_id: str | None = None, expected_account_fingerprint: str | None = None,
        session_key: str | None = None,
    ) -> dict[str, Any]:
        with self._lifecycle_lock:
            target_id = account_id or self._active_account_id(session_key=session_key)
            result = _reset_credits.consume_reset_credit(
                self, account_id=account_id, credit_id=credit_id, idempotency_key=idempotency_key,
                expected_account_id=expected_account_id, expected_account_fingerprint=expected_account_fingerprint,
                session_key=session_key,
            )
            return {**result, "account_id": target_id, "pool": self.get_accounts_status(session_key=session_key)}

    @classmethod
    def _eval_reset_condition(cls, cond: dict[str, Any], quota: dict[str, Any], now: float) -> tuple[bool, str]:
        return _reset_credits.eval_reset_condition(cond, quota, now, parse_reset_ts=cls._parse_reset_timestamp)

    def use_reset_credit(
        self,
        *,
        dry_run: bool = False,
        reason: str | None = None,
        session_key: str | None = None,
        account_id: str | None = None,
        expected_account_id: str | None = None,
        expected_account_fingerprint: str | None = None,
    ) -> dict[str, Any]:
        return _reset_credits.use_reset_credit(
            self, account_id=account_id, expected_account_id=expected_account_id,
            expected_account_fingerprint=expected_account_fingerprint,
            dry_run=dry_run,
            reason=reason,
            session_key=session_key,
            now_fn=time.time,
        )
