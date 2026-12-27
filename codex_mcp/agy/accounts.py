"""Independent AGY accounts store with one-time legacy migration, switching, verification, and rollback."""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any, Callable

from .auto_switch import (
    GEMINI_POOL,
    RESET_CALIBRATION_GRACE_MS,
    WEEKLY_CYCLE_MS,
    project_weekly_window,
)
from .cloudcode import CloudCodeError, fetch_account_quota_via_cloudcode, refresh_oauth_access_token
from .credentials import (
    SystemCredentialStore,
    atomic_write_json,
    decode_jwt_email,
    extract_credential_from_snapshot,
    generate_unified_writer_id,
    infer_oauth_slot,
    inspect_cred_email,
    normalize_auth_method,
    normalize_email,
    normalize_unified_writer_id,
    parse_unified_oauth_token_topic_base64,
    parse_unified_user_status_topic_base64,
    read_state_db_items,
)
from .host_api import LocalHostClient, connect_local_host, fetch_host_quota_snapshot, fetch_host_user_status
from .launcher import capture_supervised_language_servers, read_reload_status, resolve_desktop_host_pid

BACKUP_DIRECT_REFRESH_COOLDOWN_MS = 10 * 60 * 1000  # 10 min rate-limit protection when direct query is enabled
CLOUDCODE_FORBIDDEN_BACKOFF_MS = 30 * 60 * 1000  # 30 min backoff on direct CloudCode 401/403 (never marks authInvalid)
SWITCH_VERIFY_TIMEOUT_MS = 120_000
WRONG_ACCOUNT_GRACE_MS = 25_000
SEAMLESS_RELOAD_COOLDOWN_MS = 60_000


def build_account_scope_key(email: str) -> str:
    clean = normalize_email(email)
    if not clean:
        return "anonymous"
    return hashlib.sha256(clean.encode("utf-8")).hexdigest()[:16]


def default_data_dir(*, platform: str | None = None, home_dir: Path | str | None = None) -> Path:
    configured = os.environ.get("AGY_REMOTE_SWITCHER_DATA", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    plat = platform or sys.platform
    home = Path(home_dir) if home_dir is not None else Path.home()
    if plat == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
        return base / "AGY Remote Switcher"
    if plat == "darwin":
        return home / "Library" / "Application Support" / "AGY Remote Switcher"
    xdg_data = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg_data) if xdg_data else (home / ".local" / "share")
    return base / "agy-remote-switcher"


def default_legacy_viewer_accounts_path(*, platform: str | None = None, home_dir: Path | str | None = None) -> Path:
    plat = platform or sys.platform
    home = Path(home_dir) if home_dir is not None else Path.home()
    if plat == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
        return base / "AntigravityContextMeter" / "accounts_v1.json"
    if plat == "darwin":
        return home / "Library" / "Application Support" / "AntigravityContextMeter" / "accounts_v1.json"
    xdg_state = os.environ.get("XDG_STATE_HOME", "").strip()
    base = Path(xdg_state) if xdg_state else (home / ".local" / "state")
    return base / "AntigravityContextMeter" / "accounts_v1.json"


REMOTE_CLIENT_MODES = ("desktop_only", "web", "mobile_app")
DEFAULT_REMOTE_CLIENT_MODE = "mobile_app"


def normalize_remote_client_mode(raw: Any) -> str:
    val = str(raw or "").strip().lower()
    return val if val in REMOTE_CLIENT_MODES else DEFAULT_REMOTE_CLIENT_MODE


def is_remote_supported_tier(tier_id: Any, tier_name: Any) -> bool:
    combined = f"{tier_id or ''} {tier_name or ''}".strip().lower()
    return "enterprise" not in combined


def _empty_store() -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "migratedFromLegacyViewer": False,
        "activeAccountEmail": None,
        "accounts": {},
        "settings": {
            "directBackupQueryEnabled": False,  # Safe zero-direct-API default
            "seamlessReloadEnabled": True,
            "remoteClientMode": DEFAULT_REMOTE_CLIENT_MODE,
            "mobileRemoteGuardEnabled": False,
            "remotePreferFullRestart": False,
        },
        "switchStatus": {
            "lastResult": None,
            "lastError": None,
        },
    }


def _sanitize_imported_account(email: str, raw: dict[str, Any]) -> dict[str, Any]:
    raw_cred = raw.get("credential") if isinstance(raw.get("credential"), dict) else {}
    slot = infer_oauth_slot(
        oauth_slot=raw.get("oauthSlot"),
        oauth_client_key=raw.get("oauthClientKey"),
        oauth_client_id=raw.get("oauthClientId"),
    )
    writer_id = normalize_unified_writer_id(raw_cred.get("writerId") or raw_cred.get("writer_id"))
    auth_method = normalize_auth_method(raw_cred.get("authMethod") or raw_cred.get("auth_method"), "")
    credential: dict[str, Any] = {
        "accessToken": str(raw_cred.get("accessToken") or ""),
        "refreshToken": str(raw_cred.get("refreshToken") or ""),
        "expiresAt": raw_cred.get("expiresAt"),
        "idToken": str(raw_cred.get("idToken") or ""),
    }
    if writer_id:
        credential["writerId"] = writer_id
    if auth_method:
        credential["authMethod"] = auth_method
    scope_key = str(raw.get("accountScopeKey") or "").strip() or build_account_scope_key(email)
    is_suspended = bool(raw.get("suspended"))
    auth_invalid = bool(raw.get("authInvalid"))
    auth_error = raw.get("authError")
    if not is_suspended and auth_invalid and isinstance(auth_error, str) and auth_error.strip().lower().startswith("cloudcode_"):
        auth_invalid = False
        auth_error = None
    rec = {
        "email": email,
        "accountScopeKey": scope_key,
        "name": raw.get("name"),
        "tierId": raw.get("tierId"),
        "tierName": raw.get("tierName"),
        "projectId": raw.get("projectId"),
        "oauthSlot": slot,
        "oauthClientKey": raw.get("oauthClientKey") or ("antigravity_enterprise" if slot == "unified" else "antigravity_default"),
        "oauthClientId": raw.get("oauthClientId"),
        "credential": credential,
        "suspended": is_suspended,
        "suspendedReason": raw.get("suspendedReason"),
        "authInvalid": auth_invalid,
        "authError": auth_error,
        "quotaSnapshot": raw.get("quotaSnapshot") if isinstance(raw.get("quotaSnapshot"), dict) else None,
        "lastQuotaUpdatedAtMs": raw.get("lastQuotaUpdatedAtMs"),
        "lastDirectRefreshAtMs": raw.get("lastDirectRefreshAtMs"),
        "lastCalibratedResetAtMs": raw.get("lastCalibratedResetAtMs"),
        "backoffUntilMs": raw.get("backoffUntilMs"),
        "weeklyAnchors": raw.get("weeklyAnchors") if isinstance(raw.get("weeklyAnchors"), dict) else {},
        "mobileReady": bool(raw.get("mobileReady")),
        "autoSwitchEnabled": raw.get("autoSwitchEnabled") is not False,
        "addedAtMs": raw.get("addedAtMs") or int(time.time() * 1000),
        "lastUsedAtMs": raw.get("lastUsedAtMs"),
    }
    if not rec["weeklyAnchors"] and isinstance(rec["quotaSnapshot"], dict):
        obs_ms = int(rec["lastQuotaUpdatedAtMs"]) if isinstance(rec.get("lastQuotaUpdatedAtMs"), (int, float)) else int(rec["addedAtMs"])
        _update_observed_anchors(rec, rec["quotaSnapshot"], now_ms=obs_ms, source="legacy_migrated")
    return rec


def _parse_bucket_pct(bucket: dict[str, Any]) -> float | None:
    raw_pct = bucket.get("remainingPct")
    if isinstance(raw_pct, (int, float)) and not isinstance(raw_pct, bool) and math.isfinite(raw_pct):
        return min(100.0, max(0.0, float(raw_pct)))
    raw_frac = bucket.get("remainingFraction")
    if isinstance(raw_frac, (int, float)) and not isinstance(raw_frac, bool) and math.isfinite(raw_frac):
        return min(100.0, max(0.0, float(raw_frac) * 100.0))
    return None


def _parse_bucket_reset_ms(bucket: dict[str, Any]) -> float | None:
    raw_ms = bucket.get("resetAtMs")
    if isinstance(raw_ms, (int, float)) and not isinstance(raw_ms, bool) and math.isfinite(raw_ms):
        return float(raw_ms)
    raw_iso = bucket.get("resetTimeIso") or bucket.get("resetTime")
    if isinstance(raw_iso, str) and raw_iso.strip():
        try:
            dt = datetime.fromisoformat(raw_iso[:-1] + "+00:00" if raw_iso.endswith("Z") else raw_iso)
            return dt.timestamp() * 1000.0
        except ValueError:
            return None
    return None


def _matches_weekly_bucket(bucket: Any) -> bool:
    if not isinstance(bucket, dict):
        return False
    return bucket.get("windowKey") == "weekly" or bucket.get("windowShort") == "7d"


def _has_meaningful_weekly_bucket(bucket: Any) -> bool:
    return _matches_weekly_bucket(bucket) and (
        _parse_bucket_pct(bucket) is not None or _parse_bucket_reset_ms(bucket) is not None
    )


def _find_snapshot_weekly_bucket(snapshot: dict[str, Any] | None, pool_key: str) -> dict[str, Any] | None:
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("pools"), list):
        return None
    pool = next((p for p in snapshot["pools"] if isinstance(p, dict) and p.get("poolKey") == pool_key), None)
    if not isinstance(pool, dict):
        return None
    for cand in pool.get("buckets") or ():
        if _has_meaningful_weekly_bucket(cand):
            return cand
    if _has_meaningful_weekly_bucket(pool.get("primaryBucket")):
        return pool["primaryBucket"]
    if _has_meaningful_weekly_bucket(pool):
        return pool
    return None


def _has_valid_weekly_anchor(anchors: Any, pool_key: str) -> bool:
    if not isinstance(anchors, dict):
        return False
    anchor = anchors.get(pool_key)
    if not isinstance(anchor, dict):
        return False
    pct = anchor.get("observedRemainingPct")
    reset = anchor.get("observedResetAtMs")
    has_pct = isinstance(pct, (int, float)) and not isinstance(pct, bool) and math.isfinite(pct)
    has_reset = isinstance(reset, (int, float)) and not isinstance(reset, bool) and math.isfinite(reset)
    return has_pct or has_reset


