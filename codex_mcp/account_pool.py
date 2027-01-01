"""Multi-account Codex profile pool, safe auth import, and 5h-quota rotation state.

Zero external dependencies (stdlib only). Each account maps to an isolated `CODEX_HOME`
directory (empty string = system default `~/.codex`). Credentials remain exclusively inside
each profile's `auth.json` and are never exposed in MCP responses or UI payloads.
"""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import threading
import time
from typing import Any, Callable

from .warmup_common import (
    WARMED_SWITCH_ACTIVE_URGENT_WEEKLY_PCT,
    WARMED_SWITCH_ACTIVE_URGENT_WEEKLY_SEC,
    WARMED_SWITCH_MIN_PRIMARY_PCT,
    WARMED_SWITCH_MIN_REMAINING_SEC,
    WARMED_SWITCH_MIN_WEEKLY_PCT,
    detect_active_5h_window,
    is_account_5h_dormant,
)


DEFAULT_ACCOUNT_ID = "default"
DEFAULT_ACCOUNT_LABEL = "Default (~/.codex)"
AUTO_ROTATE_COOLDOWN_SEC = 60
_CREDITS_FRESH_SEC = 300
_RESET_CREDIT_HISTORY_LIMIT = 30
PROACTIVE_MIN_EARLIER_SEC = 3600
WEEKLY_CYCLE_SEC = 7 * 24 * 3600
MANUAL_PIN_SEC = 180
TAIL_WEEKLY_THRESHOLD_PCT = 5.0
LOW_WEEKLY_WARNING_PCT = 15.0
ABUNDANT_WEEKLY_PCT = 50.0
ABUNDANT_SURPLUS_MIN_COUNT = 2
PRIMARY_QUOTA_PAUSE_REASONS = frozenset({
    "usage_limit_exceeded",
    "quota_exhausted",
    "5h_quota_low",
})
QUOTA_PAUSE_REASONS = PRIMARY_QUOTA_PAUSE_REASONS | frozenset({
    "weekly_quota_exhausted",
    "ordinary_usage_blocked",
})


def is_account_auto_eligible(account: dict[str, Any], active_id: str | None) -> bool:
    """Return True if an account participates in automatic pool failover/recovery."""
    if not account.get("enabled", True):
        return False
    return bool(account.get("auto_switch_enabled", True) or account.get("id") == active_id)


