"""L3 Closed-Loop Project Playbook store and telemetry-driven quality feedback engine."""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import threading
from typing import Any

from codex_mcp.prefs import REASONING_EFFORTS, normalize_project_key
from codex_mcp.profiles import PROFILE_ID_PATTERN
from codex_mcp.telemetry import is_first_review_round


_MAX_PLAYBOOKS = 256
_MAX_LIST_ITEMS = 16


class PlaybookStore:
    """Persistent per-project orchestration memory and closed-loop telemetry advisor."""

    def __init__(self, path: Path | None = None) -> None:
        env_path = os.environ.get("CODEX_PLAYBOOK_FILE", "").strip()
        self.path = path or (
            Path(env_path) if env_path else (Path.home() / ".gemini" / "config" / "codex-mcp-playbooks.json")
        )
        self._lock = threading.Lock()

    def _load_locked(self) -> dict[str, dict[str, Any]]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        projects = raw.get("projects")
        return deepcopy(projects) if isinstance(projects, dict) else {}

    def _save_locked(self, projects: dict[str, dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema_version": 1, "projects": projects}
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent, prefix=self.path.name + ".", delete=False
            ) as fh:
                temp_path = Path(fh.name)
                json.dump(payload, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(temp_path, self.path)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    @staticmethod
    def _empty_entry(project_key: str) -> dict[str, Any]:
        return {
            "project_key": project_key,
            "preferred_profile": None,
            "conventions": [],
            "known_pitfalls": [],
            "effort_floor_by_profile": {},
            "updated_at": None,
        }

    def get_playbook(self, cwd: str) -> dict[str, Any]:
        project_key = normalize_project_key(cwd)
        with self._lock:
            projects = self._load_locked()
            entry = projects.get(project_key)
            if not isinstance(entry, dict):
                return self._empty_entry(project_key)
            return {**self._empty_entry(project_key), **deepcopy(entry), "project_key": project_key}

    def list_playbooks(self) -> list[dict[str, Any]]:
        with self._lock:
            projects = self._load_locked()
        out = [
            {**self._empty_entry(key), **deepcopy(val), "project_key": key}
            for key, val in projects.items()
            if isinstance(val, dict)
        ]
        out.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
        return out

    def update_playbook(
        self,
        cwd: str,
        *,
        preferred_profile: str | None = ...,  # type: ignore[assignment]
        conventions: list[str] | None = None,
        known_pitfalls: list[str] | None = None,
        effort_floor_by_profile: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        project_key = normalize_project_key(cwd)
        with self._lock:
            projects = self._load_locked()
            entry = {**self._empty_entry(project_key), **deepcopy(projects.get(project_key) or {})}

            if preferred_profile is not ...:
                if preferred_profile is None or preferred_profile == "" or preferred_profile == "auto":
                    entry["preferred_profile"] = None
                elif isinstance(preferred_profile, str) and PROFILE_ID_PATTERN.fullmatch(preferred_profile.strip()):
                    entry["preferred_profile"] = preferred_profile.strip()
                else:
                    raise ValueError("preferred_profile must be null, 'auto', or a valid profile ID.")

            for field_name, items in (("conventions", conventions), ("known_pitfalls", known_pitfalls)):
                if items is not None:
                    if not isinstance(items, list) or len(items) > _MAX_LIST_ITEMS:
                        raise ValueError(f"{field_name} must be an array of at most {_MAX_LIST_ITEMS} strings.")
                    clean: list[str] = []
                    for item in items:
                        if not isinstance(item, str) or not item.strip() or len(item.strip()) > 240:
                            raise ValueError(f"{field_name} items must be non-empty strings (<= 240 chars).")
                        clean.append(item.strip())
                    entry[field_name] = list(dict.fromkeys(clean))

            if effort_floor_by_profile is not None:
                if not isinstance(effort_floor_by_profile, dict) or len(effort_floor_by_profile) > 24:
                    raise ValueError("effort_floor_by_profile must be an object with at most 24 entries.")
                floors: dict[str, str] = {}
                for pid, eff in effort_floor_by_profile.items():
                    if not isinstance(pid, str) or not PROFILE_ID_PATTERN.fullmatch(pid.strip()):
                        raise ValueError(f"Invalid profile ID in effort_floor_by_profile: {pid!r}")
                    if eff not in REASONING_EFFORTS:
                        raise ValueError(f"Invalid effort in effort_floor_by_profile[{pid!r}]: {eff!r}")
                    floors[pid.strip()] = eff
                entry["effort_floor_by_profile"] = floors

            entry["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
            projects[project_key] = entry
            if len(projects) > _MAX_PLAYBOOKS:
                oldest_key = min(projects, key=lambda k: str(projects[k].get("updated_at") or ""))
                del projects[oldest_key]
            self._save_locked(projects)
            return deepcopy(entry)

    def compute_closed_loop_hints(
        self,
        *,
        cwd: str | None,
        profile_id: str,
        telemetry_records: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Compute closed-loop routing & verification hints from past review outcomes and stored playbook."""
        stored: dict[str, Any] | None = None
        project_key: str | None = None
        if cwd:
            try:
                project_key = normalize_project_key(cwd)
                stored = self.get_playbook(cwd)
            except ValueError:
                stored = None

        # Gather recent review outcomes (prefer same project + profile; fall back to global profile history).
        def _matches_project(rec_cwd: str) -> bool:
            if not project_key or not rec_cwd:
                return False
            try:
                return normalize_project_key(rec_cwd) == project_key
            except ValueError:
                return False

        profile_reviews = [
            rec for rec in telemetry_records
            if rec.get("tool") == "codex_review"
            and rec.get("status") == "completed"
            and rec.get("review_verdict") in ("pass", "fail")
            and (rec.get("profile_id") or "software_engineering") == profile_id
        ]
        scoped_reviews = [rec for rec in profile_reviews if _matches_project(str(rec.get("cwd") or ""))]
        sample = (scoped_reviews if len(scoped_reviews) >= 2 else profile_reviews)[-20:]

        round1 = [r for r in sample if is_first_review_round(r.get("review_round"))]
        round1_passes = sum(1 for r in round1 if r.get("review_verdict") == "pass")
        first_pass_rate = round(round1_passes / len(round1), 3) if round1 else None
        total_blockers = sum(int(r.get("blocker_count") or 0) for r in sample)
        avg_blockers = round(total_blockers / len(sample), 2) if sample else 0.0

        cat_counts: Counter[str] = Counter()
        for rec in sample:
            for cat in rec.get("blocker_categories") or []:
                if isinstance(cat, str) and cat.strip():
                    cat_counts[cat.strip()] += 1
        top_blockers = [{"category": cat, "count": cnt} for cat, cnt in cat_counts.most_common(4)]

        elevate_review_effort = bool(len(round1) >= 3 and first_pass_rate is not None and first_pass_rate < 0.6)
        require_verifier_tests = elevate_review_effort or any(
            item["category"] in ("edge_case", "logic_bug", "contract_break") and item["count"] >= 2
            for item in top_blockers
        )
        fast_track_confidence = bool(len(round1) >= 5 and first_pass_rate is not None and first_pass_rate >= 0.9)

        advisories: list[str] = []
        if elevate_review_effort:
            advisories.append(
                f"Recent round-1 review pass rate for '{profile_id}' is {int((first_pass_rate or 0) * 100)}% "
                f"({round1_passes}/{len(round1)}); elevating review effort and requiring verifier tests."
            )
        if top_blockers:
            top_names = ", ".join(f"{b['category']}({b['count']})" for b in top_blockers[:3])
            advisories.append(f"Top recurring review blockers: {top_names}.")
        if fast_track_confidence:
            advisories.append(
                f"High first-pass rate ({int((first_pass_rate or 0) * 100)}%) across {len(round1)} reviews."
            )

        return {
            "project_key": project_key,
            "profile_id": profile_id,
            "reviews_analyzed": len(sample),
            "round1_reviews": len(round1),
            "first_pass_rate": first_pass_rate,
            "avg_blockers": avg_blockers,
            "top_blocker_categories": top_blockers,
            "elevate_review_effort": elevate_review_effort,
            "require_verifier_tests": require_verifier_tests,
            "fast_track_confidence": fast_track_confidence,
            "conventions": list((stored or {}).get("conventions") or []),
            "known_pitfalls": list((stored or {}).get("known_pitfalls") or []),
            "preferred_profile": (stored or {}).get("preferred_profile"),
            "advisories": advisories,
        }