def _bucket_from_anchor(anchor: dict[str, Any]) -> dict[str, Any]:
    bucket: dict[str, Any] = {"windowKey": "weekly", "windowShort": "7d"}
    pct = anchor.get("observedRemainingPct")
    if isinstance(pct, (int, float)) and not isinstance(pct, bool) and math.isfinite(pct):
        bucket["remainingPct"] = min(100.0, max(0.0, float(pct)))
    reset = anchor.get("observedResetAtMs")
    if isinstance(reset, (int, float)) and not isinstance(reset, bool) and math.isfinite(reset):
        bucket["resetAtMs"] = int(round(float(reset)))
    dur = anchor.get("windowDurationMs")
    if isinstance(dur, (int, float)) and not isinstance(dur, bool) and math.isfinite(dur):
        bucket["windowDurationMs"] = int(round(float(dur)))
    return bucket


def _ensure_missing_anchors_from_snapshot(
    rec: dict[str, Any],
    snapshot: dict[str, Any] | None,
    *,
    now_ms: int,
    source: str,
) -> None:
    """Populate Container A weeklyAnchors for any pool present in snapshot that lacks a valid anchor."""
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("pools"), list):
        return
    missing_pools = [
        pool
        for pool in snapshot["pools"]
        if isinstance(pool, dict)
        and pool.get("poolKey")
        and not _has_valid_weekly_anchor(rec.get("weeklyAnchors"), str(pool["poolKey"]))
    ]
    if missing_pools:
        _update_observed_anchors(rec, {"pools": missing_pools}, now_ms=now_ms, source=source)


