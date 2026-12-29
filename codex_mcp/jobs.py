"""Bounded execution records and atomic job lifecycle transitions."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from datetime import datetime
import threading
import time
from typing import Any
import uuid

from codex_mcp.progress import PROGRESS_FIELDS, copy_progress, initial_progress, sanitize


def execution_stage(tool: str) -> str:
    return {
        "codex_ask": "plan", "codex_run_task": "execute", "codex_start_task": "execute",
        "codex_review": "review",
    }.get(tool, "other")


class ExecutionJob(dict):
    """Dictionary record kept compatible with the client's legacy job registry."""

    def __init__(self, tool: str, **metadata: Any) -> None:
        super().__init__(
            job_id=uuid.uuid4().hex[:10], tool=tool, status="running",
            claimed=False, turn_started=False, cancel_requested=False,
            handed_off=False, handback_to_antigravity=False,
            cwd=None, sandbox=None, model=None, reasoning_effort=None,
            engine=None, account_policy="codex_pool", thread_id=None, turn_id=None, session_key=None, account_id=None, binding_mode=None,
            prompt=None, allowed_paths=[], forbidden_paths=[],
            started_at=time.monotonic(), completed_at=None,
            result=None, error=None, **initial_progress(),
        )
        self["progress_note"] = "starting"
        for key in (
            "cwd", "sandbox", "model", "reasoning_effort", "engine", "account_policy", "thread_id",
            "session_key", "account_id", "binding_mode", "prompt", "started_at", "continuity",
        ):
            if key in metadata:
                self[key] = metadata[key]
        for key in ("allowed_paths", "forbidden_paths"):
            paths = metadata.get(key)
            if isinstance(paths, list):
                self[key] = list(paths)
        self["done_event"] = threading.Event()
        self.quota_decision_id: str | None = None
        self.resume_spec: dict[str, Any] | None = (
            dict(metadata["resume_spec"]) if isinstance(metadata.get("resume_spec"), dict) else None
        )

    @property
    def job_id(self) -> str:
        return self["job_id"]

    @property
    def done_event(self) -> threading.Event:
        return self["done_event"]


