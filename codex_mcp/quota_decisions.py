"""Crash-safe SQLite store and CLI fallback for persisted quota-interrupt decisions."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import sys
import threading
import time
import uuid
from typing import Any, Iterator

VALID_SOURCES = frozenset({"codex", "agy"})
VALID_STATES = frozenset({
    "pending", "waiting_reset", "resuming", "ready_to_resume",
    "resolved", "cancelled", "action_failed", "superseded",
})
ACTIVE_STATES = frozenset({"pending", "waiting_reset", "resuming", "ready_to_resume", "action_failed"})
TERMINAL_STATES = frozenset({"resolved", "cancelled", "superseded"})
VALID_ACTIONS = frozenset({
    "wait_for_reset", "handback_local", "manual_resume", "offload_to_codex",
    "switch_secondary_pool", "cancel_task", "dismiss",
})
VALID_RESOLVED_BY = frozenset({"sidebar", "chat", "cli", "policy"})

_MAX_TERMINAL_ROWS = 100
_TERMINAL_TTL_SEC = 7 * 24 * 3600
_MAX_PREVIEW_CHARS = 240
_SAFE_RESUME_ARG_KEYS = frozenset({
    "cwd", "prompt", "acceptance_criteria", "thread_id",
    "allowed_paths", "forbidden_paths", "sandbox", "execution_track",
    "session_key", "model", "reasoning_effort", "execution_engine", "review_round",
    "allow_high_cost_model", "timeout_sec", "output_dir", "variants", "purpose",
    "paths", "base_ref", "blind_plan", "user_request", "context_paths", "constraints",
})

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS quota_decisions (
    id TEXT PRIMARY KEY,
    dedupe_key TEXT NOT NULL,
    session_key TEXT,
    source TEXT NOT NULL,
    state TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    stage TEXT NOT NULL DEFAULT 'other',
    reason TEXT NOT NULL DEFAULT '',
    tool TEXT,
    job_id TEXT,
    thread_id TEXT,
    cwd TEXT,
    prompt_preview TEXT NOT NULL DEFAULT '',
    resets_at INTEGER,
    resets_at_iso TEXT,
    resume_wait_sec INTEGER,
    available_choices_json TEXT NOT NULL,
    recommended_choice TEXT,
    secondary_pool_usable INTEGER NOT NULL DEFAULT 0,
    agy_exhausted INTEGER NOT NULL DEFAULT 0,
    resume_spec_json TEXT,
    auto_resume INTEGER NOT NULL DEFAULT 0,
    resume_active INTEGER NOT NULL DEFAULT 0,
    choice TEXT,
    resolved_by TEXT,
    resumed_job_id TEXT,
    resolution_note TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    resolved_at REAL
);
CREATE INDEX IF NOT EXISTS idx_qd_dedupe_state ON quota_decisions (dedupe_key, state);
CREATE INDEX IF NOT EXISTS idx_qd_session_state ON quota_decisions (session_key, state, updated_at DESC);
CREATE TABLE IF NOT EXISTS continuity_tasks (
    logical_task_id TEXT PRIMARY KEY,
    job_id TEXT, session_key TEXT, tool TEXT, engine TEXT, binding_mode TEXT,
    state TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1, owner_token TEXT,
    attempt_count INTEGER NOT NULL, max_attempts INTEGER NOT NULL,
    tried_accounts_json TEXT NOT NULL, current_account_id TEXT, last_error TEXT,
    checkpoint_json TEXT, resume_spec_json TEXT,
    created_at REAL NOT NULL, updated_at REAL NOT NULL, completed_at REAL
);
CREATE INDEX IF NOT EXISTS idx_continuity_state ON continuity_tasks (state, updated_at);
CREATE TABLE IF NOT EXISTS continuity_attempts (
    attempt_id TEXT PRIMARY KEY, logical_task_id TEXT NOT NULL REFERENCES continuity_tasks(logical_task_id),
    attempt_no INTEGER NOT NULL, account_id TEXT NOT NULL, engine TEXT, thread_id TEXT,
    status TEXT NOT NULL, started_at REAL NOT NULL, ended_at REAL, error TEXT, summary_json TEXT,
    UNIQUE (logical_task_id, attempt_no)
);
"""

_RECOVERABLE = ("interrupted", "checkpointed", "pending", "waiting_reset", "ready_to_resume")
_CONTINUITY_TERMINAL = ("completed", "failed", "cancelled")


def _continuity_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {key.removesuffix("_json"): json.loads(value) if key.endswith("_json") and value else value
            for key, value in dict(row).items()}


def default_decisions_db_path(base_dir: Path | None = None) -> Path:
    override = os.environ.get("CODEX_QUOTA_DECISIONS_DB", "").strip()
    if override:
        return Path(override).expanduser()
    root = base_dir if base_dir is not None else Path(__file__).resolve().parent.parent
    return root / "codex-mcp-quota-decisions.db"


