"""Thread-safe active call tracker and cached local JSONL telemetry store."""

from __future__ import annotations

from datetime import datetime, timedelta
import json
import logging
import math
import os
from pathlib import Path
import threading
import time
from typing import Any
import uuid


def _normalize_token_usage(raw: dict[str, Any] | None) -> dict[str, int] | None:
    if not isinstance(raw, dict):
        return None
    input_tokens = int(raw.get("inputTokens") or raw.get("input_tokens") or 0)
    cached_tokens = int(raw.get("cachedInputTokens") or raw.get("cached_input_tokens") or 0)
    output_tokens = int(raw.get("outputTokens") or raw.get("output_tokens") or 0)
    reasoning_tokens = int(raw.get("reasoningOutputTokens") or raw.get("reasoning_output_tokens") or 0)
    total_tokens = int(raw.get("totalTokens") or raw.get("total_tokens") or (input_tokens + output_tokens))
    return {
        "input_tokens": input_tokens,
        "cached_input_tokens": cached_tokens,
        "output_tokens": output_tokens,
        "reasoning_output_tokens": reasoning_tokens,
        "total_tokens": total_tokens,
    }


class TelemetryStore:
    """Thread-safe active call tracker and persistent local JSONL call history store."""

    MAX_RECORDS = 2000
    TRIM_THRESHOLD = 2200

    def __init__(self, path: Path | None = None) -> None:
        env_path = os.environ.get("CODEX_TELEMETRY_FILE", "").strip()
        self.path = path or (
            Path(env_path) if env_path else (Path.home() / ".gemini" / "config" / "codex-mcp-telemetry.jsonl")
        )
        self._lock = threading.Lock()
        self._active: dict[str, dict[str, Any]] = {}
        self._line_count: int | None = None
        self._cached_sig: tuple[int, int] | None = None
        self._cached_records: list[dict[str, Any]] = []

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
    ) -> str:
        call_id = uuid.uuid4().hex[:12]
        now_dt = datetime.now().astimezone()
        now = time.monotonic()
        entry: dict[str, Any] = {
            "call_id": call_id,
            "job_id": job_id,
            "session_key": session_key,
            "tool": tool,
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
            "prompt_preview": (prompt or "")[:240],
            "progress_note": "initializing",
            "steps": [],
            "step_count": 0,
        }
        with self._lock:
            self._active[call_id] = entry
        return call_id

    def update_call(self, call_id: str, **fields: Any) -> None:
        updates = {key: value for key, value in fields.items() if value is not None}
        with self._lock:
            entry = self._active.get(call_id)
            if entry is None or not updates:
                return
            entry.update(updates)
            entry["last_activity_mono"] = time.monotonic()

    def record_step(self, call_id: str, kind: str, label: str) -> None:
        with self._lock:
            entry = self._active.get(call_id)
            if entry is None:
                return
            steps: list[dict[str, str]] = entry["steps"]
            steps.append(
                {"ts": datetime.now().astimezone().isoformat(timespec="seconds"), "kind": kind, "label": label}
            )
            del steps[:-12]
            entry["step_count"] = int(entry.get("step_count") or 0) + 1
            entry["progress_note"] = label
            entry["last_activity_mono"] = time.monotonic()

    def get_active_call(self, call_id: str) -> dict[str, Any] | None:
        with self._lock:
            entry = self._active.get(call_id)
            if entry is None:
                return None
            snap = dict(entry)
            snap["steps"] = [dict(step) for step in (entry.get("steps") or [])]
            return snap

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
    ) -> dict[str, Any]:
        now_dt = datetime.now().astimezone()
        with self._lock:
            active = self._active.pop(call_id, None) or {}
            record: dict[str, Any] = {
                "call_id": call_id,
                "job_id": active.get("job_id"),
                "session_key": active.get("session_key"),
                "timestamp": active.get("timestamp") or now_dt.isoformat(timespec="seconds"),
                "date": now_dt.strftime("%Y-%m-%d"),
                "tool": active.get("tool") or "codex_ask",
                "status": status,
                "execution_track": execution_track or active.get("execution_track"),
                "track_reasons": list(track_reasons or []),
                "model": model or active.get("model") or "unknown",
                "reasoning_effort": reasoning_effort or active.get("reasoning_effort") or "unknown",
                "sandbox": sandbox or active.get("sandbox") or "unknown",
                "cwd": cwd or active.get("cwd") or "",
                "thread_id": thread_id or active.get("thread_id"),
                "duration_ms": int(duration_ms),
                "token_usage": token_usage,
                "prompt_preview": active.get("prompt_preview") or "",
                "summary_preview": (summary_preview or "")[:600],
                "steps": [dict(step) for step in (active.get("steps") or [])[-8:]],
                "step_count": int(active.get("step_count") or len(active.get("steps") or [])),
                "changed_files": list(changed_files or []),
                "diff_stat": (diff_stat or "")[:1500],
                "error": error,
            }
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
                record["wrapup_summary"] = wrapup_summary[:1200]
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
                return dict(rec)
            if job_id and rec.get("job_id") == job_id:
                return dict(rec)
        if session_key:
            for rec in reversed(records):
                if rec.get("session_key") == session_key:
                    return dict(rec)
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
            records = self._read_records_locked()
            if not records:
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
                    updated["wrapup_summary"] = wrapup_summary[:1200]
                else:
                    updated.pop("wrapup_summary", None)
            if wrapup_owner is not None:
                updated["wrapup_owner"] = wrapup_owner
            if type(resets_at) is int:
                updated["resets_at"] = resets_at
            if resets_at_iso:
                updated["resets_at_iso"] = resets_at_iso
            records[target_idx] = updated
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                serialized = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records)
                self.path.write_text(serialized, encoding="utf-8")
                self._line_count = len(records)
                self._invalidate_cache_locked()
            except OSError as exc:
                self._line_count = None
                logging.warning("Could not persist telemetry transition: %s", exc)
            return dict(updated)

    def _invalidate_cache_locked(self) -> None:
        self._cached_sig = None
        self._cached_records = []

    def _append_record_locked(self, record: dict[str, Any]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self._line_count is None:
                try:
                    with self.path.open("rb") as existing:
                        self._line_count = sum(1 for _ in existing)
                except FileNotFoundError:
                    self._line_count = 0
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            self._line_count += 1
            self._invalidate_cache_locked()
            if self._line_count > self.TRIM_THRESHOLD:
                with self.path.open(encoding="utf-8", errors="ignore") as fh:
                    trimmed = fh.readlines()[-self.MAX_RECORDS:]
                self.path.write_text("".join(trimmed), encoding="utf-8")
                self._line_count = len(trimmed)
        except OSError as exc:
            self._line_count = None
            logging.warning("Could not append or trim telemetry: %s", exc)

    def read_recent_records(self, limit: int = 500) -> list[dict[str, Any]]:
        with self._lock:
            records = self._read_records_locked()
        return list(records[-max(1, limit):])

    def _read_records_locked(self) -> list[dict[str, Any]]:
        try:
            info = self.path.stat()
        except OSError:
            self._invalidate_cache_locked()
            return []

        sig = (info.st_mtime_ns, info.st_size)
        if self._cached_sig == sig:
            return list(self._cached_records)

        records: list[dict[str, Any]] = []
        try:
            for line in self.path.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                    if isinstance(item, dict):
                        item.setdefault("session_key", None)
                        records.append(item)
                except ValueError:
                    continue
        except OSError:
            return []

        self._cached_sig = sig
        self._cached_records = records
        return list(records)

    def get_snapshot(
        self, *, limit: int = 50, defaults: dict[str, Any] | None = None,
        session_key: str | None = None, session_only: bool = False,
    ) -> dict[str, Any]:
        today = datetime.now().astimezone().date()
        today_str = today.isoformat()
        daily = {}
        for offset in range(6, -1, -1):
            day = today - timedelta(days=offset)
            day_str = day.isoformat()
            daily[day_str] = {"date": day_str, "label": day.strftime("%m-%d"), "calls": 0, "tokens": 0, "failed": 0}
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
                snap = dict(entry)
                snap["steps"] = [dict(step) for step in entry["steps"]]
                started = snap.pop("started_mono")
                snap.pop("last_activity_mono")
                snap["elapsed_ms"] = max(0, int((now_mono - started) * 1000))
                active_calls.append(snap)
            records = [] if session_only and not session_key else self._read_records_locked()

        if session_only:
            records = [record for record in records if record.get("session_key") == session_key]

        total_calls = len(records)
        success_count = 0
        failed_count = 0
        total_duration_ms = 0
        total_tokens = 0
        input_tokens = 0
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
            tu = rec.get("token_usage") or {}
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
                if int(rec.get("review_round") or 1) == 1:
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

        cache_hit_rate = round((cached_input_tokens / input_tokens) * 100, 1) if input_tokens > 0 else 0.0
        avg_duration_ms = int(total_duration_ms / total_calls) if total_calls else 0
        p95_duration_ms = sorted(durations)[math.ceil(0.95 * total_calls) - 1] if durations else 0
        history = list(reversed(records[-max(1, min(int(limit), 200)) :]))

        return {
            "active_calls": active_calls,
            "stats": {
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
            },
            "history": history,
            "defaults": defaults or {},
        }

    def clear(self) -> dict[str, Any]:
        with self._lock:
            try:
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