def atomic_write_secret_bytes(target_path: Path, raw: bytes, *, target_mode: int = 0o600) -> None:
    """Atomically write a sensitive file with owner-only permissions (0600 on POSIX)."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.parent / f".{target_path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp"
    fd = -1
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        restrictive_mode = (target_mode & 0o600) if target_mode else 0o600
        if restrictive_mode == 0:
            restrictive_mode = 0o600
        fd = os.open(str(tmp_path), flags, restrictive_mode)
        if os.name != "nt":
            try:
                os.fchmod(fd, restrictive_mode)
            except OSError:
                pass
        written = 0
        while written < len(raw):
            written += os.write(fd, raw[written:])
        os.fsync(fd)
        os.close(fd)
        fd = -1
        os.replace(tmp_path, target_path)
        if os.name != "nt":
            try:
                os.chmod(target_path, restrictive_mode)
            except OSError:
                pass
    except Exception:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise
_SWITCH_GROUP_ORDER = {
    "active": 0, "ready": 1, "assumed_reset": 2, "low_weekly_warning": 3,
    "tail_fallback": 4, "five_hour_limited": 5, "weekly_exhausted": 6,
    "manual_only": 7, "unavailable": 8,
}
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
    """Safely extract read-only display metadata (email, name, plan_type) from local auth.json."""
    info: dict[str, str | None] = {"email": None, "name": None, "plan_type": None}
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
                name = claims.get("name")
                if isinstance(name, str) and name.strip():
                    info["name"] = name.strip()[:120]
                auth_claim = claims.get("https://api.openai.com/auth")
                if isinstance(auth_claim, dict):
                    plan = auth_claim.get("chatgpt_plan_type")
                    if isinstance(plan, str) and plan.strip():
                        info["plan_type"] = plan.strip().lower()[:32]
            access_tok = tokens.get("access_token")
            if isinstance(access_tok, str) and access_tok and (not info["name"] or not info["email"]):
                access_claims = _decode_jwt_payload(access_tok)
                profile = access_claims.get("https://api.openai.com/profile")
                if isinstance(profile, dict):
                    if not info["name"]:
                        p_name = profile.get("name")
                        if isinstance(p_name, str) and p_name.strip():
                            info["name"] = p_name.strip()[:120]
                    if not info["email"]:
                        p_email = profile.get("email")
                        if isinstance(p_email, str) and "@" in p_email:
                            info["email"] = p_email.strip()[:120]
    except Exception:
        pass
    return info


def compute_quota_account_fingerprint(
    codex_home: str | None, *, fallback_account: dict[str, Any] | None = None,
) -> str | None:
    """Hash stable identifiers from auth.json, overlaying live identity only on absence or contradiction."""
    try:
        auth = json.loads(_auth_file_for_home(codex_home or "").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        auth = {}
    if not isinstance(auth, dict):
        auth = {}
    tokens = auth.get("tokens")
    tokens = tokens if isinstance(tokens, dict) else {}
    token = tokens.get("id_token")
    claims = _decode_jwt_payload(token) if isinstance(token, str) else {}
    claims_identity = {"email": claims.get("email"), "user_id": claims.get("sub")}
    canonical_groups = (
        ("email", ("email",)),
        ("user_id", ("user_id", "userId")),
        ("account_id", ("account_id", "accountId")),
        ("id", ("id",)),
    )
    fields: dict[str, str] = {}
    for prefix, identity in (("auth.", auth), ("tokens.", tokens), ("claims.", claims_identity)):
        for canonical, group_keys in canonical_groups:
            for key in group_keys:
                value = str(identity.get(key) or "").strip()
                if value:
                    fields[prefix + canonical] = value.casefold() if canonical == "email" else value
                    break
    if isinstance(fallback_account, dict) and fallback_account:
        has_auth_identity = bool(fields)
        for canonical, group_keys in canonical_groups:
            live_norm = ""
            for key in group_keys:
                raw = str(fallback_account.get(key) or "").strip()
                if raw:
                    live_norm = raw.casefold() if canonical == "email" else raw
                    break
            if not live_norm:
                continue
            if not has_auth_identity:
                fields["live." + canonical] = live_norm
                continue
            auth_vals = {
                fields[p + canonical]
                for p in ("auth.", "tokens.", "claims.")
                if (p + canonical) in fields
            }
            if auth_vals and live_norm not in auth_vals:
                fields["live." + canonical] = live_norm
    if not fields:
        return None
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode("utf-8")).hexdigest()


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


# Sort scores and verified quota tier stay separate from the public status row.
_RankedAccount = tuple[tuple, str | None, dict[str, Any]]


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
            "routing_revision": 0, "reset_credit_history": [],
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
            history = data.get("reset_credit_history")
            return {
                "active_account_id": str(data.get("active_account_id") or DEFAULT_ACCOUNT_ID),
                "routing_revision": int(data.get("routing_revision") or 0),
                "reset_credit_history": history[-_RESET_CREDIT_HISTORY_LIMIT:] if isinstance(history, list) else [],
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
                self._state["routing_revision"] = int(self._state.get("routing_revision") or 0) + 1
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
            self._state["routing_revision"] += 1
            rt["last_activated_at"] = now
            if manual_pin_sec is not None:
                self._state["manual_pin_until"] = now + max(0, int(manual_pin_sec))
            try:
                self._save_locked(strict=True)
            except OSError as exc:
                self._state["active_account_id"] = prev_active
                self._state["routing_revision"] -= 1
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
        reset_credits: list[dict[str, Any]] | None = None,
        reset_eligible_hint: bool | None = None,
        credits_checked_at: int | None = None,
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
        if reset_credits_available is not None or credits_checked_at is not None:
            patch["reset_credits_available"] = reset_credits_available
            patch["credits_checked_at"] = now_ts if credits_checked_at is None else credits_checked_at
        if reset_credits is not None:
            patch["reset_credits"] = [dict(card) for card in reset_credits]
        if reset_eligible_hint is not None:
            patch["reset_eligible_hint"] = reset_eligible_hint
        with self._lock:
            existing = self._state["runtime"].get(account_id) or {}
            patch["obs_seq"] = int(existing.get("obs_seq") or 0) + 1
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

    def record_router_quota_headers(
        self,
        account_id: str,
        *,
        parsed: dict[str, Any],
        mark_exhausted: bool = False,
        resets_at: int | None = None,
        primary_reset_trusted: bool = True,
        now_ts: float | None = None,
    ) -> tuple[dict[str, Any], int | None]:
        """Atomically merge partial x-codex-* headers without clobbering unrelated cached fields.

        Returns ``(updated_runtime, effective_blocking_reset_ts)``.
        """
        now_f = time.time() if now_ts is None else float(now_ts)
        now_int = int(now_f)
        with self._lock:
            existing = dict(self._state["runtime"].get(account_id) or {})
            patch: dict[str, Any] = {
                "obs_seq": int(existing.get("obs_seq") or 0) + 1,
                "last_checked_at": now_int,
            }
            if parsed.get("plan_type"):
                patch["plan_type"] = parsed["plan_type"]

            has_sec = "secondary_remaining" in parsed
            if has_sec:
                sec_rem = parsed["secondary_remaining"]
                patch["secondary_remaining_percent"] = sec_rem
                if "secondary_used" in parsed:
                    patch["secondary_used_percent"] = parsed["secondary_used"]
                sec_reset = parsed.get("secondary_resets_at")
                patch["secondary_resets_at"] = sec_reset
                patch["secondary_resets_at_iso"] = (
                    datetime.fromtimestamp(sec_reset, tz=timezone.utc).isoformat() if sec_reset else None
                )
                patch["secondary_last_checked_at"] = now_int
            elif "secondary_resets_at" in parsed and parsed["secondary_resets_at"] is not None:
                sec_reset = parsed["secondary_resets_at"]
                patch["secondary_resets_at"] = sec_reset
                patch["secondary_resets_at_iso"] = datetime.fromtimestamp(sec_reset, tz=timezone.utc).isoformat()

            effective_view = _effective_quota_view({**existing, **patch}, now_f)
            eff_sec_rem = effective_view["effective_secondary_remaining"]
            eff_sec_reset = patch.get("secondary_resets_at", existing.get("secondary_resets_at"))
            weekly_blocked = bool(
                eff_sec_rem is not None
                and eff_sec_rem <= 0
                and not effective_view["secondary_estimated_reset"]
                and (not isinstance(eff_sec_reset, (int, float)) or float(eff_sec_reset) > now_f)
            )
            prev_paused = bool(existing.get("paused"))
            prev_reason = str(existing.get("reason") or "")
            non_primary_pause = prev_paused and prev_reason not in (PRIMARY_QUOTA_PAUSE_REASONS | {""})

            if mark_exhausted:
                eff_pri_reset = resets_at if resets_at is not None else parsed.get("resets_at")
                trusted = bool(primary_reset_trusted and eff_pri_reset is not None)
                if eff_pri_reset is None:
                    eff_pri_reset = int(now_f + 5 * 3600)
                if non_primary_pause and not weekly_blocked:
                    reason = prev_reason
                else:
                    reason = "weekly_quota_exhausted" if weekly_blocked else "usage_limit_exceeded"
                patch.update({
                    "primary_remaining_percent": 0,
                    "primary_used_percent": 100,
                    "paused": True,
                    "primary_reset_cleared": False,
                    "resets_at": int(eff_pri_reset),
                    "resets_at_iso": datetime.fromtimestamp(int(eff_pri_reset), tz=timezone.utc).isoformat(),
                    "primary_reset_trusted": trusted,
                    "reason": reason,
                    "triggered_at": existing.get("triggered_at") if non_primary_pause else now_int,
                })
                updated = self.update_runtime(account_id, patch)
                if weekly_blocked:
                    if isinstance(eff_sec_reset, (int, float)) and float(eff_sec_reset) > now_f:
                        blocking_reset: int | None = max(int(eff_pri_reset), int(eff_sec_reset))
                    else:
                        blocking_reset = None
                else:
                    blocking_reset = int(eff_pri_reset)
                return updated, blocking_reset

            # Partial 2xx telemetry update: only touch fields actually observed in headers.
            if "primary_remaining" in parsed:
                pri_rem = parsed["primary_remaining"]
                patch["primary_remaining_percent"] = pri_rem
                if "primary_used" in parsed:
                    patch["primary_used_percent"] = parsed["primary_used"]
                patch["primary_reset_cleared"] = False
                if pri_rem <= 0:
                    patch["paused"] = True
                    if non_primary_pause and not weekly_blocked:
                        patch["reason"] = prev_reason
                    else:
                        patch["reason"] = "weekly_quota_exhausted" if weekly_blocked else "usage_limit_exceeded"
                    patch["triggered_at"] = existing.get("triggered_at") or now_int
                elif prev_paused and not weekly_blocked and not non_primary_pause:
                    patch["paused"] = False
                    patch["reason"] = None
                    patch["triggered_at"] = None
            if "resets_at" in parsed and parsed["resets_at"] is not None:
                pri_r = int(parsed["resets_at"])
                patch["resets_at"] = pri_r
                patch["resets_at_iso"] = datetime.fromtimestamp(pri_r, tz=timezone.utc).isoformat()
                patch["primary_reset_trusted"] = True
            if weekly_blocked and not prev_paused:
                patch["paused"] = True
                patch["reason"] = "weekly_quota_exhausted"
                patch["triggered_at"] = existing.get("triggered_at") or now_int

            updated = self.update_runtime(account_id, patch)
            return updated, parsed.get("resets_at")

    def routing_revision(self) -> int:
        with self._lock:
            return int(self._state.get("routing_revision", 0))

    def try_sync_router_active_account(
        self,
        account_id: str,
        configured: list[dict[str, Any]] | None,
        *,
        expected_routing_revision: int | None = None,
        expected_from_account: str | None = None,
    ) -> dict[str, Any] | None:
        """Sync global active account after router failover unless user manually switched meanwhile."""
        now_ts = time.time()
        with self._lock:
            if self.manual_pin_until(now_ts=now_ts) is not None:
                return None
            cur_rev = int(self._state.get("routing_revision", 0))
            cur_active = self._state.get("active_account_id")
            if (
                expected_routing_revision is not None
                and cur_rev != expected_routing_revision
                and (expected_from_account is None or cur_active != expected_from_account)
            ):
                return None
        return self.set_active_account(account_id, configured)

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

    def record_reset_credit_event(
        self, account_id: str, account_label: str, credit_id: str | None, outcome: str, trigger: str,
    ) -> None:
        with self._lock:
            history = self._state["reset_credit_history"]
            history.append({
                "account_id": account_id, "account_label": account_label, "credit_id": credit_id,
                "outcome": outcome, "trigger": trigger, "at": int(time.time()),
            })
            del history[:-_RESET_CREDIT_HISTORY_LIMIT]
            self._save_locked()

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
                weekly_only_pause = rt.get("reason") == "weekly_quota_exhausted"
                if (primary_ready and (primary_expired or view["secondary_estimated_reset"])) or (
                    weekly_only_pause and view["secondary_estimated_reset"]
                ):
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

    def _classify_accounts_locked(
        self, accounts: list[dict[str, Any]], now: float, min_remaining_percent: float,
        exclude_ids: set[str] | None = None,
    ) -> list[_RankedAccount]:
        """Rank the whole pool; a projected cycle changes ordering, not the observed quota tier."""
        active_id = self.get_active_account(accounts)["id"]
        start = next(i for i, acc in enumerate(accounts) if acc["id"] == active_id) + 1
        ranked: list[_RankedAccount] = []
        abundant = 0
        for acc in accounts[start:] + accounts[:start]:
            aid = acc["id"]
            active = aid == active_id
            rt = self._state["runtime"].get(aid) or {}
            view = _effective_quota_view(rt, now)
            primary = view["effective_primary_remaining"]
            weekly = view["effective_secondary_remaining"]
            h_reset = rt.get("resets_at")
            w_reset = rt.get("secondary_resets_at")
            h_key = h_reset if type(h_reset) in (int, float) and h_reset > now else math.inf
            w_key = w_reset if type(w_reset) in (int, float) and w_reset > now else math.inf
            projected = None
            if view["secondary_estimated_reset"]:
                k = int((now - w_reset) // WEEKLY_CYCLE_SEC)
                projected = w_reset + (k + 1) * WEEKLY_CYCLE_SEC
                w_key = projected

            weekly_only_pause = rt.get("reason") == "weekly_quota_exhausted"
            pause_cleared_by_reset = (
                view["secondary_estimated_reset"] if weekly_only_pause else view["primary_estimated_reset"]
            )
            paused = bool(rt.get("paused") and (not pause_cleared_by_reset or view["weekly_exhausted"]))
            healthy_5h = not paused and primary is not None and math.isfinite(primary) and primary > min_remaining_percent
            has_auth = _has_auth_file(acc["codex_home"])
            available = acc["enabled"] and has_auth and not (exclude_ids and aid in exclude_ids)
            known_weekly = weekly is not None and math.isfinite(weekly)
            tier = None
            if (
                available and (active or acc["auto_switch_enabled"]) and healthy_5h
                and projected is None and known_weekly and weekly > 0
            ):
                tier = "normal" if weekly >= TAIL_WEEKLY_THRESHOLD_PCT else "tail"

            scores = ()
            if active:
                group = "active"
            elif not available:
                group = "unavailable"
            elif not acc["auto_switch_enabled"]:
                group = "manual_only"
                scores = ((_read_auth_identity(acc["codex_home"])["email"] or aid).lower(), aid)
            elif projected is None and not known_weekly:
                group = "unavailable"
            elif projected is None and weekly <= 0:
                group = "weekly_exhausted"
                scores = (w_key,)
            elif not healthy_5h:
                group = "five_hour_limited"
                scores = (h_key, w_key, -primary if primary is not None else 0)
            elif projected is not None:
                group = "assumed_reset"
                scores = (projected, w_reset, h_key, -primary)
                abundant += 1
            else:
                group = "tail_fallback" if tier == "tail" else "ready"
                scores = (w_key, h_key, -weekly, -primary)
                if weekly >= ABUNDANT_WEEKLY_PCT:
                    abundant += 1
            item = {
                **acc, **view, "is_active": active, "has_auth": has_auth, "paused": paused,
                "resets_at": h_reset, "secondary_resets_at": w_reset,
                "projected_weekly_resets_at": projected, "switch_group": group,
            }
            ranked.append((scores, tier, item))

        if abundant >= ABUNDANT_SURPLUS_MIN_COUNT:
            for _, _, item in ranked:
                if item["switch_group"] == "ready" and item["effective_secondary_remaining"] < LOW_WEEKLY_WARNING_PCT:
                    item["switch_group"] = "low_weekly_warning"
        # Stable ties follow pool order after the active account, never manual priority.
        ranked.sort(key=lambda row: (_SWITCH_GROUP_ORDER[row[2]["switch_group"]], row[0]))
        for rank, (_, _, item) in enumerate(ranked):
            item["switch_rank"] = rank
        return ranked

    def pick_calibration_candidate(
        self, configured: list[dict[str, Any]] | None, *,
        exclude_ids: set[str] | None = None, now_ts: float | None = None,
        min_remaining_percent: float = 5.0,
    ) -> dict[str, Any] | None:
        now = time.time() if now_ts is None else now_ts
        accounts = self.normalize_accounts(configured)
        with self._lock:
            ranked = self._classify_accounts_locked(accounts, now, min_remaining_percent, exclude_ids)
        return next((item for _, _, item in ranked if item["switch_group"] == "assumed_reset"), None)

    def pick_relay_warmup_candidate(
        self, configured: list[dict[str, Any]] | None, *, now_ts: float | None = None,
        min_remaining_percent: float = 5.0,
    ) -> dict[str, Any] | None:
        now = time.time() if now_ts is None else now_ts
        accounts = self.normalize_accounts(configured)
        with self._lock:
            ranked = self._classify_accounts_locked(accounts, now, min_remaining_percent)
        for _, _, item in ranked:
            if item["is_active"] or not (item["enabled"] and item["auto_switch_enabled"] and item["has_auth"]):
                continue
            group = item["switch_group"]
            if group in {"ready", "assumed_reset", "low_weekly_warning", "tail_fallback"} or (
                group == "unavailable" and not item["paused"]
                and item["effective_secondary_remaining"] is None
                and item["projected_weekly_resets_at"] is None
            ):
                return item.copy()
        return None

    def calibration_candidate_ids(
        self, configured: list[dict[str, Any]] | None, *,
        exclude_ids: set[str] | None = None, now_ts: float | None = None,
        min_remaining_percent: float = 5.0,
    ) -> set[str]:
        now = time.time() if now_ts is None else now_ts
        accounts = self.normalize_accounts(configured)
        with self._lock:
            ranked = self._classify_accounts_locked(accounts, now, min_remaining_percent, exclude_ids)
        return {item["id"] for _, _, item in ranked if item["switch_group"] == "assumed_reset"}

    def _switch_candidates(
        self, configured: list[dict[str, Any]] | None, exclude_ids: set[str] | None,
        now_ts: float | None, min_remaining_percent: float,
    ) -> tuple[dict | None, dict | None, dict | None]:
        now = time.time() if now_ts is None else now_ts
        accounts = self.normalize_accounts(configured)
        with self._lock:
            ranked = self._classify_accounts_locked(accounts, now, min_remaining_percent, exclude_ids)
        return self._candidates_from_ranked(ranked, now)

    @staticmethod
    def _candidates_from_ranked(
        ranked: list[_RankedAccount], now: float,
    ) -> tuple[dict | None, dict | None, dict | None]:
        def future(timestamp):
            return int(timestamp) if type(timestamp) in (int, float) and timestamp > now else None

        def best(tier):
            candidates = [(scores, item) for scores, verified, item in ranked if verified == tier and not item["is_active"]]
            if not candidates:
                return None
            scores, account = candidates[0]
            group = account["switch_group"]
            reason = "only_candidate"
            if len(candidates) > 1 and candidates[1][1]["switch_group"] == group:
                criteria = (
                    "earliest_weekly_reset", "earliest_five_hour_reset", "highest_weekly_balance",
                    "highest_five_hour_balance",
                )
                if group == "assumed_reset":
                    criteria = ("earliest_weekly_reset", "earliest_weekly_reset", "earliest_five_hour_reset", "highest_five_hour_balance")
                runner_up = candidates[1][0]
                reason = next((name for name, a, b in zip(criteria, scores, runner_up) if a != b), "pool_order")
            return {
                **account,
                "email": _read_auth_identity(account["codex_home"])["email"],
                "weekly_resets_at": future(account["secondary_resets_at"]),
                "five_hour_resets_at": future(account["resets_at"]),
                "tier": tier,
                "weekly_remaining_percent": account["effective_secondary_remaining"],
                "selection_reason": reason,
            }

        upcoming = None
        for _, _, item in ranked:
            if item["switch_group"] == "weekly_exhausted" and future(item["secondary_resets_at"]) is not None:
                upcoming = {
                    "id": item["id"], "label": item["label"],
                    "email": _read_auth_identity(item["codex_home"])["email"],
                    "weekly_resets_at": int(item["secondary_resets_at"]),
                }
                break
        return best("normal"), best("tail"), upcoming

    def proactive_switch_ready(
        self,
        active_id: str,
        active_quota_snapshot: dict[str, Any] | None,
        candidate: dict[str, Any] | None,
        *,
        min_remaining_percent: float,
        now_ts: float,
        proactive_earliest_reset: bool = True,
    ) -> bool:
        if not active_quota_snapshot or active_quota_snapshot.get("account_id") != active_id or not candidate:
            return False
        # 5H buffer == 0 means "drain active account to 0% before switching" — never preempt early.
        if proactive_earliest_reset is not True or min_remaining_percent <= 0:
            return False
        if candidate.get("switch_group") != "ready" or candidate.get("primary_estimated_reset"):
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
            and now_ts < candidate_reset
            and active_reset - candidate_reset >= PROACTIVE_MIN_EARLIER_SEC
            and candidate.get("tier", "normal") == "normal"
            and type(candidate_weekly) in (int, float) and candidate_weekly >= TAIL_WEEKLY_THRESHOLD_PCT
        )

    def pick_warmed_window_candidate(
        self,
        configured: list[dict[str, Any]] | None,
        *,
        now_ts: float | None = None,
        min_remaining_percent: float = 0.0,
        recent_ok_provider: Callable[[str, int], int | None] | None = None,
        preferred_account_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Pick a healthy standby with a ticking 5h window when the active account is dormant.

        Guards:
        - Active account must be enabled, auto-switchable, unpaused, and have positive evidence
          of a dormant (reset/unstarted) 5h window.
        - Active account must NOT have urgent expiring weekly quota (<24h to reset and >10% left).
        - Standby must be `ready` (normal tier, >=15% weekly), unpaused, >=20% 5h remaining,
          and have at least 20 minutes left in its ticking 5h window.
        """
        now = time.time() if now_ts is None else float(now_ts)
        now_int = int(now)
        if self.manual_pin_until(now_ts=now) is not None or not self.can_auto_rotate(now_ts=now):
            return None
        self.clear_expired_pauses(now)
        accounts = self.normalize_accounts(configured)
        if len(accounts) < 2:
            return None
        with self._lock:
            active_preview = self.get_active_account(accounts, persist=False)
            active_preview_id = active_preview["id"]
            if not active_preview.get("enabled", True) or not active_preview.get("auto_switch_enabled", True):
                return None
            has_other_auto = any(
                acc["id"] != active_preview_id and acc.get("enabled", True) and acc.get("auto_switch_enabled", True)
                for acc in accounts
            )
            if not has_other_auto:
                return None
        recent_ok_map: dict[str, int | None] = {}
        if recent_ok_provider is not None:
            for acc in accounts:
                recent_ok_map[acc["id"]] = recent_ok_provider(acc["id"], now_int)
        with self._lock:
            active = self.get_active_account(accounts, persist=False)
            active_id = active["id"]
            if not active.get("enabled", True) or not active.get("auto_switch_enabled", True):
                return None
            active_rt = dict(self._state["runtime"].get(active_id) or {})
            active_recent_ok = recent_ok_map.get(active_id)
            if not is_account_5h_dormant(active_rt, now_ts=now, recent_ok_ran_at=active_recent_ok):
                return None
            active_view = _effective_quota_view(active_rt, now)
            active_sec_reset = active_rt.get("secondary_resets_at")
            active_sec_rem = active_view["effective_secondary_remaining"]
            if (
                not active_view["secondary_estimated_reset"]
                and isinstance(active_sec_reset, (int, float))
                and 0 < (float(active_sec_reset) - now) < WARMED_SWITCH_ACTIVE_URGENT_WEEKLY_SEC
                and isinstance(active_sec_rem, (int, float))
                and float(active_sec_rem) > WARMED_SWITCH_ACTIVE_URGENT_WEEKLY_PCT
            ):
                return None

            eff_floor = max(float(min_remaining_percent), WARMED_SWITCH_MIN_PRIMARY_PCT)
            ranked = self._classify_accounts_locked(accounts, now, min_remaining_percent)
            best_row: tuple[tuple[float, float, float], dict[str, Any], int] | None = None
            for _, verified_tier, item in ranked:
                if item["is_active"] or verified_tier != "normal":
                    continue
                if item["switch_group"] != "ready" or item["primary_estimated_reset"] or item["paused"]:
                    continue
                cid = item["id"]
                if preferred_account_id is not None and cid != preferred_account_id:
                    continue
                cand_rt = self._state["runtime"].get(cid) or {}
                cand_recent_ok = recent_ok_map.get(cid)
                ticking_reset = detect_active_5h_window(cand_rt, now_ts=now, recent_ok_ran_at=cand_recent_ok)
                if ticking_reset is None or (ticking_reset - now) < WARMED_SWITCH_MIN_REMAINING_SEC:
                    continue
                eff_p = item["effective_primary_remaining"]
                eff_s = item["effective_secondary_remaining"]
                if not isinstance(eff_p, (int, float)) or float(eff_p) < eff_floor:
                    continue
                if not isinstance(eff_s, (int, float)) or float(eff_s) < WARMED_SWITCH_MIN_WEEKLY_PCT:
                    continue
                w_reset = item["secondary_resets_at"]
                w_sort = float(w_reset) if isinstance(w_reset, (int, float)) and float(w_reset) > now else math.inf
                sort_key = (float(ticking_reset), w_sort, -float(eff_p))
                if best_row is None or sort_key < best_row[0]:
                    best_row = (sort_key, item, int(ticking_reset))

            if best_row is None:
                return None
            _, chosen, chosen_5h_reset = best_row
            w_reset = chosen["secondary_resets_at"]
            return {
                **chosen,
                "email": _read_auth_identity(chosen["codex_home"])["email"],
                "weekly_resets_at": int(w_reset) if isinstance(w_reset, (int, float)) and float(w_reset) > now else None,
                "five_hour_resets_at": chosen_5h_reset,
                "tier": "normal",
                "weekly_remaining_percent": chosen["effective_secondary_remaining"],
                "selection_reason": "warmed_5h_window",
            }

    def auto_eligible_accounts(
        self,
        configured: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]]:
        """Return enabled accounts eligible for automatic failover or recovery."""
        accounts = self.normalize_accounts(configured)
        active_id = self.get_active_account(accounts, persist=False)["id"]
        return [acc for acc in accounts if is_account_auto_eligible(acc, active_id)]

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
                if not is_account_auto_eligible(acc, active_id):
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

    def earliest_recoverable_reset(
        self,
        configured: list[dict[str, Any]] | None,
        *,
        active_account_id: str | None = None,
        min_remaining_percent: float = 5.0,
        now_ts: float | None = None,
        exclude_ids: set[str] | None = None,
    ) -> dict[str, Any] | None:
        """Return the earliest trusted future recovery across active + auto-switch standbys."""
        now = time.time() if now_ts is None else now_ts
        accounts = self.normalize_accounts(configured)
        active_id = active_account_id or self.get_active_account(accounts, persist=False)["id"]
        best: dict[str, Any] | None = None
        with self._lock:
            for acc in accounts:
                aid = acc["id"]
                if not acc["enabled"] or (exclude_ids and aid in exclude_ids):
                    continue
                is_standby = aid != active_id
                if is_standby and (not acc["auto_switch_enabled"] or not _has_auth_file(acc["codex_home"])):
                    continue
                rt = self._state["runtime"].get(aid) or {}
                view = _effective_quota_view(rt, now)
                eff_p = view["effective_primary_remaining"]
                constrained = bool(
                    rt.get("paused")
                    or view["weekly_exhausted"]
                    or (eff_p is not None and math.isfinite(eff_p) and eff_p <= min_remaining_percent)
                )
                if not constrained:
                    continue
                primary_trusted = rt.get("primary_reset_trusted", True)
                resets_at = rt.get("resets_at")
                primary_ts = (
                    int(resets_at)
                    if primary_trusted and isinstance(resets_at, (int, float)) and float(resets_at) > now
                    else None
                )
                sec_rem = view["effective_secondary_remaining"]
                sec_resets = rt.get("secondary_resets_at")
                if sec_rem is not None and sec_rem <= 0 and not view["secondary_estimated_reset"]:
                    if isinstance(sec_resets, (int, float)) and float(sec_resets) > now:
                        effective_ts = max(primary_ts or 0, int(sec_resets))
                        is_weekly = True
                    else:
                        continue
                else:
                    if is_standby and sec_rem is None and not view["secondary_estimated_reset"]:
                        # Without observed weekly balance, standby cannot auto-rotate on 5h reset alone.
                        continue
                    effective_ts = primary_ts
                    is_weekly = False
                if effective_ts is None or effective_ts <= now:
                    continue
                if best is None or effective_ts < best["resets_at"] or (
                    effective_ts == best["resets_at"] and not is_standby and best["is_standby"]
                ):
                    email = _read_auth_identity(acc["codex_home"]).get("email")
                    display_label = email if aid == DEFAULT_ACCOUNT_ID and email else acc["label"]
                    best = {
                        "account_id": aid,
                        "label": display_label,
                        "resets_at": effective_ts,
                        "resets_at_iso": datetime.fromtimestamp(effective_ts, tz=timezone.utc).isoformat(),
                        "is_weekly": is_weekly,
                        "is_standby": is_standby,
                    }
        return best

    def build_status(
        self,
        configured: list[dict[str, Any]] | None,
        *,
        rotation_enabled: bool,
        in_flight_turns: int = 0,
        now_ts: float | None = None,
        proactive_earliest_reset: bool = False,
        min_remaining_percent: float = 5.0,
        effective_min_remaining_percent: float | None = None,
        active_quota_snapshot: dict[str, Any] | None = None,
        active_jobs: bool = False,
    ) -> dict[str, Any]:
        now = time.time() if now_ts is None else now_ts
        self.clear_expired_pauses(now)
        accounts = self.normalize_accounts(configured)
        eff_min = min_remaining_percent if effective_min_remaining_percent is None else effective_min_remaining_percent
        with self._lock:
            ranked = self._classify_accounts_locked(accounts, now, eff_min)
            routing_revision = self._state["routing_revision"]
            history = [dict(event) for event in self._state["reset_credit_history"]]
            healthy_count = sum(tier == "normal" for _, tier, _ in ranked)
            items = [item for _, _, item in ranked]
            from codex_mcp.account_routing import compute_profile_fingerprint
            for item in items:
                rt = self._state["runtime"].get(item["id"]) or {}
                ident = _read_auth_identity(item["codex_home"])
                resets_at = item["resets_at"]
                checked_at = rt.get("credits_checked_at")
                if not item["enabled"] or not item["has_auth"]:
                    credits_status = "unavailable"
                elif rt.get("reset_credits_available") is None:
                    credits_status = "unknown"
                elif checked_at is not None and now - checked_at <= _CREDITS_FRESH_SEC:
                    credits_status = "fresh"
                else:
                    credits_status = "cached"
                item.update({
                    "name": ident["name"],
                    "email": ident["email"],
                    "account_fingerprint": compute_profile_fingerprint(item),
                    "plan_type": rt.get("plan_type") or ident["plan_type"],
                    "primary_remaining_percent": rt.get("primary_remaining_percent"),
                    "primary_used_percent": rt.get("primary_used_percent"),
                    "secondary_remaining_percent": rt.get("secondary_remaining_percent"),
                    "secondary_used_percent": rt.get("secondary_used_percent"),
                    "secondary_resets_at_iso": rt.get("secondary_resets_at_iso"),
                    "reset_credits_available": rt.get("reset_credits_available"),
                    "reset_credits": [dict(card) for card in rt.get("reset_credits", [])],
                    "reset_eligible_hint": rt.get("reset_eligible_hint"),
                    "credits_checked_at": checked_at,
                    "credits_status": credits_status,
                    "resets_at_iso": rt.get("resets_at_iso"),
                    "seconds_until_reset": max(0, int(resets_at - now)) if item["paused"] and isinstance(resets_at, (int, float)) else None,
                    "reason": rt.get("reason") if item["paused"] else None,
                    "last_checked_at": rt.get("last_checked_at"),
                })
        earliest_ts, earliest_acc = self.earliest_reset_timestamp(accounts, now_ts=now)
        candidate, fallback, upcoming = self._candidates_from_ranked(ranked, now)

        def project_candidate(item):
            if item is None:
                return None
            return {
                "account_id": item["id"],
                **{key: item[key] for key in (
                    "label", "email", "weekly_resets_at", "five_hour_resets_at", "selection_reason",
                    "tier", "switch_group", "weekly_remaining_percent",
                )},
            }

        active = items[0]
        active_display = (
            active["email"]
            if active["id"] == DEFAULT_ACCOUNT_ID and active.get("email")
            else active["label"]
        )
        cooldown_until = self.auto_rotate_cooldown_until(now_ts=now)
        if not rotation_enabled:
            auto_status, reason = "disabled", None
        elif cooldown_until is not None:
            auto_status, reason = "cooldown", "cooldown_active"
        elif candidate is None:
            auto_status, reason = "blocked_no_candidates", "only_tail_fallback" if fallback else "no_eligible_candidates"
        elif (in_flight_turns or active_jobs) and self.proactive_switch_ready(
            active["id"], active_quota_snapshot, candidate, min_remaining_percent=eff_min, now_ts=now,
            proactive_earliest_reset=proactive_earliest_reset,
        ):
            auto_status, reason = "waiting_idle", "idle_required"
        else:
            auto_status, reason = "watching", None
        with self._lock:
            last_event = self._state["last_auto_switch_event"]
        return {
            "rotation_enabled": bool(rotation_enabled),
            "routing_revision": routing_revision,
            "reset_credit_history": history,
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
                "proactive_earliest_reset": bool(rotation_enabled and proactive_earliest_reset and eff_min > 0),
                "low_quota_threshold_percent": min_remaining_percent,
                "effective_low_quota_threshold_percent": eff_min,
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
