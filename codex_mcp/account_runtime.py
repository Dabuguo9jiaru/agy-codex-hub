"""Per-account isolated Codex runtime state and bounded lazy runtime registry."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
import hashlib
from pathlib import Path
from queue import Queue
import re
import subprocess
import threading
import time
from typing import Any


DEFAULT_MAX_RUNNING_RUNTIMES = 4
DEFAULT_IDLE_EVICT_SEC = 600.0
_SAFE_DIR_RE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_runtime_dir_name(account_id: str) -> str:
    """Map an account_id to a deterministic filesystem-safe directory slug."""
    cleaned = _SAFE_DIR_RE.sub("_", (account_id or "default").strip())[:40].strip("._-") or "account"
    digest = hashlib.sha256((account_id or "default").encode("utf-8")).hexdigest()[:10]
    return f"{cleaned}-{digest}"


class AccountRuntime:
    """Isolated transport, thread, turn, and quota state for a single Codex account."""

    def __init__(self, account_id: str, state_dir: Path) -> None:
        self.account_id: str = account_id
        self.state_dir: Path = state_dir
        runtime_dir = state_dir / "account-runtime" / safe_runtime_dir_name(account_id)
        self.runtime_dir: Path = runtime_dir
        self.quota_cache_path: Path = runtime_dir / "quota-cache.json"
        self.quota_guard_path: Path = runtime_dir / "quota-guard.json"

        # Lock hierarchy: global client._lifecycle_lock -> runtime.lifecycle_lock -> runtime.state_lock / write_lock
        self.lifecycle_lock = threading.RLock()
        self.write_lock = threading.Lock()
        self.state_lock = threading.Lock()

        # Official Codex app-server transport state
        self.proc: subprocess.Popen[str] | None = None
        self.starting_proc: subprocess.Popen[str] | None = None
        self.pending_slim_restart: bool = False
        self.next_id: int = 1
        self.pending: dict[int, Any] = {}
        self.thread_queues: dict[str, Queue[dict[str, Any] | None]] = {}
        self.threads: dict[str, dict[str, Any]] = {}
        self.stderr_tail: deque[str] = deque(maxlen=60)
        self.stderr_thread: threading.Thread | None = None
        self.connection_generation: int = 0
        self.job_connection_generation: int = 0
        self.user_agent: str | None = None
        self.account: dict[str, Any] = {}
        self.started_allow_api_key: bool = False
        self.started_allow_custom_provider: bool = False
        self.started_provider_env_key: str | None = None

        # Per-account quota & concurrency state (shared across Pi and Codex engines for this account)
        self.quota_cache: tuple[float, dict[str, Any]] | None = None
        self.live_quota_identity: tuple[str, int] | None = None
        self.quota_refreshing: bool = False
        self.quota_guard_state: dict[str, Any] | None = None
        self.in_flight_turns: int = 0
        self.pending_rotation_after_drain: int | None = None
        self.reset_credit_in_progress: bool = False
        self.reset_credit_redeemed_refresh: bool = False
        self.disk_loaded: bool = False
        self.last_used_monotonic: float = time.monotonic()

    def touch(self) -> None:
        self.last_used_monotonic = time.monotonic()

    def is_running(self) -> bool:
        proc = self.proc
        return proc is not None and proc.poll() is None

    def is_busy(self) -> bool:
        with self.state_lock:
            return bool(
                self.in_flight_turns > 0
                or self.pending
                or self.starting_proc is not None
                or self.quota_refreshing
                or self.reset_credit_in_progress
            )


class AccountRuntimeRegistry:
    """Thread-safe lazy registry of per-account Codex runtimes with bounded idle eviction."""

    def __init__(
        self,
        state_dir: Path,
        *,
        max_running: int = DEFAULT_MAX_RUNNING_RUNTIMES,
        idle_evict_sec: float = DEFAULT_IDLE_EVICT_SEC,
    ) -> None:
        self._state_dir = state_dir
        self._max_running = max(1, int(max_running))
        self._idle_evict_sec = max(1.0, float(idle_evict_sec))
        self._lock = threading.RLock()
        self._runtimes: dict[str, AccountRuntime] = {}

    @property
    def max_active_runtimes(self) -> int:
        return self._max_running

    def get(self, account_id: str) -> AccountRuntime:
        key = str(account_id or "default")
        with self._lock:
            rt = self._runtimes.get(key)
            if rt is None:
                rt = AccountRuntime(key, self._state_dir)
                self._runtimes[key] = rt
            rt.touch()
            return rt

    def peek(self, account_id: str) -> AccountRuntime | None:
        key = str(account_id or "default")
        with self._lock:
            return self._runtimes.get(key)

    def all_runtimes(self) -> list[AccountRuntime]:
        with self._lock:
            return list(self._runtimes.values())

    def in_flight_by_account(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for rt in self.all_runtimes():
            with rt.state_lock:
                cnt = int(rt.in_flight_turns)
            if cnt > 0:
                out[rt.account_id] = cnt
        return out

    def total_in_flight(self) -> int:
        return sum(self.in_flight_by_account().values())

    def evict_idle(
        self,
        terminate_fn: Callable[[AccountRuntime], None],
        *,
        exclude_account_ids: set[str] | frozenset[str] = frozenset(),
        max_running: int | None = None,
        idle_sec: float | None = None,
    ) -> list[str]:
        """Evict idle running app-server processes beyond age or count limits."""
        cap = self._max_running if max_running is None else max(1, int(max_running))
        max_age = self._idle_evict_sec if idle_sec is None else max(0.0, float(idle_sec))
        now = time.monotonic()
        runtimes = self.all_runtimes()
        running = [rt for rt in runtimes if rt.is_running()]
        evict_targets: list[AccountRuntime] = []

        for rt in running:
            if rt.account_id in exclude_account_ids or rt.is_busy():
                continue
            if now - rt.last_used_monotonic >= max_age:
                evict_targets.append(rt)

        remaining_running = [rt for rt in running if rt not in evict_targets]
        if len(remaining_running) > cap:
            candidates = sorted(
                (rt for rt in remaining_running if rt.account_id not in exclude_account_ids and not rt.is_busy()),
                key=lambda rt: rt.last_used_monotonic,
            )
            excess = len(remaining_running) - cap
            evict_targets.extend(candidates[:excess])

        evicted: list[str] = []
        for rt in evict_targets:
            # Non-blocking trylock eliminates ABBA deadlocks when two accounts concurrently
            # hold their own lifecycle_lock while calling ensure_started -> evict_idle.
            if not rt.lifecycle_lock.acquire(blocking=False):
                continue
            try:
                if rt.is_running() and not rt.is_busy():
                    try:
                        terminate_fn(rt)
                        evicted.append(rt.account_id)
                    except Exception:
                        pass
            finally:
                rt.lifecycle_lock.release()
        return evicted


__all__ = [
    "AccountRuntime",
    "AccountRuntimeRegistry",
    "DEFAULT_IDLE_EVICT_SEC",
    "DEFAULT_MAX_RUNNING_RUNTIMES",
    "safe_runtime_dir_name",
]
