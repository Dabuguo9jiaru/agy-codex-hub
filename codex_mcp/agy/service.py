"""In-process AGY service orchestrating native accounts, quota refresh, smart auto-switch, and staged restarts."""

from __future__ import annotations

from datetime import datetime, timezone
import inspect
import logging
import math
from pathlib import Path
import re
import sys
import threading
import time
from typing import Any, Callable
from urllib.parse import urlencode
from uuid import uuid4

from .accounts import (
    DEFAULT_REMOTE_CLIENT_MODE,
    NativeAccountsManager,
    default_data_dir,
    evaluate_direct_refresh_policy,
    extract_weekly_bucket,
    is_remote_supported_tier,
    normalize_remote_client_mode,
)
from .auto_switch import (
    DEFAULT_LOW_QUOTA_THRESHOLD_PCT,
    AutoSwitchController,
    is_fresh_account,
    project_weekly_window,
    resolve_auto_resume_patch,
    select_auto_switch_candidate,
    sort_accounts_by_switch_order,
)
from .credentials import normalize_email
from .handoff import build_structured_handoff_prompt, resolve_model_fallback_tier, sanitize_exact_model
from .host_api import (
    connect_local_host,
    create_conversation_with_prompt,
    fetch_host_user_status,
    get_conversation,
    probe_language_server,
)
from .launcher import (
    capture_supervised_language_servers,
    relaunch_desktop_host,
    reload_desktop_service,
    resolve_desktop_executable,
    resolve_desktop_host_pid,
)
from .mobile_panel import MobilePanelServer
from .oauth_login import AgyOAuthLoginManager
from .warmup import AgyWarmupManager

_CONFIRMATION_TTL_MS = 120_000
_MAX_EPOCH_MS = 8_640_000_000_000_000
_SOURCE_FIELDS = (
    ("host_live", "hostEmail"),
    ("os_credential", "osEmail"),
    ("desktop_db", "dbEmail"),
    ("cli", "cliEmail"),
)
_POOL_LABELS = (
    ("shared_gemini_main", "Gemini"),
    ("shared_3p_pool", "Claude / GPT"),
)
_UNSAFE_TEXT_RE = re.compile(
    r"[\x00-\x1f\x7f/\\:=]|\b(?:oauth|access[_ -]?token|refresh[_ -]?token|bearer|token|secret|password|stack trace)\b"
    r"|\bya29\.|\b1\/\/|[\w-]{40}",
    re.I,
)
_ACCOUNT_ID_RE = re.compile(r"^[a-z\d_.@+-]{1,256}$", re.I | re.ASCII)