def sanitize_resume_spec(spec: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(spec, dict):
        return None
    tool = spec.get("tool")
    raw_args = spec.get("args")
    if not isinstance(tool, str) or tool not in {
        "codex_ask", "codex_run_task", "codex_start_task", "codex_review", "codex_generate_image",
    }:
        return None
    if not isinstance(raw_args, dict):
        return None
    cleaned_args: dict[str, Any] = {}
    for key, val in raw_args.items():
        if key not in _SAFE_RESUME_ARG_KEYS or val is None:
            continue
        if isinstance(val, (str, int, float, bool)):
            cleaned_args[key] = val
        elif isinstance(val, list) and all(isinstance(item, str) for item in val):
            cleaned_args[key] = list(val)
    if tool in {"codex_run_task", "codex_start_task"} and (not cleaned_args.get("prompt") or not cleaned_args.get("cwd")):
        return None
    if tool == "codex_ask" and not (cleaned_args.get("prompt") or (cleaned_args.get("blind_plan") and cleaned_args.get("user_request"))):
        return None
    if tool == "codex_review" and (not cleaned_args.get("acceptance_criteria") or not cleaned_args.get("cwd")):
        return None
    if tool == "codex_generate_image" and (not cleaned_args.get("prompt") or not cleaned_args.get("cwd")):
        return None
    return {"tool": tool, "args": cleaned_args}


def _row_to_public(row: sqlite3.Row) -> dict[str, Any]:
    try:
        choices = json.loads(row["available_choices_json"])
        if not isinstance(choices, list):
            choices = []
    except Exception:
        choices = []
    return {
        "decision_id": row["id"],
        "dedupe_key": row["dedupe_key"],
        "session_key": row["session_key"],
        "source": row["source"],
        "state": row["state"],
        "revision": int(row["revision"]),
        "stage": row["stage"],
        "reason": row["reason"],
        "account_id": row["account_id"] if "account_id" in row.keys() else None,
        "binding_mode": row["binding_mode"] if "binding_mode" in row.keys() else None,
        "engine": row["engine"] if "engine" in row.keys() else None,
        "tool": row["tool"],
        "job_id": row["job_id"],
        "thread_id": row["thread_id"],
        "cwd": row["cwd"],
        "prompt_preview": row["prompt_preview"],
        "resets_at": row["resets_at"],
        "resets_at_iso": row["resets_at_iso"],
        "resume_wait_sec": row["resume_wait_sec"],
        "available_choices": [str(c) for c in choices if isinstance(c, str)],
        "recommended_choice": row["recommended_choice"],
        "secondary_pool_usable": bool(row["secondary_pool_usable"]),
        "agy_exhausted": bool(row["agy_exhausted"]),
        "can_auto_resume": bool(row["resume_spec_json"]),
        "auto_resume": bool(row["auto_resume"]),
        "choice": row["choice"],
        "resolved_by": row["resolved_by"],
        "resumed_job_id": row["resumed_job_id"],
        "resolution_note": row["resolution_note"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "resolved_at": row["resolved_at"],
    }


class QuotaDecisionStore:
    """Thread-safe, multi-process-safe SQLite store for quota-interrupt decisions."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self._lock = threading.RLock()
        self._ensure_schema()

    @contextmanager
    def _connect(self, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
            if immediate:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            if immediate and conn.in_transaction:
                conn.execute("COMMIT")
        except BaseException:
            if immediate and conn.in_transaction:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
            raise
        finally:
            conn.close()

    def _ensure_schema(self) -> None:
        with self._lock, self._connect(immediate=True) as conn:
            conn.executescript(_SCHEMA_SQL)
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(quota_decisions)").fetchall()}
            if "resume_active" not in cols:
                conn.execute("ALTER TABLE quota_decisions ADD COLUMN resume_active INTEGER NOT NULL DEFAULT 0")
            if "account_id" not in cols:
                conn.execute("ALTER TABLE quota_decisions ADD COLUMN account_id TEXT")
            if "binding_mode" not in cols:
                conn.execute("ALTER TABLE quota_decisions ADD COLUMN binding_mode TEXT")
            if "engine" not in cols:
                conn.execute("ALTER TABLE quota_decisions ADD COLUMN engine TEXT")

    def upsert_continuity_task(
        self, logical_task_id: str, *, job_id=None, session_key=None, tool=None, engine=None,
        binding_mode="follow_global", state="running", current_account_id=None, attempt_count=1,
        max_attempts=3, tried_accounts=None, resume_spec=None, checkpoint=None,
    ) -> dict[str, Any]:
        """Register an initial attempt. Re-registration must not reset a claim or cancellation."""
        now = time.time()
        tried = list(tried_accounts or [])
        if current_account_id and current_account_id not in tried:
            tried.append(current_account_id)
        with self._lock, self._connect(immediate=True) as conn:
            conn.execute(
                """INSERT INTO continuity_tasks (
                    logical_task_id, job_id, session_key, tool, engine, binding_mode, state,
                    current_account_id, attempt_count, max_attempts, tried_accounts_json,
                    resume_spec_json, checkpoint_json, created_at, updated_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(logical_task_id) DO UPDATE SET
                    job_id = COALESCE(excluded.job_id, job_id), session_key = COALESCE(excluded.session_key, session_key),
                    tool = COALESCE(excluded.tool, tool), engine = COALESCE(excluded.engine, engine),
                    resume_spec_json = COALESCE(excluded.resume_spec_json, resume_spec_json),
                    updated_at = excluded.updated_at, revision = revision + 1
                WHERE completed_at IS NULL AND owner_token IS NULL""",
                (logical_task_id, job_id, session_key, tool, engine, binding_mode, state, current_account_id,
                 attempt_count, max_attempts, json.dumps(tried), json.dumps(resume_spec) if resume_spec else None,
                 json.dumps(checkpoint) if checkpoint is not None else None, now, now,
                 now if state in _CONTINUITY_TERMINAL else None),
            )
            return _continuity_row(conn.execute(
                "SELECT * FROM continuity_tasks WHERE logical_task_id = ?", (logical_task_id,),
            ).fetchone())

    def save_continuity_checkpoint(
        self, logical_task_id: str, checkpoint: dict, *, state="interrupted", last_error=None,
        expected_revision=None, owner_token=None,
    ) -> dict[str, Any] | None:
        return self.transition_continuity_task(
            logical_task_id, state=state, checkpoint=checkpoint, last_error=last_error,
            expected_revision=expected_revision, owner_token=owner_token,
        )

    def record_continuity_attempt(
        self, logical_task_id: str, *, account_id: str, attempt_no=1, attempt_id=None,
        engine=None, thread_id=None, status="running", owner_token=None,
    ) -> dict[str, Any] | None:
        with self._lock, self._connect(immediate=True) as conn:
            row = conn.execute(
                """INSERT INTO continuity_attempts (
                    attempt_id, logical_task_id, attempt_no, account_id, engine, thread_id, status, started_at
                ) SELECT ?, logical_task_id, attempt_count, ?, COALESCE(?, engine), ?, ?, ? FROM continuity_tasks
                  WHERE logical_task_id = ? AND attempt_count = ? AND owner_token IS ?
                    AND completed_at IS NULL AND (current_account_id IS NULL OR current_account_id = ?)
                ON CONFLICT(logical_task_id, attempt_no) DO UPDATE SET
                    thread_id = COALESCE(excluded.thread_id, thread_id)
                WHERE attempt_id = excluded.attempt_id AND ended_at IS NULL RETURNING *""",
                (attempt_id or f"att_{uuid.uuid4().hex[:12]}", account_id, engine, thread_id,
                 status, time.time(), logical_task_id, attempt_no, owner_token, account_id),
            ).fetchone()
            return _continuity_row(row)

    def finish_continuity_attempt(
        self, attempt_id: str, *, status: str, thread_id=None, error=None, summary=None, owner_token=None,
    ) -> dict[str, Any] | None:
        with self._lock, self._connect(immediate=True) as conn:
            return _continuity_row(conn.execute(
                """UPDATE continuity_attempts SET status = ?, thread_id = COALESCE(?, thread_id),
                       error = ?, summary_json = ?, ended_at = ?
                   WHERE attempt_id = ? AND ended_at IS NULL AND EXISTS (
                       SELECT 1 FROM continuity_tasks t WHERE t.logical_task_id = continuity_attempts.logical_task_id
                       AND t.owner_token IS ? AND t.attempt_count = continuity_attempts.attempt_no
                       AND t.completed_at IS NULL
                   ) RETURNING *""",
                (status, thread_id, error, json.dumps(summary) if summary is not None else None,
                 time.time(), attempt_id, owner_token),
            ).fetchone())

    def claim_next_continuity_attempt(
        self, logical_task_id: str, *, expected_revision: int, owner_token: str, next_account_id: str,
    ) -> dict[str, Any] | None:
        """Reserve the next sequence number and create its attempt in one write transaction."""
        if not owner_token or not next_account_id:
            return None
        now = time.time()
        with self._lock, self._connect(immediate=True) as conn:
            task = _continuity_row(conn.execute(
                """SELECT * FROM continuity_tasks WHERE logical_task_id = ? AND revision = ?
                   AND owner_token IS NULL AND completed_at IS NULL AND binding_mode != 'pinned'
                   AND attempt_count < max_attempts""", (logical_task_id, expected_revision),
            ).fetchone())
            if not task or task["state"] not in _RECOVERABLE or next_account_id in task["tried_accounts"]:
                return None
            task = _continuity_row(conn.execute(
                """UPDATE continuity_tasks SET state = 'resuming', owner_token = ?, revision = revision + 1,
                       current_account_id = ?, attempt_count = attempt_count + 1, tried_accounts_json = ?, updated_at = ?
                   WHERE logical_task_id = ? AND revision = ? RETURNING *""",
                (owner_token, next_account_id, json.dumps([*task["tried_accounts"], next_account_id]),
                 now, logical_task_id, expected_revision),
            ).fetchone())
            attempt_id = f"att_{uuid.uuid4().hex[:12]}"
            conn.execute(
                """INSERT INTO continuity_attempts
                   (attempt_id, logical_task_id, attempt_no, account_id, engine, status, started_at)
                   VALUES (?, ?, ?, ?, ?, 'running', ?)""",
                (attempt_id, logical_task_id, task["attempt_count"], next_account_id, task["engine"], now),
            )
            return {**task, "attempt_id": attempt_id, "attempt_no": task["attempt_count"]}

    def transition_continuity_task(
        self, logical_task_id: str, state: str, *, expected_revision=None, owner_token=None,
        last_error=None, checkpoint=None,
    ) -> dict[str, Any] | None:
        now = time.time()
        with self._lock, self._connect(immediate=True) as conn:
            row = conn.execute(
                """UPDATE continuity_tasks SET state = ?, revision = revision + 1, updated_at = ?,
                       last_error = ?, checkpoint_json = COALESCE(?, checkpoint_json),
                       owner_token = CASE WHEN ? IN ('running', 'resuming') THEN owner_token END, completed_at = ?
                   WHERE logical_task_id = ? AND completed_at IS NULL
                     AND (? IS NULL OR revision = ?) AND (? = 'cancelled' OR owner_token IS ?)
                   RETURNING *""",
                (state, now, last_error, json.dumps(checkpoint) if checkpoint is not None else None, state,
                 now if state in _CONTINUITY_TERMINAL else None, logical_task_id,
                 expected_revision, expected_revision, state, owner_token),
            ).fetchone()
            if row and state == "cancelled":
                conn.execute(
                    """UPDATE continuity_attempts SET status = 'cancelled', ended_at = ?
                       WHERE logical_task_id = ? AND ended_at IS NULL""", (now, logical_task_id),
                )
            return _continuity_row(row)

    def cancel_continuity_task(self, logical_task_id: str, *, reason=None) -> dict[str, Any] | None:
        return self.transition_continuity_task(logical_task_id, "cancelled", last_error=reason)

    def get_continuity_task(self, logical_task_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            return _continuity_row(conn.execute(
                "SELECT * FROM continuity_tasks WHERE logical_task_id = ?", (logical_task_id,),
            ).fetchone())

    def list_continuity_tasks(self, session_key=None, *, include_completed=False, states=None) -> list[dict]:
        clauses, params = [], []
        if session_key is not None:
            clauses.append("session_key = ?")
            params.append(session_key)
        if states is not None:
            clauses.append(f"state IN ({','.join('?' for _ in states)})")
            params.extend(states)
        elif not include_completed:
            clauses.append("completed_at IS NULL")
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM continuity_tasks" + where + " ORDER BY updated_at DESC", params)
            return [_continuity_row(row) for row in rows]

    def list_recoverable_continuity_tasks(self, session_key=None) -> list[dict]:
        return [task for task in self.list_continuity_tasks(session_key, states=_RECOVERABLE)
                if task["binding_mode"] != "pinned" and task["attempt_count"] < task["max_attempts"]
                and task["owner_token"] is None]

    def reconcile_orphaned_continuity_tasks(
        self,
        *,
        stale_after_sec: float = 0.0,
        active_job_ids: set[str] | None = None,
        active_logical_ids: set[str] | None = None,
    ) -> int:
        """Recover orphaned continuity_tasks left mid-flight or mid-claim after a crash/restart."""
        now = time.time()
        cutoff = now - max(0.0, stale_after_sec)
        live_jobs = set(active_job_ids or ())
        live_logical = set(active_logical_ids or ())
        reconciled = 0
        with self._lock, self._connect(immediate=True) as conn:
            rows = conn.execute(
                """
                SELECT * FROM continuity_tasks
                WHERE completed_at IS NULL
                  AND (
                    state IN ('resuming', 'checkpointing', 'reconciling', 'waiting_route')
                    OR (state = 'running' AND updated_at <= ?)
                    OR (owner_token IS NOT NULL AND updated_at <= ?)
                  )
                """,
                (cutoff, cutoff),
            ).fetchall()
            for row in rows:
                if row["logical_task_id"] in live_logical:
                    continue
                if row["job_id"] and row["job_id"] in live_jobs:
                    continue
                if float(row["updated_at"] or 0.0) > cutoff:
                    continue
                cp = None
                if row["checkpoint_json"]:
                    try:
                        cp = json.loads(row["checkpoint_json"])
                    except Exception:
                        cp = None
                has_risk = (
                    not isinstance(cp, dict)
                    or bool(cp.get("external_conflicts"))
                    or bool(cp.get("uncertain_commands"))
                )
                next_state = "needs_confirmation" if has_risk else "interrupted"
                conn.execute(
                    """
                    UPDATE continuity_attempts
                    SET status = 'interrupted', ended_at = COALESCE(ended_at, ?)
                    WHERE logical_task_id = ? AND status = 'running'
                    """,
                    (now, row["logical_task_id"]),
                )
                cur = conn.execute(
                    """
                    UPDATE continuity_tasks
                    SET state = ?, owner_token = NULL, updated_at = ?, revision = revision + 1
                    WHERE logical_task_id = ? AND revision = ?
                    """,
                    (next_state, now, row["logical_task_id"], row["revision"]),
                )
                reconciled += int(cur.rowcount or 0)
            self._prune_locked(conn, now)
        return reconciled

    def _prune_locked(self, conn: sqlite3.Connection, now: float) -> None:
        cutoff = now - _TERMINAL_TTL_SEC
        conn.execute(
            """
            DELETE FROM quota_decisions
            WHERE state IN ('resolved', 'cancelled', 'superseded', 'action_failed', 'ready_to_resume')
              AND resume_active = 0
              AND updated_at < ?
            """,
            (cutoff,),
        )
        conn.execute(
            """
            DELETE FROM quota_decisions
            WHERE id IN (
                SELECT id FROM quota_decisions
                WHERE state IN ('resolved', 'cancelled', 'superseded')
                  AND resume_active = 0
                ORDER BY updated_at DESC
                LIMIT -1 OFFSET ?
            )
            """,
            (_MAX_TERMINAL_ROWS,),
        )
        conn.execute(
            """
            DELETE FROM continuity_attempts
            WHERE logical_task_id IN (
                SELECT logical_task_id FROM continuity_tasks
                WHERE completed_at IS NOT NULL AND updated_at < ?
            )
            """,
            (cutoff,),
        )
        conn.execute(
            """
            DELETE FROM continuity_tasks
            WHERE completed_at IS NOT NULL AND updated_at < ?
            """,
            (cutoff,),
        )
        conn.execute(
            """
            DELETE FROM continuity_attempts
            WHERE logical_task_id IN (
                SELECT logical_task_id FROM continuity_tasks
                WHERE completed_at IS NOT NULL
                ORDER BY updated_at DESC
                LIMIT -1 OFFSET ?
            )
            """,
            (_MAX_TERMINAL_ROWS,),
        )
        conn.execute(
            """
            DELETE FROM continuity_tasks
            WHERE logical_task_id IN (
                SELECT logical_task_id FROM continuity_tasks
                WHERE completed_at IS NOT NULL
                ORDER BY updated_at DESC
                LIMIT -1 OFFSET ?
            )
            """,
            (_MAX_TERMINAL_ROWS,),
        )

    def record_pending(
        self,
        *,
        dedupe_key: str,
        source: str,
        session_key: str | None = None,
        stage: str = "other",
        reason: str = "",
        tool: str | None = None,
        job_id: str | None = None,
        thread_id: str | None = None,
        cwd: str | None = None,
        prompt_preview: str = "",
        resets_at: int | None = None,
        resets_at_iso: str | None = None,
        resume_wait_sec: int | None = None,
        available_choices: list[str] | None = None,
        recommended_choice: str | None = None,
        secondary_pool_usable: bool = False,
        agy_exhausted: bool = False,
        resume_spec: dict[str, Any] | None = None,
        account_id: str | None = None,
        binding_mode: str | None = None,
        engine: str | None = None,
    ) -> dict[str, Any]:
        if source not in VALID_SOURCES:
            raise ValueError(f"Unsupported quota decision source: {source!r}")
        now = time.time()
        clean_choices = [str(c) for c in (available_choices or ["cancel_task"]) if isinstance(c, str)]
        if not clean_choices:
            clean_choices = ["cancel_task"]
        choices_json = json.dumps(clean_choices, ensure_ascii=False, separators=(",", ":"))
        preview = (prompt_preview or "").strip()[:_MAX_PREVIEW_CHARS]
        sanitized_spec = sanitize_resume_spec(resume_spec)
        spec_json = json.dumps(sanitized_spec, ensure_ascii=False, separators=(",", ":")) if sanitized_spec else None

        with self._lock, self._connect(immediate=True) as conn:
            existing = conn.execute(
                """
                SELECT * FROM quota_decisions
                WHERE dedupe_key = ? AND state IN ('pending', 'waiting_reset', 'resuming', 'ready_to_resume')
                ORDER BY updated_at DESC LIMIT 1
                """,
                (dedupe_key,),
            ).fetchone()
            if existing is not None:
                # Update volatile metadata without clobbering committed state/choice.
                next_spec = spec_json if spec_json is not None else existing["resume_spec_json"]
                next_preview = preview or existing["prompt_preview"]
                next_job = job_id or existing["job_id"]
                next_thread = thread_id or existing["thread_id"]
                next_cwd = cwd or existing["cwd"]
                next_tool = tool or existing["tool"]
                next_account = account_id or (existing["account_id"] if "account_id" in existing.keys() else None)
                next_binding = binding_mode or (existing["binding_mode"] if "binding_mode" in existing.keys() else None)
                next_engine = engine or (existing["engine"] if "engine" in existing.keys() else None)
                conn.execute(
                    """
                    UPDATE quota_decisions
                    SET resets_at = ?, resets_at_iso = ?, resume_wait_sec = ?,
                        available_choices_json = ?, recommended_choice = ?,
                        secondary_pool_usable = ?, agy_exhausted = ?,
                        resume_spec_json = ?, prompt_preview = ?,
                        job_id = ?, thread_id = ?, cwd = ?, tool = ?,
                        account_id = ?, binding_mode = ?, engine = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        resets_at, resets_at_iso, resume_wait_sec,
                        choices_json, recommended_choice,
                        1 if secondary_pool_usable else 0, 1 if agy_exhausted else 0,
                        next_spec, next_preview,
                        next_job, next_thread, next_cwd, next_tool,
                        next_account, next_binding, next_engine,
                        now, existing["id"],
                    ),
                )
                row = conn.execute("SELECT * FROM quota_decisions WHERE id = ?", (existing["id"],)).fetchone()
                return _row_to_public(row)

            decision_id = f"qd_{uuid.uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO quota_decisions (
                    id, dedupe_key, session_key, source, state, revision,
                    stage, reason, tool, job_id, thread_id, cwd, prompt_preview,
                    resets_at, resets_at_iso, resume_wait_sec,
                    available_choices_json, recommended_choice,
                    secondary_pool_usable, agy_exhausted, resume_spec_json,
                    account_id, binding_mode, engine,
                    auto_resume, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'pending', 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    decision_id, dedupe_key, session_key, source,
                    stage or "other", reason or "", tool, job_id, thread_id, cwd, preview,
                    resets_at, resets_at_iso, resume_wait_sec,
                    choices_json, recommended_choice,
                    1 if secondary_pool_usable else 0, 1 if agy_exhausted else 0, spec_json,
                    account_id, binding_mode, engine,
                    now, now,
                ),
            )
            self._prune_locked(conn, now)
            row = conn.execute("SELECT * FROM quota_decisions WHERE id = ?", (decision_id,)).fetchone()
            return _row_to_public(row)

    def get(self, decision_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM quota_decisions WHERE id = ?", (decision_id,)).fetchone()
            return _row_to_public(row) if row is not None else None

    def cancelled_decision_ids(self, decision_ids: list[str]) -> set[str]:
        """Read only the cancellation state, without loading saved prompts or the UI page."""
        if not decision_ids:
            return set()
        placeholders = ",".join("?" for _ in decision_ids)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"SELECT id FROM quota_decisions WHERE id IN ({placeholders}) "
                "AND (state = 'cancelled' OR choice = 'cancel_task')",
                decision_ids,
            )
            return {row["id"] for row in rows}

    def get_resume_spec(self, decision_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT resume_spec_json FROM quota_decisions WHERE id = ?", (decision_id,)).fetchone()
            if row is None or not row["resume_spec_json"]:
                return None
            try:
                parsed = json.loads(row["resume_spec_json"])
                return sanitize_resume_spec(parsed)
            except Exception:
                return None

    def list_decisions(
        self,
        session_key: str | None = None,
        *,
        include_resolved: bool = False,
        include_global: bool = True,
        states: set[str] | frozenset[str] | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if states is not None:
            placeholders = ",".join("?" for _ in states)
            clauses.append(f"state IN ({placeholders})")
            params.extend(sorted(states))
        elif not include_resolved:
            clauses.append("state IN ('pending', 'waiting_reset', 'resuming', 'ready_to_resume', 'action_failed')")
        if session_key is not None:
            if include_global:
                clauses.append("(session_key = ? OR session_key IS NULL)")
            else:
                clauses.append("session_key = ?")
            params.append(session_key)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            f"SELECT * FROM quota_decisions {where} "
            "ORDER BY CASE state "
            "WHEN 'pending' THEN 0 WHEN 'ready_to_resume' THEN 1 "
            "WHEN 'resuming' THEN 2 WHEN 'waiting_reset' THEN 3 "
            "WHEN 'action_failed' THEN 4 ELSE 5 END, updated_at DESC LIMIT 50"
        )
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [_row_to_public(row) for row in rows]

    def has_open_decision_for_account(self, account_id: str, *, source: str = "codex") -> bool:
        """Return True if any non-terminal decision references this account_id (unbounded by display LIMIT)."""
        clean = str(account_id or "").strip()
        if not clean:
            return False
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM quota_decisions
                WHERE source = ? AND account_id = ?
                  AND state IN ('pending', 'waiting_reset', 'resuming', 'ready_to_resume', 'action_failed')
                LIMIT 1
                """,
                (source, clean),
            ).fetchone()
            return row is not None

    def list_due_waiting_decisions(self, now_ts: float) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM quota_decisions
                WHERE state = 'waiting_reset' AND auto_resume = 1
                  AND (resets_at IS NULL OR resets_at <= ?)
                ORDER BY COALESCE(resets_at, 0) ASC, created_at ASC
                """,
                (now_ts,),
            )
            return [_row_to_public(row) for row in rows]

    def has_waiting_decisions(self) -> bool:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM quota_decisions WHERE state = 'waiting_reset' AND auto_resume = 1 LIMIT 1",
            ).fetchone()
            return row is not None

    def resolve(
        self,
        decision_id: str,
        action: str,
        *,
        expected_revision: int | None = None,
        resolved_by: str = "sidebar",
        resolution_note: str | None = None,
    ) -> dict[str, Any]:
        if action not in VALID_ACTIONS:
            raise ValueError(f"Unsupported quota decision action: {action!r}")
        if resolved_by not in VALID_RESOLVED_BY:
            raise ValueError(f"Unsupported resolved_by value: {resolved_by!r}")
        now = time.time()

        with self._lock, self._connect(immediate=True) as conn:
            row = conn.execute("SELECT * FROM quota_decisions WHERE id = ?", (decision_id,)).fetchone()
            if row is None:
                return {"outcome": "not_found", "decision": None}
            current = _row_to_public(row)
            if expected_revision is not None and current["revision"] != expected_revision:
                # Still report already_resolved / conflict cleanly if terminal or already chosen.
                if current["state"] in TERMINAL_STATES or current["state"] in {"waiting_reset", "resuming"}:
                    if current["choice"] == action:
                        return {"outcome": "already_resolved", "decision": current}
                    if action != "cancel_task":
                        return {"outcome": "conflict", "decision": current}
                return {"outcome": "stale", "decision": current}

            state = current["state"]
            cancelling_resumed = state == "resolved" and action == "cancel_task" and current["resumed_job_id"]
            if state in TERMINAL_STATES and not cancelling_resumed:
                outcome = "already_resolved" if current["choice"] == action else "conflict"
                return {"outcome": outcome, "decision": current}

            if state == "resuming" or cancelling_resumed:
                if action == "wait_for_reset":
                    return {"outcome": "already_resolved", "decision": current}
                if action == "cancel_task":
                    next_state = "cancelled"
                    next_choice = "cancel_task"
                    auto_resume = 0
                elif action == "dismiss":
                    next_state = "resolved"
                    next_choice = current["choice"] or "dismiss"
                    auto_resume = 0
                else:
                    return {"outcome": "conflict", "decision": current}
            elif state in {"waiting_reset", "ready_to_resume"}:
                if action == "wait_for_reset":
                    return {"outcome": "already_resolved", "decision": current}
                if action == "cancel_task":
                    next_state = "cancelled"
                    next_choice = "cancel_task"
                    auto_resume = 0
                elif action == "manual_resume":
                    next_state = "resolved"
                    next_choice = "manual_resume"
                    auto_resume = 0
                elif action == "dismiss" and state == "ready_to_resume":
                    next_state = "resolved"
                    next_choice = current["choice"] or "wait_for_reset"
                    auto_resume = 0
                else:
                    return {"outcome": "conflict", "decision": current}
            elif state == "action_failed":
                if action == "dismiss":
                    next_state = "resolved"
                    next_choice = current["choice"] or "dismiss"
                    auto_resume = 0
                elif action == "cancel_task":
                    next_state = "cancelled"
                    next_choice = "cancel_task"
                    auto_resume = 0
                else:
                    return {"outcome": "conflict", "decision": current}
            else:
                # state == 'pending'
                if action == "dismiss":
                    return {"outcome": "unavailable", "decision": current}
                if action not in {"cancel_task", "manual_resume"} and action not in current["available_choices"]:
                    return {"outcome": "unavailable", "decision": current}
                if action == "wait_for_reset":
                    next_state = "waiting_reset"
                    next_choice = "wait_for_reset"
                    auto_resume = 1
                elif action == "cancel_task":
                    next_state = "cancelled"
                    next_choice = "cancel_task"
                    auto_resume = 0
                else:
                    next_state = "resolved"
                    next_choice = action
                    auto_resume = 0

            note = resolution_note if resolution_note is not None else current["resolution_note"]
            cur = conn.execute(
                """
                UPDATE quota_decisions
                SET state = ?, choice = ?, auto_resume = ?, resume_active = 0, resolved_by = ?,
                    resolution_note = ?, resolved_at = ?, updated_at = ?, revision = revision + 1
                WHERE id = ? AND revision = ?
                """,
                (next_state, next_choice, auto_resume, resolved_by, note, now, now, decision_id, current["revision"]),
            )
            if cur.rowcount != 1:
                latest = conn.execute("SELECT * FROM quota_decisions WHERE id = ?", (decision_id,)).fetchone()
                return {"outcome": "stale", "decision": _row_to_public(latest) if latest else None}
            updated = conn.execute("SELECT * FROM quota_decisions WHERE id = ?", (decision_id,)).fetchone()
            return {"outcome": "accepted", "decision": _row_to_public(updated)}

    def claim_for_resume(self, decision_id: str, *, expected_revision: int) -> dict[str, Any] | None:
        now = time.time()
        with self._lock, self._connect(immediate=True) as conn:
            cur = conn.execute(
                """
                UPDATE quota_decisions
                SET state = 'resuming', updated_at = ?, revision = revision + 1
                WHERE id = ? AND state = 'waiting_reset' AND auto_resume = 1 AND revision = ?
                """,
                (now, decision_id, expected_revision),
            )
            if cur.rowcount != 1:
                return None
            row = conn.execute("SELECT * FROM quota_decisions WHERE id = ?", (decision_id,)).fetchone()
            return _row_to_public(row) if row is not None else None

    def release_resume_claim(
        self, decision_id: str, *, expected_revision: int, note: str | None = None,
    ) -> dict[str, Any] | None:
        now = time.time()
        with self._lock, self._connect(immediate=True) as conn:
            cur = conn.execute(
                """
                UPDATE quota_decisions
                SET state = 'waiting_reset', resolution_note = COALESCE(?, resolution_note),
                    updated_at = ?, revision = revision + 1
                WHERE id = ? AND state = 'resuming' AND revision = ?
                """,
                (note, now, decision_id, expected_revision),
            )
            if cur.rowcount != 1:
                return None
            row = conn.execute("SELECT * FROM quota_decisions WHERE id = ?", (decision_id,)).fetchone()
            return _row_to_public(row) if row is not None else None

    def mark_resumed(
        self, decision_id: str, *, expected_revision: int, resumed_job_id: str, note: str | None = None,
    ) -> dict[str, Any] | None:
        now = time.time()
        with self._lock, self._connect(immediate=True) as conn:
            cur = conn.execute(
                """
                UPDATE quota_decisions
                SET state = 'resolved', auto_resume = 0, resume_active = 1, resumed_job_id = ?,
                    resolution_note = COALESCE(?, resolution_note),
                    resolved_at = ?, updated_at = ?, revision = revision + 1
                WHERE id = ? AND state = 'resuming' AND revision = ?
                """,
                (resumed_job_id, note, now, now, decision_id, expected_revision),
            )
            if cur.rowcount != 1:
                return None
            row = conn.execute("SELECT * FROM quota_decisions WHERE id = ?", (decision_id,)).fetchone()
            return _row_to_public(row) if row is not None else None

    def mark_resume_finished(
        self, decision_id: str, *, resumed_job_id: str | None = None,
    ) -> bool:
        now = time.time()
        with self._lock, self._connect(immediate=True) as conn:
            if resumed_job_id is not None:
                cur = conn.execute(
                    """
                    UPDATE quota_decisions
                    SET resume_active = 0, updated_at = ?
                    WHERE id = ? AND resume_active = 1 AND resumed_job_id = ?
                    """,
                    (now, decision_id, resumed_job_id),
                )
            else:
                cur = conn.execute(
                    """
                    UPDATE quota_decisions
                    SET resume_active = 0, updated_at = ?
                    WHERE id = ? AND resume_active = 1
                    """,
                    (now, decision_id),
                )
            return bool(cur.rowcount)

    def mark_ready_to_resume(
        self, decision_id: str, *, note: str | None = None, expected_revision: int | None = None,
    ) -> dict[str, Any] | None:
        now = time.time()
        with self._lock, self._connect(immediate=True) as conn:
            if expected_revision is not None:
                cur = conn.execute(
                    """
                    UPDATE quota_decisions
                    SET state = 'ready_to_resume', auto_resume = 0,
                        resolution_note = COALESCE(?, resolution_note),
                        updated_at = ?, revision = revision + 1
                    WHERE id = ? AND state IN ('waiting_reset', 'resuming') AND revision = ?
                    """,
                    (note, now, decision_id, expected_revision),
                )
            else:
                cur = conn.execute(
                    """
                    UPDATE quota_decisions
                    SET state = 'ready_to_resume', auto_resume = 0,
                        resolution_note = COALESCE(?, resolution_note),
                        updated_at = ?, revision = revision + 1
                    WHERE id = ? AND state IN ('waiting_reset', 'resuming')
                    """,
                    (note, now, decision_id),
                )
            if cur.rowcount != 1:
                return None
            row = conn.execute("SELECT * FROM quota_decisions WHERE id = ?", (decision_id,)).fetchone()
            return _row_to_public(row) if row is not None else None

    def mark_action_failed(
        self, decision_id: str, *, note: str, expected_revision: int, resumed_job_id: str | None = None,
    ) -> dict[str, Any] | None:
        now = time.time()
        with self._lock, self._connect(immediate=True) as conn:
            cur = conn.execute(
                """
                UPDATE quota_decisions
                SET state = 'action_failed', auto_resume = 0, resume_active = 0, resolution_note = ?,
                    updated_at = ?, revision = revision + 1
                WHERE id = ? AND revision = ? AND (
                    (state = 'resuming' AND ? IS NULL) OR (state = 'resolved' AND resumed_job_id = ?)
                )
                """,
                (note, now, decision_id, expected_revision, resumed_job_id, resumed_job_id),
            )
            if cur.rowcount != 1:
                return None
            row = conn.execute("SELECT * FROM quota_decisions WHERE id = ?", (decision_id,)).fetchone()
            return _row_to_public(row) if row is not None else None

    def supersede_pending(
        self,
        source: str,
        *,
        session_key: str | None = None,
        account_id: str | None = None,
        note: str | None = None,
    ) -> int:
        now = time.time()
        clauses = ["source = ?", "state = 'pending'"]
        params: list[Any] = [note, now, source]
        if session_key is not None:
            clauses.append("(session_key = ? OR session_key IS NULL)")
            params.append(session_key)
        if account_id is not None:
            clauses.append("(account_id = ? OR account_id IS NULL)")
            params.append(account_id)
        where_sql = " AND ".join(clauses)
        with self._lock, self._connect(immediate=True) as conn:
            cur = conn.execute(
                f"""
                UPDATE quota_decisions
                SET state = 'superseded', resolution_note = COALESCE(?, resolution_note),
                    updated_at = ?, revision = revision + 1
                WHERE {where_sql}
                """,
                tuple(params),
            )
            return int(cur.rowcount or 0)

    def reconcile_orphaned_resuming(
        self, *, stale_after_sec: float = 0.0,
        note: str = "Server restarted during auto-resume; verify workspace/active jobs before retrying.",
    ) -> int:
        now = time.time()
        cutoff = now - max(0.0, stale_after_sec)
        with self._lock, self._connect(immediate=True) as conn:
            conn.execute(
                """
                UPDATE quota_decisions
                SET resume_active = 0, updated_at = ?
                WHERE resume_active = 1 AND updated_at <= ?
                """,
                (now, cutoff),
            )
            cur = conn.execute(
                """
                UPDATE quota_decisions
                SET state = 'ready_to_resume', auto_resume = 0, resume_active = 0,
                    resolution_note = COALESCE(?, resolution_note),
                    updated_at = ?, revision = revision + 1
                WHERE state = 'resuming' AND updated_at <= ?
                """,
                (note, now, cutoff),
            )
            return int(cur.rowcount or 0)

    def adopt_session(self, source_key: str, target_key: str) -> int:
        if not source_key or not target_key or source_key == target_key:
            return 0
        now = time.time()
        migrated = 0
        with self._lock, self._connect(immediate=True) as conn:
            rows = conn.execute(
                "SELECT * FROM quota_decisions WHERE session_key = ?",
                (source_key,),
            ).fetchall()
            for row in rows:
                old_dedupe = str(row["dedupe_key"] or "")
                new_dedupe = old_dedupe.replace(f":{source_key}:", f":{target_key}:")
                new_spec_json = row["resume_spec_json"]
                if new_spec_json:
                    try:
                        parsed = json.loads(new_spec_json)
                        if isinstance(parsed, dict) and isinstance(parsed.get("args"), dict):
                            if parsed["args"].get("session_key") == source_key:
                                parsed["args"]["session_key"] = target_key
                                new_spec_json = json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))
                    except Exception:
                        pass
                collision = None
                if row["state"] in ("pending", "waiting_reset", "resuming", "ready_to_resume"):
                    collision = conn.execute(
                        """
                        SELECT id FROM quota_decisions
                        WHERE dedupe_key = ? AND id != ?
                          AND state IN ('pending', 'waiting_reset', 'resuming', 'ready_to_resume')
                        LIMIT 1
                        """,
                        (new_dedupe, row["id"]),
                    ).fetchone()
                if collision is not None and row["state"] == "pending":
                    conn.execute(
                        """
                        UPDATE quota_decisions
                        SET session_key = ?, dedupe_key = ?, state = 'superseded',
                            resolution_note = 'Merged during session adoption',
                            updated_at = ?, revision = revision + 1
                        WHERE id = ?
                        """,
                        (target_key, new_dedupe, now, row["id"]),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE quota_decisions
                        SET session_key = ?, dedupe_key = ?, resume_spec_json = ?, updated_at = ?,
                            revision = revision + 1,
                            state = CASE WHEN state = 'resuming' THEN 'waiting_reset' ELSE state END
                        WHERE id = ?
                        """,
                        (target_key, new_dedupe, new_spec_json, now, row["id"]),
                    )
                migrated += 1
            return migrated


def _cli_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AGY-Codex Hub offline quota decision CLI")
    parser.add_argument("--db", default="", help="Optional path to codex-mcp-quota-decisions.db")
    sub = parser.add_subparsers(dest="command", required=True)

    list_cmd = sub.add_parser("list", help="List persisted quota decisions")
    list_cmd.add_argument("--session", default=None, help="Filter by session_key")
    list_cmd.add_argument("--all", action="store_true", help="Include resolved/cancelled decisions")

    res_cmd = sub.add_parser("resolve", help="Atomically resolve a quota decision")
    res_cmd.add_argument("decision_id", help="Decision ID (qd_...)")
    res_cmd.add_argument("action", choices=sorted(VALID_ACTIONS), help="Action to commit")
    res_cmd.add_argument("--revision", type=int, default=None, help="Expected revision number")
    res_cmd.add_argument("--note", default=None, help="Optional resolution note")

    args = parser.parse_args(argv)
    db_path = Path(args.db).expanduser() if args.db else default_decisions_db_path()
    store = QuotaDecisionStore(db_path)

    if args.command == "list":
        items = store.list_decisions(session_key=args.session, include_resolved=bool(args.all))
        print(json.dumps({"decisions": items, "count": len(items), "db": str(db_path)}, ensure_ascii=False, indent=2))
        return 0
    if args.command == "resolve":
        result = store.resolve(
            args.decision_id, args.action,
            expected_revision=args.revision, resolved_by="cli", resolution_note=args.note,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["outcome"] in {"accepted", "already_resolved"} else 1
    return 1


if __name__ == "__main__":
    raise SystemExit(_cli_main(sys.argv[1:]))
