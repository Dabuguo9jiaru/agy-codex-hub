"""Thread-safe active call tracker and cached local JSONL telemetry store."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
from datetime import date, datetime, timedelta
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import threading
import time
from typing import Any
import uuid

from codex_mcp.fs_utils import atomic_write_text, interprocess_lock
from codex_mcp.progress import _normalize_token_usage as _normalize_token_usage
from codex_mcp.progress import copy_progress, initial_progress, sanitize


_TELEMETRY_FILE_LOCK = threading.Lock()
_MAX_STATS_CACHE_ENTRIES = 64


@contextmanager
def _locked_telemetry(path: Path) -> Iterator[None]:
    """Process- and instance-safe lock coordinating JSONL appends, status updates, and compaction."""
    with interprocess_lock(path, prefix="codex-mcp-telemetry", thread_lock=_TELEMETRY_FILE_LOCK):
        yield


def is_first_review_round(value: Any) -> bool:
    return value is None or (type(value) is int and value == 1)


class TelemetryStore:
    """Thread-safe active call tracker and persistent local JSONL call history store."""

    MAX_RECORDS = 2000
    TRIM_THRESHOLD = 2200
    MAX_RECORD_CHANGED_FILES = 50
    MAX_SNAPSHOT_CHANGED_FILES = 30
    MAX_RECORD_LINE_BYTES = 32_768

    @staticmethod
    def compact_continuity(value: dict[str, Any]) -> dict[str, Any]:
        out = {k: value[k] for k in (
            "logical_task_id", "attempt", "max_attempts", "state", "from_account_id", "to_account_id",
            "handoff_mode", "mode", "continued_from_thread_id", "job_id", "engine", "tool", "current_account_id",
        ) if k in value}
        if value.get("handoff_summary"):
            out["handoff_summary"] = sanitize(value["handoff_summary"], 600)
        for key in ("tried_accounts", "external_conflicts", "uncertain_commands"):
            if key in value:
                out[key] = [sanitize(item, 240) for item in value[key][:12]]
        return out

    @classmethod
    def _compact_record(
        cls,
        record: dict[str, Any],
        *,
        max_files: int | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Bound oversized fields while preserving all Fork-specific orchestration/progress metadata."""
        limit_files = cls.MAX_RECORD_CHANGED_FILES if max_files is None else max(1, int(max_files))
        out = dict(record)
        changed = False

        if isinstance(record.get("continuity"), dict):
            out["continuity"] = cls.compact_continuity(record["continuity"])
            changed = out["continuity"] != record["continuity"]

        raw_files = out.get("changed_files")
        if isinstance(raw_files, list):
            raw_total = out.get("changed_files_total")
            existing_total = raw_total if type(raw_total) is int and raw_total >= len(raw_files) else len(raw_files)
            if len(raw_files) > limit_files:
                out["changed_files"] = raw_files[:limit_files]
                out["changed_files_total"] = existing_total
                changed = True
            elif existing_total > len(raw_files):
                out["changed_files_total"] = existing_total

        steps = out.get("steps")
        if isinstance(steps, list) and len(steps) > 10:
            out["steps"] = steps[-10:]
            changed = True

        plan = out.get("plan")
        if isinstance(plan, list) and len(plan) > 24:
            out["plan"] = plan[:24]
            changed = True

        for key, max_len in (
            ("diff_stat", 1500),
            ("summary_preview", 600),
            ("prompt_preview", 600),
            ("error", 600),
            ("wrapup_summary", 1200),
        ):
            val = out.get(key)
            if isinstance(val, str) and len(val) > max_len:
                out[key] = val[:max_len]
                changed = True

        return out, changed

    def __init__(self, path: Path | None = None) -> None:
        env_path = os.environ.get("CODEX_TELEMETRY_FILE", "").strip()
        self.path = path or (
            Path(env_path) if env_path else (Path.home() / ".gemini" / "config" / "codex-mcp-telemetry.jsonl")
        )
        self._lock = threading.Lock()
        self._active: dict[str, dict[str, Any]] = {}
        self._line_count: int | None = None
        self._cached_sig: tuple[int, int, int] | None = None
        self._cached_records: list[dict[str, Any]] = []
        self._stats_cache: OrderedDict[
            tuple[tuple[int, int, int] | None, str, str | None],
            tuple[dict[str, Any], list[dict[str, Any]]],
        ] = OrderedDict()
        self._recent_sessions_cache: tuple[tuple[int, int, int] | None, list[tuple[str, str | None]]] | None = None
        self._history_aggregation_count: int = 0

    def start_call(
        self,
        *,
        tool: str,
        model: str | None,
        reasoning_effort: str | None,
        sandbox: str,
        cwd: str,
        prompt: str,
        thread_id: str | None = None,
        job_id: str | None = None,
        session_key: str | None = None,
        execution_track: str | None = None,
        profile_id: str | None = None,
        collaboration_pattern: str | None = None,
        autonomy_level: str | None = None,
        wave_id: str | None = None,
        review_round: int | None = None,
        engine: str | None = None,
        account_id: str | None = None,
        binding_mode: str | None = None,
        continuity: dict[str, Any] | None = None,
    ) -> str:
        call_id = uuid.uuid4().hex[:12]
        now_dt = datetime.now().astimezone()
        now = time.monotonic()
        entry: dict[str, Any] = {
            "call_id": call_id,
            "job_id": job_id,
            "session_key": session_key,
            "tool": tool,
            "engine": engine or "codex",
            **({"account_id": account_id} if account_id else {}),
            **({"binding_mode": binding_mode} if binding_mode else {}),
            **({"continuity": self.compact_continuity(continuity)} if continuity else {}),
            "execution_track": execution_track,
            "track_reasons": None,
            "profile_id": profile_id,
            "collaboration_pattern": collaboration_pattern,
            "autonomy_level": autonomy_level,
            "wave_id": wave_id,
            "review_round": review_round,
            "status": "running",
            "timestamp": now_dt.isoformat(timespec="seconds"),
            "started_mono": now,
            "last_activity_mono": now,
            "model": model,
            "reasoning_effort": reasoning_effort,
            "sandbox": sandbox,
            "cwd": cwd,
            "thread_id": thread_id,
            "prompt_preview": sanitize(prompt or ""),
            **initial_progress(),
            "progress_note": "initializing",
        }
        with self._lock:
            self._active[call_id] = entry
        return call_id

    def update_call(self, call_id: str, **fields: Any) -> None:
        updates = {key: value for key, value in fields.items() if value is not None or key == "thread_id"}
        if "continuity" in updates:
            updates["continuity"] = self.compact_continuity(updates["continuity"])
        with self._lock:
            entry = self._active.get(call_id)
            if entry is None or not updates:
                return
            entry.update(updates)
            entry["last_activity_mono"] = time.monotonic()

    def apply_progress_snapshot(self, call_id: str, snap: dict[str, Any]) -> None:
        with self._lock:
            entry = self._active.get(call_id)
            if entry is not None:
                entry.update(copy_progress(snap))
                entry["last_activity_mono"] = time.monotonic()

    def record_step(self, call_id: str, kind: str, label: str) -> None:
        with self._lock:
            entry = self._active.get(call_id)
            if entry is None:
                return
            label = sanitize(label, 200)
            steps = entry["steps"]
            steps.append(
                {"ts": datetime.now().astimezone().isoformat(timespec="seconds"), "kind": kind, "label": label}
            )
            del steps[:-20]
            entry["progress_revision"] += 1
            entry["step_count"] = int(entry.get("step_count") or 0) + 1
            entry["progress_note"] = label
            entry["last_activity_mono"] = time.monotonic()

    def get_active_call(self, call_id: str) -> dict[str, Any] | None:
        with self._lock:
            entry = self._active.get(call_id)
            if entry is None:
                return None
            return deepcopy(entry)

    def finish_call(
        self,
        call_id: str,
        *,
        status: str,
        model: str | None = None,
        reasoning_effort: str | None = None,
        sandbox: str | None = None,
        cwd: str | None = None,
        thread_id: str | None = None,
        duration_ms: int = 0,
        token_usage: dict[str, int] | None = None,
        summary_preview: str = "",
        changed_files: list[dict[str, str]] | None = None,
        diff_stat: str = "",
        error: str | None = None,
        execution_track: str | None = None,
        track_reasons: list[str] | None = None,
        wrapup_summary: str = "",
        wrapup_owner: str | None = None,
        resets_at: int | None = None,
        resets_at_iso: str | None = None,
        profile_id: str | None = None,
        collaboration_pattern: str | None = None,
        autonomy_level: str | None = None,
        wave_id: str | None = None,
        review_verdict: str | None = None,
        blocker_count: int | None = None,
        blocker_categories: list[str] | None = None,
        review_round: int | None = None,
        cross_model_verified: bool | None = None,
        engine: str | None = None,
        account_id: str | None = None,
        binding_mode: str | None = None,
        continuity: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now_dt = datetime.now().astimezone()
        with self._lock:
            active = self._active.pop(call_id, None) or {}
            progress = copy_progress(active)
            progress["steps"] = progress.get("steps", [])[-10:]
            progress["plan"] = progress.get("plan", [])[:24]
            if token_usage is not None:
                progress["token_usage"] = deepcopy(token_usage)
            raw_changed_files = list(changed_files or [])
            stored_files = raw_changed_files[: self.MAX_RECORD_CHANGED_FILES]
            record: dict[str, Any] = {
                "call_id": call_id,
                "job_id": active.get("job_id"),
                "session_key": active.get("session_key"),
                "timestamp": active.get("timestamp") or now_dt.isoformat(timespec="seconds"),
                "date": now_dt.strftime("%Y-%m-%d"),
                "tool": active.get("tool") or "codex_ask",
                "engine": engine or active.get("engine") or "codex",
                "status": status,
                "execution_track": execution_track or active.get("execution_track"),
                "track_reasons": list(track_reasons or []),
                "model": model or active.get("model") or "unknown",
                "reasoning_effort": reasoning_effort or active.get("reasoning_effort") or "unknown",
                "sandbox": sandbox or active.get("sandbox") or "unknown",
                "cwd": cwd or active.get("cwd") or "",
                "thread_id": thread_id or active.get("thread_id"),
                "duration_ms": int(duration_ms),
                **progress,
                "prompt_preview": active.get("prompt_preview") or "",
                "summary_preview": sanitize(summary_preview or "", 600),
                "changed_files": stored_files,
                "diff_stat": (diff_stat or "")[:1500],
                "error": sanitize(error, 600) if error else error,
            }
            if info := continuity or active.get("continuity"):
                record["continuity"] = self.compact_continuity(info)
            if len(raw_changed_files) > self.MAX_RECORD_CHANGED_FILES:
                record["changed_files_total"] = len(raw_changed_files)
            eff_profile = profile_id or active.get("profile_id")
            if eff_profile:
                record["profile_id"] = eff_profile
            eff_pattern = collaboration_pattern or active.get("collaboration_pattern")
            if eff_pattern:
                record["collaboration_pattern"] = eff_pattern
            eff_autonomy = autonomy_level or active.get("autonomy_level")
            if eff_autonomy:
                record["autonomy_level"] = eff_autonomy
            eff_wave = wave_id or active.get("wave_id")
            if eff_wave:
                record["wave_id"] = eff_wave
            eff_account = account_id or active.get("account_id")
            if eff_account:
                record["account_id"] = eff_account
            eff_binding = binding_mode or active.get("binding_mode")
            if eff_binding:
                record["binding_mode"] = eff_binding
            if review_verdict:
                record["review_verdict"] = review_verdict
            if isinstance(blocker_count, int):
                record["blocker_count"] = blocker_count
            if blocker_categories:
                record["blocker_categories"] = list(blocker_categories)
            eff_round = review_round if review_round is not None else active.get("review_round")
            if isinstance(eff_round, int):
                record["review_round"] = eff_round
            if isinstance(cross_model_verified, bool):
                record["cross_model_verified"] = cross_model_verified
            if wrapup_summary:
                record["wrapup_summary"] = sanitize(wrapup_summary, 1200)
            if wrapup_owner:
                record["wrapup_owner"] = wrapup_owner
            if type(resets_at) is int:
                record["resets_at"] = resets_at
            if resets_at_iso:
                record["resets_at_iso"] = resets_at_iso
            self._append_record_locked(record)
        return record

    def find_latest_call(
        self,
        *,
        call_id: str | None = None,
        job_id: str | None = None,
        session_key: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            records = self._read_records_locked()
        for rec in reversed(records):
            if call_id and rec.get("call_id") == call_id:
                return deepcopy(rec)
            if job_id and rec.get("job_id") == job_id:
                return deepcopy(rec)
        if session_key:
            for rec in reversed(records):
                if rec.get("session_key") == session_key:
                    return deepcopy(rec)
        return None

    def transition_call_status(
        self,
        *,
        status: str,
        call_id: str | None = None,
        job_id: str | None = None,
        session_key: str | None = None,
        thread_id: str | None = None,
        wrapup_summary: str | None = None,
        wrapup_owner: str | None = None,
        resets_at: int | None = None,
        resets_at_iso: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            try:
                with _locked_telemetry(self.path):
                    records, _, read_ok = self._parse_lines_from_disk_locked()
                    if not read_ok or not records:
                        return None
                    target_idx: int | None = None
                    if call_id:
                        for idx in range(len(records) - 1, -1, -1):
                            if records[idx].get("call_id") == call_id:
                                target_idx = idx
                                break
                    if target_idx is None and job_id:
                        for idx in range(len(records) - 1, -1, -1):
                            if records[idx].get("job_id") == job_id:
                                target_idx = idx
                                break
                    if target_idx is None and session_key:
                        for idx in range(len(records) - 1, -1, -1):
                            rec = records[idx]
                            if rec.get("session_key") != session_key:
                                continue
                            if thread_id and rec.get("thread_id") and rec.get("thread_id") != thread_id:
                                continue
                            err_str = str(rec.get("error") or "")
                            if rec.get("status") in {"waiting_reset", "handed_back"} or (
                                rec.get("status") == "failed" and err_str.startswith("CODEX_QUOTA_")
                            ):
                                target_idx = idx
                                break
                    if target_idx is None:
                        return None
                    updated = dict(records[target_idx])
                    updated["status"] = status
                    if wrapup_summary is not None:
                        if wrapup_summary:
                            updated["wrapup_summary"] = sanitize(wrapup_summary, 1200)
                        else:
                            updated.pop("wrapup_summary", None)
                    if wrapup_owner is not None:
                        updated["wrapup_owner"] = wrapup_owner
                    if type(resets_at) is int:
                        updated["resets_at"] = resets_at
                    if resets_at_iso:
                        updated["resets_at_iso"] = resets_at_iso
                    records[target_idx] = updated
                    self._atomic_rewrite_locked(records)
                    self._invalidate_cache_locked()
                    return dict(updated)
            except OSError as exc:
                self._line_count = None
                logging.warning("Could not persist telemetry transition: %s", exc)
                return None

    def _invalidate_cache_locked(self) -> None:
        self._cached_sig = None
        self._cached_records = []
        self._stats_cache.clear()
        self._recent_sessions_cache = None

    def _append_record_locked(self, record: dict[str, Any]) -> None:
        try:
            with _locked_telemetry(self.path):
                self.path.parent.mkdir(parents=True, exist_ok=True)
                if self._line_count is None:
                    try:
                        with self.path.open("rb") as existing:
                            self._line_count = sum(1 for _ in existing)
                    except FileNotFoundError:
                        self._line_count = 0
                with self.path.open("a", encoding="utf-8", newline="\n") as fh:
                    fh.write(json.dumps(record, ensure_ascii=False) + "\n")
                self._line_count += 1
                self._invalidate_cache_locked()
                if self._line_count > self.TRIM_THRESHOLD:
                    trimmed_records, _, read_ok = self._parse_lines_from_disk_locked()
                    if read_ok:
                        self._atomic_rewrite_locked(trimmed_records[-self.MAX_RECORDS:])
                        self._invalidate_cache_locked()
        except OSError as exc:
            self._line_count = None
            logging.warning("Could not append or trim telemetry: %s", exc)

    def read_recent_records(self, limit: int = 500) -> list[dict[str, Any]]:
        with self._lock:
            records = self._read_records_locked()
        return deepcopy(records[-max(1, limit):])

    def _atomic_rewrite_locked(self, records: list[dict[str, Any]]) -> None:
        serialized = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records)
        atomic_write_text(
            self.path,
            serialized,
            encoding="utf-8",
            newline="\n",
            prefix=".telemetry-",
            suffix=".tmp",
        )
        self._line_count = len(records)

    def _parse_lines_from_disk_locked(self) -> tuple[list[dict[str, Any]], bool, bool]:
        records: list[dict[str, Any]] = []
        needs_rewrite = False
        try:
            raw_text = self.path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return [], False, False
        for line in raw_text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            oversized_line = len(stripped.encode("utf-8")) > self.MAX_RECORD_LINE_BYTES
            try:
                item = json.loads(stripped)
                if isinstance(item, dict):
                    item.setdefault("session_key", None)
                    compacted, was_compacted = self._compact_record(item)
                    if oversized_line or was_compacted:
                        needs_rewrite = True
                    records.append(compacted)
            except ValueError:
                continue
        if len(records) > self.MAX_RECORDS:
            records = records[-self.MAX_RECORDS:]
            needs_rewrite = True
        return records, needs_rewrite, True

    @staticmethod
    def _stat_sig(info: os.stat_result) -> tuple[int, int, int]:
        return (info.st_mtime_ns, info.st_size, getattr(info, "st_ino", 0))

    def _read_records_with_sig_locked(self) -> tuple[tuple[int, int, int] | None, list[dict[str, Any]], bool]:
        try:
            info = self.path.stat()
        except FileNotFoundError:
            self._invalidate_cache_locked()
            return None, [], True
        except OSError:
            self._invalidate_cache_locked()
            return None, [], False

        sig = self._stat_sig(info)
        if self._cached_sig == sig:
            return sig, list(self._cached_records), True

        records, needs_rewrite, read_ok = self._parse_lines_from_disk_locked()
        if not read_ok:
            return None, [], False

        if needs_rewrite:
            try:
                # Re-read and rewrite under the cross-instance/cross-process file lock
                # so concurrent appends from other TelemetryStore instances are never lost.
                with _locked_telemetry(self.path):
                    fresh_records, fresh_needs_rewrite, fresh_ok = self._parse_lines_from_disk_locked()
                    if fresh_ok:
                        if fresh_needs_rewrite:
                            self._atomic_rewrite_locked(fresh_records)
                        records = fresh_records
                        new_info = self.path.stat()
                        sig = self._stat_sig(new_info)
            except OSError as exc:
                logging.warning("Could not compact telemetry file: %s", exc)

        self._cached_sig = sig
        self._cached_records = records
        self._stats_cache.clear()
        self._recent_sessions_cache = None
        return sig, list(records), True

    def _read_records_locked(self) -> list[dict[str, Any]]:
        _, records, _ = self._read_records_with_sig_locked()
        return records

    def get_recent_session_activity(
        self, *, limit: int = 200,
    ) -> tuple[set[str], list[tuple[str, str | None]]]:
        """Lightweight read-only index of active and recent session keys without full stats aggregation."""
        max_records = max(1, int(limit))
        with self._lock:
            active_entries = sorted(
                self._active.values(),
                key=lambda entry: (entry["last_activity_mono"], entry["started_mono"]),
                reverse=True,
            )
            active_keys: set[str] = set()
            latest_ts_by_key: dict[str, str] = {}
            ordered_keys: list[str] = []
            seen: set[str] = set()
            for entry in active_entries:
                sk = entry.get("session_key")
                if isinstance(sk, str) and sk:
                    active_keys.add(sk)
                    if sk not in seen:
                        seen.add(sk)
                        ordered_keys.append(sk)
                    ts = entry.get("timestamp")
                    if isinstance(ts, str) and ts > latest_ts_by_key.get(sk, ""):
                        latest_ts_by_key[sk] = ts

            file_sig, records, read_ok = self._read_records_with_sig_locked()
            if read_ok and self._recent_sessions_cache is not None and self._recent_sessions_cache[0] == file_sig:
                cached_recent = self._recent_sessions_cache[1]
            else:
                hist_ts: dict[str, str] = {}
                hist_order: list[str] = []
                hist_seen: set[str] = set()
                for rec in reversed(records):
                    sk = rec.get("session_key")
                    if isinstance(sk, str) and sk:
                        if sk not in hist_seen:
                            hist_seen.add(sk)
                            hist_order.append(sk)
                        ts = rec.get("timestamp")
                        if isinstance(ts, str) and ts > hist_ts.get(sk, ""):
                            hist_ts[sk] = ts
                cached_recent = [(k, hist_ts.get(k)) for k in hist_order]
                if read_ok:
                    self._recent_sessions_cache = (file_sig, cached_recent)

        for sk, ts in cached_recent[:max_records]:
            if sk not in seen:
                seen.add(sk)
                ordered_keys.append(sk)
            if isinstance(ts, str) and ts > latest_ts_by_key.get(sk, ""):
                latest_ts_by_key[sk] = ts

        return active_keys, [(sk, latest_ts_by_key.get(sk)) for sk in ordered_keys]

    def compute_revision(
        self,
        *,
        limit: int = 50,
        defaults: dict[str, Any] | None = None,
        session_key: str | None = None,
        session_only: bool = False,
    ) -> tuple[str | None, bool]:
        """Compute a lightweight snapshot revision fingerprint without aggregating history."""
        today_str = datetime.now().astimezone().date().isoformat()
        with self._lock:
            stat_failed = False
            try:
                info = self.path.stat()
                file_sig: tuple[int, int, int] | None = self._stat_sig(info)
            except FileNotFoundError:
                file_sig = None
            except OSError:
                file_sig = None
                stat_failed = True
            active_fp = sorted(
                (
                    str(entry.get("call_id") or ""),
                    int(entry.get("progress_revision") or 0),
                    str(entry.get("status") or ""),
                    str(entry.get("current_stage") or ""),
                )
                for entry in self._active.values()
                if not session_only or (session_key and entry.get("session_key") == session_key)
            )
        has_active = bool(active_fp)
        if stat_failed:
            return None, has_active
        payload = json.dumps(
            {
                "d": today_str,
                "f": file_sig,
                "l": max(1, min(int(limit), 200)),
                "sk": session_key,
                "so": bool(session_only),
                "df": defaults or {},
                "a": active_fp,
            },
            sort_keys=True,
            default=str,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16], has_active

    @staticmethod
    def _aggregate_history_stats(records: list[dict[str, Any]], today: date) -> dict[str, Any]:
        today_str = today.isoformat()
        daily = {}
        for offset in range(6, -1, -1):
            day = today - timedelta(days=offset)
            day_str = day.isoformat()
            daily[day_str] = {"date": day_str, "label": day.strftime("%m-%d"), "calls": 0, "tokens": 0, "failed": 0}

        total_calls = len(records)
        success_count = 0
        failed_count = 0
        total_duration_ms = 0
        total_tokens = 0
        input_tokens = 0
        effective_input_tokens = 0
        cached_input_tokens = 0
        output_tokens = 0
        reasoning_output_tokens = 0
        model_buckets: dict[str, dict[str, Any]] = {}
        profile_buckets: dict[str, dict[str, Any]] = {}
        blocker_cat_counts: dict[str, int] = {}
        total_reviews = 0
        round1_reviews = 0
        round1_passes = 0
        total_blockers = 0
        cross_model_reviews = 0
        wave_calls = 0
        durations: list[int] = []

        for rec in records:
            rec_status = rec.get("status")
            completed = rec_status == "completed"
            is_hard_failed = rec_status == "failed"
            if completed:
                success_count += 1
            elif is_hard_failed:
                failed_count += 1
            dur = int(rec.get("duration_ms") or 0)
            total_duration_ms += dur
            durations.append(dur)
            # A cumulative thread total may include previously recorded turns.
            tu = {} if rec.get("token_usage_scope") == "thread" else rec.get("token_usage") or {}
            t_tok = int(tu.get("total_tokens") or 0)
            day_bucket = daily.get(rec.get("date"))
            if day_bucket is not None:
                day_bucket["calls"] += 1
                day_bucket["tokens"] += t_tok
                day_bucket["failed"] += int(is_hard_failed)
            i_tok = int(tu.get("input_tokens") or 0)
            c_tok = int(tu.get("cached_input_tokens") or 0)
            o_tok = int(tu.get("output_tokens") or 0)
            r_tok = int(tu.get("reasoning_output_tokens") or 0)
            total_tokens += t_tok
            input_tokens += i_tok
            rec_eng = str(rec.get("engine") or "").strip().lower()
            is_exclusive_in = rec_eng in ("pi", "claude-code", "anthropic")
            effective_input_tokens += (i_tok + c_tok) if (is_exclusive_in or c_tok > i_tok) else i_tok
            cached_input_tokens += c_tok
            output_tokens += o_tok
            reasoning_output_tokens += r_tok

            m_name = rec.get("model") or "unknown"
            bucket = model_buckets.setdefault(
                m_name,
                {
                    "model": m_name,
                    "calls": 0,
                    "completed": 0,
                    "failed": 0,
                    "total_tokens": 0,
                    "total_duration_ms": 0,
                    "efforts": {},
                },
            )
            bucket["calls"] += 1
            if completed:
                bucket["completed"] += 1
            elif is_hard_failed:
                bucket["failed"] += 1
            bucket["total_tokens"] += t_tok
            bucket["total_duration_ms"] += dur
            eff = rec.get("reasoning_effort") or "unknown"
            bucket["efforts"][eff] = bucket["efforts"].get(eff, 0) + 1

            if rec.get("wave_id"):
                wave_calls += 1
            pid = rec.get("profile_id") or "unclassified"
            pb = profile_buckets.setdefault(
                pid,
                {
                    "profile_id": pid,
                    "calls": 0,
                    "completed": 0,
                    "failed": 0,
                    "reviews": 0,
                    "round1_reviews": 0,
                    "round1_passes": 0,
                    "total_blockers": 0,
                    "total_tokens": 0,
                },
            )
            pb["calls"] += 1
            if completed:
                pb["completed"] += 1
            elif is_hard_failed:
                pb["failed"] += 1
            pb["total_tokens"] += t_tok

            if rec.get("tool") == "codex_review" and completed:
                total_reviews += 1
                pb["reviews"] += 1
                b_cnt = int(rec.get("blocker_count") or 0)
                total_blockers += b_cnt
                pb["total_blockers"] += b_cnt
                if rec.get("review_verdict") in ("pass", "fail") and is_first_review_round(rec.get("review_round")):
                    round1_reviews += 1
                    pb["round1_reviews"] += 1
                    if rec.get("review_verdict") == "pass":
                        round1_passes += 1
                        pb["round1_passes"] += 1
                if rec.get("cross_model_verified") is True:
                    cross_model_reviews += 1
                for cat in rec.get("blocker_categories") or []:
                    if isinstance(cat, str) and cat.strip():
                        key = cat.strip()
                        blocker_cat_counts[key] = blocker_cat_counts.get(key, 0) + 1

        by_model = sorted(model_buckets.values(), key=lambda b: (b["calls"], b["total_tokens"]), reverse=True)
        for b in by_model:
            b["avg_duration_ms"] = int(b["total_duration_ms"] / b["calls"]) if b["calls"] else 0

        by_profile = sorted(profile_buckets.values(), key=lambda b: (b["calls"], b["total_tokens"]), reverse=True)
        for pb in by_profile:
            pb["first_pass_rate"] = (
                round((pb["round1_passes"] / pb["round1_reviews"]) * 100, 1) if pb["round1_reviews"] else None
            )

        top_blocker_categories = [
            {"category": cat, "count": cnt}
            for cat, cnt in sorted(blocker_cat_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:6]
        ]
        quality_summary = {
            "total_reviews": total_reviews,
            "round1_reviews": round1_reviews,
            "round1_passes": round1_passes,
            "first_pass_rate": round((round1_passes / round1_reviews) * 100, 1) if round1_reviews else None,
            "total_blockers": total_blockers,
            "avg_blockers_per_review": round(total_blockers / total_reviews, 2) if total_reviews else 0.0,
            "cross_model_reviews": cross_model_reviews,
            "cross_model_rate": round((cross_model_reviews / total_reviews) * 100, 1) if total_reviews else None,
            "wave_calls": wave_calls,
            "top_blocker_categories": top_blocker_categories,
        }

        cache_hit_rate = (
            min(100.0, round((cached_input_tokens / effective_input_tokens) * 100, 1))
            if effective_input_tokens > 0
            else 0.0
        )
        avg_duration_ms = int(total_duration_ms / total_calls) if total_calls else 0
        p95_duration_ms = sorted(durations)[math.ceil(0.95 * total_calls) - 1] if durations else 0
        return {
            "today_calls": daily[today_str]["calls"],
            "total_calls": total_calls,
            "success_count": success_count,
            "failed_count": failed_count,
            "avg_duration_ms": avg_duration_ms,
            "p95_duration_ms": p95_duration_ms,
            "daily_7d": list(daily.values()),
            "total_tokens": total_tokens,
            "input_tokens": input_tokens,
            "cached_input_tokens": cached_input_tokens,
            "output_tokens": output_tokens,
            "reasoning_output_tokens": reasoning_output_tokens,
            "cache_hit_rate": cache_hit_rate,
            "by_model": by_model,
            "by_profile": by_profile,
            "quality_summary": quality_summary,
        }

    def get_snapshot(
        self, *, limit: int = 50, defaults: dict[str, Any] | None = None,
        session_key: str | None = None, session_only: bool = False,
        revision: str | None = None,
    ) -> dict[str, Any]:
        snap_rev, has_active = self.compute_revision(
            limit=limit, defaults=defaults, session_key=session_key, session_only=session_only,
        )
        if revision and snap_rev is not None and not has_active and revision == snap_rev:
            return {"unchanged": True, "revision": snap_rev}
        today = datetime.now().astimezone().date()
        today_str = today.isoformat()
        scope_key = session_key if session_only else None
        with self._lock:
            now_mono = time.monotonic()
            active_calls: list[dict[str, Any]] = []
            entries = (
                entry for entry in self._active.values()
                if not session_only or (session_key and entry.get("session_key") == session_key)
            )
            for entry in sorted(
                entries,
                key=lambda entry: (entry["last_activity_mono"], entry["started_mono"]),
                reverse=True,
            ):
                snap = deepcopy(entry)
                started = snap.pop("started_mono")
                snap.pop("last_activity_mono")
                snap["elapsed_ms"] = max(0, int((now_mono - started) * 1000))
                active_calls.append(snap)

            if session_only and not session_key:
                file_sig = None
                all_records: list[dict[str, Any]] = []
                read_ok = True
            else:
                file_sig, all_records, read_ok = self._read_records_with_sig_locked()

            if not read_ok:
                scoped_records = []
                stats_copy = self._aggregate_history_stats([], today)
            else:
                cache_key = (file_sig, today_str, scope_key)
                cached = self._stats_cache.get(cache_key)
                if cached is not None:
                    self._stats_cache.move_to_end(cache_key)
                    stats_template, scoped_records = cached
                else:
                    scoped_records = (
                        [record for record in all_records if record.get("session_key") == session_key]
                        if session_only
                        else all_records
                    )
                    self._history_aggregation_count += 1
                    stats_template = self._aggregate_history_stats(scoped_records, today)
                    self._stats_cache[cache_key] = (stats_template, scoped_records)
                    while len(self._stats_cache) > _MAX_STATS_CACHE_ENTRIES:
                        self._stats_cache.popitem(last=False)
                stats_copy = deepcopy(stats_template)

            clamped_limit = max(1, min(int(limit), 200))
            history_raw = list(reversed(scoped_records[-clamped_limit:]))

        history = [
            self._compact_record(deepcopy(rec), max_files=self.MAX_SNAPSHOT_CHANGED_FILES)[0]
            for rec in history_raw
        ]

        return {
            "revision": snap_rev if read_ok else None,
            "active_calls": active_calls,
            "stats": stats_copy,
            "history": history,
            "defaults": defaults or {},
        }

    def clear(self) -> dict[str, Any]:
        with self._lock:
            try:
                with _locked_telemetry(self.path):
                    try:
                        self.path.stat()
                    except FileNotFoundError:
                        self._invalidate_cache_locked()
                        self._line_count = 0
                        return {"cleared": True}
                    self.path.write_text("", encoding="utf-8")
            except OSError as exc:
                raise RuntimeError(f"Unable to clear telemetry: {exc}") from exc
            self._line_count = 0
            self._invalidate_cache_locked()
        return {"cleared": True}