class JobManager:
    def __init__(self, max_jobs: int = 128, completed_ttl_sec: float = 1800.0) -> None:
        self.jobs: dict[str, dict[str, Any]] = {}
        self.max_jobs = max_jobs
        self.completed_ttl_sec = completed_ttl_sec
        self._lock = threading.Lock()
        self._shutdown = False
        self._active_workers: set[str] = set()

    def _prune(self) -> None:
        cutoff = time.monotonic() - self.completed_ttl_sec
        for job_id, job in list(self.jobs.items()):
            completed_at = job.get("completed_at")
            if (
                job["status"] != "running" and job_id not in self._active_workers
                and completed_at is not None and completed_at <= cutoff
            ):
                del self.jobs[job_id]

    def create_job(self, tool: str, *, for_worker: bool = False, **metadata: Any) -> ExecutionJob:
        with self._lock:
            if self._shutdown:
                raise RuntimeError("Codex client is shutting down.")
            if for_worker and len(self._active_workers) >= self.max_jobs:
                raise RuntimeError("Codex job capacity reached. Try again after a worker exits.")
            self._prune()
            if len(self.jobs) >= self.max_jobs:
                oldest = min(
                    (
                        job for job in self.jobs.values()
                        if job["status"] != "running" and job["job_id"] not in self._active_workers
                    ),
                    key=lambda job: (
                        bool(job.get("handed_off") or job.get("tool") == "codex_start_task"),
                        job.get("completed_at") or 0,
                    ),
                    default=None,
                )
                if oldest is None:
                    raise RuntimeError("Codex job capacity reached. Try again after a job finishes.")
                del self.jobs[oldest["job_id"]]
            job = ExecutionJob(tool, **metadata)
            self.jobs[job.job_id] = job
            if for_worker:
                self._active_workers.add(job.job_id)
            return job

    def cancel_reservation(self, job: ExecutionJob) -> None:
        """Release capacity for a job that will never receive a worker."""
        with self._lock:
            if job["status"] == "running":
                job["cancel_requested"] = True
                self._finish(job, "cancelled")
            self._active_workers.discard(job.job_id)
            self.jobs.pop(job.job_id, None)

    def engine_running(self, engine_id: str) -> bool:
        with self._lock:
            return any(j.get("engine") == engine_id and j["status"] == "running" for j in self.jobs.values())

    def active_resumed_jobs(self) -> list[ExecutionJob]:
        with self._lock:
            return [
                job for job_id in self._active_workers
                if isinstance(job := self.jobs.get(job_id), ExecutionJob)
                and job.quota_decision_id and job["status"] == "running"
            ]

    def release_worker(self, job: ExecutionJob) -> None:
        with self._lock:
            self._active_workers.discard(job.job_id)

    def _get(self, job: str | ExecutionJob) -> dict[str, Any]:
        if isinstance(job, ExecutionJob):
            return job
        if job not in self.jobs:
            raise ValueError(f"Unknown job_id: {job}")
        return self.jobs[job]

    @staticmethod
    def _event(job: dict[str, Any]) -> threading.Event:
        if "done_event" not in job:
            job["done_event"] = threading.Event()
        return job["done_event"]

    def claim(
        self,
        job_id: str | ExecutionJob,
        *,
        account_id: str | None = None,
        binding_mode: str | None = None,
        account_policy: str | None = None,
    ) -> bool:
        with self._lock:
            job = self._get(job_id)
            if (
                job["status"] != "running" or job.get("claimed")
                or job.get("turn_started") or job.get("cancel_requested")
            ):
                return False
            job.update(
                claimed=True,
                account_policy=account_policy or job["account_policy"],
                account_id=account_id or job.get("account_id"),
                binding_mode=binding_mode or job.get("binding_mode"),
            )
            return True

    def retarget(self, job: ExecutionJob, account_id: str, continuity: dict[str, Any]) -> bool:
        """Keep the worker claim, but never carry a remote turn across accounts."""
        with self._lock:
            if job["status"] != "running" or job["cancel_requested"]:
                return False
            job.update(account_id=account_id, thread_id=None, turn_id=None, turn_started=False,
                       continuity=continuity, progress_note="resuming on new account")
            return True

    def begin_turn(self, job_id: str | ExecutionJob) -> bool:
        with self._lock:
            job = self._get(job_id)
            if (
                job["status"] != "running" or not job.get("claimed")
                or job.get("cancel_requested") or job.get("turn_started")
            ):
                return False
            job["turn_started"] = True
            return True

    def update_progress(self, job_id: str | ExecutionJob, **fields: Any) -> bool:
        """Publish progress and report whether a newly published turn needs interruption."""
        with self._lock:
            job = self._get(job_id)
            if job["status"] != "running":
                return False
            new_turn = fields.get("turn_id") and not job.get("turn_id")
            if new_turn:
                job["turn_started"] = True
            job.update({
                key: value for key, value in fields.items()
                if key in {
                    "thread_id", "turn_id", "model", "reasoning_effort", "engine", "account_policy", "progress_note",
                    "cwd", "sandbox", "session_key", "account_id", "binding_mode", "allowed_paths", "forbidden_paths", "continuity",
                } and value is not None
            })
            return bool(new_turn and job.get("cancel_requested"))

    def apply_progress_snapshot(self, job_id: str | ExecutionJob, snap: dict[str, Any]) -> None:
        with self._lock:
            job = self._get(job_id)
            if job["status"] == "running":
                job.update(copy_progress(snap))

    def append_step(self, job_id: str | ExecutionJob, kind: str, label: str) -> None:
        with self._lock:
            job = self._get(job_id)
            if job["status"] == "running":
                steps = job.setdefault("steps", [])
                steps.append({
                    "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "kind": kind,
                    "label": sanitize(label, 200),
                })
                del steps[:-20]
                job["progress_revision"] = job.get("progress_revision", 0) + 1
                job["step_count"] = int(job.get("step_count") or 0) + 1

    def request_cancel(self, job_id: str) -> tuple[str | None, str | None, bool]:
        with self._lock:
            self._prune()
            job = self._get(job_id)
            terminal = job["status"] != "running"
            if terminal or job.get("cancel_requested"):
                return None, None, terminal
            job["cancel_requested"] = True
            if not (job.get("claimed") or job.get("turn_started")):
                self._finish(job, "cancelled")
            return job.get("thread_id"), job.get("turn_id"), False

    def withdraw_unclaimed(self, job_id: str, reason: str, **details: Any) -> bool:
        with self._lock:
            job = self.jobs.get(job_id)
            return job is not None and self._withdraw(job, reason, details)

    def _withdraw(self, job: dict[str, Any], reason: str, details: dict[str, Any]) -> bool:
        if job.get("account_policy") == "independent":
            return False
        if job["status"] != "running" or job.get("claimed") or job.get("turn_started"):
            return False
        job.update(
            **details, handback_to_antigravity=True,
            progress_note="handed back to Antigravity (5h quota guard)",
        )
        self._finish(job, "withdrawn_to_antigravity", error=reason)
        return True

    def withdraw_queued(
        self, reason: str, *, resets_at: int | None, resets_at_iso: str | None, account_id: str | None = None,
        exclude_job: ExecutionJob | None = None,
        build_disposition: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        withdrawn = []
        with self._lock:
            for job_id, job in self.jobs.items():
                if job is exclude_job or job.get("account_policy") == "independent":
                    continue
                if account_id is not None:
                    job_acc = job.get("account_id")
                    if job_acc is not None and job_acc != account_id:
                        continue
                    if job_acc is None and job.get("binding_mode") == "pinned":
                        continue
                if job["status"] != "running" or job.get("claimed") or job.get("turn_started"):
                    continue
                details = {"resets_at": resets_at, "resets_at_iso": resets_at_iso}
                disposition = build_disposition(job) if build_disposition else None
                action = disposition["action_required"] if disposition is not None else "handback_local"
                pause_without_handback = action in {"ask_user_choice", "wait_for_reset"}
                summary = {
                    "job_id": job_id, "tool": job.get("tool"),
                    "status": "failed" if pause_without_handback else "withdrawn_to_antigravity",
                    "handback_to_antigravity": not pause_without_handback,
                }
                session_key = job.get("session_key")
                if disposition is not None:
                    disposition["withdrawn_jobs"] = [summary] if session_key is not None else []
                    details["quota_disposition"] = disposition
                if action == "ask_user_choice":
                    self._finish(
                        job, "failed", **details, progress_note="awaiting user choice (Codex quota guard)",
                        error=f"CODEX_QUOTA_HANDBACK: Job {job_id} paused before execution ({reason}); "
                        "ask the user how to proceed.",
                    )
                elif action == "wait_for_reset":
                    self._finish(
                        job, "failed", **details, progress_note="waiting for Codex quota reset (+60s buffer)",
                        error=f"CODEX_QUOTA_PAUSED: Job {job_id} paused before execution ({reason}); "
                        f"auto-resume scheduled after quota reset (resets_at={resets_at_iso or resets_at}).",
                    )
                else:
                    error = (
                        f"CODEX_QUOTA_HANDBACK: Job {job_id} withdrawn before execution ({reason}); "
                        f"complete locally on Antigravity (5h resets_at={resets_at_iso or resets_at})."
                    )
                    self._withdraw(job, error, details)
                withdrawn.append({**summary, "session_key": session_key})
        return withdrawn

    def _finish(self, job: dict[str, Any], status: str, **fields: Any) -> None:
        if fields.get("error"):
            fields["error"] = sanitize(fields["error"], 600)
        job.update(status=status, completed_at=time.monotonic(), **fields)
        self._event(job).set()

    def complete(self, job_id: str | ExecutionJob, result: dict[str, Any]) -> None:
        with self._lock:
            job = self._get(job_id)
            if job["status"] != "running":
                return
            if job.get("cancel_requested"):
                self._finish(job, "cancelled")
                return
            for key in ("model", "reasoning_effort", "engine", "account_policy", "thread_id", "turn_id", "cwd", "sandbox", "continuity"):
                if result.get(key) is not None:
                    job[key] = result[key]
            self._finish(job, "completed", result=result)

    def fail(
        self, job_id: str | ExecutionJob, error: str, *, handback: bool = False,
        quota_disposition: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            job = self._get(job_id)
            if job["status"] != "running":
                return
            if job.get("cancel_requested"):
                self._finish(job, "cancelled")
                return
            sanitized = (
                {**quota_disposition, "withdrawn_jobs": []} if quota_disposition else None
            )
            details = {"quota_disposition": sanitized} if sanitized else {}
            if handback and self._withdraw(job, error, details):
                return
            if sanitized:
                action = sanitized.get("action_required")
                if action == "ask_user_choice":
                    details["progress_note"] = "awaiting user choice (Codex quota guard)"
                elif action == "wait_rotation":
                    details["progress_note"] = "waiting for Codex account rotation"
            self._finish(job, "failed", error=error, **details)

    @staticmethod
    def _snapshot(job: dict[str, Any]) -> dict[str, Any]:
        public = (
            "job_id", "tool", "status", "claimed", "account_id", "turn_started", "cancel_requested", "handed_off",
            "handback_to_antigravity", "cwd", "sandbox", "model", "reasoning_effort", "engine", "account_policy",
            "thread_id", "turn_id", "allowed_paths", "forbidden_paths", "result", "error",
            "quota_disposition", "resets_at", "resets_at_iso", "continuity", *PROGRESS_FIELDS,
        )
        snapshot = deepcopy({key: job[key] for key in public if key in job})
        end = job.get("completed_at")
        if end is None:
            end = time.monotonic()
        snapshot["elapsed_ms"] = int((end - job["started_at"]) * 1000)
        return snapshot

    def snapshot(self, job_id: str | ExecutionJob) -> dict[str, Any]:
        with self._lock:
            self._prune()
            return self._snapshot(self._get(job_id))

    def wait(self, job_id: str | ExecutionJob, timeout_sec: float | None, *, until_terminal: bool = False) -> dict[str, Any]:
        deadline = None if timeout_sec is None else time.monotonic() + timeout_sec
        with self._lock:
            self._prune()
            job = self._get(job_id)
        while True:
            with self._lock:
                if job["status"] != "running" or self._shutdown:
                    return self._snapshot(job)
                event = self._event(job)
            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            wait_for = None if remaining is None else min(remaining, threading.TIMEOUT_MAX)
            signalled = event.wait(wait_for)
            if not until_terminal or (not signalled and wait_for == remaining):
                with self._lock:
                    return self._snapshot(job)

    def mark_handed_off(self, job_id: str | ExecutionJob) -> dict[str, Any]:
        with self._lock:
            job = self._get(job_id)
            if job["status"] == "running":
                job["handed_off"] = True
            return self._snapshot(job)

    def discard_unsubmitted_failure(self, job: ExecutionJob, *, preflight: bool = False) -> None:
        with self._lock:
            if job["status"] == "failed" and not job["handed_off"] and (preflight or not job["claimed"]):
                self.jobs.pop(job.job_id, None)

    def wake_all_waiters(self, *, shutdown: bool = True) -> None:
        with self._lock:
            self._shutdown |= shutdown
            for job in self.jobs.values():
                self._event(job).set()
                if job["status"] == "running" and not self._shutdown:
                    job["done_event"] = threading.Event()
