"""Contract-first parallel Wave DAG scheduler built over JobManager and workspace write-scope guards."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from datetime import datetime
import re
import threading
import time
from typing import Any
import uuid

from codex_mcp.context_pack import format_context_pack_block, validate_context_pack
from codex_mcp.git_audit import paths_overlap
from codex_mcp.routing import MAX_WAVE_SUBTASKS


_SUBTASK_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
_TERMINAL_JOB_STATUSES = frozenset({"completed", "failed", "cancelled", "withdrawn_to_antigravity"})


def plan_wave_layers(
    subtasks: Any,
    *,
    max_subtasks: int = MAX_WAVE_SUBTASKS,
) -> list[list[dict[str, Any]]]:
    """Validate subtasks, compute acyclic topological wave layers, and enforce disjoint write scopes."""
    if not isinstance(subtasks, list) or not (1 <= len(subtasks) <= max_subtasks):
        raise ValueError(f"WAVE_INVALID: subtasks must contain 1..{max_subtasks} items.")

    normalized: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for idx, raw in enumerate(subtasks):
        if not isinstance(raw, dict):
            raise ValueError(f"WAVE_INVALID: subtasks[{idx}] must be an object.")
        raw_id = raw.get("id")
        if not isinstance(raw_id, str) or not _SUBTASK_ID_PATTERN.fullmatch(raw_id.strip()):
            raise ValueError(f"WAVE_INVALID: subtasks[{idx}].id must match ^[A-Za-z0-9][A-Za-z0-9_-]{{0,31}}$.")
        sid = raw_id.strip()
        if sid in normalized:
            raise ValueError(f"WAVE_INVALID: duplicate subtask id {sid!r}.")

        title = raw.get("title")
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > 120:
            raise ValueError(f"WAVE_INVALID: subtask {sid!r} requires a non-empty title (<= 120 chars).")

        prompt = raw.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError(f"WAVE_INVALID: subtask {sid!r} requires a non-empty prompt.")

        sandbox = raw.get("sandbox", "workspace-write")
        if sandbox not in ("workspace-write", "read-only"):
            raise ValueError(f"WAVE_INVALID: subtask {sid!r} sandbox must be 'workspace-write' or 'read-only'.")

        raw_allowed = raw.get("allowed_paths")
        if raw_allowed is not None:
            if not isinstance(raw_allowed, list) or not all(isinstance(p, str) and p.strip() for p in raw_allowed):
                raise ValueError(f"WAVE_INVALID: subtask {sid!r} allowed_paths must be an array of non-empty strings.")
            allowed_paths = [p.strip() for p in raw_allowed]
        else:
            allowed_paths = []
        if sandbox == "workspace-write" and len(subtasks) > 1 and not allowed_paths:
            raise ValueError(
                f"WAVE_INVALID: multi-subtask workspace-write subtask {sid!r} requires explicit allowed_paths."
            )

        raw_forbidden = raw.get("forbidden_paths")
        if raw_forbidden is not None:
            if not isinstance(raw_forbidden, list) or not all(isinstance(p, str) and p.strip() for p in raw_forbidden):
                raise ValueError(f"WAVE_INVALID: subtask {sid!r} forbidden_paths must be an array of non-empty strings.")
            forbidden_paths = [p.strip() for p in raw_forbidden]
        else:
            forbidden_paths = []

        raw_deps = raw.get("depends_on")
        if raw_deps is None:
            depends_on: list[str] = []
        elif isinstance(raw_deps, list) and all(isinstance(d, str) and d.strip() for d in raw_deps):
            depends_on = list(dict.fromkeys(d.strip() for d in raw_deps))
        else:
            raise ValueError(f"WAVE_INVALID: subtask {sid!r} depends_on must be an array of subtask IDs.")

        model = raw.get("model")
        if model is not None and (not isinstance(model, str) or not model.strip()):
            raise ValueError(f"WAVE_INVALID: subtask {sid!r} model must be a non-empty string when provided.")
        effort = raw.get("reasoning_effort")
        if effort is not None and (not isinstance(effort, str) or not effort.strip()):
            raise ValueError(f"WAVE_INVALID: subtask {sid!r} reasoning_effort must be a non-empty string when provided.")

        normalized[sid] = {
            "id": sid,
            "title": title.strip(),
            "prompt": prompt.strip(),
            "sandbox": sandbox,
            "allowed_paths": allowed_paths,
            "forbidden_paths": forbidden_paths,
            "depends_on": depends_on,
            "model": model.strip() if isinstance(model, str) else None,
            "reasoning_effort": effort.strip() if isinstance(effort, str) else None,
        }
        order.append(sid)

    # Validate dependency references and self-dependencies.
    for sid in order:
        for dep in normalized[sid]["depends_on"]:
            if dep == sid:
                raise ValueError(f"WAVE_CYCLE_DETECTED: subtask {sid!r} cannot depend on itself.")
            if dep not in normalized:
                raise ValueError(f"WAVE_INVALID: subtask {sid!r} depends_on unknown subtask {dep!r}.")

    # Kahn layer assignment (all subtasks whose dependencies are satisfied by earlier layers run concurrently).
    placed: set[str] = set()
    remaining = list(order)
    layers: list[list[dict[str, Any]]] = []
    while remaining:
        ready = [sid for sid in remaining if all(dep in placed for dep in normalized[sid]["depends_on"])]
        if not ready:
            raise ValueError(f"WAVE_CYCLE_DETECTED: cyclic depends_on among subtasks {', '.join(remaining)}.")
        layer = [normalized[sid] for sid in ready]
        # Verify strict disjointness among concurrent workspace-write subtasks in the same wave layer.
        writers = [item for item in layer if item["sandbox"] == "workspace-write"]
        for i in range(len(writers)):
            for j in range(i + 1, len(writers)):
                a, b = writers[i], writers[j]
                if paths_overlap(a["allowed_paths"], b["allowed_paths"]):
                    raise ValueError(
                        f"WAVE_SCOPE_OVERLAP: concurrent subtasks {a['id']!r} ({a['allowed_paths']}) and "
                        f"{b['id']!r} ({b['allowed_paths']}) have overlapping write scopes. "
                        "Use disjoint allowed_paths or order them via depends_on."
                    )
        layers.append(layer)
        placed.update(ready)
        remaining = [sid for sid in remaining if sid not in placed]

    return layers


class WaveManager:
    """Thread-safe coordinator for contract-first parallel Wave DAG execution."""

    def __init__(self, max_waves: int = 64, completed_ttl_sec: float = 3600.0) -> None:
        self._lock = threading.Lock()
        self._waves: dict[str, dict[str, Any]] = {}
        self.max_waves = max_waves
        self.completed_ttl_sec = completed_ttl_sec
        self._shutdown = False

    def _prune_locked(self) -> None:
        cutoff = time.monotonic() - self.completed_ttl_sec
        for wid, wave in list(self._waves.items()):
            if wave["status"] != "running" and (wave.get("completed_at") or 0.0) <= cutoff:
                del self._waves[wid]

    @staticmethod
    def _build_subtask_prompt(
        subtask: dict[str, Any],
        *,
        contract_lock: str,
        context_pack_block: str,
        wave_id: str,
        layer_index: int,
    ) -> str:
        header = (
            f"[Wave DAG Execution | Wave: {wave_id} | Layer: {layer_index} | Subtask: {subtask['id']} — {subtask['title']}]\n\n"
            f"[Locked Contract & Acceptance Assertions — DO NOT VIOLATE]\n{contract_lock.strip()}"
        )
        return f"{header}{context_pack_block}\n\n[Subtask Instructions]\n{subtask['prompt']}"

    def dispatch_wave(
        self,
        *,
        start_task_fn: Callable[..., dict[str, Any]],
        task_status_fn: Callable[..., dict[str, Any]],
        cancel_task_fn: Callable[[str], dict[str, Any]],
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
        poll_interval_sec: float = 0.25,
        execution_engine: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(contract_lock, str) or not contract_lock.strip():
            raise ValueError("WAVE_INVALID: contract_lock must be a non-empty string.")
        if len(contract_lock) > 8000:
            raise ValueError("WAVE_INVALID: contract_lock cannot exceed 8000 characters.")
        if failure_policy not in ("best_effort", "fail_fast"):
            raise ValueError("WAVE_INVALID: failure_policy must be 'best_effort' or 'fail_fast'.")
        if type(max_parallel) is not int or not (1 <= max_parallel <= MAX_WAVE_SUBTASKS):
            raise ValueError(f"WAVE_INVALID: max_parallel must be an integer between 1 and {MAX_WAVE_SUBTASKS}.")

        validated_pack = validate_context_pack(context_pack, blind_mode=False)
        context_pack_block = format_context_pack_block(validated_pack)
        layers = plan_wave_layers(subtasks)

        wave_id = f"wave-{uuid.uuid4().hex[:10]}"
        now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
        subtask_states: dict[str, dict[str, Any]] = {}
        layer_plan: list[list[str]] = []
        for layer_idx, layer in enumerate(layers):
            ids: list[str] = []
            for st in layer:
                ids.append(st["id"])
                subtask_states[st["id"]] = {
                    "id": st["id"],
                    "title": st["title"],
                    "layer": layer_idx,
                    "sandbox": st["sandbox"],
                    "allowed_paths": list(st["allowed_paths"]),
                    "forbidden_paths": list(st["forbidden_paths"]),
                    "depends_on": list(st["depends_on"]),
                    "status": "pending",
                    "job_id": None,
                    "thread_id": None,
                    "model": st["model"],
                    "reasoning_effort": st["reasoning_effort"],
                    "engine": execution_engine or "codex",
                    "elapsed_ms": 0,
                    "changed_files": [],
                    "total_changed_lines": 0,
                    "scope_violations": [],
                    "summary_preview": "",
                    "error": None,
                    "quota_disposition": None,
                }
            layer_plan.append(ids)

        wave_record: dict[str, Any] = {
            "wave_id": wave_id,
            "status": "running",
            "cwd": cwd,
            "session_key": session_key,
            "profile_id": profile_id,
            "failure_policy": failure_policy,
            "max_parallel": max_parallel,
            "created_at": now_iso,
            "started_at": time.monotonic(),
            "completed_at": None,
            "current_layer": 0,
            "layer_count": len(layers),
            "layers": layer_plan,
            "cancel_requested": False,
            "subtasks": subtask_states,
            "aggregated": {
                "completed_count": 0,
                "failed_count": 0,
                "skipped_count": 0,
                "cancelled_count": 0,
                "total_count": len(subtask_states),
                "changed_files": [],
                "total_changed_lines": 0,
                "scope_violations": [],
            },
            "done_event": threading.Event(),
            "_cancel_fn": cancel_task_fn,
        }

        with self._lock:
            if self._shutdown:
                raise RuntimeError("WaveManager is shutting down.")
            self._prune_locked()
            if len(self._waves) >= self.max_waves:
                oldest = min(
                    (w for w in self._waves.values() if w["status"] != "running"),
                    key=lambda w: w.get("completed_at") or 0.0,
                    default=None,
                )
                if oldest is None:
                    raise RuntimeError("Wave capacity reached. Wait for an active wave to complete.")
                del self._waves[oldest["wave_id"]]
            self._waves[wave_id] = wave_record

        def _coordinator() -> None:
            abort_remaining = False
            try:
                for layer_idx, layer in enumerate(layers):
                    with self._lock:
                        wave_record["current_layer"] = layer_idx
                        cancelled = wave_record["cancel_requested"] or self._shutdown
                    if cancelled or abort_remaining:
                        with self._lock:
                            for st in layer:
                                state = wave_record["subtasks"][st["id"]]
                                if state["status"] == "pending":
                                    state["status"] = "cancelled" if cancelled else "skipped"
                                    state["error"] = (
                                        "wave cancelled" if cancelled else "aborted by fail_fast policy"
                                    )
                        continue

                    pending_in_layer: list[dict[str, Any]] = []
                    for st in layer:
                        with self._lock:
                            failed_deps = [
                                dep for dep in st["depends_on"]
                                if wave_record["subtasks"][dep]["status"] != "completed"
                            ]
                            if failed_deps:
                                state = wave_record["subtasks"][st["id"]]
                                state["status"] = "skipped"
                                state["error"] = f"upstream dependency did not complete: {', '.join(failed_deps)}"
                                continue
                        pending_in_layer.append(st)

                    running: dict[str, str] = {}  # subtask_id -> job_id
                    queue = list(pending_in_layer)

                    while queue or running:
                        with self._lock:
                            cancelled = wave_record["cancel_requested"] or self._shutdown
                        if cancelled:
                            for sid, jid in list(running.items()):
                                try:
                                    cancel_task_fn(jid)
                                except Exception:
                                    pass
                                with self._lock:
                                    wave_record["subtasks"][sid]["status"] = "cancelled"
                                    wave_record["subtasks"][sid]["error"] = "wave cancelled"
                            running.clear()
                            with self._lock:
                                for st in queue:
                                    wave_record["subtasks"][st["id"]]["status"] = "cancelled"
                                    wave_record["subtasks"][st["id"]]["error"] = "wave cancelled"
                            queue.clear()
                            break

                        # Fill available parallelism slots.
                        while queue and len(running) < max_parallel and not abort_remaining:
                            st = queue.pop(0)
                            sid = st["id"]
                            full_prompt = self._build_subtask_prompt(
                                st,
                                contract_lock=contract_lock,
                                context_pack_block=context_pack_block,
                                wave_id=wave_id,
                                layer_index=layer_idx,
                            )
                            try:
                                started = start_task_fn(
                                    prompt=full_prompt,
                                    cwd=cwd,
                                    model=st["model"],
                                    reasoning_effort=st["reasoning_effort"],
                                    sandbox=st["sandbox"],
                                    allowed_paths=st["allowed_paths"] or None,
                                    forbidden_paths=st["forbidden_paths"] or None,
                                    allow_high_cost_model=allow_high_cost_model,
                                    timeout_sec=timeout_sec,
                                    session_key=session_key,
                                    execution_track="wave",
                                    profile_id=profile_id,
                                    wave_id=wave_id,
                                    _execution_engine=execution_engine,
                                )
                                jid = started["job_id"]
                                with self._lock:
                                    state = wave_record["subtasks"][sid]
                                    state["status"] = "running"
                                    state["job_id"] = jid
                                    state["model"] = started.get("model") or state["model"]
                                    state["reasoning_effort"] = started.get("reasoning_effort") or state["reasoning_effort"]
                                    if started.get("engine"):
                                        state["engine"] = started["engine"]
                                running[sid] = jid
                            except Exception as exc:
                                with self._lock:
                                    state = wave_record["subtasks"][sid]
                                    state["status"] = "failed"
                                    state["error"] = str(exc)
                                    disp = getattr(exc, "quota_disposition", None)
                                    if isinstance(disp, dict):
                                        state["quota_disposition"] = deepcopy(disp)
                                if failure_policy == "fail_fast":
                                    abort_remaining = True

                        if abort_remaining and running:
                            for sid, jid in list(running.items()):
                                try:
                                    cancel_task_fn(jid)
                                except Exception:
                                    pass
                                with self._lock:
                                    if wave_record["subtasks"][sid]["status"] == "running":
                                        wave_record["subtasks"][sid]["status"] = "cancelled"
                                        wave_record["subtasks"][sid]["error"] = "aborted by fail_fast policy"
                            running.clear()
                            with self._lock:
                                for st in queue:
                                    wave_record["subtasks"][st["id"]]["status"] = "skipped"
                                    wave_record["subtasks"][st["id"]]["error"] = "aborted by fail_fast policy"
                            queue.clear()
                            break

                        if not running:
                            continue

                        # Poll active jobs in this layer.
                        finished_any = False
                        for sid, jid in list(running.items()):
                            try:
                                snap = task_status_fn(jid, wait_sec=0)
                            except Exception as exc:
                                with self._lock:
                                    state = wave_record["subtasks"][sid]
                                    state["status"] = "failed"
                                    state["error"] = str(exc)
                                del running[sid]
                                finished_any = True
                                if failure_policy == "fail_fast":
                                    abort_remaining = True
                                continue

                            job_status = snap.get("status")
                            with self._lock:
                                state = wave_record["subtasks"][sid]
                                state["elapsed_ms"] = int(snap.get("elapsed_ms") or 0)
                                if snap.get("thread_id"):
                                    state["thread_id"] = snap["thread_id"]
                                if snap.get("model"):
                                    state["model"] = snap["model"]
                                if snap.get("reasoning_effort"):
                                    state["reasoning_effort"] = snap["reasoning_effort"]

                            if job_status in _TERMINAL_JOB_STATUSES:
                                del running[sid]
                                finished_any = True
                                res = snap.get("result") if isinstance(snap.get("result"), dict) else {}
                                with self._lock:
                                    state = wave_record["subtasks"][sid]
                                    state["status"] = job_status
                                    state["changed_files"] = list(res.get("changed_files") or [])
                                    state["total_changed_lines"] = int(res.get("total_changed_lines") or 0)
                                    state["scope_violations"] = list(res.get("scope_violations") or [])
                                    state["summary_preview"] = str(res.get("text") or "")[:500]
                                    state["error"] = snap.get("error")
                                    if isinstance(snap.get("quota_disposition"), dict):
                                        state["quota_disposition"] = deepcopy(snap["quota_disposition"])
                                if job_status != "completed" and failure_policy == "fail_fast":
                                    abort_remaining = True

                        if running and not finished_any:
                            time.sleep(max(0.01, min(1.0, poll_interval_sec)))
            finally:
                with self._lock:
                    self._finalize_wave_locked(wave_record)

        thread = threading.Thread(target=_coordinator, name=f"codex-{wave_id}", daemon=True)
        thread.start()
        return self.snapshot(wave_id)

    def _finalize_wave_locked(self, wave: dict[str, Any]) -> None:
        states = list(wave["subtasks"].values())
        completed = sum(1 for s in states if s["status"] == "completed")
        failed = sum(1 for s in states if s["status"] in ("failed", "withdrawn_to_antigravity"))
        skipped = sum(1 for s in states if s["status"] == "skipped")
        cancelled = sum(1 for s in states if s["status"] == "cancelled")

        seen_files: dict[str, dict[str, str]] = {}
        violations: list[dict[str, Any]] = []
        total_lines = 0
        for st in states:
            for cf in st.get("changed_files") or []:
                if isinstance(cf, dict) and cf.get("path"):
                    seen_files[cf["path"]] = dict(cf)
            total_lines += int(st.get("total_changed_lines") or 0)
            for v in st.get("scope_violations") or []:
                violations.append({**dict(v), "subtask_id": st["id"]})

        if wave["cancel_requested"]:
            final_status = "cancelled"
        elif failed == 0 and skipped == 0 and cancelled == 0:
            final_status = "completed"
        elif completed > 0:
            final_status = "partial_failed"
        else:
            final_status = "failed"

        wave["status"] = final_status
        wave["completed_at"] = time.monotonic()
        wave["aggregated"] = {
            "completed_count": completed,
            "failed_count": failed,
            "skipped_count": skipped,
            "cancelled_count": cancelled,
            "total_count": len(states),
            "changed_files": list(seen_files.values()),
            "total_changed_lines": total_lines,
            "scope_violations": violations,
        }
        wave["done_event"].set()

    @staticmethod
    def _serialize_locked(wave: dict[str, Any]) -> dict[str, Any]:
        end = wave.get("completed_at")
        if end is None:
            end = time.monotonic()
        states = list(wave["subtasks"].values())
        completed = sum(1 for s in states if s["status"] == "completed")
        failed = sum(1 for s in states if s["status"] in ("failed", "withdrawn_to_antigravity"))
        skipped = sum(1 for s in states if s["status"] == "skipped")
        cancelled = sum(1 for s in states if s["status"] == "cancelled")
        agg = deepcopy(wave["aggregated"])
        agg.update({
            "completed_count": completed,
            "failed_count": failed,
            "skipped_count": skipped,
            "cancelled_count": cancelled,
            "total_count": len(states),
        })
        return {
            "wave_id": wave["wave_id"],
            "status": wave["status"],
            "cwd": wave["cwd"],
            "session_key": wave["session_key"],
            "profile_id": wave["profile_id"],
            "failure_policy": wave["failure_policy"],
            "max_parallel": wave["max_parallel"],
            "created_at": wave["created_at"],
            "elapsed_ms": max(0, int((end - wave["started_at"]) * 1000)),
            "current_layer": wave["current_layer"],
            "layer_count": wave["layer_count"],
            "layers": [list(layer) for layer in wave["layers"]],
            "subtasks": deepcopy(states),
            "aggregated": agg,
        }

    def snapshot(self, wave_id: str) -> dict[str, Any]:
        with self._lock:
            self._prune_locked()
            wave = self._waves.get(wave_id)
            if wave is None:
                raise ValueError(f"Unknown wave_id: {wave_id}")
            return self._serialize_locked(wave)

    def get_status(
        self,
        wave_id: str,
        *,
        wait_sec: float = 0.0,
        cancel: bool = False,
    ) -> dict[str, Any]:
        if isinstance(wait_sec, bool) or not isinstance(wait_sec, (int, float)) or wait_sec < 0 or wait_sec > 140:
            raise ValueError("Parameter 'wait_sec' must be a number between 0 and 140.")
        cancel_fn: Callable[[str], Any] | None = None
        running_jobs: list[str] = []
        with self._lock:
            self._prune_locked()
            wave = self._waves.get(wave_id)
            if wave is None:
                raise ValueError(f"Unknown wave_id: {wave_id}")
            event = wave["done_event"]
            if cancel and wave["status"] == "running":
                wave["cancel_requested"] = True
                cancel_fn = wave.get("_cancel_fn")
                running_jobs = [
                    st["job_id"] for st in wave["subtasks"].values()
                    if st["status"] == "running" and st.get("job_id")
                ]
        if cancel and cancel_fn is not None:
            for jid in running_jobs:
                try:
                    cancel_fn(jid)
                except Exception:
                    pass
            event.wait(timeout=min(5.0, float(wait_sec) if wait_sec > 0 else 2.0))
        elif wait_sec > 0:
            event.wait(timeout=float(wait_sec))
        return self.snapshot(wave_id)

    def list_active_waves(
        self,
        *,
        session_key: str | None = None,
        session_only: bool = False,
    ) -> list[dict[str, Any]]:
        with self._lock:
            self._prune_locked()
            items: list[dict[str, Any]] = []
            for wave in self._waves.values():
                if wave["status"] != "running":
                    continue
                if session_only and (not session_key or wave.get("session_key") != session_key):
                    continue
                items.append(self._serialize_locked(wave))
            items.sort(key=lambda w: w["elapsed_ms"])
            return items

    def shutdown(self) -> None:
        with self._lock:
            self._shutdown = True
            for wave in self._waves.values():
                wave["cancel_requested"] = True
                wave["done_event"].set()