def _finite(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
        return float(val)
    return None


def _safe_label(val: Any) -> str | None:
    if isinstance(val, str) and 0 < len(val) <= 120 and not _UNSAFE_TEXT_RE.search(val):
        return val
    return None


def _safe_account_id(val: Any) -> str | None:
    if (
        isinstance(val, str)
        and _ACCOUNT_ID_RE.fullmatch(val)
        and not val.lower().startswith(("1//", "sk-", "ya29.", "eyj"))
        and (len(val) <= 64 or "@" in val)
    ):
        return val
    return None


def _handoff_url(email: str) -> str:
    return "https://accounts.google.com/AccountChooser?" + urlencode({
        "Email": email,
        "continue": "https://antigravity.google.com/",
    })


def _find_bucket(pool: dict[str, Any], *keys: str) -> dict[str, Any] | None:
    def _matches(bucket: Any) -> bool:
        return isinstance(bucket, dict) and (bucket.get("windowKey") in keys or bucket.get("windowShort") in keys)

    for cand in pool.get("buckets") or ():
        if _matches(cand):
            return cand
    if _matches(pool.get("primaryBucket")):
        return pool["primaryBucket"]
    if _matches(pool):
        return pool
    return None


def _project_window(
    bucket: dict[str, Any] | None,
    now_ms: float,
    *,
    is_weekly: bool = False,
    last_calibrated_reset_at_ms: float | None = None,
) -> dict[str, Any] | None:
    if not isinstance(bucket, dict):
        return None
    frac = _finite(bucket.get("remainingFraction"))
    pct = _finite(bucket.get("remainingPct"))
    if pct is None and frac is not None:
        pct = frac * 100.0
    reset_at = _finite(bucket.get("resetAtMs"))
    if reset_at is None:
        raw_iso = bucket.get("resetTimeIso") or bucket.get("resetTime")
        if isinstance(raw_iso, str) and raw_iso.strip():
            try:
                dt = datetime.fromisoformat(raw_iso[:-1] + "+00:00" if raw_iso.endswith("Z") else raw_iso)
                reset_at = dt.timestamp() * 1000.0
            except ValueError:
                reset_at = None
    out: dict[str, Any] = {
        "remainingPct": min(100.0, max(0.0, pct)) if pct is not None else None,
        "resetAtMs": reset_at,
        "isResetPassed": bool(reset_at <= now_ms) if reset_at is not None else bool(bucket.get("isResetPassed") is True),
    }
    if is_weekly:
        proj_input = dict(bucket)
        proj_input["resetAtMs"] = reset_at
        proj = project_weekly_window(
            proj_input,
            now_ms,
            last_calibrated_reset_at_ms=last_calibrated_reset_at_ms,
        )
        out.update(proj)
    return out


def _project_account(
    record: dict[str, Any],
    active_email: str | None,
    now_ms: float,
    *,
    include_cred: bool = False,
    allow_direct: bool | None = None,
) -> dict[str, Any] | None:
    email = normalize_email(record.get("email"))
    account_id = _safe_account_id(record.get("accountId")) or _safe_account_id(record.get("accountScopeKey"))
    if not email or not account_id:
        return None
    is_active = email == normalize_email(active_email)
    has_refresh = bool(record.get("hasRefreshToken") is True or (record.get("credential") or {}).get("refreshToken"))
    block_reason: str | None = None
    if is_active:
        block_reason = "already_active"
    elif record.get("suspended"):
        block_reason = "suspended"
    elif record.get("authInvalid"):
        block_reason = "auth_invalid"
    elif not has_refresh:
        block_reason = "missing_refresh_token"

    last_cal = _finite(record.get("lastCalibratedResetAtMs"))
    pools: list[dict[str, Any]] = []
    raw_pools = (record.get("quotaSnapshot") or {}).get("pools") if isinstance(record.get("quotaSnapshot"), dict) else None
    anchors = record.get("weeklyAnchors") if isinstance(record.get("weeklyAnchors"), dict) else {}
    for pool_key, label in _POOL_LABELS:
        found = next((p for p in (raw_pools or ()) if isinstance(p, dict) and p.get("poolKey") == pool_key), None)
        weekly_bucket = extract_weekly_bucket(record, pool_key)
        if found is None and weekly_bucket is None and pool_key not in anchors:
            continue
        pools.append({
            "poolKey": pool_key,
            "label": label,
            "fiveHour": _project_window(_find_bucket(found, "5h"), now_ms) if found is not None else None,
            "weekly": _project_window(
                weekly_bucket,
                now_ms,
                is_weekly=True,
                last_calibrated_reset_at_ms=last_cal,
            ),
        })

    out: dict[str, Any] = {
        "accountId": account_id,
        "email": email,
        "name": _safe_label(record.get("name")),
        "tierLabel": _safe_label(record.get("tierName") or record.get("tierId")),
        "isActive": is_active,
        "switchable": block_reason is None,
        "switchBlockReason": block_reason,
        "quotaUpdatedAtMs": _finite(record.get("lastQuotaUpdatedAtMs")),
        "mobileReady": bool(record.get("mobileReady")),
        "autoSwitchEnabled": record.get("autoSwitchEnabled") is not False,
        "remoteSupported": (
            record["remoteSupported"]
            if isinstance(record.get("remoteSupported"), bool)
            else is_remote_supported_tier(record.get("tierId"), record.get("tierName"))
        ),
        "pools": pools,
    }
    if allow_direct is not None:
        pol = evaluate_direct_refresh_policy(
            record,
            is_active=is_active,
            allow_direct=allow_direct,
            now_ms=now_ms,
            backoff_until_ms=_finite(record.get("backoffUntilMs")) or 0.0,
        )
        out["directRefreshPolicy"] = {
            "eligible": bool(pol["eligible"]),
            "reason": str(pol["reason"]),
            "nextEligibleAtMs": pol.get("nextEligibleAtMs"),
        }
    if include_cred:
        out["hasRefreshToken"] = has_refresh
    return out


def _project_active(detected: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    det_email = normalize_email(detected.get("email"))
    email = det_email or normalize_email(state.get("activeAccountEmail"))
    if not email:
        return {"email": None, "source": "none"}
    sources = detected.get("sources") if isinstance(detected.get("sources"), dict) else {}
    for src_name, field_name in _SOURCE_FIELDS:
        if det_email and normalize_email(sources.get(field_name)) == det_email:
            return {"email": email, "source": src_name}
    return {"email": email, "source": "store_cached"}


def _project_switch_state(state: dict[str, Any]) -> dict[str, Any]:
    last = (state.get("switchStatus") or {}).get("lastResult")
    target = normalize_email(state.get("pendingRestartTargetEmail")) or normalize_email(last.get("toEmail") if isinstance(last, dict) else "")
    mode_extra: dict[str, Any] = {}
    if isinstance(last, dict):
        if last.get("switchMode") in {"service_reload", "full_restart"}:
            mode_extra["switchMode"] = last["switchMode"]
        if "fallbackReason" in last:
            mode_extra["fallbackReason"] = last.get("fallbackReason")
    if state.get("pendingRestartTargetEmail") or (isinstance(last, dict) and last.get("restartPending")):
        return {"status": "restart_pending", "targetEmail": target or None, "rollback": "not_needed", "messageCode": None, **mode_extra}
    if isinstance(last, dict) and last.get("ok") is True and last.get("verifiedEffective") is True:
        return {"status": "verified", "targetEmail": target or None, "rollback": "not_needed", "messageCode": None, **mode_extra}
    if isinstance(last, dict) and last.get("ok") is False:
        rb = "reported_restored" if last.get("rolledBack") is True else ("unconfirmed" if last.get("rolledBack") is False else "not_needed")
        code = last.get("reason") or "switch_failed"
        return {"status": "failed", "targetEmail": target or None, "rollback": rb, "messageCode": code, **mode_extra}
    return {"status": "idle", "targetEmail": None, "rollback": "not_needed", "messageCode": None}


def _safe_reset_ms(window: dict[str, Any] | None, now_ms: float) -> int | None:
    if not isinstance(window, dict):
        return None
    val = _finite(window.get("resetAtMs"))
    if val is None or val <= now_ms or abs(val) > _MAX_EPOCH_MS:
        return None
    return int(round(val))


def _project_offload_advice(
    active: dict[str, Any],
    accounts: list[dict[str, Any]],
    now_ms: float,
    max_age_ms: float,
    *,
    direct_backup_query_enabled: bool,
    low_quota_threshold_pct: float,
    require_mobile_ready: bool = False,
) -> dict[str, Any]:
    fresh = [acc for acc in accounts if is_fresh_account(acc, now_ms, max_age_ms)]
    active_acc = next((acc for acc in fresh if acc.get("isActive")), None)
    gemini = next((p for p in (active_acc.get("pools") if active_acc else ()) if p.get("poolKey") == "shared_gemini_main"), None)
    secondary = next((p for p in (active_acc.get("pools") if active_acc else ()) if p.get("poolKey") == "shared_3p_pool"), None)

    g5 = _finite((gemini.get("fiveHour") or {}).get("remainingPct")) if gemini else None
    g7 = _finite((gemini.get("weekly") or {}).get("remainingPct")) if gemini else None
    s5 = _finite((secondary.get("fiveHour") or {}).get("remainingPct")) if secondary else None
    s7 = _finite((secondary.get("weekly") or {}).get("remainingPct")) if secondary else None

    has_standby = select_auto_switch_candidate(
        accounts,
        active.get("email"),
        now_ms,
        direct_backup_query_enabled=direct_backup_query_enabled,
        low_quota_threshold_pct=low_quota_threshold_pct,
        max_candidate_age_ms=max_age_ms,
        require_mobile_ready=require_mobile_ready,
    ) is not None

    def _usable(win: dict[str, Any] | None) -> bool:
        pct = _finite(win.get("remainingPct")) if isinstance(win, dict) else None
        return pct is not None and (pct > 0 or win.get("isResetPassed") is True)

    secondary_usable = bool(secondary and _usable(secondary.get("fiveHour")) and _usable(secondary.get("weekly")))

    status = "unknown"
    limiting_pool: str | None = None
    limiting_window: str | None = None
    resets_at_ms: int | None = None
    resets_at_iso: str | None = None
    seconds_until_reset: int | None = None
    resume_wait_sec: int | None = None

    active_5h = gemini.get("fiveHour") if (gemini and isinstance(gemini.get("fiveHour"), dict) and g5 is not None and not gemini["fiveHour"].get("isResetPassed")) else None
    active_7d = gemini.get("weekly") if (gemini and isinstance(gemini.get("weekly"), dict) and g7 is not None and not gemini["weekly"].get("isResetPassed")) else None
    known = [float(w["remainingPct"]) for w in (active_5h, active_7d) if w is not None]
    if known:
        lowest = min(known)
        if lowest <= low_quota_threshold_pct:
            exhausted = lowest <= 0
            status = "standby_available" if has_standby else ("exhausted_no_standby" if exhausted else "low_no_standby")
            limiting_pool = "gemini"
            five_ex = active_5h is not None and float(active_5h["remainingPct"]) <= 0
            week_ex = active_7d is not None and float(active_7d["remainingPct"]) <= 0
            r5 = _safe_reset_ms(active_5h, now_ms)
            r7 = _safe_reset_ms(active_7d, now_ms)
            picked_reset: int | None = None
            if five_ex and week_ex:
                if r5 is not None and r7 is not None:
                    limiting_window, picked_reset = ("5h", r5) if r5 > r7 else ("weekly", r7)
                else:
                    limiting_window, picked_reset = "weekly", None
            elif week_ex:
                limiting_window, picked_reset = "weekly", r7
            elif five_ex:
                limiting_window, picked_reset = "5h", r5
            else:
                weekly_limiting = active_7d is not None and (active_5h is None or float(active_7d["remainingPct"]) <= float(active_5h["remainingPct"]))
                limiting_window, picked_reset = ("weekly", r7) if weekly_limiting else ("5h", r5)
            if picked_reset is not None:
                resets_at_ms = picked_reset
                resets_at_iso = datetime.fromtimestamp(picked_reset / 1000.0, tz=timezone.utc).isoformat().replace("+00:00", "Z")
                seconds_until_reset = max(0, int(round((picked_reset - now_ms) / 1000.0)))
                resume_wait_sec = max(30, seconds_until_reset + 30)
        else:
            status = "healthy"

    return {
        "status": status,
        "geminiFiveHourPct": g5,
        "geminiWeeklyPct": g7,
        "hasEligibleStandby": has_standby,
        "secondaryPoolUsable": secondary_usable,
        "recommendedStrategy": None,
        "thresholdPct": low_quota_threshold_pct,
        "limitingPool": limiting_pool,
        "limitingWindow": limiting_window,
        "resetsAtMs": resets_at_ms,
        "resetsAtIso": resets_at_iso,
        "secondsUntilReset": seconds_until_reset,
        "resumeWaitSec": resume_wait_sec,
        "secondaryFiveHourPct": s5,
        "secondaryWeeklyPct": s7,
    }


class AgyService:
    """Native in-process AGY service backing `agy-app-*` MCP tools and background auto-switching."""

    def __init__(
        self,
        *,
        data_dir: Path | str | None = None,
        is_codex_busy: Callable[[], bool] = lambda: False,
        reserve_restart: Callable[[str], bool] | None = None,
        release_restart: Callable[[str], None] | None = None,
        accounts_manager: NativeAccountsManager | None = None,
        connect_host_fn: Callable[[], Any] | None = None,
        resolve_executable_fn: Callable[[], str] | None = None,
        get_host_pid_fn: Callable[[str | None], int | None] | None = None,
        relaunch_fn: Callable[..., dict[str, Any]] | None = None,
        capture_services_fn: Callable[..., dict[str, Any] | None] | None = None,
        reload_service_fn: Callable[..., dict[str, Any]] | None = None,
        now_ms_fn: Callable[[], int] | None = None,
        max_candidate_age_ms: float = 300_000,
        oauth_login_manager: AgyOAuthLoginManager | None = None,
        warmup_manager: AgyWarmupManager | None = None,
        on_conversation_resumed: Callable[[str, str], Any] | None = None,
        brain_dir: Path | str | None = None,
    ) -> None:
        self.data_dir = Path(data_dir) if data_dir is not None else default_data_dir()
        self._is_codex_busy = is_codex_busy
        self._reserve_restart = reserve_restart
        self._release_restart = release_restart
        self._on_conversation_resumed = on_conversation_resumed
        self._brain_dir = Path(brain_dir) if brain_dir is not None else None
        self._connect_host = connect_host_fn or connect_local_host
        self._resolve_executable = resolve_executable_fn or resolve_desktop_executable
        self._get_host_pid = get_host_pid_fn or resolve_desktop_host_pid
        self._relaunch = relaunch_fn or relaunch_desktop_host
        self._capture_services = capture_services_fn or capture_supervised_language_servers
        self._reload_service = reload_service_fn or reload_desktop_service
        self._now_ms = now_ms_fn or (lambda: int(time.time() * 1000))
        self._max_candidate_age_ms = max_candidate_age_ms

        self.manager = accounts_manager or NativeAccountsManager(
            data_dir=self.data_dir,
            connect_host_fn=self._connect_host,
            get_host_pid_fn=lambda: self._get_host_pid(None),
            now_ms_fn=self._now_ms,
        )
        self._op_lock = threading.RLock()
        self._manual_busy = False
        self._confirmations: dict[str, dict[str, Any]] = {}
        self._staged_restarts: dict[str, dict[str, Any]] = {}
        self.oauth_login_manager = oauth_login_manager or AgyOAuthLoginManager(
            on_enroll=self.manager.enroll_oauth_account,
            prefer_unified_fn=self.manager.cred_store.is_unified_session_active,
            now_ms_fn=self._now_ms,
        )

        self.auto_switch = AutoSwitchController(
            data_dir=self.data_dir,
            read_overview=self._automation_view,
            probe_trajectories=self._probe_trajectories,
            read_host_quota=self._read_host_quota_account,
            commit_switch=self._commit_auto_switch,
            capture_resume_context=self._capture_resume_context,
            dispatch_auto_resume=self._dispatch_auto_resume,
            read_switch_status=lambda: self.manager.get_overview_state().get("switchStatus"),
            is_manual_busy=lambda: self._manual_busy,
            is_codex_busy=self._is_codex_busy,
            on_needs_refresh=self._calibrate_single_assumed_reset_candidate,
            now_ms_fn=self._now_ms,
            max_candidate_age_ms=self._max_candidate_age_ms,
        )
        self.warmup = warmup_manager or AgyWarmupManager(
            data_dir=self.data_dir,
            connect_host_fn=self._connect_host,
        )
        self.mobile_panel = MobilePanelServer(
            get_overview=lambda: self.get_overview(include_auto_switch=True),
            refresh_quota=lambda aid: self.refresh_quota(account_id=aid),
            set_settings=self.set_auto_switch,
            switch_account=lambda aid, cid: self.switch_account(account_id=aid, confirmation_id=cid),
            finish_restart=lambda rid, go: self.finish_restart(rid, go=go),
            is_codex_busy=self._is_codex_busy,
            now_ms_fn=self._now_ms,
        )

    def start_background(self) -> None:
        self.auto_switch.start()
        self.warmup.start_scheduler()

    def close(self) -> None:
        self.mobile_panel.close()
        self.oauth_login_manager.close()
        self.warmup.stop_scheduler()
        self.auto_switch.close()
        with self._op_lock:
            for release_id in list(self._staged_restarts):
                self.finish_restart(release_id, go=False)

    def _calibrate_single_assumed_reset_candidate(self) -> None:
        """On-demand low-risk calibration: verify AT MOST ONE top-ranked reset-passed standby."""
        state = self.manager.get_overview_state()
        if state.get("directBackupQueryEnabled") is not True:
            return
        active_email = state.get("activeAccountEmail")
        now = float(self._now_ms())
        threshold = float(self.auto_switch._config.get("lowQuotaThresholdPct", DEFAULT_LOW_QUOTA_THRESHOLD_PCT))
        projected = [
            acc
            for rec in state.get("accounts") or ()
            if (acc := _project_account(rec, active_email, now, allow_direct=True)) is not None
        ]
        mobile_guard_enabled = state.get("mobileRemoteGuardEnabled") is True
        ordered = sort_accounts_by_switch_order(
            projected, active_email, now, low_quota_threshold_pct=threshold, require_mobile_ready=mobile_guard_enabled,
        )
        eligible_pool = (
            [a for a in ordered if a.get("mobileReady") is True and a.get("remoteSupported", True) is not False]
            if mobile_guard_enabled
            else ordered
        )
        if any(a.get("switchGroup") == "ready" for a in eligible_pool):
            return
        for cand in eligible_pool:
            if cand.get("switchGroup") != "assumed_reset":
                continue
            pol = cand.get("directRefreshPolicy") or {}
            if pol.get("eligible") is True and pol.get("reason") == "weekly_reset_due":
                self.manager.refresh_account_quota(cand["email"], manual=False, force=False)
                return

    def _automation_view(self) -> dict[str, Any]:
        detected = self.manager.detect_current_active_account()
        state = self.manager.get_overview_state()
        active = _project_active(detected, state)
        now = float(self._now_ms())
        direct_enabled = state.get("directBackupQueryEnabled") is True
        threshold = float(self.auto_switch._config.get("lowQuotaThresholdPct", DEFAULT_LOW_QUOTA_THRESHOLD_PCT))
        accounts = [
            acc
            for rec in state.get("accounts") or ()
            if (acc := _project_account(rec, active["email"], now, include_cred=True, allow_direct=direct_enabled)) is not None
        ]
        mobile_guard_enabled = state.get("mobileRemoteGuardEnabled") is True
        accounts = sort_accounts_by_switch_order(
            accounts, active["email"], now, low_quota_threshold_pct=threshold, require_mobile_ready=mobile_guard_enabled,
        )
        return {
            "active": active,
            "accounts": accounts,
            "directBackupQueryEnabled": direct_enabled,
            "mobileRemoteGuardEnabled": mobile_guard_enabled,
            "switchPending": bool(self._staged_restarts) or _project_switch_state(state)["status"] == "restart_pending",
        }

    def _probe_trajectories(self, **kwargs: Any) -> dict[str, Any]:
        client = self._connect_host()
        return probe_language_server(client, **kwargs)

    def _read_host_quota_account(self, view: dict[str, Any]) -> dict[str, Any] | None:
        active_email = normalize_email((view.get("active") or {}).get("email"))
        if not active_email:
            return None
        self.manager.refresh_account_quota(active_email, manual=False, force=True)
        state = self.manager.get_overview_state()
        rec = next((r for r in state.get("accounts") or () if normalize_email(r.get("email")) == active_email), None)
        return _project_account(rec, active_email, float(self._now_ms())) if rec else None

    def _capture_resume_context(self, observation: dict[str, Any]) -> dict[str, Any] | None:
        cascade_id = observation.get("cascadeId")
        if not cascade_id:
            return None
        source = get_conversation(self._connect_host(), cascade_id)
        if not source or source.get("id") != cascade_id or not source.get("updateTime"):
            return None
        obs_model = observation.get("model")
        ctx: dict[str, Any] = {
            "sourceConversationId": cascade_id,
            "sourceUpdateTime": source["updateTime"],
            "projectId": source.get("projectId"),
            "environmentId": source.get("environmentId"),
            "title": (source.get("title") or source.get("summary") or "")[:120],
            "lastUserPrompt": (observation.get("lastUserPrompt") or "")[:400],
            "model": resolve_model_fallback_tier(obs_model),
        }
        exact_model = sanitize_exact_model(obs_model)
        if exact_model:
            ctx["exactModel"] = exact_model
        return ctx

    def _dispatch_auto_resume(self, pending: dict[str, Any]) -> dict[str, Any]:
        client = connect_local_host(allow_env=False) if self._connect_host is connect_local_host else self._connect_host()
        if fetch_host_user_status(client)["email"] != pending["targetEmail"]:
            return {"status": "skipped", "reason": "target_account_mismatch"}
        source_id = pending["sourceConversationId"]
        source = get_conversation(client, source_id)
        if (
            not source or source.get("id") != source_id or source.get("runState") == "RUN_STATE_RUNNING"
            or source.get("updateTime") != pending["sourceUpdateTime"]
        ):
            return {"status": "skipped", "reason": "already_resumed_or_changed"}
        prompt, primary_model, fallback_model = build_structured_handoff_prompt(
            pending, brain_dir=self._brain_dir,
        )
        result = create_conversation_with_prompt(
            prompt,
            client=client,
            project_id=pending.get("projectId"),
            environment_id=pending.get("environmentId"),
            title=f"续跑 · {pending.get('title') or source_id}"[:120],
            tags=["agy-auto-resume"],
            model=primary_model,
            fallback_model=fallback_model,
            env={},
        )
        if not result.get("launched") or not result.get("conversation_id"):
            return {"status": "failed", "reason": "create_conversation_failed"}
        resumed_id = result["conversation_id"]
        if self._on_conversation_resumed is not None:
            try:
                self._on_conversation_resumed(source_id, resumed_id)
            except Exception as exc:
                logging.getLogger(__name__).warning(
                    "AGY auto-resume session override clone failed: %s", type(exc).__name__
                )
        return {"status": "dispatched", "resumedConversationId": resumed_id}

    def _commit_auto_switch(self, req: dict[str, Any]) -> dict[str, Any]:
        check_id = f"agy-auto-{uuid4().hex[:12]}"
        reserved = False
        if self._reserve_restart is not None:
            if self._reserve_restart(check_id) is not True:
                return {"status": "blocked", "reason": "deferred_codex_busy"}
            reserved = True
        elif self._is_codex_busy():
            return {"status": "blocked", "reason": "deferred_codex_busy"}

        try:
            res, release_id = self._perform_switch(
                req["accountId"],
                trigger="auto",
                pre_commit_check=req.get("check"),
                on_commit=req.get("onCommit"),
            )
            if res.get("status") == "restart_scheduled" and release_id:
                if not self.finish_restart(release_id, go=True):
                    return {"status": "failed", "reason": "switch_failed"}
            return res
        finally:
            if reserved and self._release_restart is not None:
                self._release_restart(check_id)

    def _perform_switch(
        self,
        account_id: str,
        *,
        confirmation_id: str | None = None,
        trigger: str = "manual",
        pre_commit_check: Callable[[Callable[[], dict[str, Any]], str], str | None] | None = None,
        on_commit: Callable[..., bool] | None = None,
    ) -> tuple[dict[str, Any], str | None]:
        now = self._now_ms()
        for cid, entry in list(self._confirmations.items()):
            if entry["expiresAtMs"] <= now:
                self._confirmations.pop(cid, None)

        state = self.manager.get_overview_state()
        target_rec = next(
            (r for r in state.get("accounts") or () if r.get("accountScopeKey") == account_id or normalize_email(r.get("email")) == normalize_email(account_id)),
            None,
        )
        if target_rec is None:
            return self._switch_result("blocked", "account_not_found"), None
        target_email = normalize_email(target_rec.get("email"))

        active_email = normalize_email(state.get("activeAccountEmail"))
        if target_email == active_email:
            return self._switch_result("already_active", "already_active", targetEmail=target_email, handoffUrl=_handoff_url(target_email)), None

        confirmed_without_backup = False
        if confirmation_id:
            entry = self._confirmations.pop(confirmation_id, None)
            if not entry or entry["accountId"] != target_rec["accountScopeKey"] or entry["expiresAtMs"] <= now:
                return self._switch_result("blocked", "invalid_confirmation_id", targetEmail=target_email), None
            confirmed_without_backup = True

        executable = self._resolve_executable()
        if not executable or (executable != "antigravity" and not Path(executable).exists()):
            return self._switch_result("failed", "desktop_executable_not_found", targetEmail=target_email), None

        host_pid = self._get_host_pid(executable)
        release_id = str(uuid4())
        tx_id = uuid4().hex[:12]

        desired_mode = "full_restart"
        fallback_reason: str | None = None
        host_snapshot: dict[str, Any] | None = None
        remote_guard_full_restart = (
            self.manager.get_mobile_remote_guard_enabled()
            and self.manager.get_remote_prefer_full_restart()
        )
        if not self.manager.get_seamless_reload_enabled():
            fallback_reason = "disabled"
        elif remote_guard_full_restart:
            fallback_reason = "remote_guard_full_restart"
        elif sys.platform != "win32" and self._reload_service is reload_desktop_service:
            fallback_reason = "unsupported_platform"
        elif self.manager.is_seamless_reload_in_cooldown():
            fallback_reason = "cooldown"
        else:
            host_snapshot = self._capture_services(host_pid=host_pid, known_executable=executable)
            if isinstance(host_snapshot, dict) and host_snapshot.get("services"):
                desired_mode = "service_reload"
                snap_host_pid = host_snapshot.get("hostPid")
                if isinstance(snap_host_pid, int) and snap_host_pid > 0:
                    host_pid = snap_host_pid
            else:
                fallback_reason = "no_supervised_service" if host_pid else "host_pid_unavailable"

        def _pre_check_wrapper(phase: str) -> dict[str, Any] | None:
            if pre_commit_check is None:
                return None
            reason = pre_commit_check(self._automation_view, phase)
            if reason:
                return {"ok": False, "deferred": reason in {"generation_in_progress", "idle_unverified", "idle_required"}, "reason": reason}
            return None

        staged_called = False
        prev_pin = self.auto_switch.current_manual_pin()

        def _stage_restart() -> dict[str, Any]:
            nonlocal staged_called
            if on_commit is not None:
                try:
                    inspect.signature(on_commit).bind(tx_id)
                except TypeError:
                    committed = on_commit()
                else:
                    committed = on_commit(tx_id)
                if committed is False:
                    return {"ok": False, "reason": "switch_failed"}
            staged_called = True
            self._staged_restarts[release_id] = {
                "execPath": executable,
                "delayMs": 0 if trigger == "auto" else (450 if desired_mode == "service_reload" else 600),
                "targetEmail": target_email,
                "trigger": trigger,
                "switchMode": desired_mode,
                "fallbackReason": fallback_reason,
                "txId": tx_id,
                "hostSnapshot": host_snapshot,
            }
            return {"ok": True}

        switch_res = self.manager.switch_active_account(
            target_email,
            trigger=trigger,
            warn_if_active_unrecoverable=(trigger == "manual"),
            confirm_without_backup=confirmed_without_backup,
            pre_commit_check=_pre_check_wrapper,
            restart_client=_stage_restart,
            host_pid=host_pid,
            switch_mode=desired_mode,
            fallback_reason=fallback_reason,
            service_pids=[int(s["pid"]) for s in (host_snapshot.get("services") or ())] if host_snapshot else None,
            tx_id=tx_id,
        )

        if switch_res.get("requiresConfirm"):
            new_cid = str(uuid4())
            self._confirmations[new_cid] = {
                "accountId": target_rec["accountScopeKey"],
                "expiresAtMs": now + _CONFIRMATION_TTL_MS,
            }
            return self._switch_result(
                "confirmation_required",
                "active_account_missing_credential",
                targetEmail=target_email,
                confirmationId=new_cid,
            ), None

        if switch_res.get("ok") and switch_res.get("restartPending") and staged_called:
            effective_mode = switch_res.get("switchMode") or desired_mode
            effective_fallback = switch_res.get("fallbackReason", fallback_reason)
            expected_pin = normalize_email(target_email) if (on_commit is None and trigger == "manual") else None
            if release_id in self._staged_restarts:
                self._staged_restarts[release_id]["switchMode"] = effective_mode
                self._staged_restarts[release_id]["fallbackReason"] = effective_fallback
                self._staged_restarts[release_id]["fromEmail"] = switch_res.get("fromEmail") or active_email or ""
                self._staged_restarts[release_id]["preSnapshot"] = switch_res.get("preSnapshot")
                self._staged_restarts[release_id]["prevManualPinnedEmail"] = prev_pin
                self._staged_restarts[release_id]["committedManualPinnedEmail"] = expected_pin
            if on_commit is None:
                self.auto_switch.record_commit(target_email, manual=(trigger == "manual"))
            return self._switch_result(
                "restart_scheduled",
                None,
                targetEmail=target_email,
                handoffUrl=_handoff_url(target_email),
                switchMode=effective_mode,
                fallbackReason=effective_fallback,
            ), release_id

        self._staged_restarts.pop(release_id, None)
        reason = switch_res.get("reason") or "switch_failed"
        rb = "reported_restored" if switch_res.get("rolledBack") is True else ("unconfirmed" if switch_res.get("rolledBack") is False else "not_needed")
        blocked_reasons = {
            "account_not_found", "account_suspended", "target_auth_invalid", "missing_target_refresh_token",
            "concurrent_in_flight", "restart_pending", "generation_in_progress", "switch_lock_busy",
            "source_account_changed", "deferred_codex_busy", "idle_required", "idle_unverified",
            "quota_block_recovered", "target_not_eligible",
        }
        status = "blocked" if reason in blocked_reasons else "failed"
        return self._switch_result(status, reason, targetEmail=target_email, rollback=rb), None

    def _switch_result(self, status: str, reason: str | None = None, **fields: Any) -> dict[str, Any]:
        return {
            "schemaVersion": 1,
            "status": status,
            "reason": reason,
            "targetEmail": None,
            "handoffUrl": None,
            "confirmationId": None,
            "rollback": "not_needed",
            **fields,
        }

    def _compensate_restart(self, staged: dict[str, Any], reason: str) -> None:
        rolled_back = False
        snapshot = staged.get("preSnapshot")
        if snapshot is not None:
            try:
                try:
                    restored = self.manager.cred_store.restore_snapshot(snapshot)
                finally:
                    self.manager._invalidate_os_cache()
                rolled_back = bool(restored.get("ok"))
            except Exception:
                rolled_back = False
        if rolled_back or snapshot is None:
            self.auto_switch.restore_manual_pin(
                staged.get("prevManualPinnedEmail"),
                expected_current=staged.get("committedManualPinnedEmail"),
            )
        self.manager._record_switch_failure(
            str(staged.get("fromEmail") or ""), staged["targetEmail"], self._now_ms(),
            staged.get("trigger") or "manual", reason, rolled_back,
            tx_id=str(staged.get("txId") or "") or None,
        )

    def finish_restart(self, release_id: str, *, go: bool = True) -> bool:
        # Only the caller consuming this release may launch or compensate it.
        with self._op_lock:
            staged = self._staged_restarts.pop(release_id, None)
            if staged is None:
                return False
            if not go:
                self._compensate_restart(staged, "switch_aborted")
                return True
            try:
                if staged.get("switchMode") == "service_reload" and isinstance(staged.get("hostSnapshot"), dict):
                    reload_res = self._reload_service(
                        state_dir=self.data_dir,
                        host_snapshot=staged["hostSnapshot"],
                        tx_id=str(staged.get("txId") or release_id),
                        exec_path=staged["execPath"],
                        delay_ms=staged["delayMs"],
                    )
                    if reload_res.get("ok"):
                        self.manager.record_seamless_reload_attempt()
                        return True
                    if reload_res.get("fallbackToFullRestart"):
                        fb_reason = reload_res.get("reason") or "breakaway_unavailable"
                        self.manager.update_pending_switch_mode("full_restart", fb_reason)
                    else:
                        self._compensate_restart(staged, reload_res.get("reason") or "worker_stage_failed")
                        return False
                res = self._relaunch(
                    state_dir=self.data_dir,
                    exec_path=staged["execPath"],
                    delay_ms=staged["delayMs"],
                )
                if res.get("ok"):
                    return True
                reason = res.get("reason") or "switch_failed"
            except Exception:
                reason = "switch_failed"
            self._compensate_restart(staged, reason)
            return False

    # --- Public Tool Handlers ---

    def get_overview(self, *, include_auto_switch: bool = False, allow_auto_resume: bool = True) -> dict[str, Any]:
        with self._op_lock:
            detected = self.manager.detect_current_active_account()
            state = self.manager.get_overview_state()
            active = _project_active(detected, state)
            now = float(self._now_ms())
            direct_enabled = state.get("directBackupQueryEnabled") is True
            threshold = float(self.auto_switch._config.get("lowQuotaThresholdPct", DEFAULT_LOW_QUOTA_THRESHOLD_PCT))
            accounts = [
                acc
                for rec in state.get("accounts") or ()
                if (acc := _project_account(rec, active["email"], now, allow_direct=direct_enabled)) is not None
            ]
            active_acc = next((a for a in accounts if a["isActive"]), None)
            if active["source"] == "host_live" and active["email"] and (
                active_acc is None or not is_fresh_account(active_acc, now, 60_000)
            ):
                if self.manager.refresh_account_quota(active["email"], manual=False, force=False).get("ok"):
                    now = float(self._now_ms())
                    state = self.manager.get_overview_state()
                    accounts = [
                        acc
                        for rec in state.get("accounts") or ()
                        if (acc := _project_account(rec, active["email"], now, allow_direct=direct_enabled)) is not None
                    ]
            mobile_guard_enabled = state.get("mobileRemoteGuardEnabled") is True
            accounts = sort_accounts_by_switch_order(
                accounts, active["email"], now, low_quota_threshold_pct=threshold, require_mobile_ready=mobile_guard_enabled,
            )

            auto_accounts = [
                acc
                for rec in state.get("accounts") or ()
                if (acc := _project_account(rec, active["email"], now, include_cred=True, allow_direct=direct_enabled)) is not None
            ]
            auto_accounts = sort_accounts_by_switch_order(
                auto_accounts, active["email"], now, low_quota_threshold_pct=threshold, require_mobile_ready=mobile_guard_enabled,
            )
            remote_client_mode = normalize_remote_client_mode(state.get("remoteClientMode"))
            remote_prefer_full = state.get("remotePreferFullRestart") is True
            auto_view = {
                "active": active,
                "accounts": auto_accounts,
                "directBackupQueryEnabled": direct_enabled,
                "mobileRemoteGuardEnabled": mobile_guard_enabled,
                "switchPending": bool(self._staged_restarts) or _project_switch_state(state)["status"] == "restart_pending",
            }
            self.auto_switch.observe_overview(auto_view, allow_auto_resume=allow_auto_resume)
            auto_state = self.auto_switch.state(auto_view)
            offload = _project_offload_advice(
                active,
                accounts,
                now,
                self._max_candidate_age_ms,
                direct_backup_query_enabled=direct_enabled,
                low_quota_threshold_pct=auto_state["lowQuotaThresholdPct"],
                require_mobile_ready=mobile_guard_enabled,
            )
            payload: dict[str, Any] = {
                "schemaVersion": 1,
                "engineMode": "native",
                "viewerAvailable": True,
                "viewerError": None,
                "viewerVersion": None,
                "directBackupQueryEnabled": direct_enabled,
                "seamlessReloadEnabled": state.get("seamlessReloadEnabled") is not False,
                "remoteClientMode": remote_client_mode,
                "mobileRemoteGuardEnabled": mobile_guard_enabled,
                "remotePreferFullRestart": remote_prefer_full,
                "active": active,
                "accounts": accounts,
                "switchState": _project_switch_state(state),
                "offloadAdvice": offload,
                "warmup": self.warmup.get_status(),
            }
            if include_auto_switch:
                payload["autoSwitch"] = auto_state
            return payload

    def refresh_quota(self, *, account_id: str) -> dict[str, Any]:
        with self._op_lock:
            self._manual_busy = True
            try:
                res = self.manager.refresh_account_quota(account_id, manual=True, force=True)
                state = self.manager.get_overview_state()
                active_email = state.get("activeAccountEmail")
                now = float(self._now_ms())
                rec = next(
                    (
                        r
                        for r in state.get("accounts") or ()
                        if r.get("accountScopeKey") == account_id or normalize_email(r.get("email")) == normalize_email(account_id)
                    ),
                    None,
                )
                projected = _project_account(
                    rec,
                    active_email,
                    now,
                    allow_direct=state.get("directBackupQueryEnabled") is True,
                ) if rec else None
                if res.get("ok"):
                    status = "updated" if res.get("updated") else "unchanged"
                    reason = None
                elif res.get("blockedByPolicy"):
                    status, reason = "blocked", "direct_query_disabled"
                elif res.get("rateLimited"):
                    status, reason = "backoff", "rate_limited_429"
                elif res.get("skippedByPolicy"):
                    status, reason = "skipped", res.get("reason") or "cycle_cache_valid"
                elif res.get("staleDiscarded"):
                    status, reason = "skipped", "stale_discarded"
                else:
                    reason = res.get("reason") or "refresh_failed"
                    status = "blocked" if reason in {"account_not_found", "account_suspended", "auth_invalid", "missing_target_refresh_token"} else "failed"
                return {
                    "schemaVersion": 1,
                    "accountId": projected["accountId"] if projected else "",
                    "status": status,
                    "reason": reason,
                    "retryAtMs": _finite(res.get("retryAtMs")),
                    "account": projected,
                }
            finally:
                self._manual_busy = False

    def switch_account(self, *, account_id: str, confirmation_id: str | None = None) -> tuple[dict[str, Any], str | None]:
        with self._op_lock:
            self._manual_busy = True
            try:
                return self._perform_switch(account_id, confirmation_id=confirmation_id, trigger="manual")
            finally:
                self._manual_busy = False

    def set_auto_switch(self, args: dict[str, Any]) -> dict[str, Any]:
        with self._op_lock:
            # Validate resume-mode conflicts fail-loud BEFORE mutating any settings or account flags.
            resolved_resume_mode = resolve_auto_resume_patch(args)
            direct_saved: bool | None = None
            seamless_saved: bool | None = None
            remote_mode_saved: str | None = None
            remote_guard_saved: bool | None = None
            remote_full_saved: bool | None = None
            updated_mobile_ready: dict[str, Any] | None = None
            updated_auto_switch: dict[str, Any] | None = None
            settings_patch: dict[str, Any] = {}
            if isinstance(args.get("directBackupQueryEnabled"), bool):
                settings_patch["directBackupQueryEnabled"] = args["directBackupQueryEnabled"]
            if isinstance(args.get("seamlessReloadEnabled"), bool):
                settings_patch["seamlessReloadEnabled"] = args["seamlessReloadEnabled"]
            if isinstance(args.get("remoteClientMode"), str):
                settings_patch["remoteClientMode"] = args["remoteClientMode"]
            if isinstance(args.get("mobileRemoteGuardEnabled"), bool):
                settings_patch["mobileRemoteGuardEnabled"] = args["mobileRemoteGuardEnabled"]
            if isinstance(args.get("remotePreferFullRestart"), bool):
                settings_patch["remotePreferFullRestart"] = args["remotePreferFullRestart"]
            if settings_patch:
                res = self.manager.save_settings(settings_patch)
                if "directBackupQueryEnabled" in settings_patch:
                    direct_saved = res.get("directBackupQueryEnabled") is True
                if "seamlessReloadEnabled" in settings_patch:
                    seamless_saved = res.get("seamlessReloadEnabled") is not False
                if "remoteClientMode" in settings_patch:
                    remote_mode_saved = normalize_remote_client_mode(res.get("remoteClientMode"))
                if "mobileRemoteGuardEnabled" in settings_patch:
                    remote_guard_saved = res.get("mobileRemoteGuardEnabled") is True
                if "remotePreferFullRestart" in settings_patch:
                    remote_full_saved = res.get("remotePreferFullRestart") is True
            if isinstance(args.get("mobileReadyAccountId"), str) and isinstance(args.get("mobileReady"), bool):
                mr_res = self.manager.set_account_mobile_ready(args["mobileReadyAccountId"], args["mobileReady"])
                if mr_res.get("ok"):
                    updated_mobile_ready = {
                        "accountId": mr_res["accountId"],
                        "email": mr_res["email"],
                        "mobileReady": bool(mr_res["mobileReady"]),
                    }
            if isinstance(args.get("autoSwitchAccountId"), str) and isinstance(args.get("autoSwitchEnabled"), bool):
                as_res = self.manager.set_account_auto_switch_enabled(
                    args["autoSwitchAccountId"], args["autoSwitchEnabled"],
                )
                if as_res.get("ok"):
                    updated_auto_switch = {
                        "accountId": as_res["accountId"],
                        "email": as_res["email"],
                        "autoSwitchEnabled": bool(as_res["autoSwitchEnabled"]),
                    }
            if args.get("dismissSwitchNotice") is True:
                self.manager.dismiss_switch_notice()
            patch: dict[str, Any] = {}
            if isinstance(args.get("enabled"), bool):
                patch["enabled"] = args["enabled"]
            if isinstance(args.get("proactiveEarliestReset"), bool):
                patch["proactiveEarliestReset"] = args["proactiveEarliestReset"]
            if resolved_resume_mode is not None:
                patch["autoResumeMode"] = resolved_resume_mode
            if "lowQuotaThresholdPct" in args:
                patch["lowQuotaThresholdPct"] = args["lowQuotaThresholdPct"]
            auto_state = self.auto_switch.configure(patch) if patch else self.auto_switch.state(self._automation_view())
            if remote_guard_saved is not None or updated_mobile_ready is not None or updated_auto_switch is not None:
                auto_state = self.auto_switch.state(self._automation_view())
            out: dict[str, Any] = {"schemaVersion": 1, "autoSwitch": auto_state}
            if resolved_resume_mode is not None:
                out["autoResumeMode"] = auto_state["autoResumeMode"]
                out["autoResumeAfterSwitch"] = auto_state["autoResumeAfterSwitch"]
            if direct_saved is not None:
                out["directBackupQueryEnabled"] = direct_saved
            if seamless_saved is not None:
                out["seamlessReloadEnabled"] = seamless_saved
            if remote_mode_saved is not None:
                out["remoteClientMode"] = remote_mode_saved
            if remote_guard_saved is not None:
                out["mobileRemoteGuardEnabled"] = remote_guard_saved
            if remote_full_saved is not None:
                out["remotePreferFullRestart"] = remote_full_saved
            if updated_mobile_ready is not None:
                out["updatedAccountMobileReady"] = updated_mobile_ready
            if updated_auto_switch is not None:
                out["updatedAccountAutoSwitch"] = updated_auto_switch
            return out

    def remote_status(self, *, mobile_only: bool = False, open_panel: bool = False) -> dict[str, Any]:
        ov = self.get_overview(include_auto_switch=True, allow_auto_resume=False)
        accounts = list(ov.get("accounts") or ())
        if mobile_only:
            accounts = [a for a in accounts if a.get("isActive") or (a.get("mobileReady") and a.get("remoteSupported", True))]
        auto_state = ov.get("autoSwitch") if isinstance(ov.get("autoSwitch"), dict) else None
        cand = auto_state.get("nextCandidate") if isinstance(auto_state, dict) else None
        recommended = None
        if isinstance(cand, dict):
            matched = next(
                (a for a in ov.get("accounts") or () if a.get("accountId") == cand.get("accountId") or a.get("email") == cand.get("email")),
                None,
            )
            if matched is not None:
                recommended = {
                    "accountId": matched["accountId"],
                    "email": matched["email"],
                    "mobileReady": bool(matched.get("mobileReady")),
                    "remoteSupported": bool(matched.get("remoteSupported", True)),
                }
        panel_url: str | None = None
        panel_expires_at_ms: int | None = None
        if open_panel:
            info = self.mobile_panel.ensure_started()
            panel_url = str(info.get("url") or "") or None
            panel_expires_at_ms = int(info["expiresAtMs"]) if info.get("expiresAtMs") else None
        return {
            "schemaVersion": 1,
            "available": True,
            "unavailableReason": None,
            "remoteClientMode": ov.get("remoteClientMode") or DEFAULT_REMOTE_CLIENT_MODE,
            "mobileRemoteGuardEnabled": ov.get("mobileRemoteGuardEnabled") is True,
            "remotePreferFullRestart": ov.get("remotePreferFullRestart") is True,
            "seamlessReloadEnabled": ov.get("seamlessReloadEnabled") is not False,
            "active": ov["active"],
            "accounts": accounts,
            "switchState": ov["switchState"],
            "autoSwitch": auto_state,
            "recommendedTarget": recommended,
            "panelUrl": panel_url,
            "panelExpiresAtMs": panel_expires_at_ms,
        }

    def remote_switch(
        self,
        *,
        account_id: str | None = None,
        confirm: bool = False,
        confirmation_id: str | None = None,
        force_if_codex_busy: bool = False,
        codex_busy: bool = False,
    ) -> tuple[dict[str, Any], str | None]:
        with self._op_lock:
            ov = self.get_overview(include_auto_switch=True, allow_auto_resume=False)
            remote_mode = ov.get("remoteClientMode") or DEFAULT_REMOTE_CLIENT_MODE
            remote_guard = ov.get("mobileRemoteGuardEnabled") is True
            prefer_full = ov.get("remotePreferFullRestart") is True
            seamless = ov.get("seamlessReloadEnabled") is not False
            expected_mode = "full_restart" if (not seamless or (remote_guard and prefer_full)) else "service_reload"
            accounts = list(ov.get("accounts") or ())
            active_email = normalize_email((ov.get("active") or {}).get("email"))

            req_id = str(account_id or "").strip()
            target_acc: dict[str, Any] | None = None
            if not req_id or req_id.lower() == "best":
                cand = (ov.get("autoSwitch") or {}).get("nextCandidate")
                if not cand:
                    cand = select_auto_switch_candidate(
                        accounts,
                        active_email,
                        float(self._now_ms()),
                        direct_backup_query_enabled=ov.get("directBackupQueryEnabled"),
                        low_quota_threshold_pct=float(self.auto_switch._config.get("lowQuotaThresholdPct", DEFAULT_LOW_QUOTA_THRESHOLD_PCT)),
                        max_candidate_age_ms=self._max_candidate_age_ms,
                        require_mobile_ready=remote_guard,
                    )
                if cand:
                    target_acc = next(
                        (a for a in accounts if a.get("accountId") == cand.get("accountId") or normalize_email(a.get("email")) == normalize_email(cand.get("email"))),
                        None,
                    )
                if target_acc is None:
                    reason = "no_mobile_ready_candidates" if remote_guard else "no_eligible_candidates"
                    return {
                        "schemaVersion": 1,
                        "status": "blocked",
                        "reason": reason,
                        "targetEmail": None,
                        "targetAccountId": None,
                        "targetMobileReady": None,
                        "targetRemoteSupported": None,
                        "remoteClientMode": remote_mode,
                        "mobileRemoteGuardEnabled": remote_guard,
                        "expectedSwitchMode": expected_mode,
                        "handoffUrl": None,
                        "confirmationId": None,
                        "rollback": "not_needed",
                    }, None
            else:
                norm_req = normalize_email(req_id)
                target_acc = next(
                    (a for a in accounts if a.get("accountId") == req_id or (norm_req and normalize_email(a.get("email")) == norm_req)),
                    None,
                )
                if target_acc is None:
                    return {
                        "schemaVersion": 1,
                        "status": "blocked",
                        "reason": "account_not_found",
                        "targetEmail": norm_req or None,
                        "targetAccountId": None,
                        "targetMobileReady": None,
                        "targetRemoteSupported": None,
                        "remoteClientMode": remote_mode,
                        "mobileRemoteGuardEnabled": remote_guard,
                        "expectedSwitchMode": expected_mode,
                        "handoffUrl": None,
                        "confirmationId": None,
                        "rollback": "not_needed",
                    }, None

            t_email = target_acc["email"]
            t_id = target_acc["accountId"]
            t_mobile = bool(target_acc.get("mobileReady"))
            t_remote_ok = bool(target_acc.get("remoteSupported", True))
            base_meta = {
                "targetEmail": t_email,
                "targetAccountId": t_id,
                "targetMobileReady": t_mobile,
                "targetRemoteSupported": t_remote_ok,
                "remoteClientMode": remote_mode,
                "mobileRemoteGuardEnabled": remote_guard,
                "expectedSwitchMode": expected_mode,
            }
            if target_acc.get("isActive"):
                return {
                    "schemaVersion": 1,
                    "status": "already_active",
                    "reason": "already_active",
                    "handoffUrl": _handoff_url(t_email),
                    "confirmationId": None,
                    "rollback": "not_needed",
                    **base_meta,
                }, None
            if not target_acc.get("switchable"):
                block_map = {
                    "suspended": "account_suspended",
                    "auth_invalid": "target_auth_invalid",
                    "missing_refresh_token": "missing_target_refresh_token",
                }
                reason = block_map.get(str(target_acc.get("switchBlockReason") or ""), "target_not_eligible")
                return {
                    "schemaVersion": 1,
                    "status": "blocked",
                    "reason": reason,
                    "handoffUrl": None,
                    "confirmationId": None,
                    "rollback": "not_needed",
                    **base_meta,
                }, None
            if not confirm:
                return {
                    "schemaVersion": 1,
                    "status": "preview",
                    "reason": None,
                    "handoffUrl": _handoff_url(t_email),
                    "confirmationId": None,
                    "rollback": "not_needed",
                    **base_meta,
                }, None
            if codex_busy and not force_if_codex_busy:
                return {
                    "schemaVersion": 1,
                    "status": "blocked",
                    "reason": "deferred_codex_busy",
                    "handoffUrl": None,
                    "confirmationId": None,
                    "rollback": "not_needed",
                    **base_meta,
                }, None

            self._manual_busy = True
            try:
                res, release_id = self._perform_switch(t_id, confirmation_id=confirmation_id, trigger="manual")
            finally:
                self._manual_busy = False
            merged = {
                **res,
                **base_meta,
                "targetEmail": res.get("targetEmail") or t_email,
            }
            return merged, release_id

    def remove_account(self, *, account_id: str) -> dict[str, Any]:
        with self._op_lock:
            res = self.manager.remove_account(account_id)
            if res.get("ok"):
                return {
                    "schemaVersion": 1,
                    "status": "removed",
                    "reason": None,
                    "removedEmail": res.get("removedEmail"),
                }
            reason = res.get("reason") or "account_not_found"
            return {
                "schemaVersion": 1,
                "status": "blocked",
                "reason": reason,
                "removedEmail": None,
            }

    def oauth_login(self, *, action: str) -> dict[str, Any]:
        if action == "start":
            return self.oauth_login_manager.start()
        if action == "cancel":
            return self.oauth_login_manager.cancel()
        if action == "status":
            return self.oauth_login_manager.status()
        raise ValueError(f"Unknown AGY oauth_login action: {action}")

    def warmup_action(self, args: dict[str, Any]) -> dict[str, Any]:
        action = str(args.get("action") or "status").strip().lower()
        if action == "status":
            return {"schemaVersion": 1, "ok": True, "warmup": self.warmup.get_status(refresh_external=True)}
        if action == "configure":
            cur = self.warmup.get_status().get("config") or {}
            patch = {
                "enabled": args["enabled"] if "enabled" in args else bool(cur.get("enabled")),
                "times": args["times"] if "times" in args else list(cur.get("times") or ["08:00"]),
            }
            status = self.warmup.configure(patch)
            return {"schemaVersion": 1, "ok": True, "warmup": status}
        if action == "run_now":
            run_res = self.warmup.run_warmup(slot=args.get("slot"), manual=True)
            return {
                "schemaVersion": 1,
                "ok": bool(run_res.get("ok")),
                "warmup": self.warmup.get_status(refresh_external=True),
                "run": run_res.get("run"),
            }
        raise ValueError(f"Unknown AGY warmup action: {action}")

    def call(self, method: str, args: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
        if method == "get_overview":
            return self.get_overview(include_auto_switch=args.get("includeAutoSwitch") is True), None
        if method == "refresh_quota":
            return self.refresh_quota(account_id=str(args.get("accountId") or "")), None
        if method == "switch_account":
            return self.switch_account(
                account_id=str(args.get("accountId") or ""),
                confirmation_id=args.get("confirmationId"),
            )
        if method == "set_auto_switch":
            return self.set_auto_switch(args), None
        if method == "remove_account":
            return self.remove_account(account_id=str(args.get("accountId") or "")), None
        if method == "oauth_login":
            return self.oauth_login(action=str(args.get("action") or "status")), None
        if method == "warmup":
            return self.warmup_action(args), None
        if method == "remote_status":
            return self.remote_status(
                mobile_only=args.get("mobileOnly") is True,
                open_panel=args.get("openPanel") is True,
            ), None
        if method == "remote_switch":
            return self.remote_switch(
                account_id=args.get("accountId"),
                confirm=args.get("confirm") is True,
                confirmation_id=args.get("confirmationId"),
                force_if_codex_busy=args.get("forceIfCodexBusy") is True,
                codex_busy=args.get("_codexBusy") is True,
            )
        raise ValueError(f"Unknown AGY method: {method}")
