"""Multi-account Codex profile pool, safe auth import, and 5h-quota rotation state.

Zero external dependencies (stdlib only). Each account maps to an isolated `CODEX_HOME`
directory (empty string = system default `~/.codex`). Credentials remain exclusively inside
each profile's `auth.json` and are never exposed in MCP responses or UI payloads.
"""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Any


DEFAULT_ACCOUNT_ID = "default"
DEFAULT_ACCOUNT_LABEL = "Default (~/.codex)"
AUTO_ROTATE_COOLDOWN_SEC = 60
MANUAL_PIN_SEC = 180
TAIL_WEEKLY_THRESHOLD_PCT = 5.0
_ACCOUNT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$")
_TRY_AGAIN_TIME_RE = re.compile(
    r"try again at\s+(\d{1,2}):(\d{2})\s*(AM|PM)\b",
    re.IGNORECASE,
)


def parse_usage_limit_reset_hint(error_text: str, now_ts: float | None = None) -> int | None:
    """Parse human-readable reset time like 'try again at 5:21 AM' into next local Unix timestamp."""
    if not error_text:
        return None
    m = _TRY_AGAIN_TIME_RE.search(error_text)
    if not m:
        return None
    hour = int(m.group(1))
    minute = int(m.group(2))
    ampm = m.group(3).upper()
    if hour < 1 or hour > 12 or minute < 0 or minute > 59:
        return None
    hour_24 = (hour % 12) + (12 if ampm == "PM" else 0)
    now_dt = (
        datetime.fromtimestamp(now_ts).astimezone()
        if now_ts is not None
        else datetime.now().astimezone()
    )
    candidate = now_dt.replace(hour=hour_24, minute=minute, second=0, microsecond=0)
    if candidate <= now_dt:
        candidate += timedelta(days=1)
    return int(candidate.timestamp())


def is_usage_limit_error(err: Any) -> bool:
    """Detect official Codex usageLimitExceeded errors from turn/error payloads or exception strings."""
    if isinstance(err, dict):
        if str(err.get("codexErrorInfo") or "").lower() == "usagelimitexceeded":
            return True
        msg = str(err.get("message") or "")
    else:
        msg = str(err or "")
    lower = msg.lower()
    return (
        "usagelimitexceeded" in lower
        or "hit your usage limit" in lower
        or "usage limit exceeded" in lower
        or "rate limit exceeded" in lower
    )


def slugify_account_id(label: str, existing: set[str]) -> str:
    base = re.sub(r"[^a-z0-9_-]+", "-", (label or "").strip().lower()).strip("-_")
    if not base or not base[0].isalnum():
        base = "acc"
    base = base[:36]
    candidate = base
    idx = 2
    while candidate in existing:
        candidate = f"{base[:30]}-{idx}"
        idx += 1
    return candidate


def default_profiles_root() -> Path:
    return Path.home() / ".codex-mcp-accounts"


def _auth_file_for_home(codex_home: str) -> Path:
    if codex_home:
        return Path(codex_home) / "auth.json"
    env_home = os.environ.get("CODEX_HOME", "").strip()
    return (Path(env_home) if env_home else (Path.home() / ".codex")) / "auth.json"


def _has_auth_file(codex_home: str) -> bool:
    try:
        path = _auth_file_for_home(codex_home)
        return path.is_file() and path.stat().st_size > 2
    except OSError:
        return False