def _merge_quota_snapshot_preserving_weekly(
    prev_snapshot: dict[str, Any] | None,
    new_snapshot: dict[str, Any] | None,
    anchors: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    if not isinstance(new_snapshot, dict):
        return new_snapshot
    merged = dict(new_snapshot)
    raw_pools = new_snapshot.get("pools")
    if not isinstance(raw_pools, list):
        return merged
    out_pools: list[Any] = []
    seen_pool_keys: set[str] = set()
    for pool in raw_pools:
        if not isinstance(pool, dict) or not pool.get("poolKey"):
            out_pools.append(pool)
            continue
        pool_key = str(pool["poolKey"])
        seen_pool_keys.add(pool_key)
        pool_copy = dict(pool)
        existing_weekly = _find_snapshot_weekly_bucket({"pools": [pool_copy]}, pool_key)
        if existing_weekly is None:
            fallback_weekly = _find_snapshot_weekly_bucket(prev_snapshot, pool_key)
            if fallback_weekly is None and _has_valid_weekly_anchor(anchors, pool_key):
                fallback_weekly = _bucket_from_anchor(anchors[pool_key])  # type: ignore[index]
            if fallback_weekly is not None:
                raw_buckets = pool_copy.get("buckets")
                buckets = [dict(b) if isinstance(b, dict) else b for b in (raw_buckets if isinstance(raw_buckets, list) else [])]
                buckets = [b for b in buckets if not (_matches_weekly_bucket(b) and not _has_meaningful_weekly_bucket(b))]
                buckets.append(dict(fallback_weekly))
                pool_copy["buckets"] = buckets
        out_pools.append(pool_copy)

    # Preserve weekly-only buckets for prior pools omitted entirely from a partial new snapshot.
    if isinstance(prev_snapshot, dict) and isinstance(prev_snapshot.get("pools"), list):
        for prev_pool in prev_snapshot["pools"]:
            if not isinstance(prev_pool, dict) or not prev_pool.get("poolKey"):
                continue
            p_key = str(prev_pool["poolKey"])
            if p_key in seen_pool_keys:
                continue
            prev_weekly = _find_snapshot_weekly_bucket({"pools": [prev_pool]}, p_key)
            if prev_weekly is not None:
                seen_pool_keys.add(p_key)
                carried: dict[str, Any] = {"poolKey": p_key, "buckets": [dict(prev_weekly)]}
                if prev_pool.get("title"):
                    carried["title"] = prev_pool["title"]
                out_pools.append(carried)
    if isinstance(anchors, dict):
        for p_key, anchor in anchors.items():
            if p_key in seen_pool_keys or not _has_valid_weekly_anchor(anchors, p_key):
                continue
            seen_pool_keys.add(p_key)
            out_pools.append({"poolKey": p_key, "buckets": [_bucket_from_anchor(anchor)]})

    merged["pools"] = out_pools
    return merged


def extract_weekly_bucket(rec: dict[str, Any], pool_key: str = GEMINI_POOL) -> dict[str, Any] | None:
    """Resolve canonical weekly bucket from quotaSnapshot (buckets/primaryBucket/pool) with Container A anchor fallback."""
    snap = rec.get("quotaSnapshot")
    bucket: dict[str, Any] | None = None
    if isinstance(snap, dict) and isinstance(snap.get("pools"), list):
        pool = next((p for p in snap["pools"] if isinstance(p, dict) and p.get("poolKey") == pool_key), None)
        if isinstance(pool, dict):
            for cand in pool.get("buckets") or ():
                if _matches_weekly_bucket(cand):
                    bucket = cand
                    break
            if bucket is None and _matches_weekly_bucket(pool.get("primaryBucket")):
                bucket = pool["primaryBucket"]
            if bucket is None and _matches_weekly_bucket(pool):
                bucket = pool

    anchors = rec.get("weeklyAnchors")
    anchor = anchors.get(pool_key) if isinstance(anchors, dict) and isinstance(anchors.get(pool_key), dict) else None

    if bucket is None and anchor is None:
        return None

    out: dict[str, Any] = dict(bucket) if isinstance(bucket, dict) else {"windowKey": "weekly", "windowShort": "7d"}
    pct = _parse_bucket_pct(out)
    if pct is None and anchor is not None:
        a_pct = anchor.get("observedRemainingPct")
        if isinstance(a_pct, (int, float)) and not isinstance(a_pct, bool) and math.isfinite(a_pct):
            pct = min(100.0, max(0.0, float(a_pct)))
    out["remainingPct"] = pct

    reset_ms = _parse_bucket_reset_ms(out)
    if reset_ms is None and anchor is not None:
        a_reset = anchor.get("observedResetAtMs")
        if isinstance(a_reset, (int, float)) and not isinstance(a_reset, bool) and math.isfinite(a_reset):
            reset_ms = float(a_reset)
    out["resetAtMs"] = reset_ms

    if out.get("windowDurationMs") is None and anchor is not None and anchor.get("windowDurationMs") is not None:
        out["windowDurationMs"] = anchor["windowDurationMs"]
    return out


def _update_observed_anchors(rec: dict[str, Any], snapshot: dict[str, Any] | None, *, now_ms: int, source: str) -> None:
    """Container A: persist observed weekly anchors from real host_live / cloudcode observations only."""
    if not isinstance(snapshot, dict):
        return
    anchors = rec.get("weeklyAnchors")
    if not isinstance(anchors, dict):
        anchors = {}
        rec["weeklyAnchors"] = anchors
    for pool in snapshot.get("pools") or ():
        if not isinstance(pool, dict) or not pool.get("poolKey"):
            continue
        pool_key = str(pool["poolKey"])
        weekly: dict[str, Any] | None = None
        for cand in pool.get("buckets") or ():
            if _matches_weekly_bucket(cand):
                weekly = cand
                break
        if weekly is None and _matches_weekly_bucket(pool.get("primaryBucket")):
            weekly = pool["primaryBucket"]
        if weekly is None and _matches_weekly_bucket(pool):
            weekly = pool
        if not isinstance(weekly, dict):
            continue
        reset_at = _parse_bucket_reset_ms(weekly)
        rem_pct = _parse_bucket_pct(weekly)
        if reset_at is None and rem_pct is None:
            continue
        dur_ms = weekly.get("windowDurationMs")
        if dur_ms is None and (weekly.get("windowKey") == "weekly" or weekly.get("windowShort") == "7d"):
            dur_ms = WEEKLY_CYCLE_MS
        prev_anchor = anchors.get(pool_key) if isinstance(anchors.get(pool_key), dict) else {}
        eff_reset = int(round(reset_at)) if reset_at is not None else prev_anchor.get("observedResetAtMs")
        eff_pct = float(rem_pct) if rem_pct is not None else prev_anchor.get("observedRemainingPct")
        eff_dur = (
            int(dur_ms)
            if isinstance(dur_ms, (int, float))
            else prev_anchor.get("windowDurationMs")
        )
        anchors[pool_key] = {
            "observedResetAtMs": eff_reset,
            "observedRemainingPct": eff_pct,
            "observedAtMs": int(now_ms),
            "windowDurationMs": eff_dur,
            "source": source,
        }


def evaluate_direct_refresh_policy(
    rec: dict[str, Any],
    *,
    is_active: bool,
    allow_direct: bool,
    now_ms: float,
    backoff_until_ms: float = 0.0,
) -> dict[str, Any]:
    """Canonical backend admission gate for AGY quota refreshes (enforced BEFORE OAuth/CloudCode)."""
    if is_active:
        return {"eligible": True, "reason": "active_host", "nextEligibleAtMs": None}
    if not allow_direct:
        return {"eligible": False, "reason": "direct_query_disabled", "nextEligibleAtMs": None}
    if rec.get("suspended"):
        return {"eligible": False, "reason": "account_unavailable", "refreshReason": "account_suspended", "nextEligibleAtMs": None}
    if rec.get("authInvalid"):
        return {"eligible": False, "reason": "account_unavailable", "refreshReason": "auth_invalid", "nextEligibleAtMs": None}
    cred = rec.get("credential") if isinstance(rec.get("credential"), dict) else {}
    has_refresh = bool(rec.get("hasRefreshToken") is True or str(cred.get("refreshToken") or "").strip())
    if not has_refresh:
        return {"eligible": False, "reason": "account_unavailable", "refreshReason": "missing_target_refresh_token", "nextEligibleAtMs": None}

    rec_backoff = rec.get("backoffUntilMs")
    eff_backoff = max(
        float(backoff_until_ms or 0.0),
        float(rec_backoff) if isinstance(rec_backoff, (int, float)) else 0.0,
    )
    if eff_backoff > now_ms:
        return {"eligible": False, "reason": "rate_limited_429", "nextEligibleAtMs": int(round(eff_backoff))}

    last_direct = rec.get("lastDirectRefreshAtMs")
    if isinstance(last_direct, (int, float)) and (now_ms - float(last_direct)) < BACKUP_DIRECT_REFRESH_COOLDOWN_MS:
        return {
            "eligible": False,
            "reason": "cooldown",
            "nextEligibleAtMs": int(round(float(last_direct) + BACKUP_DIRECT_REFRESH_COOLDOWN_MS)),
        }

    weekly = extract_weekly_bucket(rec, GEMINI_POOL)
    if weekly is None:
        return {"eligible": True, "reason": "initial_unknown", "nextEligibleAtMs": None}

    w_pct_raw = weekly.get("remainingPct")
    w_pct = float(w_pct_raw) if isinstance(w_pct_raw, (int, float)) and not isinstance(w_pct_raw, bool) else None
    reset_at_raw = weekly.get("resetAtMs")
    reset_at = float(reset_at_raw) if isinstance(reset_at_raw, (int, float)) and not isinstance(reset_at_raw, bool) else None
    last_cal_raw = rec.get("lastCalibratedResetAtMs")
    last_cal = float(last_cal_raw) if isinstance(last_cal_raw, (int, float)) and not isinstance(last_cal_raw, bool) else None
    proj = project_weekly_window(weekly, now_ms, last_calibrated_reset_at_ms=last_cal)
    cycles = int(proj["cyclesAdvanced"])
    last_passed = proj["lastPassedResetAtMs"]
    next_reset = proj["projectedNextResetAtMs"]

    if cycles >= 1 and last_passed is not None:
        grace_end = int(last_passed + RESET_CALIBRATION_GRACE_MS)
        if now_ms < grace_end:
            reason = "weekly_exhausted_waiting_reset" if (w_pct is not None and w_pct <= 0) else "cycle_cache_valid"
            return {"eligible": False, "reason": reason, "nextEligibleAtMs": grace_end}
        if last_cal is not None and last_cal >= last_passed:
            next_eligible = int(next_reset + RESET_CALIBRATION_GRACE_MS) if next_reset is not None else None
            return {"eligible": False, "reason": "already_calibrated", "nextEligibleAtMs": next_eligible}
        return {
            "eligible": True,
            "reason": "weekly_reset_due",
            "nextEligibleAtMs": None,
            "lastPassedResetAtMs": int(last_passed),
        }

    if w_pct is not None and w_pct <= 0:
        if reset_at is not None and reset_at > now_ms:
            return {
                "eligible": False,
                "reason": "weekly_exhausted_waiting_reset",
                "nextEligibleAtMs": int(round(reset_at + RESET_CALIBRATION_GRACE_MS)),
            }
        return {"eligible": False, "reason": "weekly_exhausted_unknown_reset", "nextEligibleAtMs": None}

    if w_pct is None:
        return {"eligible": True, "reason": "initial_unknown", "nextEligibleAtMs": None}

    return {
        "eligible": False,
        "reason": "cycle_cache_valid",
        "nextEligibleAtMs": int(round(reset_at + RESET_CALIBRATION_GRACE_MS)) if (reset_at is not None and reset_at > now_ms) else None,
    }


class NativeAccountsManager:
    """Self-contained AGY multi-account store, switcher, verifier, and quota refresher."""

    def __init__(
        self,
        *,
        data_dir: Path | str | None = None,
        credential_store: SystemCredentialStore | None = None,
        connect_host_fn: Callable[[], LocalHostClient] | None = None,
        get_host_pid_fn: Callable[[], int | None] | None = None,
        cloudcode_refresh_token_fn: Callable[..., dict[str, Any]] | None = None,
        cloudcode_quota_fn: Callable[..., dict[str, Any]] | None = None,
        now_ms_fn: Callable[[], int] | None = None,
        legacy_accounts_path: Path | str | None = None,
        disable_legacy_migration: bool = False,
    ) -> None:
        self.data_dir = Path(data_dir) if data_dir is not None else default_data_dir()
        self.store_path = self.data_dir / "agy-accounts-v1.json"
        self.lock_path = self.data_dir / "switch.lock"
        self.cred_store = credential_store or SystemCredentialStore()
        self._connect_host = connect_host_fn or connect_local_host
        self._get_host_pid = get_host_pid_fn or resolve_desktop_host_pid
        self._refresh_token_fn = cloudcode_refresh_token_fn or refresh_oauth_access_token
        self._cloudcode_quota_fn = cloudcode_quota_fn or fetch_account_quota_via_cloudcode
        self._now_ms = now_ms_fn or (lambda: int(time.time() * 1000))
        self._legacy_path = Path(legacy_accounts_path) if legacy_accounts_path is not None else default_legacy_viewer_accounts_path()
        self._disable_legacy_migration = bool(disable_legacy_migration)

        self._lock = threading.RLock()
        self._in_flight_switch = False
        self._os_cred_cache: tuple[int, Any] = (0, None)
        self._backoff_until_ms: dict[str, int] = {}
        self._in_flight_refreshes: dict[str, dict[str, Any]] = {}

    def _invalidate_os_cache(self) -> None:
        self._os_cred_cache = (0, None)

    def _read_os_cred_cached(self, expected_email: str = "") -> Any:
        now = self._now_ms()
        if not expected_email and self._os_cred_cache[1] is not None and (now - self._os_cred_cache[0] < 30_000):
            return self._os_cred_cache[1]
        cred = self.cred_store.read_active_credential(expected_email=expected_email)
        if not expected_email:
            self._os_cred_cache = (now, cred)
        return cred

    def _load_store(self) -> dict[str, Any]:
        with self._lock:
            if self.store_path.is_file():
                try:
                    raw = json.loads(self.store_path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        base = _empty_store()
                        base.update(raw)
                        if not isinstance(base.get("accounts"), dict):
                            base["accounts"] = {}
                        if not isinstance(base.get("settings"), dict):
                            base["settings"] = {"directBackupQueryEnabled": False}
                        if not isinstance(base.get("switchStatus"), dict):
                            base["switchStatus"] = {"lastResult": None, "lastError": None}
                        dirty = self._repair_and_backfill_store_accounts(base)
                        if dirty:
                            self._save_store(base)
                        return base
                except (OSError, ValueError):
                    # Mark store as read-only fallback so no caller can overwrite the existing file with empty accounts!
                    fallback = _empty_store()
                    fallback["_readFailed"] = True
                    return fallback
                fallback = _empty_store()
                fallback["_readFailed"] = True
                return fallback

            store = _empty_store()
            if not self._disable_legacy_migration and self._legacy_path.is_file():
                self._migrate_from_legacy_readonly(store)
            self._save_store(store)
            return store

    def _repair_and_backfill_store_accounts(self, store: dict[str, Any]) -> bool:
        """Auto-heal CloudCode 401/403 false authInvalid flags and backfill missing Gemini weekly buckets from legacy viewer."""
        accounts = store.get("accounts")
        if not isinstance(accounts, dict):
            return False
        dirty = False
        need_weekly_backfill: list[str] = []
        for email, rec in accounts.items():
            if not isinstance(rec, dict):
                continue
            auth_err = rec.get("authError")
            if (
                not rec.get("suspended")
                and rec.get("authInvalid") is True
                and isinstance(auth_err, str)
                and auth_err.strip().lower().startswith("cloudcode_")
            ):
                rec["authInvalid"] = False
                rec["authError"] = None
                dirty = True
            if (
                _find_snapshot_weekly_bucket(rec.get("quotaSnapshot"), GEMINI_POOL) is None
                and not _has_valid_weekly_anchor(rec.get("weeklyAnchors"), GEMINI_POOL)
            ):
                need_weekly_backfill.append(email)

        if need_weekly_backfill and not self._disable_legacy_migration and self._legacy_path.is_file():
            try:
                legacy = json.loads(self._legacy_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                legacy = None
            raw_legacy_accounts = legacy.get("accounts") if isinstance(legacy, dict) else None
            if isinstance(raw_legacy_accounts, dict):
                legacy_by_email: dict[str, dict[str, Any]] = {}
                for l_key, l_rec in raw_legacy_accounts.items():
                    if not isinstance(l_rec, dict):
                        continue
                    l_email = normalize_email(l_rec.get("email") or l_key)
                    if l_email:
                        legacy_by_email[l_email] = l_rec
                for email in need_weekly_backfill:
                    norm_email = normalize_email(email)
                    l_rec = legacy_by_email.get(norm_email)
                    if not isinstance(l_rec, dict):
                        continue
                    l_weekly = _find_snapshot_weekly_bucket(l_rec.get("quotaSnapshot"), GEMINI_POOL)
                    if l_weekly is None:
                        continue
                    rec = accounts[email]
                    weekly_copy = dict(l_weekly)
                    snap = rec.get("quotaSnapshot")
                    if not isinstance(snap, dict):
                        rec["quotaSnapshot"] = {"pools": [{"poolKey": GEMINI_POOL, "buckets": [weekly_copy]}]}
                    else:
                        pools = snap.get("pools")
                        if not isinstance(pools, list):
                            snap["pools"] = [{"poolKey": GEMINI_POOL, "buckets": [weekly_copy]}]
                        else:
                            g_pool = next((p for p in pools if isinstance(p, dict) and p.get("poolKey") == GEMINI_POOL), None)
                            if g_pool is None:
                                pools.append({"poolKey": GEMINI_POOL, "buckets": [weekly_copy]})
                            else:
                                raw_buckets = g_pool.get("buckets")
                                buckets = [b for b in (raw_buckets if isinstance(raw_buckets, list) else []) if not (_matches_weekly_bucket(b) and not _has_meaningful_weekly_bucket(b))]
                                buckets.append(weekly_copy)
                                g_pool["buckets"] = buckets
                    obs_raw = l_rec.get("lastQuotaUpdatedAtMs")
                    obs_ms = int(obs_raw) if isinstance(obs_raw, (int, float)) and not isinstance(obs_raw, bool) and math.isfinite(obs_raw) else self._now_ms()
                    _update_observed_anchors(
                        rec,
                        {"pools": [{"poolKey": GEMINI_POOL, "buckets": [weekly_copy]}]},
                        now_ms=obs_ms,
                        source="legacy_backfill",
                    )
                    dirty = True
        return dirty

    def _migrate_from_legacy_readonly(self, store: dict[str, Any]) -> None:
        try:
            legacy = json.loads(self._legacy_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(legacy, dict):
            return
        raw_accounts = legacy.get("accounts")
        if isinstance(raw_accounts, dict):
            for key, rec in raw_accounts.items():
                if not isinstance(rec, dict):
                    continue
                email = normalize_email(rec.get("email") or key)
                if not email:
                    continue
                store["accounts"][email] = _sanitize_imported_account(email, rec)
        active = normalize_email(legacy.get("activeAccountEmail"))
        if active and active in store["accounts"]:
            store["activeAccountEmail"] = active
        # Deliberately do NOT import legacy failed switchStatus.lastResult.
        store["migratedFromLegacyViewer"] = True

    def _save_store(self, store: dict[str, Any]) -> bool:
        with self._lock:
            if store.get("_readFailed") is True:
                return False
            self.data_dir.mkdir(parents=True, exist_ok=True)
            clean = {k: v for k, v in store.items() if k != "_readFailed"}
            atomic_write_json(self.store_path, clean)
            return True

    def _acquire_switch_lock(self, ttl_ms: int = 25_000) -> bool:
        now = self._now_ms()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        try:
            if self.lock_path.is_file():
                existing = json.loads(self.lock_path.read_text(encoding="utf-8"))
                if isinstance(existing, dict) and now - int(existing.get("atMs") or 0) < ttl_ms:
                    return False
        except (OSError, ValueError):
            pass
        try:
            atomic_write_json(self.lock_path, {"pid": os.getpid(), "atMs": now})
            return True
        except OSError:
            return False

    def _release_switch_lock(self) -> None:
        try:
            if self.lock_path.exists():
                self.lock_path.unlink()
        except OSError:
            pass

    def _is_switch_lock_active(self, ttl_ms: int = 25_000) -> bool:
        if self._in_flight_switch:
            return True
        try:
            if not self.lock_path.is_file():
                return False
            existing = json.loads(self.lock_path.read_text(encoding="utf-8"))
            return isinstance(existing, dict) and (self._now_ms() - int(existing.get("atMs") or 0) < ttl_ms)
        except (OSError, ValueError):
            return False

    def get_settings(self) -> dict[str, Any]:
        store = self._load_store()
        settings = store.get("settings") if isinstance(store.get("settings"), dict) else {}
        return {
            "directBackupQueryEnabled": settings.get("directBackupQueryEnabled") is True,
            "seamlessReloadEnabled": settings.get("seamlessReloadEnabled") is not False,
            "remoteClientMode": normalize_remote_client_mode(settings.get("remoteClientMode")),
            "mobileRemoteGuardEnabled": settings.get("mobileRemoteGuardEnabled") is True,
            "remotePreferFullRestart": settings.get("remotePreferFullRestart") is True,
        }

    def get_seamless_reload_enabled(self) -> bool:
        return self.get_settings()["seamlessReloadEnabled"]

    def get_remote_client_mode(self) -> str:
        return self.get_settings()["remoteClientMode"]

    def get_mobile_remote_guard_enabled(self) -> bool:
        return self.get_settings()["mobileRemoteGuardEnabled"]

    def get_remote_prefer_full_restart(self) -> bool:
        return self.get_settings()["remotePreferFullRestart"]

    def set_seamless_reload_enabled(self, enabled: bool) -> dict[str, Any]:
        return self.save_settings({"seamlessReloadEnabled": bool(enabled)})

    def is_seamless_reload_in_cooldown(self, now_ms: int | None = None) -> bool:
        now = int(now_ms if now_ms is not None else self._now_ms())
        store = self._load_store()
        last_at = (store.get("switchStatus") or {}).get("lastSeamlessReloadAtMs")
        return isinstance(last_at, (int, float)) and (now - int(last_at)) < SEAMLESS_RELOAD_COOLDOWN_MS

    def record_seamless_reload_attempt(self, at_ms: int | None = None) -> None:
        now = int(at_ms if at_ms is not None else self._now_ms())
        with self._lock:
            store = self._load_store()
            if store.get("_readFailed") is True:
                return
            store.setdefault("switchStatus", {})["lastSeamlessReloadAtMs"] = now
            self._save_store(store)

    def update_pending_switch_mode(self, switch_mode: str, fallback_reason: str | None = None) -> None:
        with self._lock:
            store = self._load_store()
            last = (store.get("switchStatus") or {}).get("lastResult")
            if isinstance(last, dict) and last.get("restartPending") is True:
                last["switchMode"] = switch_mode
                last["fallbackReason"] = fallback_reason
                self._save_store(store)

    def save_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            store = self._load_store()
            if store.get("_readFailed") is True:
                return {
                    "ok": False,
                    "reason": "store_read_failed",
                    "directBackupQueryEnabled": False,
                    "seamlessReloadEnabled": True,
                    "remoteClientMode": DEFAULT_REMOTE_CLIENT_MODE,
                    "mobileRemoteGuardEnabled": False,
                    "remotePreferFullRestart": False,
                }
            if isinstance(patch.get("directBackupQueryEnabled"), bool):
                store["settings"]["directBackupQueryEnabled"] = patch["directBackupQueryEnabled"]
            if isinstance(patch.get("seamlessReloadEnabled"), bool):
                store["settings"]["seamlessReloadEnabled"] = patch["seamlessReloadEnabled"]
            if isinstance(patch.get("remoteClientMode"), str) and patch["remoteClientMode"] in REMOTE_CLIENT_MODES:
                store["settings"]["remoteClientMode"] = patch["remoteClientMode"]
            if isinstance(patch.get("mobileRemoteGuardEnabled"), bool):
                store["settings"]["mobileRemoteGuardEnabled"] = patch["mobileRemoteGuardEnabled"]
            if isinstance(patch.get("remotePreferFullRestart"), bool):
                store["settings"]["remotePreferFullRestart"] = patch["remotePreferFullRestart"]
            saved = self._save_store(store)
            return {
                "ok": saved,
                "directBackupQueryEnabled": store["settings"].get("directBackupQueryEnabled") is True,
                "seamlessReloadEnabled": store["settings"].get("seamlessReloadEnabled") is not False,
                "remoteClientMode": normalize_remote_client_mode(store["settings"].get("remoteClientMode")),
                "mobileRemoteGuardEnabled": store["settings"].get("mobileRemoteGuardEnabled") is True,
                "remotePreferFullRestart": store["settings"].get("remotePreferFullRestart") is True,
            }

    def set_account_mobile_ready(self, email_or_id: str, mobile_ready: bool) -> dict[str, Any]:
        with self._lock:
            store = self._load_store()
            if store.get("_readFailed") is True:
                return {"ok": False, "reason": "store_read_failed"}
            target_email = self._resolve_email_in_store(store, email_or_id)
            if not target_email or target_email not in store["accounts"]:
                return {"ok": False, "reason": "account_not_found"}
            rec = store["accounts"][target_email]
            if not isinstance(rec, dict):
                return {"ok": False, "reason": "account_not_found"}
            rec["mobileReady"] = bool(mobile_ready)
            saved = self._save_store(store)
            return {
                "ok": saved,
                "accountId": rec.get("accountScopeKey") or build_account_scope_key(target_email),
                "email": target_email,
                "mobileReady": bool(rec["mobileReady"]),
            }

    def set_account_auto_switch_enabled(self, email_or_id: str, auto_switch_enabled: bool) -> dict[str, Any]:
        with self._lock:
            store = self._load_store()
            if store.get("_readFailed") is True:
                return {"ok": False, "reason": "store_read_failed"}
            target_email = self._resolve_email_in_store(store, email_or_id)
            if not target_email or target_email not in store["accounts"]:
                return {"ok": False, "reason": "account_not_found"}
            rec = store["accounts"][target_email]
            if not isinstance(rec, dict):
                return {"ok": False, "reason": "account_not_found"}
            rec["autoSwitchEnabled"] = bool(auto_switch_enabled)
            saved = self._save_store(store)
            return {
                "ok": saved,
                "accountId": rec.get("accountScopeKey") or build_account_scope_key(target_email),
                "email": target_email,
                "autoSwitchEnabled": bool(rec["autoSwitchEnabled"]),
            }

    def dismiss_switch_notice(self) -> dict[str, Any]:
        with self._lock:
            store = self._load_store()
            last = store["switchStatus"].get("lastResult")
            if isinstance(last, dict) and not last.get("restartPending"):
                store["switchStatus"]["lastResult"] = None
                store["switchStatus"]["lastError"] = None
                self._save_store(store)
                return {"ok": True, "cleared": True}
            return {"ok": True, "cleared": False}

    def enroll_oauth_account(
        self,
        *,
        email: str,
        name: str = "",
        access_token: str = "",
        refresh_token: str = "",
        expires_at: Any = None,
        id_token: str = "",
        oauth_slot: Any = None,
        oauth_client_key: Any = None,
        oauth_client_id: Any = None,
        auth_method: Any = None,
    ) -> dict[str, Any]:
        norm_email = normalize_email(email)
        clean_refresh = str(refresh_token or "").strip()
        if not norm_email:
            return {"ok": False, "reason": "oauth_userinfo_failed"}
        if not clean_refresh:
            return {"ok": False, "reason": "missing_target_refresh_token"}
        id_state, _ = inspect_cred_email({"id_token": id_token, "id_token_email": norm_email})
        if id_state == "invalid":
            return {"ok": False, "reason": "auth_invalid"}

        now = self._now_ms()
        slot = infer_oauth_slot(
            oauth_slot=oauth_slot,
            oauth_client_key=oauth_client_key,
            oauth_client_id=oauth_client_id,
        )
        client_key = str(oauth_client_key or "").strip() or (
            "antigravity_enterprise" if slot == "unified" else "antigravity_default"
        )
        resolved_auth_method = normalize_auth_method(auth_method, "consumer")

        with self._lock:
            store = self._load_store()
            existed = norm_email in store["accounts"] and isinstance(store["accounts"].get(norm_email), dict)
            rec = store["accounts"].get(norm_email) if existed else None
            if not isinstance(rec, dict):
                rec = _sanitize_imported_account(norm_email, {"email": norm_email, "addedAtMs": now})
                store["accounts"][norm_email] = rec

            clean_name = str(name or "").strip()
            if clean_name:
                rec["name"] = clean_name

            prev_cred = rec.get("credential") if isinstance(rec.get("credential"), dict) else {}
            cred: dict[str, Any] = {
                "accessToken": str(access_token or prev_cred.get("accessToken") or ""),
                "refreshToken": clean_refresh,
                "expiresAt": expires_at if expires_at is not None else prev_cred.get("expiresAt"),
                "idToken": str(id_token or prev_cred.get("idToken") or ""),
                "authMethod": resolved_auth_method,
            }
            if slot == "unified":
                cred["writerId"] = normalize_unified_writer_id(prev_cred.get("writerId")) or generate_unified_writer_id()
            rec["credential"] = cred
            rec["oauthSlot"] = slot
            rec["oauthClientKey"] = client_key
            if oauth_client_id:
                rec["oauthClientId"] = str(oauth_client_id).strip()
            if not rec.get("suspended"):
                rec["authInvalid"] = False
                rec["authError"] = None

            saved = self._save_store(store)
            if not saved:
                return {"ok": False, "reason": "oauth_enroll_failed"}
            return {
                "ok": True,
                "email": norm_email,
                "accountScopeKey": rec.get("accountScopeKey") or build_account_scope_key(norm_email),
                "existed": existed,
            }

    def remove_account(self, email_or_id: str) -> dict[str, Any]:
        with self._lock:
            store = self._load_store()
            target_email = self._resolve_email_in_store(store, email_or_id)
            if not target_email or target_email not in store["accounts"]:
                return {"ok": False, "reason": "account_not_found"}
            if normalize_email(store.get("activeAccountEmail")) == target_email:
                return {"ok": False, "reason": "cannot_remove_active"}
            del store["accounts"][target_email]
            self._save_store(store)
            return {"ok": True, "removedEmail": target_email}

    def _resolve_email_in_store(self, store: dict[str, Any], email_or_id: str) -> str:
        norm = normalize_email(email_or_id)
        if norm and norm in store["accounts"]:
            return norm
        raw = str(email_or_id or "").strip()
        for email, rec in store["accounts"].items():
            if rec.get("accountScopeKey") == raw:
                return email
        return ""

    def _upsert_active_record(
        self,
        store: dict[str, Any],
        email: str,
        *,
        host_user_status: dict[str, Any] | None = None,
        os_cred: dict[str, Any] | None = None,
        now_ms: int,
    ) -> None:
        rec = store["accounts"].get(email)
        if not isinstance(rec, dict):
            rec = _sanitize_imported_account(email, {"email": email, "addedAtMs": now_ms})
            store["accounts"][email] = rec
        rec["lastUsedAtMs"] = now_ms
        if isinstance(host_user_status, dict):
            name = str(host_user_status.get("name") or "").strip()
            if name:
                rec["name"] = name
        # Hydrate refresh token from active OS keyring if missing or updated for the same email.
        if isinstance(os_cred, dict):
            token = os_cred.get("token") if isinstance(os_cred.get("token"), dict) else os_cred
            refresh = str(token.get("refresh_token") or "").strip()
            cred_state, cred_email = inspect_cred_email(os_cred)
            if refresh and cred_state != "invalid" and (not cred_email or cred_email == email):
                slot = "unified" if os_cred.get("unified") is True or os_cred.get("_oauthSlot") == "unified" else "classic"
                writer_id = normalize_unified_writer_id(os_cred.get("writer_id"))
                auth_method = normalize_auth_method(os_cred.get("auth_method"), "")
                cred = rec.get("credential") if isinstance(rec.get("credential"), dict) else {}
                rotated_from = str(cred.get("rotatedFromRefreshToken") or "").strip()
                if rotated_from and refresh == rotated_from and str(cred.get("refreshToken") or "").strip():
                    # OS keyring still holds the pre-rotation token; never regress over the newer rotated refreshToken.
                    return
                cred["accessToken"] = str(token.get("access_token") or cred.get("accessToken") or "")
                cred["refreshToken"] = refresh
                if rotated_from and refresh != rotated_from:
                    cred.pop("rotatedFromRefreshToken", None)
                cred["expiresAt"] = token.get("expiry") or cred.get("expiresAt")
                if os_cred.get("id_token"):
                    cred["idToken"] = str(os_cred["id_token"])
                if slot == "unified":
                    cred["writerId"] = writer_id or normalize_unified_writer_id(cred.get("writerId")) or generate_unified_writer_id()
                if auth_method:
                    cred["authMethod"] = auth_method
                rec["credential"] = cred
                rec["oauthSlot"] = slot
                rec["oauthClientKey"] = "antigravity_enterprise" if slot == "unified" else "antigravity_default"
                if not rec.get("suspended"):
                    rec["authInvalid"] = False
                    rec["authError"] = None

    def detect_current_active_account(self) -> dict[str, Any]:
        if self._is_switch_lock_active():
            locked = self._load_store()
            active = locked.get("activeAccountEmail")
            return {
                "email": active,
                "accountScopeKey": build_account_scope_key(active) if active else None,
                "switchInProgress": True,
                "sources": {"hostEmail": None, "osEmail": None, "dbEmail": None, "cliEmail": None},
            }

        def _switch_epoch(st: dict[str, Any]) -> tuple[Any, ...]:
            last = (st.get("switchStatus") or {}).get("lastResult")
            if not isinstance(last, dict):
                return (None, None, None, None, None)
            return (last.get("txId"), last.get("atMs"), last.get("restartPending"), last.get("ok"), last.get("rolledBack"))

        pre_probe_epoch = _switch_epoch(self._load_store())

        host_email = ""
        host_user_status: dict[str, Any] | None = None
        try:
            # A pending restart can leave the sidecar pointing at the old host.
            if pre_probe_epoch[2] is True and self._connect_host is connect_local_host:
                client = connect_local_host(allow_env=False)
            else:
                client = self._connect_host()
            res = fetch_host_user_status(client)
            host_email = normalize_email(res.get("email"))
            host_user_status = res.get("userStatus")
        except Exception:
            pass

        os_cred = None
        os_email = ""
        if not host_email:
            os_cred = self._read_os_cred_cached()
            if isinstance(os_cred, dict):
                os_state, parsed_os_email = inspect_cred_email(os_cred)
                os_email = parsed_os_email if os_state == "valid" else ""

        paths = self.cred_store.get_paths()
        db_email = ""
        if paths["desktopDbExists"]:
            items = read_state_db_items(
                paths["desktopDbPath"],
                ("antigravityUnifiedStateSync.userStatus", "antigravityUnifiedStateSync.oauthToken"),
            )
            user_info = parse_unified_user_status_topic_base64(items.get("antigravityUnifiedStateSync.userStatus"))
            tok_info = parse_unified_oauth_token_topic_base64(items.get("antigravityUnifiedStateSync.oauthToken"))
            db_state, parsed_db_email = inspect_cred_email({
                "id_token": tok_info.get("idToken") if tok_info else "",
                "id_token_email": user_info.get("email") if user_info else "",
            })
            db_email = parsed_db_email if db_state == "valid" else ""

        cli_email = ""
        try:
            if paths["googleAccountsPath"].is_file():
                ga = json.loads(paths["googleAccountsPath"].read_text(encoding="utf-8"))
                cli_email = normalize_email(ga.get("active") if isinstance(ga, dict) else "")
        except (OSError, ValueError):
            pass

        resolved = host_email or os_email or db_email or cli_email or None
        now = self._now_ms()

        with self._lock:
            store = self._load_store()
            pending = store["switchStatus"].get("lastResult")
            if isinstance(pending, dict) and pending.get("restartPending") is True:
                target_email = normalize_email(pending.get("toEmail"))
                from_email = normalize_email(pending.get("fromEmail"))
                current_host_pid = self._get_host_pid()
                pending_host_pid = pending.get("hostPid")
                host_pid_changed = bool(
                    isinstance(pending_host_pid, int)
                    and pending_host_pid > 0
                    and isinstance(current_host_pid, int)
                    and current_host_pid > 0
                    and pending_host_pid != current_host_pid
                )
                is_new_process = pending.get("pid") != os.getpid()
                elapsed_ms = now - int(pending.get("atMs") or 0)
                effective_mode = str(pending.get("switchMode") or "full_restart")
                tx_id = pending.get("txId")
                reload_status = read_reload_status(self.data_dir, str(tx_id)) if tx_id else None
                if isinstance(reload_status, dict) and reload_status.get("outcome") == "fallback_full_restart":
                    effective_mode = "full_restart"
                    pending = {**pending, "switchMode": "full_restart"}

                if effective_mode == "service_reload":
                    old_pids = {int(p) for p in (pending.get("servicePids") or ()) if isinstance(p, int) and p > 0}
                    worker_new_pids = (
                        [int(p) for p in (reload_status.get("newServicePids") or ()) if isinstance(p, int) and p > 0 and p not in old_pids]
                        if isinstance(reload_status, dict) and reload_status.get("outcome") == "reloaded"
                        else []
                    )
                    live_new_pids: list[int] = []
                    if not worker_new_pids:
                        live_snap = capture_supervised_language_servers(
                            host_pid=pending_host_pid if isinstance(pending_host_pid, int) and pending_host_pid > 0 else None
                        )
                        if isinstance(live_snap, dict):
                            live_new_pids = [
                                int(s["pid"]) for s in (live_snap.get("services") or ())
                                if isinstance(s, dict) and isinstance(s.get("pid"), int) and int(s["pid"]) not in old_pids
                            ]
                    service_replaced = bool(worker_new_pids or live_new_pids)
                    if worker_new_pids and isinstance(reload_status, dict) and reload_status.get("replacedAtMs"):
                        replaced_at_ms = int(reload_status["replacedAtMs"])
                    elif live_new_pids:
                        if not pending.get("serviceReplacedAtMs"):
                            pending = {**pending, "serviceReplacedAtMs": now}
                            store["switchStatus"]["lastResult"] = pending
                            self._save_store(store)
                        replaced_at_ms = int(pending["serviceReplacedAtMs"])
                    else:
                        replaced_at_ms = 0
                    grace_elapsed = (now - replaced_at_ms) if replaced_at_ms > 0 else 0
                    verified = bool(target_email) and host_email == target_email and service_replaced
                    wrong_account = service_replaced and bool(host_email) and host_email != target_email and grace_elapsed >= WRONG_ACCOUNT_GRACE_MS
                else:
                    fallback_observed = isinstance(reload_status, dict) and reload_status.get("outcome") == "fallback_full_restart"
                    host_restart_observed = is_new_process or host_pid_changed or fallback_observed
                    verified = bool(target_email) and host_email == target_email and (host_restart_observed or from_email != target_email)
                    wrong_account = host_restart_observed and bool(host_email) and host_email != target_email and elapsed_ms >= WRONG_ACCOUNT_GRACE_MS
                timed_out = elapsed_ms >= SWITCH_VERIFY_TIMEOUT_MS

                if not verified and not wrong_account and not timed_out:
                    effective = host_email if (host_email and host_email != target_email) else (from_email or store.get("activeAccountEmail"))
                    return {
                        "email": effective or None,
                        "accountScopeKey": build_account_scope_key(effective) if effective else None,
                        "switchInProgress": True,
                        "restartPending": True,
                        "pendingTargetEmail": target_email or None,
                        "sources": {"hostEmail": host_email or None, "osEmail": os_email or None, "dbEmail": db_email or None, "cliEmail": cli_email or None},
                    }

                if verified:
                    store["activeAccountEmail"] = target_email
                    store["switchStatus"]["lastResult"] = {
                        **pending,
                        "switchMode": effective_mode,
                        "restartPending": False,
                        "ok": True,
                        "verifiedEffective": True,
                        "verifiedAtMs": now,
                        "observedEmail": host_email,
                    }
                    if tx_id:
                        store["switchStatus"]["lastVerifiedSwitchTxId"] = str(tx_id)
                        if store["switchStatus"].get("lastFailedSwitchTxId") == str(tx_id):
                            store["switchStatus"]["lastFailedSwitchTxId"] = None
                    store["switchStatus"]["lastError"] = None
                    self._save_store(store)
                else:
                    rolled_back = False
                    if from_email and from_email in store["accounts"]:
                        orig = store["accounts"][from_email]
                        orig_cred = orig.get("credential") or {}
                        if orig_cred.get("refreshToken"):
                            rb = self.cred_store.apply_credential(
                                email=from_email,
                                name=str(orig.get("name") or ""),
                                access_token=str(orig_cred.get("accessToken") or ""),
                                refresh_token=str(orig_cred.get("refreshToken") or ""),
                                expires_at=orig_cred.get("expiresAt"),
                                id_token=str(orig_cred.get("idToken") or ""),
                                oauth_slot=orig.get("oauthSlot"),
                                oauth_client_key=orig.get("oauthClientKey"),
                                oauth_client_id=orig.get("oauthClientId"),
                                writer_id=orig_cred.get("writerId"),
                                auth_method=orig_cred.get("authMethod"),
                            )
                            self._invalidate_os_cache()
                            rolled_back = bool(rb.get("ok"))
                    else:
                        self._invalidate_os_cache()
                    reason = "switch_verify_timeout" if timed_out and not wrong_account else "switch_wrong_account"
                    restored_active = from_email or normalize_email(store.get("activeAccountEmail")) or None
                    if restored_active:
                        store["activeAccountEmail"] = restored_active
                    store["switchStatus"]["lastResult"] = {
                        **pending,
                        "switchMode": effective_mode,
                        "restartPending": False,
                        "ok": False,
                        "verifiedEffective": False,
                        "rolledBack": rolled_back,
                        "observedEmail": host_email or None,
                        "reason": reason,
                        "error": reason,
                    }
                    if tx_id:
                        store["switchStatus"]["lastFailedSwitchTxId"] = str(tx_id)
                    store["switchStatus"]["lastError"] = reason
                    self._save_store(store)
                    return {
                        "email": restored_active,
                        "accountScopeKey": build_account_scope_key(restored_active) if restored_active else None,
                        "switchInProgress": False,
                        "sources": {"hostEmail": host_email or None, "osEmail": None, "dbEmail": db_email or None, "cliEmail": cli_email or None},
                    }

            if not (isinstance(pending, dict) and pending.get("restartPending") is True):
                if _switch_epoch(store) != pre_probe_epoch:
                    cur_active = normalize_email(store.get("activeAccountEmail")) or None
                    return {
                        "email": cur_active,
                        "accountScopeKey": build_account_scope_key(cur_active) if cur_active else None,
                        "switchInProgress": False,
                        "sources": {"hostEmail": None, "osEmail": None, "dbEmail": None, "cliEmail": None},
                    }
            if resolved:
                store["activeAccountEmail"] = resolved
                # If we haven't checked OS keyring yet and this account lacks a refresh token, hydrate it once.
                rec = store["accounts"].get(resolved)
                if os_cred is None and (not isinstance(rec, dict) or not (rec.get("credential") or {}).get("refreshToken")):
                    os_cred = self._read_os_cred_cached(expected_email=resolved)
                self._upsert_active_record(store, resolved, host_user_status=host_user_status, os_cred=os_cred, now_ms=now)
                self._save_store(store)

        return {
            "email": resolved,
            "accountScopeKey": build_account_scope_key(resolved) if resolved else None,
            "sources": {
                "hostEmail": host_email or None,
                "osEmail": os_email or None,
                "dbEmail": db_email or None,
                "cliEmail": cli_email or None,
            },
        }

    def get_overview_state(self) -> dict[str, Any]:
        store = self._load_store()
        active = normalize_email(store.get("activeAccountEmail"))
        accounts: list[dict[str, Any]] = []
        for email, rec in store["accounts"].items():
            if not isinstance(rec, dict):
                continue
            cred = rec.get("credential") if isinstance(rec.get("credential"), dict) else {}
            accounts.append({
                "email": email,
                "accountScopeKey": rec.get("accountScopeKey") or build_account_scope_key(email),
                "name": rec.get("name"),
                "tierId": rec.get("tierId"),
                "tierName": rec.get("tierName"),
                "suspended": bool(rec.get("suspended")),
                "authInvalid": bool(rec.get("authInvalid")),
                "hasRefreshToken": bool(cred.get("refreshToken")),
                "lastQuotaUpdatedAtMs": rec.get("lastQuotaUpdatedAtMs"),
                "lastDirectRefreshAtMs": rec.get("lastDirectRefreshAtMs"),
                "lastCalibratedResetAtMs": rec.get("lastCalibratedResetAtMs"),
                "backoffUntilMs": max(
                    int(self._backoff_until_ms.get(email, 0)),
                    int(rec["backoffUntilMs"]) if isinstance(rec.get("backoffUntilMs"), (int, float)) else 0,
                ) or None,
                "weeklyAnchors": rec.get("weeklyAnchors") if isinstance(rec.get("weeklyAnchors"), dict) else {},
                "quotaSnapshot": rec.get("quotaSnapshot"),
                "oauthSlot": rec.get("oauthSlot") or "classic",
                "mobileReady": bool(rec.get("mobileReady")),
                "autoSwitchEnabled": rec.get("autoSwitchEnabled") is not False,
                "remoteSupported": is_remote_supported_tier(rec.get("tierId"), rec.get("tierName")),
            })
        accounts.sort(key=lambda item: (0 if item["email"] == active else 1, item["email"]))
        pending = store["switchStatus"].get("lastResult")
        pending_target = pending.get("toEmail") if isinstance(pending, dict) and pending.get("restartPending") else None
        settings = store.get("settings") if isinstance(store.get("settings"), dict) else {}
        return {
            "activeAccountEmail": active or None,
            "activeAccountScopeKey": build_account_scope_key(active) if active else None,
            "accounts": accounts,
            "pendingRestartTargetEmail": pending_target,
            "switchStatus": store["switchStatus"],
            "directBackupQueryEnabled": settings.get("directBackupQueryEnabled") is True,
            "seamlessReloadEnabled": settings.get("seamlessReloadEnabled") is not False,
            "remoteClientMode": normalize_remote_client_mode(settings.get("remoteClientMode")),
            "mobileRemoteGuardEnabled": settings.get("mobileRemoteGuardEnabled") is True,
            "remotePreferFullRestart": settings.get("remotePreferFullRestart") is True,
        }

    def refresh_account_quota(
        self,
        email_or_id: str,
        *,
        manual: bool = False,
        force: bool = False,
        direct_backup_query_enabled: bool | None = None,
    ) -> dict[str, Any]:
        now = self._now_ms()
        store = self._load_store()
        target_email = self._resolve_email_in_store(store, email_or_id)
        if not target_email or target_email not in store["accounts"]:
            return {"ok": False, "reason": "account_not_found"}

        active_email = normalize_email(store.get("activeAccountEmail"))
        is_active = target_email == active_email

        if is_active:
            try:
                client = self._connect_host()
                host_res = fetch_host_quota_snapshot(client, now_ms=now)
                observed = normalize_email(host_res.get("email"))
                if observed and observed != target_email:
                    return {"ok": False, "staleDiscarded": True, "reason": "stale_discarded"}
                with self._lock:
                    fresh_store = self._load_store()
                    rec = fresh_store["accounts"].get(target_email)
                    if rec is not None:
                        if isinstance(rec.get("quotaSnapshot"), dict):
                            prev_ts = int(rec["lastQuotaUpdatedAtMs"]) if isinstance(rec.get("lastQuotaUpdatedAtMs"), (int, float)) else now
                            _ensure_missing_anchors_from_snapshot(rec, rec["quotaSnapshot"], now_ms=prev_ts, source="cached")
                        raw_host_snapshot = host_res["snapshot"]
                        rec["quotaSnapshot"] = _merge_quota_snapshot_preserving_weekly(
                            rec.get("quotaSnapshot"),
                            raw_host_snapshot,
                            rec.get("weeklyAnchors"),
                        )
                        rec["lastQuotaUpdatedAtMs"] = now
                        _update_observed_anchors(rec, raw_host_snapshot, now_ms=now, source="host_live")
                        if host_res.get("name"):
                            rec["name"] = host_res["name"]
                        if host_res.get("tierId"):
                            rec["tierId"] = host_res["tierId"]
                        if host_res.get("tierName"):
                            rec["tierName"] = host_res["tierName"]
                        self._save_store(fresh_store)
                return {"ok": True, "updated": True, "email": target_email}
            except Exception:
                return {"ok": False, "reason": "refresh_failed"}

        # Backup account refresh: enforce canonical low-risk admission gate BEFORE OAuth/CloudCode.
        allow_direct = (
            direct_backup_query_enabled
            if isinstance(direct_backup_query_enabled, bool)
            else store["settings"].get("directBackupQueryEnabled") is True
        )

        # Deduplicate concurrent in-flight direct refreshes for the same backup account.
        wait_entry: dict[str, Any] | None = None
        own_entry: dict[str, Any] | None = None
        cal_target_reset: int | None = None
        with self._lock:
            existing = self._in_flight_refreshes.get(target_email)
            if existing is not None:
                wait_entry = existing
            else:
                fresh_store = self._load_store()
                rec = fresh_store["accounts"].get(target_email)
                if rec is None:
                    return {"ok": False, "reason": "account_not_found"}
                policy = evaluate_direct_refresh_policy(
                    rec,
                    is_active=False,
                    allow_direct=allow_direct,
                    now_ms=now,
                    backoff_until_ms=self._backoff_until_ms.get(target_email, 0),
                )
                if not policy["eligible"]:
                    reason = policy.get("refreshReason") or policy["reason"]
                    out: dict[str, Any] = {"ok": False, "reason": reason}
                    if reason == "direct_query_disabled":
                        out["blockedByPolicy"] = True
                    elif reason == "rate_limited_429":
                        out["rateLimited"] = True
                    elif reason in {
                        "weekly_exhausted_waiting_reset",
                        "weekly_exhausted_unknown_reset",
                        "cycle_cache_valid",
                        "already_calibrated",
                        "cooldown",
                    }:
                        out["skippedByPolicy"] = True
                    if policy.get("nextEligibleAtMs") is not None:
                        out["retryAtMs"] = policy["nextEligibleAtMs"]
                    return out

                # Record attempt timestamp BEFORE network I/O (10m cooldown),
                # but defer lastCalibratedResetAtMs until a real weekly observation succeeds.
                rec["lastDirectRefreshAtMs"] = now
                if policy.get("reason") == "weekly_reset_due" and policy.get("lastPassedResetAtMs") is not None:
                    cal_target_reset = int(policy["lastPassedResetAtMs"])
                self._save_store(fresh_store)
                cred = rec.get("credential") if isinstance(rec.get("credential"), dict) else {}
                refresh_tok = str(cred.get("refreshToken") or "").strip()
                oauth_slot = rec.get("oauthSlot")
                oauth_client_key = rec.get("oauthClientKey")
                oauth_client_id = rec.get("oauthClientId")
                project_id = str(rec.get("projectId") or "")
                own_entry = {"event": threading.Event(), "result": None}
                self._in_flight_refreshes[target_email] = own_entry

        if wait_entry is not None:
            wait_entry["event"].wait(timeout=30.0)
            shared = wait_entry.get("result")
            return dict(shared) if isinstance(shared, dict) else {"ok": False, "reason": "refresh_failed"}

        result: dict[str, Any] = {"ok": False, "reason": "refresh_failed"}
        try:
            refreshed = self._refresh_token_fn(
                refresh_tok,
                oauth_slot=oauth_slot,
                oauth_client_key=oauth_client_key,
                oauth_client_id=oauth_client_id,
                now_ms=now,
            )
            # Immediately persist refreshed/rotated OAuth credentials before calling CloudCode,
            # so a subsequent CloudCode 403/429/network failure never drops a rotated refreshToken.
            persisted_cred = False
            expected_rt = refresh_tok
            with self._lock:
                cred_store_data = self._load_store()
                if cred_store_data.get("_readFailed") is not True:
                    cred_rec = cred_store_data["accounts"].get(target_email)
                    if cred_rec is not None:
                        t_cred = cred_rec.get("credential") if isinstance(cred_rec.get("credential"), dict) else {}
                        cur_rt = str(t_cred.get("refreshToken") or "").strip()
                        if cur_rt and cur_rt != refresh_tok:
                            # A concurrent OAuth re-enrollment replaced refreshToken while refresh was in flight;
                            # preserve the newer credential instead of clobbering it.
                            persisted_cred = True
                            expected_rt = ""
                        else:
                            prev_rt = cur_rt or refresh_tok
                            new_rt = str(refreshed.get("refreshToken") or "").strip()
                            final_rt = new_rt or prev_rt
                            t_cred["accessToken"] = refreshed["accessToken"]
                            t_cred["refreshToken"] = final_rt
                            if new_rt and prev_rt and new_rt != prev_rt:
                                t_cred["rotatedFromRefreshToken"] = prev_rt
                            t_cred["expiresAt"] = refreshed["expiresAt"]
                            if refreshed.get("idToken"):
                                t_cred["idToken"] = refreshed["idToken"]
                            cred_rec["credential"] = t_cred
                            cred_rec["oauthSlot"] = refreshed.get("oauthSlot") or cred_rec.get("oauthSlot")
                            cred_rec["oauthClientKey"] = refreshed.get("oauthClientKey") or cred_rec.get("oauthClientKey")
                            cred_rec["oauthClientId"] = refreshed.get("oauthClientId") or cred_rec.get("oauthClientId")
                            persisted_cred = bool(self._save_store(cred_store_data))
                            expected_rt = final_rt
            if not persisted_cred:
                return {"ok": False, "reason": "refresh_failed"}
            quota_res = self._cloudcode_quota_fn(
                refreshed["accessToken"],
                email=target_email,
                project_id=project_id,
                now_ms=now,
            )
            with self._lock:
                fresh_store = self._load_store()
                target_rec = fresh_store["accounts"].get(target_email)
                if target_rec is not None:
                    t_cred = target_rec.get("credential") if isinstance(target_rec.get("credential"), dict) else {}
                    cur_rt = str(t_cred.get("refreshToken") or "").strip()
                    if expected_rt and (not cur_rt or cur_rt == expected_rt):
                        t_cred["accessToken"] = refreshed["accessToken"]
                        t_cred["refreshToken"] = refreshed.get("refreshToken") or expected_rt
                        t_cred["expiresAt"] = refreshed["expiresAt"]
                        if refreshed.get("idToken"):
                            t_cred["idToken"] = refreshed["idToken"]
                        target_rec["credential"] = t_cred
                        target_rec["oauthSlot"] = refreshed.get("oauthSlot") or target_rec.get("oauthSlot")
                        target_rec["oauthClientKey"] = refreshed.get("oauthClientKey") or target_rec.get("oauthClientKey")
                        target_rec["oauthClientId"] = refreshed.get("oauthClientId") or target_rec.get("oauthClientId")
                    if quota_res.get("projectId"):
                        target_rec["projectId"] = quota_res["projectId"]
                    if quota_res.get("tierId"):
                        target_rec["tierId"] = quota_res["tierId"]
                    if quota_res.get("tierName"):
                        target_rec["tierName"] = quota_res["tierName"]
                    if isinstance(target_rec.get("quotaSnapshot"), dict):
                        prev_ts = int(target_rec["lastQuotaUpdatedAtMs"]) if isinstance(target_rec.get("lastQuotaUpdatedAtMs"), (int, float)) else now
                        _ensure_missing_anchors_from_snapshot(target_rec, target_rec["quotaSnapshot"], now_ms=prev_ts, source="cached")
                    raw_cc_snapshot = quota_res["snapshot"]
                    target_rec["quotaSnapshot"] = _merge_quota_snapshot_preserving_weekly(
                        target_rec.get("quotaSnapshot"),
                        raw_cc_snapshot,
                        target_rec.get("weeklyAnchors"),
                    )
                    target_rec["lastQuotaUpdatedAtMs"] = now
                    target_rec["lastDirectRefreshAtMs"] = now
                    target_rec["backoffUntilMs"] = None
                    _update_observed_anchors(target_rec, raw_cc_snapshot, now_ms=now, source="cloudcode")
                    if cal_target_reset is not None and _find_snapshot_weekly_bucket(raw_cc_snapshot, GEMINI_POOL) is not None:
                        prev_cal = target_rec.get("lastCalibratedResetAtMs")
                        target_rec["lastCalibratedResetAtMs"] = (
                            max(int(prev_cal), cal_target_reset)
                            if isinstance(prev_cal, (int, float)) and not isinstance(prev_cal, bool)
                            else cal_target_reset
                        )
                    target_rec["authInvalid"] = False
                    target_rec["authError"] = None
                    target_rec["suspended"] = False
                    self._save_store(fresh_store)
            self._backoff_until_ms.pop(target_email, None)
            result = {"ok": True, "updated": True, "email": target_email}
        except CloudCodeError as exc:
            if exc.status == 429:
                retry_at = now + int(exc.retry_after_ms or 120_000)
                self._backoff_until_ms[target_email] = retry_at
                with self._lock:
                    fresh_store = self._load_store()
                    target_rec = fresh_store["accounts"].get(target_email)
                    if target_rec is not None:
                        target_rec["backoffUntilMs"] = retry_at
                        self._save_store(fresh_store)
                result = {"ok": False, "rateLimited": True, "reason": "rate_limited_429", "retryAtMs": retry_at}
            elif exc.is_suspended or exc.is_auth_invalid:
                with self._lock:
                    fresh_store = self._load_store()
                    target_rec = fresh_store["accounts"].get(target_email)
                    if target_rec is not None:
                        if exc.is_suspended:
                            target_rec["suspended"] = True
                            target_rec["suspendedReason"] = str(exc)
                        else:
                            target_rec["authInvalid"] = True
                            target_rec["authError"] = str(exc)
                        self._save_store(fresh_store)
                result = {"ok": False, "reason": "account_suspended" if exc.is_suspended else "auth_invalid"}
            elif exc.is_cloudcode_forbidden:
                retry_at = now + CLOUDCODE_FORBIDDEN_BACKOFF_MS
                self._backoff_until_ms[target_email] = retry_at
                with self._lock:
                    fresh_store = self._load_store()
                    target_rec = fresh_store["accounts"].get(target_email)
                    if target_rec is not None:
                        target_rec["backoffUntilMs"] = retry_at
                        self._save_store(fresh_store)
                result = {"ok": False, "reason": "refresh_failed", "retryAtMs": retry_at}
            else:
                result = {"ok": False, "reason": "refresh_failed"}
        except Exception:
            result = {"ok": False, "reason": "refresh_failed"}
        finally:
            if own_entry is not None:
                own_entry["result"] = result
                own_entry["event"].set()
                with self._lock:
                    if self._in_flight_refreshes.get(target_email) is own_entry:
                        self._in_flight_refreshes.pop(target_email, None)
        return result

    def switch_active_account(
        self,
        target_email_or_id: str,
        *,
        trigger: str = "manual",
        warn_if_active_unrecoverable: bool = False,
        confirm_without_backup: bool = False,
        pre_commit_check: Callable[[str], dict[str, Any] | None] | None = None,
        restart_client: Callable[[], dict[str, Any]] | None = None,
        host_pid: int | None = None,
        switch_mode: str = "full_restart",
        fallback_reason: str | None = None,
        service_pids: list[int] | None = None,
        tx_id: str | None = None,
    ) -> dict[str, Any]:
        now = self._now_ms()
        with self._lock:
            if self._in_flight_switch:
                return {"ok": False, "busy": True, "reason": "concurrent_in_flight"}
            self._in_flight_switch = True

        try:
            store = self._load_store()
            clean_target = self._resolve_email_in_store(store, target_email_or_id)
            if not clean_target or clean_target not in store["accounts"]:
                return {"ok": False, "reason": "account_not_found"}

            # Coordinate with any in-flight OAuth/CloudCode refresh for the same account
            # so switching always reads and writes the latest rotated refreshToken.
            with self._lock:
                pending_refresh = self._in_flight_refreshes.get(clean_target)
            if pending_refresh is not None:
                pending_refresh["event"].wait(timeout=15.0)
                store = self._load_store()
                if clean_target not in store["accounts"]:
                    return {"ok": False, "reason": "account_not_found"}

            current_active = normalize_email(store.get("activeAccountEmail"))
            pending = store["switchStatus"].get("lastResult")
            if isinstance(pending, dict) and pending.get("restartPending") is True and now - int(pending.get("atMs") or 0) < SWITCH_VERIFY_TIMEOUT_MS:
                return {"ok": False, "busy": True, "reason": "restart_pending"}

            target_rec = store["accounts"][clean_target]
            if target_rec.get("suspended"):
                return {"ok": False, "reason": "account_suspended"}
            target_cred = target_rec.get("credential") if isinstance(target_rec.get("credential"), dict) else {}
            if not target_cred.get("refreshToken"):
                return {"ok": False, "reason": "missing_target_refresh_token"}
            if target_rec.get("authInvalid"):
                return {"ok": False, "reason": "target_auth_invalid"}
            target_id_state, _ = inspect_cred_email({
                "id_token": target_cred.get("idToken"),
                "id_token_email": clean_target,
            })
            if target_id_state == "invalid":
                return {"ok": False, "reason": "target_auth_invalid"}

            if not self._acquire_switch_lock():
                return {"ok": False, "busy": True, "reason": "switch_lock_busy"}

            pre_snap: dict[str, Any] | None = None
            try:
                effective_mode = switch_mode
                effective_fallback = fallback_reason
                effective_service_pids = list(service_pids) if service_pids else None
                if effective_mode == "service_reload" and self.is_seamless_reload_in_cooldown(now):
                    effective_mode = "full_restart"
                    effective_fallback = "cooldown"
                    effective_service_pids = None

                if pre_commit_check is not None:
                    check = pre_commit_check("before_credential_write")
                    if isinstance(check, dict) and check.get("ok") is False:
                        return {
                            "ok": False,
                            "abortedBeforeWrite": True,
                            "deferred": bool(check.get("deferred")),
                            "reason": check.get("reason") or "auto_switch_aborted",
                        }

                pre_snap = self.cred_store.capture_snapshot()

                # Preserve current active account's refresh token before overwriting OS credentials.
                if current_active and current_active != clean_target:
                    prev_rec = store["accounts"].get(current_active)
                    prev_cred = prev_rec.get("credential") if isinstance(prev_rec, dict) else None
                    if not (isinstance(prev_cred, dict) and prev_cred.get("refreshToken")):
                        preserved = extract_credential_from_snapshot(pre_snap, current_active)
                        if preserved and preserved.get("refreshToken") and preserved["refreshToken"] != target_cred.get("refreshToken"):
                            if prev_rec is None:
                                prev_rec = _sanitize_imported_account(current_active, {"email": current_active, "addedAtMs": now})
                                store["accounts"][current_active] = prev_rec
                            p_slot = infer_oauth_slot(oauth_slot=preserved.get("oauthSlot"))
                            prev_rec["credential"] = {
                                "accessToken": preserved.get("accessToken") or "",
                                "refreshToken": preserved["refreshToken"],
                                "expiresAt": preserved.get("expiresAt"),
                                "idToken": preserved.get("idToken") or "",
                                **({"writerId": preserved["writerId"]} if preserved.get("writerId") else {}),
                                **({"authMethod": preserved["authMethod"]} if preserved.get("authMethod") else {}),
                            }
                            prev_rec["oauthSlot"] = p_slot
                            prev_rec["oauthClientKey"] = "antigravity_enterprise" if p_slot == "unified" else "antigravity_default"
                            prev_rec["authInvalid"] = False
                            self._save_store(store)
                        elif warn_if_active_unrecoverable and trigger != "auto" and not confirm_without_backup:
                            return {
                                "ok": False,
                                "requiresConfirm": True,
                                "abortedBeforeWrite": True,
                                "reason": "active_account_missing_credential",
                                "targetEmail": clean_target,
                            }

                # Write target credentials directly (let official Antigravity client self-refresh on relaunch).
                write_res = self.cred_store.apply_credential(
                    email=clean_target,
                    name=str(target_rec.get("name") or ""),
                    access_token=str(target_cred.get("accessToken") or ""),
                    refresh_token=str(target_cred.get("refreshToken") or ""),
                    expires_at=target_cred.get("expiresAt"),
                    id_token=str(target_cred.get("idToken") or ""),
                    oauth_slot=target_rec.get("oauthSlot"),
                    oauth_client_key=target_rec.get("oauthClientKey"),
                    oauth_client_id=target_rec.get("oauthClientId"),
                    writer_id=target_cred.get("writerId"),
                    auth_method=target_cred.get("authMethod"),
                )
                if not write_res.get("ok"):
                    rb = self.cred_store.restore_snapshot(pre_snap)
                    rolled_back = bool(rb.get("ok"))
                    self._record_switch_failure(current_active, clean_target, now, trigger, "switch_failed", rolled_back, tx_id=tx_id)
                    return {"ok": False, "reason": "switch_failed", "rolledBack": rolled_back}

                self._invalidate_os_cache()

                if pre_commit_check is not None:
                    check = pre_commit_check("before_restart")
                    if isinstance(check, dict) and check.get("ok") is False:
                        rb = self.cred_store.restore_snapshot(pre_snap)
                        rolled_back = bool(rb.get("ok"))
                        reason = check.get("reason") or "auto_switch_aborted"
                        self._record_switch_failure(current_active, clean_target, now, trigger, reason, rolled_back, tx_id=tx_id)
                        return {"ok": False, "deferred": bool(check.get("deferred")), "rolledBack": rolled_back, "reason": reason}

                resolved_host_pid = host_pid if (isinstance(host_pid, int) and host_pid > 0) else self._get_host_pid()
                with self._lock:
                    pending_store = self._load_store()
                    pending_store["switchStatus"]["lastResult"] = {
                        "ok": False,
                        "restartPending": True,
                        "fromEmail": current_active or None,
                        "toEmail": clean_target,
                        "atMs": now,
                        "pid": os.getpid(),
                        **({"hostPid": resolved_host_pid} if resolved_host_pid else {}),
                        "switchMode": effective_mode,
                        "fallbackReason": effective_fallback,
                        **({"servicePids": effective_service_pids} if effective_service_pids else {}),
                        **({"txId": tx_id} if tx_id else {}),
                        "executionMode": "native-python",
                        "trigger": trigger,
                    }
                    pending_store["switchStatus"]["lastError"] = None
                    self._save_store(pending_store)

                if restart_client is not None:
                    restart_res = restart_client()
                    if not restart_res.get("ok"):
                        rb = self.cred_store.restore_snapshot(pre_snap)
                        rolled_back = bool(rb.get("ok"))
                        reason = restart_res.get("reason") or "switch_failed"
                        self._record_switch_failure(current_active, clean_target, now, trigger, reason, rolled_back, tx_id=tx_id)
                        return {"ok": False, "reason": reason, "rolledBack": rolled_back}

                return {
                    "ok": True,
                    "restartPending": True,
                    "targetEmail": clean_target,
                    "fromEmail": current_active or None,
                    "preSnapshot": pre_snap,
                    "switchMode": effective_mode,
                    "fallbackReason": effective_fallback,
                }
            except Exception:
                rolled_back = False
                if pre_snap is not None:
                    rb = self.cred_store.restore_snapshot(pre_snap)
                    rolled_back = bool(rb.get("ok"))
                self._record_switch_failure(current_active, clean_target, now, trigger, "switch_failed", rolled_back, tx_id=tx_id)
                return {"ok": False, "reason": "switch_failed", "rolledBack": rolled_back}
            finally:
                self._release_switch_lock()
        finally:
            with self._lock:
                self._in_flight_switch = False

    def _record_switch_failure(
        self,
        from_email: str,
        to_email: str,
        at_ms: int,
        trigger: str,
        reason: str,
        rolled_back: bool,
        *,
        tx_id: str | None = None,
    ) -> None:
        with self._lock:
            store = self._load_store()
            store["switchStatus"]["lastResult"] = {
                "ok": False,
                "restartPending": False,
                "verifiedEffective": False,
                "fromEmail": from_email or None,
                "toEmail": to_email,
                "atMs": at_ms,
                "trigger": trigger,
                "rolledBack": rolled_back,
                "reason": reason,
                "error": reason,
                **({"txId": str(tx_id)} if tx_id else {}),
            }
            if tx_id:
                store["switchStatus"]["lastFailedSwitchTxId"] = str(tx_id)
            store["switchStatus"]["lastError"] = reason
            self._save_store(store)