def _decode_jwt_payload(jwt_token: str) -> dict[str, Any]:
    """Decode only the non-secret JWT payload claims (email/plan) without ever returning raw tokens."""
    parts = (jwt_token or "").split(".")
    if len(parts) < 2 or not parts[1]:
        return {}
    segment = parts[1]
    pad = "=" * ((4 - len(segment) % 4) % 4)
    try:
        raw = base64.urlsafe_b64decode((segment + pad).encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _read_auth_identity(codex_home: str) -> dict[str, str | None]:
    """Safely extract read-only display metadata (email, plan_type) from local auth.json."""
    info: dict[str, str | None] = {"email": None, "plan_type": None}
    try:
        path = _auth_file_for_home(codex_home)
        if not path.is_file():
            return info
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return info
        tokens = data.get("tokens")
        if isinstance(tokens, dict):
            id_tok = tokens.get("id_token")
            if isinstance(id_tok, str) and id_tok:
                claims = _decode_jwt_payload(id_tok)
                email = claims.get("email")
                if isinstance(email, str) and "@" in email:
                    info["email"] = email.strip()[:120]
                auth_claim = claims.get("https://api.openai.com/auth")
                if isinstance(auth_claim, dict):
                    plan = auth_claim.get("chatgpt_plan_type")
                    if isinstance(plan, str) and plan.strip():
                        info["plan_type"] = plan.strip().lower()[:32]
    except Exception:
        pass
    return info


def _effective_quota_view(rt: dict[str, Any], now: float) -> dict[str, Any]:
    """Derive passive reset estimation (zero extra network probes) from cached 5h/7d snapshots."""
    p_rem = rt.get("primary_remaining_percent")
    p_resets = rt.get("resets_at")
    s_rem = rt.get("secondary_remaining_percent")
    s_resets = rt.get("secondary_resets_at")
    last_checked = rt.get("last_checked_at")
    weekly_checked = rt.get("secondary_last_checked_at", last_checked)

    p_est_reset = bool(
        rt.get("primary_reset_trusted", True)
        and type(p_resets) in (int, float)
        and now >= float(p_resets)
        and (
            rt.get("paused")
            or rt.get("primary_reset_cleared")
            or (isinstance(last_checked, (int, float)) and float(last_checked) <= float(p_resets))
        )
    )
    s_est_reset = bool(
        isinstance(s_resets, (int, float))
        and now >= float(s_resets)
        and isinstance(weekly_checked, (int, float))
        and float(weekly_checked) <= float(s_resets)
    )

    eff_p = 100.0 if p_est_reset else (p_rem if type(p_rem) in (int, float) else None)
    # A passed weekly reset is a refresh hint, never evidence of a new balance.
    eff_s = s_rem if type(s_rem) in (int, float) else None
    weekly_exhausted = bool(
        eff_s is not None
        and eff_s <= 0
        and not s_est_reset
        and (not isinstance(s_resets, (int, float)) or now < float(s_resets))
    )
    return {
        "primary_estimated_reset": p_est_reset,
        "secondary_estimated_reset": s_est_reset,
        "effective_primary_remaining": eff_p,
        "effective_secondary_remaining": eff_s,
        "weekly_exhausted": weekly_exhausted,
    }


def _quota_tier(view: dict[str, Any], min_remaining_percent: float) -> str | None:
    weekly = view["effective_secondary_remaining"]
    primary = view["effective_primary_remaining"]
    if weekly is None or not math.isfinite(weekly) or weekly <= 0:
        return None
    if not view["primary_estimated_reset"] and (
        primary is None or not math.isfinite(primary) or primary <= min_remaining_percent
    ):
        return None
    return "normal" if weekly >= TAIL_WEEKLY_THRESHOLD_PCT else "tail"


class AccountPoolStore:
    """Thread-safe persistence for active Codex account & per-account 5h quota/reset state."""

    def __init__(self, state_path: Path, profiles_root: Path | None = None) -> None:
        self._path = state_path
        self._profiles_root = profiles_root or default_profiles_root()
        self._lock = threading.RLock()
        self._state: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        default = {
            "active_account_id": DEFAULT_ACCOUNT_ID, "runtime": {},
            "last_auto_rotated_at": 0, "last_auto_switch_event": None,
            "manual_pin_until": 0,
            "retired_account_ids": [],
        }
        try:
            if not self._path.is_file():
                return default
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return default
            raw_retired = data.get("retired_account_ids")
            retired_ids = (
                [str(x) for x in raw_retired if isinstance(x, str) and x.strip()][-256:]
                if isinstance(raw_retired, list)
                else []
            )
            return {
                "active_account_id": str(data.get("active_account_id") or DEFAULT_ACCOUNT_ID),
                "runtime": data.get("runtime") if isinstance(data.get("runtime"), dict) else {},
                "last_auto_rotated_at": int(data.get("last_auto_rotated_at") or 0),
                "last_auto_switch_event": data.get("last_auto_switch_event"),
                "manual_pin_until": int(data.get("manual_pin_until") or 0),
                "retired_account_ids": retired_ids,
            }
        except (OSError, ValueError):
            return default

    def _save_locked(self, *, strict: bool = False) -> None:
        from .fs_utils import atomic_write_json

        try:
            atomic_write_json(
                self._path,
                self._state,
                indent=2,
                ensure_ascii=False,
                trailing_newline=False,
                prefix=f".{self._path.name}.{os.getpid()}.",
                respect_umask=True,
            )
        except OSError:
            if strict:
                raise

    @staticmethod
    def normalize_accounts(configured: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in configured or []:
            if not isinstance(item, dict):
                continue
            aid = str(item.get("id") or "").strip()
            if not aid or not _ACCOUNT_ID_RE.fullmatch(aid) or aid in seen:
                continue
            seen.add(aid)
            raw_pri = item.get("priority", 1)
            pri = int(raw_pri) if isinstance(raw_pri, int) and not isinstance(raw_pri, bool) and 1 <= raw_pri <= 99 else 1
            rows.append(
                {
                    "id": aid,
                    "label": str(item.get("label") or aid).strip()[:64] or aid,
                    "codex_home": str(item.get("codex_home") or "").strip(),
                    "enabled": item.get("enabled", True) is not False,
                    "auto_switch_enabled": item.get("auto_switch_enabled", True) is not False,
                    "priority": pri,
                }
            )
        if not rows:
            rows.append(
                {
                    "id": DEFAULT_ACCOUNT_ID,
                    "label": DEFAULT_ACCOUNT_LABEL,
                    "codex_home": "",
                    "enabled": True,
                    "auto_switch_enabled": True,
                    "priority": 1,
                }
            )
        return rows

    def get_active_account(
        self, configured: list[dict[str, Any]] | None, *, persist: bool = True,
    ) -> dict[str, Any]:
        enabled = [a for a in self.normalize_accounts(configured) if a["enabled"]]
        if not enabled:
            raise ValueError("At least one Codex account must remain enabled.")
        with self._lock:
            active_id = self._state.get("active_account_id") or DEFAULT_ACCOUNT_ID
            chosen = next((a for a in enabled if a["id"] == active_id), enabled[0])
            if persist and chosen["id"] != active_id:
                self._state["active_account_id"] = chosen["id"]
                self._save_locked()
            return chosen

    def set_active_account(
        self,
        account_id: str,
        configured: list[dict[str, Any]] | None,
        *,
        manual_pin_sec: int | None = None,
    ) -> dict[str, Any]:
        accounts = self.normalize_accounts(configured)
        target = next((a for a in accounts if a["id"] == account_id), None)
        if target is None:
            raise ValueError(f"Unknown Codex account id: {account_id!r}")
        if not target["enabled"]:
            raise ValueError(f"Codex account is disabled: {account_id!r}")
        with self._lock:
            now = int(time.time())
            prev_active = self._state.get("active_account_id")
            prev_pin = self._state.get("manual_pin_until")
            had_rt = target["id"] in self._state["runtime"]
            rt = self._state["runtime"].setdefault(target["id"], {})
            had_activated = "last_activated_at" in rt
            prev_activated = rt.get("last_activated_at")
            self._state["active_account_id"] = target["id"]
            rt["last_activated_at"] = now
            if manual_pin_sec is not None:
                self._state["manual_pin_until"] = now + max(0, int(manual_pin_sec))
            try:
                self._save_locked(strict=True)
            except OSError as exc:
                self._state["active_account_id"] = prev_active
                self._state["manual_pin_until"] = prev_pin
                if not had_rt:
                    self._state["runtime"].pop(target["id"], None)
                elif had_activated:
                    rt["last_activated_at"] = prev_activated
                else:
                    rt.pop("last_activated_at", None)
                raise RuntimeError(f"Failed to persist active Codex account: {exc}") from exc
        return dict(target)

    def get_runtime(self, account_id: str) -> dict[str, Any]:
        with self._lock:
            return dict(self._state["runtime"].get(account_id) or {})

    def update_runtime(self, account_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            rt = self._state["runtime"].setdefault(account_id, {})
            for key, val in patch.items():
                if val is None:
                    rt.pop(key, None)
                else:
                    rt[key] = val
            self._save_locked()
            return dict(rt)

    def record_account_quota(
        self,
        account_id: str,
        *,
        primary_remaining: int | float | None,
        primary_used: int | float | None,
        secondary_remaining: int | float | None,
        resets_at: int | None,
        plan_type: str | None,
        paused: bool,
        reason: str | None,
        triggered_at: int | None = None,
        secondary_used: int | float | None = None,
        secondary_resets_at: int | None = None,
        reset_credits_available: int | None = None,
        primary_reset_trusted: bool = True,
    ) -> dict[str, Any]:
        now_ts = int(time.time())
        resets_iso = datetime.fromtimestamp(resets_at, tz=timezone.utc).isoformat() if resets_at else None
        sec_resets_iso = (
            datetime.fromtimestamp(secondary_resets_at, tz=timezone.utc).isoformat() if secondary_resets_at else None
        )
        patch: dict[str, Any] = {
            "primary_remaining_percent": primary_remaining,
            "primary_used_percent": primary_used,
            "plan_type": plan_type,
            "paused": bool(paused),
            "primary_reset_cleared": False,
            "resets_at": resets_at,
            "resets_at_iso": resets_iso,
            "primary_reset_trusted": primary_reset_trusted,
            "reason": reason if paused else None,
            "triggered_at": triggered_at if paused else None,
            "last_checked_at": now_ts,
        }
        if secondary_used is not None:
            patch["secondary_used_percent"] = secondary_used
        if secondary_resets_at is not None:
            patch["secondary_resets_at"] = secondary_resets_at
            patch["secondary_resets_at_iso"] = sec_resets_iso
        if reset_credits_available is not None:
            patch["reset_credits_available"] = int(reset_credits_available)
        with self._lock:
            existing = self._state["runtime"].get(account_id) or {}
            if secondary_remaining is not None:
                patch["secondary_remaining_percent"] = secondary_remaining
                patch["secondary_last_checked_at"] = now_ts
                # A new balance without a reset cannot use a previous cycle's reset.
                patch["secondary_resets_at"] = secondary_resets_at
                patch["secondary_resets_at_iso"] = sec_resets_iso
            elif "secondary_remaining_percent" in existing:
                # Keep the balance and its reset tied to the last weekly observation.
                if existing.get("secondary_resets_at") is not None:
                    patch.pop("secondary_resets_at", None)
                    patch.pop("secondary_resets_at_iso", None)
                patch["secondary_last_checked_at"] = existing.get(
                    "secondary_last_checked_at", existing.get("last_checked_at", now_ts)
                )
            return self.update_runtime(account_id, patch)

    def can_auto_rotate(self, *, now_ts: float | None = None, cooldown_sec: int = AUTO_ROTATE_COOLDOWN_SEC) -> bool:
        """Anti-flap guardrail: prevent rapid automated switching bursts that could trigger rate-limit heuristics."""
        return self.auto_rotate_cooldown_until(now_ts=now_ts, cooldown_sec=cooldown_sec) is None

    def auto_rotate_cooldown_until(
        self, *, now_ts: float | None = None, cooldown_sec: int = AUTO_ROTATE_COOLDOWN_SEC,
    ) -> int | None:
        now = time.time() if now_ts is None else now_ts
        with self._lock:
            last_ts = self._state["last_auto_rotated_at"]
        until = last_ts + max(0, cooldown_sec)
        return until if last_ts > 0 and now < until else None

    def record_auto_switch_event(
        self, trigger: str, outcome: str, reason_code: str | None, target: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            event = {
                "trigger": trigger,
                "at": int(time.time()),
                "target_account_id": target["id"] if target else None,
                "target_label": target["label"] if target else None,
                "target_email": target["email"] if target else None,
                "outcome": outcome,
                "reason_code": reason_code,
            }
            # Repeated reads of the same blocked condition should not rewrite history.
            previous = self._state["last_auto_switch_event"]
            if outcome == "blocked" and previous and {**previous, "at": event["at"]} == event:
                return
            self._state["last_auto_switch_event"] = event
            self._save_locked()

    def mark_auto_rotated(self, *, now_ts: float | None = None) -> None:
        now = int(time.time() if now_ts is None else now_ts)
        with self._lock:
            self._state["last_auto_rotated_at"] = now
            self._state["manual_pin_until"] = 0
            self._save_locked()

    def mark_manual_switch(self, *, now_ts: float | None = None, pin_sec: int = MANUAL_PIN_SEC) -> int:
        now = int(time.time() if now_ts is None else now_ts)
        until = now + max(0, int(pin_sec))
        with self._lock:
            self._state["manual_pin_until"] = until
            self._save_locked()
        return until

    def manual_pin_until(self, *, now_ts: float | None = None) -> int | None:
        now = time.time() if now_ts is None else now_ts
        with self._lock:
            until = int(self._state.get("manual_pin_until") or 0)
        return until if until > 0 and now < until else None

    def clear_expired_pauses(self, now_ts: float | None = None) -> list[str]:
        now = time.time() if now_ts is None else now_ts
        unlocked: list[str] = []
        with self._lock:
            changed = False
            for aid, rt in self._state["runtime"].items():
                if not isinstance(rt, dict) or not rt.get("paused"):
                    continue
                resets_at = rt.get("resets_at")
                primary_expired = isinstance(resets_at, (int, float)) and now >= float(resets_at)
                if primary_expired and not rt.get("primary_reset_cleared"):
                    rt["primary_reset_cleared"] = True
                    changed = True
                view = _effective_quota_view(rt, now)
                if view["weekly_exhausted"]:
                    # Weekly window is still exhausted (or reset time unknown): keep paused so
                    # earliest_reset_timestamp continues reporting weekly recovery and the account
                    # is never prematurely re-admitted when only the 5h window resets.
                    continue
                primary_ready = resets_at is None or primary_expired
                if primary_ready and (primary_expired or view["secondary_estimated_reset"]):
                    rt["paused"] = False
                    rt["reason"] = None
                    rt["triggered_at"] = None
                    rt["auto_resumed_at"] = int(now)
                    unlocked.append(aid)
                    changed = True
            if changed:
                self._save_locked()
        return unlocked

    def pick_next_available_account(
        self, configured: list[dict[str, Any]] | None, *,
        exclude_ids: set[str] | None = None, now_ts: float | None = None,
        prefer_highest_quota: bool = False, min_remaining_percent: float = 5.0,
        allow_tail_fallback: bool = False,
    ) -> dict[str, Any] | None:
        """Keep the legacy preference argument, with one reset-first policy for both pickers."""
        self.clear_expired_pauses(now_ts)
        return self.pick_auto_switch_candidate(
            configured, exclude_ids=exclude_ids, now_ts=now_ts,
            min_remaining_percent=min_remaining_percent, allow_tail_fallback=allow_tail_fallback,
        )

    def pick_auto_switch_candidate(
        self, configured: list[dict[str, Any]] | None, *,
        exclude_ids: set[str] | None = None, now_ts: float | None = None,
        min_remaining_percent: float = 5.0, allow_tail_fallback: bool = False,
    ) -> dict[str, Any] | None:
        normal, tail, _ = self._switch_candidates(configured, exclude_ids, now_ts, min_remaining_percent)
        return normal or (tail if allow_tail_fallback else None)

    def pick_fallback_candidate(
        self, configured: list[dict[str, Any]] | None, *,
        exclude_ids: set[str] | None = None, now_ts: float | None = None,
        min_remaining_percent: float = 5.0,
    ) -> dict[str, Any] | None:
        return self._switch_candidates(configured, exclude_ids, now_ts, min_remaining_percent)[1]

    def pick_upcoming_reset_account(
        self, configured: list[dict[str, Any]] | None, *,
        exclude_ids: set[str] | None = None, now_ts: float | None = None,
    ) -> dict[str, Any] | None:
        return self._switch_candidates(configured, exclude_ids, now_ts, 0)[2]

    def _switch_candidates(
        self, configured: list[dict[str, Any]] | None, exclude_ids: set[str] | None,
        now_ts: float | None, min_remaining_percent: float,
    ) -> tuple[dict | None, dict | None, dict | None]:
        """Rank normal and emergency standbys independently from a single pool snapshot."""
        now = time.time() if now_ts is None else now_ts
        accounts = self.normalize_accounts(configured)
        infinity = float("inf")
        with self._lock:
            active_id = self.get_active_account(accounts)["id"]
            excluded = set(exclude_ids or ()) | {active_id}
            start = next(i for i, acc in enumerate(accounts) if acc["id"] == active_id) + 1
            ordered = accounts[start:] + accounts[:start]
            normal, tail = [], []
            upcoming = None
            for acc in ordered:
                if acc["id"] in excluded or not acc["enabled"] or not acc["auto_switch_enabled"]:
                    continue
                rt = self._state["runtime"].get(acc["id"]) or {}
                weekly_reset = rt.get("secondary_resets_at")
                future_weekly = weekly_reset if type(weekly_reset) in (int, float) and weekly_reset > now else None
                recorded_weekly = rt.get("secondary_remaining_percent")
                # A depleted weekly window needs a new positive reading even after its reset.
                if type(recorded_weekly) not in (int, float):
                    continue
                if recorded_weekly <= 0:
                    if future_weekly is not None and (upcoming is None or future_weekly < upcoming[0]):
                        upcoming = (future_weekly, acc)
                    continue
                if not _has_auth_file(acc["codex_home"]):
                    continue
                five_hour_reset = rt.get("resets_at")
                reset_passed = type(five_hour_reset) in (int, float) and five_hour_reset <= now
                if rt.get("paused") and not reset_passed:
                    continue
                view = _effective_quota_view(rt, now)
                tier = _quota_tier(view, min_remaining_percent)
                if tier is None:
                    continue
                primary = view["effective_primary_remaining"]
                future_five_hour = five_hour_reset if isinstance(five_hour_reset, (int, float)) and five_hour_reset > now else None
                scores = (
                    future_weekly if future_weekly is not None else infinity,
                    future_five_hour if future_five_hour is not None else infinity,
                    -recorded_weekly,
                    -primary,
                    acc["priority"],
                )
                candidates = normal if tier == "normal" else tail
                candidates.append((scores, acc, future_weekly, future_five_hour, recorded_weekly))

        def best(candidates, tier):
            if not candidates:
                return None
            # Stable sorting uses the pool's round-robin order when all scores tie.
            candidates.sort(key=lambda candidate: candidate[0])
            scores, account, weekly_reset, five_hour_reset, weekly_remaining = candidates[0]
            reason = "only_candidate"
            if len(candidates) > 1:
                criteria = (
                    "earliest_weekly_reset", "earliest_five_hour_reset", "highest_weekly_balance",
                    "highest_five_hour_balance", "priority",
                )
                runner_up = candidates[1][0]
                reason = next((name for name, a, b in zip(criteria, scores, runner_up) if a != b), "pool_order")
            return {
                **account,
                "email": _read_auth_identity(account["codex_home"])["email"],
                "weekly_resets_at": int(weekly_reset) if weekly_reset is not None else None,
                "five_hour_resets_at": int(five_hour_reset) if five_hour_reset is not None else None,
                "tier": tier,
                "weekly_remaining_percent": weekly_remaining,
                "selection_reason": reason,
            }

        reset = None
        if upcoming is not None:
            timestamp, account = upcoming
            reset = {
                "id": account["id"], "label": account["label"],
                "email": _read_auth_identity(account["codex_home"])["email"],
                "weekly_resets_at": int(timestamp),
            }
        return best(normal, "normal"), best(tail, "tail"), reset

    def proactive_switch_ready(
        self,
        active_id: str,
        active_quota_snapshot: dict[str, Any] | None,
        candidate: dict[str, Any] | None,
        *,
        min_remaining_percent: float,
        now_ts: float,
    ) -> bool:
        if not active_quota_snapshot or active_quota_snapshot.get("account_id") != active_id or not candidate:
            return False
        # 5H buffer == 0 means "drain active account to 0% before switching" — never preempt early.
        if min_remaining_percent <= 0:
            return False
        if self.manual_pin_until(now_ts=now_ts) is not None or not self.can_auto_rotate(now_ts=now_ts):
            return False
        primary = (active_quota_snapshot.get("primary") or {}).get("remaining_percent")
        secondary = active_quota_snapshot.get("secondary") or {}
        active_reset = secondary.get("resets_at")
        active_weekly = secondary.get("remaining_percent")
        candidate_reset = candidate["weekly_resets_at"]
        candidate_weekly = candidate["weekly_remaining_percent"]
        runtime = self.get_runtime(active_id)
        return (
            active_quota_snapshot.get("ordinary_usage_allowed") is not False
            and not runtime.get("paused")
            and type(primary) in (int, float) and primary > min_remaining_percent
            and (active_weekly is None or (type(active_weekly) in (int, float) and active_weekly > 0))
            and (runtime.get("secondary_remaining_percent") is None or runtime["secondary_remaining_percent"] > 0)
            and type(active_reset) in (int, float)
            and candidate_reset is not None
            and now_ts < candidate_reset < active_reset
            and candidate.get("tier", "normal") == "normal"
            and type(candidate_weekly) in (int, float) and candidate_weekly >= TAIL_WEEKLY_THRESHOLD_PCT
        )

    def earliest_reset_timestamp(
        self,
        configured: list[dict[str, Any]] | None,
        *,
        now_ts: float | None = None,
    ) -> tuple[int | None, str | None]:
        """Return (earliest_resets_at, account_id) among currently paused enabled accounts."""
        now = time.time() if now_ts is None else now_ts
        accounts = self.normalize_accounts(configured)
        active_id = self.get_active_account(accounts, persist=False)["id"]
        earliest: tuple[int, str] | None = None
        with self._lock:
            for acc in accounts:
                if not acc["enabled"] or (not acc["auto_switch_enabled"] and acc["id"] != active_id):
                    continue
                rt = self._state["runtime"].get(acc["id"]) or {}
                if not rt.get("paused"):
                    continue
                view = _effective_quota_view(rt, now)
                resets_at = rt.get("resets_at")
                primary_ts = int(resets_at) if isinstance(resets_at, (int, float)) and float(resets_at) > now else None
                sec_rem = view["effective_secondary_remaining"]
                sec_resets = rt.get("secondary_resets_at")
                if sec_rem is not None and sec_rem <= 0 and not view["secondary_estimated_reset"]:
                    if isinstance(sec_resets, (int, float)) and float(sec_resets) > now:
                        effective_ts = max(primary_ts or 0, int(sec_resets))
                    else:
                        # Weekly window is exhausted without a known future reset timestamp:
                        # do not promise a premature 5h-only recovery time.
                        continue
                else:
                    effective_ts = primary_ts
                if effective_ts is not None and effective_ts > now:
                    if earliest is None or effective_ts < earliest[0]:
                        earliest = (effective_ts, acc["id"])
        return earliest if earliest is not None else (None, None)

    def build_status(
        self,
        configured: list[dict[str, Any]] | None,
        *,
        rotation_enabled: bool,
        in_flight_turns: int = 0,
        now_ts: float | None = None,
        proactive_earliest_reset: bool = False,
        min_remaining_percent: float = 5.0,
        pending_rotation: bool = False,
        active_quota_snapshot: dict[str, Any] | None = None,
        active_jobs: bool = False,
    ) -> dict[str, Any]:
        now = time.time() if now_ts is None else now_ts
        self.clear_expired_pauses(now)
        accounts = self.normalize_accounts(configured)
        active = self.get_active_account(accounts)
        items: list[dict[str, Any]] = []
        healthy_count = 0
        with self._lock:
            for acc in accounts:
                rt = dict(self._state["runtime"].get(acc["id"]) or {})
                ident = _read_auth_identity(acc["codex_home"])
                view = _effective_quota_view(rt, now)
                paused = bool(rt.get("paused"))
                resets_at = rt.get("resets_at")
                if paused and isinstance(resets_at, (int, float)) and now >= float(resets_at) and not view["weekly_exhausted"]:
                    paused = False
                has_auth = _has_auth_file(acc["codex_home"])
                if (
                    acc["enabled"]
                    and (acc["auto_switch_enabled"] or acc["id"] == active["id"])
                    and has_auth
                    and not paused
                    and _quota_tier(view, min_remaining_percent) == "normal"
                ):
                    healthy_count += 1
                items.append(
                    {
                        "id": acc["id"],
                        "label": acc["label"],
                        "email": ident["email"],
                        "codex_home": acc["codex_home"],
                        "enabled": acc["enabled"],
                        "auto_switch_enabled": acc["auto_switch_enabled"],
                        "priority": int(acc.get("priority", 1)),
                        "is_active": acc["id"] == active["id"],
                        "has_auth": has_auth,
                        "plan_type": rt.get("plan_type") or ident["plan_type"],
                        "primary_remaining_percent": rt.get("primary_remaining_percent"),
                        "primary_used_percent": rt.get("primary_used_percent"),
                        "secondary_remaining_percent": rt.get("secondary_remaining_percent"),
                        "secondary_used_percent": rt.get("secondary_used_percent"),
                        "secondary_resets_at": rt.get("secondary_resets_at"),
                        "secondary_resets_at_iso": rt.get("secondary_resets_at_iso"),
                        "reset_credits_available": rt.get("reset_credits_available"),
                        "primary_estimated_reset": view["primary_estimated_reset"],
                        "secondary_estimated_reset": view["secondary_estimated_reset"],
                        "effective_primary_remaining": view["effective_primary_remaining"],
                        "effective_secondary_remaining": view["effective_secondary_remaining"],
                        "weekly_exhausted": view["weekly_exhausted"],
                        "paused": paused,
                        "resets_at": resets_at,
                        "resets_at_iso": rt.get("resets_at_iso"),
                        "seconds_until_reset": max(0, int(float(resets_at) - now)) if paused and isinstance(resets_at, (int, float)) else None,
                        "reason": rt.get("reason") if paused else None,
                        "last_checked_at": rt.get("last_checked_at"),
                    }
                )
        earliest_ts, earliest_acc = self.earliest_reset_timestamp(accounts, now_ts=now)
        candidate, fallback, upcoming = self._switch_candidates(accounts, None, now, min_remaining_percent)

        def project_candidate(item):
            if item is None:
                return None
            return {
                "account_id": item["id"],
                **{key: item[key] for key in (
                    "label", "email", "weekly_resets_at", "five_hour_resets_at", "selection_reason",
                    "tier", "weekly_remaining_percent",
                )},
            }

        active_item = next((i for i in items if i["id"] == active["id"]), None)
        active_display = (
            active_item["email"]
            if active_item and active_item["id"] == DEFAULT_ACCOUNT_ID and active_item.get("email")
            else active["label"]
        )
        cooldown_until = self.auto_rotate_cooldown_until(now_ts=now)
        if not rotation_enabled:
            auto_status, reason = "disabled", None
        elif cooldown_until is not None:
            auto_status, reason = "cooldown", "cooldown_active"
        elif pending_rotation and (candidate or fallback):
            auto_status, reason = (
                ("waiting_idle", "idle_required") if in_flight_turns else ("switching", None)
            )
        elif candidate is None:
            auto_status, reason = "blocked_no_candidates", "only_tail_fallback" if fallback else "no_eligible_candidates"
        elif (in_flight_turns or active_jobs) and self.proactive_switch_ready(
            active["id"], active_quota_snapshot, candidate, min_remaining_percent=min_remaining_percent, now_ts=now,
        ):
            auto_status, reason = "waiting_idle", "idle_required"
        else:
            auto_status, reason = "watching", None
        with self._lock:
            last_event = self._state["last_auto_switch_event"]
        return {
            "rotation_enabled": bool(rotation_enabled),
            "active_account_id": active["id"],
            "active_account_label": active_display,
            "best_account_id": candidate["id"] if candidate else None,
            "best_account_label": candidate["label"] if candidate else None,
            "total_accounts": len(items),
            "enabled_accounts": sum(1 for i in items if i["enabled"]),
            "auto_switch_accounts": sum(1 for i in items if i["enabled"] and i["auto_switch_enabled"]),
            "healthy_accounts": healthy_count,
            "in_flight_turns": in_flight_turns,
            "earliest_resets_at": earliest_ts,
            "earliest_resets_at_iso": datetime.fromtimestamp(earliest_ts, tz=timezone.utc).isoformat() if earliest_ts else None,
            "earliest_reset_account_id": earliest_acc,
            "manual_pin_until": self.manual_pin_until(now_ts=now),
            "accounts": items,
            "auto_switch": {
                "enabled": bool(rotation_enabled),
                "proactive_earliest_reset": bool(rotation_enabled and min_remaining_percent > 0),
                "low_quota_threshold_percent": min_remaining_percent,
                "status": auto_status,
                "reason_code": reason,
                "cooldown_until": cooldown_until,
                "next_candidate": project_candidate(candidate),
                "fallback_candidate": project_candidate(fallback),
                "upcoming_reset": upcoming,
                "last_event": dict(last_event) if isinstance(last_event, dict) else None,
            },
        }

    def retire_account_id(self, account_id: str) -> None:
        """Record a deleted account id so future imports never silently reuse it and inherit old session pins."""
        clean = str(account_id or "").strip()
        if not clean:
            return
        with self._lock:
            retired = self._state.get("retired_account_ids")
            if not isinstance(retired, list):
                retired = []
            if clean not in retired:
                retired.append(clean)
                self._state["retired_account_ids"] = retired[-256:]
                self._save_locked()

    def _retired_account_ids(self) -> set[str]:
        with self._lock:
            retired = self._state.get("retired_account_ids")
            return {str(x) for x in retired if isinstance(x, str) and x} if isinstance(retired, list) else set()

    def prepare_imported_profile(
        self,
        *,
        label: str,
        configured: list[dict[str, Any]] | None,
        auth_json_path: str | None = None,
        codex_home: str | None = None,
        capture_current: bool = False,
    ) -> dict[str, Any]:
        """Create a new account config entry by linking CODEX_HOME or copying auth.json into an isolated profile dir."""
        clean_label = (label or "").strip()[:64]
        if not clean_label:
            raise ValueError("label is required.")
        accounts = self.normalize_accounts(configured)
        existing_ids = {a["id"] for a in accounts} | self._retired_account_ids()
        new_id = slugify_account_id(clean_label, existing_ids)

        if codex_home and codex_home.strip():
            home_dir = Path(codex_home.strip()).expanduser().resolve()
            if not home_dir.is_dir():
                raise ValueError(f"CODEX_HOME directory does not exist: {home_dir}")
            return {"id": new_id, "label": clean_label, "codex_home": str(home_dir), "enabled": True, "auto_switch_enabled": True}

        src_auth: Path | None = None
        if capture_current:
            src_auth = _auth_file_for_home("")
            if not src_auth.is_file():
                raise ValueError(f"Current default Codex auth.json not found at {src_auth}. Run `codex login` first.")
        elif auth_json_path and auth_json_path.strip():
            src_auth = Path(auth_json_path.strip()).expanduser().resolve()
            if not src_auth.is_file():
                raise ValueError(f"auth.json file not found: {src_auth}")
        else:
            raise ValueError("Provide codex_home, auth_json_path, or set capture_current=true.")

        # Validate JSON structure before copying so broken files fail closed.
        try:
            parsed = json.loads(src_auth.read_text(encoding="utf-8"))
            if not isinstance(parsed, dict) or not parsed:
                raise ValueError("auth.json must contain a non-empty JSON object.")
        except ValueError as exc:
            raise ValueError(f"Invalid auth.json file: {exc}") from exc

        profile_dir = (self._profiles_root / new_id).resolve()
        profile_dir.mkdir(parents=True, exist_ok=True)
        dest_auth = profile_dir / "auth.json"
        shutil.copy2(src_auth, dest_auth)
        try:
            os.chmod(dest_auth, 0o600)
        except OSError:
            pass
        # Also copy config.toml if present alongside auth.json so user defaults carry over.
        src_cfg = src_auth.parent / "config.toml"
        if src_cfg.is_file() and not (profile_dir / "config.toml").exists():
            try:
                shutil.copy2(src_cfg, profile_dir / "config.toml")
            except OSError:
                pass

        return {"id": new_id, "label": clean_label, "codex_home": str(profile_dir), "enabled": True, "auto_switch_enabled": True}

    def create_login_staging_dir(self, token: str) -> Path:
        """Create an isolated staging CODEX_HOME directory for official `codex login` OAuth flow."""
        safe = re.sub(r"[^a-zA-Z0-9_-]+", "", token)[:16] or "flow"
        staging = (self._profiles_root / f".login-{safe}").resolve()
        staging.mkdir(parents=True, exist_ok=True)
        src_cfg = _auth_file_for_home("").parent / "config.toml"
        if src_cfg.is_file():
            try:
                cfg_text = src_cfg.read_text(encoding="utf-8", errors="replace")
                # Strip keyring override if present so login writes auth.json inside the isolated CODEX_HOME.
                filtered = "\n".join(
                    line for line in cfg_text.splitlines()
                    if not line.strip().startswith("cli_auth_credentials_store")
                )
                (staging / "config.toml").write_text(filtered, encoding="utf-8")
            except OSError:
                pass
        return staging

    def finalize_browser_login(
        self,
        *,
        staging_dir: Path,
        configured: list[dict[str, Any]] | None,
        label: str | None = None,
    ) -> tuple[dict[str, Any], bool, dict[str, str | None]]:
        """Promote a completed `codex login` staging directory into a registered account profile.

        Returns (account_entry, updated_existing, identity).
        """
        auth_file = staging_dir / "auth.json"
        if not auth_file.is_file():
            raise RuntimeError("Browser login exited without creating auth.json.")
        try:
            parsed = json.loads(auth_file.read_text(encoding="utf-8"))
            if not isinstance(parsed, dict) or not parsed:
                raise ValueError("auth.json is empty.")
        except ValueError as exc:
            raise RuntimeError(f"Invalid auth.json written by codex login: {exc}") from exc

        ident = _read_auth_identity(str(staging_dir))
        email = ident.get("email")
        accounts = self.normalize_accounts(configured)

        # Deduplicate by email when re-authenticating an already registered account.
        if email:
            email_lower = email.lower()
            for acc in accounts:
                acc_ident = _read_auth_identity(acc["codex_home"])
                if (acc_ident.get("email") or "").lower() == email_lower:
                    target_auth = _auth_file_for_home(acc["codex_home"])
                    target_auth.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(auth_file, target_auth)
                    try:
                        os.chmod(target_auth, 0o600)
                    except OSError:
                        pass
                    shutil.rmtree(staging_dir, ignore_errors=True)
                    return dict(acc), True, ident

        clean_label = (label or "").strip()[:64] or (email or f"ChatGPT #{len(accounts) + 1}")
        existing_ids = {a["id"] for a in accounts} | self._retired_account_ids()
        new_id = slugify_account_id(clean_label, existing_ids)
        final_dir = (self._profiles_root / new_id).resolve()
        if final_dir.exists():
            shutil.rmtree(final_dir, ignore_errors=True)
        final_dir.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.move(str(staging_dir), str(final_dir))
        except OSError:
            shutil.copytree(staging_dir, final_dir)
            shutil.rmtree(staging_dir, ignore_errors=True)
        try:
            os.chmod(final_dir / "auth.json", 0o600)
        except OSError:
            pass
        entry = {
            "id": new_id,
            "label": clean_label,
            "codex_home": str(final_dir),
            "enabled": True,
            "auto_switch_enabled": True,
            "priority": 1,
        }
        return entry, False, ident
