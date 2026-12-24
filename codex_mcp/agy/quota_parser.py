"""Unified quota normalizer for Antigravity Host RPC and CloudCode responses."""

from __future__ import annotations

from datetime import datetime
import math
import re
import time
from typing import Any


def normalize_subscription_tier(raw_tier: Any) -> dict[str, str | None]:
    raw = raw_tier.strip() if isinstance(raw_tier, str) else ""
    if not raw or raw == "未知" or raw.lower() == "unknown":
        return {"tierCode": None, "tierName": None, "rawTier": raw or None}
    low = raw.lower()
    if "ultra" in low:
        if re.search(r"(?:(?:^|[^0-9])20\s*(?:[x×](?:[^a-z0-9]|$)|倍)|ultra[_\-\s]*20(?:[x×]|[^0-9]|$))", low):
            return {"tierCode": "ULTRA", "tierName": "Google AI Ultra 20x", "rawTier": raw}
        if re.search(r"(?:(?:^|[^0-9])5\s*(?:[x×](?:[^a-z0-9]|$)|倍)|ultra[_\-\s]*5(?:[x×]|[^0-9]|$))", low):
            return {"tierCode": "ULTRA", "tierName": "Google AI Ultra 5x", "rawTier": raw}
        return {"tierCode": "ULTRA", "tierName": "Google AI Ultra", "rawTier": raw}
    if re.search(r"team[\s_-]+premium", low):
        return {"tierCode": "TEAM_PREMIUM", "tierName": "Team Premium", "rawTier": raw}
    if re.search(r"team[\s_-]+standard", low):
        return {"tierCode": "TEAM_STANDARD", "tierName": "Team Standard", "rawTier": raw}
    if "enterprise" in low:
        return {"tierCode": "ENTERPRISE", "tierName": "Gemini Enterprise", "rawTier": raw}
    if "workspace" in low:
        return {"tierCode": "WORKSPACE", "tierName": "Google Workspace", "rawTier": raw}
    if "pro" in low:
        return {"tierCode": "PRO", "tierName": "Google AI Pro", "rawTier": raw}
    if "plus" in low:
        return {"tierCode": "PLUS", "tierName": "Google AI Plus", "rawTier": raw}
    if any(token in low for token in ("free", "standard", "免费", "免費")):
        return {"tierCode": "FREE", "tierName": "Free", "rawTier": raw}
    return {"tierCode": None, "tierName": raw, "rawTier": raw}


def parse_timestamp_ms(value: Any) -> int | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        if value <= 0:
            return None
        return int(value) if value > 1e11 else int(value * 1000)
    if isinstance(value, dict):
        sec = value.get("seconds")
        nanos = value.get("nanos", 0)
        try:
            sec_num = float(sec)
            nano_num = float(nanos or 0)
            if math.isfinite(sec_num) and sec_num > 0:
                return int(sec_num * 1000 + nano_num / 1e6)
        except (TypeError, ValueError):
            return None
    if isinstance(value, str) and value.strip():
        raw = value.strip()
        try:
            dt = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
            ms = int(dt.timestamp() * 1000)
            return ms if ms > 0 else None
        except ValueError:
            return None
    return None


def _finite_number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    if isinstance(value, str):
        try:
            parsed = float(value.strip())
            return parsed if math.isfinite(parsed) else None
        except ValueError:
            return None
    return None


def _parse_remaining_fraction(bucket: dict[str, Any]) -> float | None:
    for key in ("remainingFraction", "remaining_fraction"):
        val = _finite_number(bucket.get(key))
        if val is not None:
            return min(1.0, max(0.0, val))
    for key in ("remainingPct", "remaining_pct", "remainingPercent", "remaining_percent"):
        val = _finite_number(bucket.get(key))
        if val is not None:
            return min(1.0, max(0.0, val / 100.0))
    for key in ("usedFraction", "used_fraction"):
        val = _finite_number(bucket.get(key))
        if val is not None:
            return min(1.0, max(0.0, 1.0 - val))
    for key in ("usedPct", "used_pct", "usedPercent", "used_percent"):
        val = _finite_number(bucket.get(key))
        if val is not None:
            return min(1.0, max(0.0, 1.0 - val / 100.0))
    # Explicit exhausted boolean only; never infer 0.0 solely from resetTime when fraction is missing.
    if bucket.get("isExhausted") is True or bucket.get("is_exhausted") is True or bucket.get("exhausted") is True:
        return 0.0
    return None


WEEKLY_WINDOW_MS = 7 * 24 * 3600 * 1000
FIVE_HOUR_WINDOW_MS = 5 * 3600 * 1000
DAILY_WINDOW_MS = 24 * 3600 * 1000


def _infer_window_meta(
    window_raw: Any,
    bucket_id: str,
    explicit_duration_ms: Any = None,
) -> tuple[str, str, int | None]:
    explicit_ms = _finite_number(explicit_duration_ms)
    if explicit_ms is not None and explicit_ms > 0:
        dur = int(round(explicit_ms))
        if dur == WEEKLY_WINDOW_MS:
            return "weekly", "7d", WEEKLY_WINDOW_MS
        if dur == FIVE_HOUR_WINDOW_MS:
            return "5h", "5h", FIVE_HOUR_WINDOW_MS
        if dur == DAILY_WINDOW_MS:
            return "daily", "24h", DAILY_WINDOW_MS
        return "custom", f"{max(1, dur // 3600_000)}h", dur

    def _classify_text(text: str) -> tuple[str, str, int | None] | None:
        low = text.strip().lower()
        if not low:
            return None
        # Parse explicit numeric durations like 48h, 14d, 3d, 2w BEFORE fuzzy keyword matching!
        m_num = re.fullmatch(r"(\d+)\s*(h|hr|hrs|hour|hours|d|day|days|w|wk|wks|week|weeks)", low)
        if m_num:
            qty = int(m_num.group(1))
            unit = m_num.group(2)
            if unit.startswith("h"):
                dur = qty * 3600 * 1000
                if dur == FIVE_HOUR_WINDOW_MS:
                    return "5h", "5h", FIVE_HOUR_WINDOW_MS
                if dur == DAILY_WINDOW_MS:
                    return "daily", "24h", DAILY_WINDOW_MS
                return ("weekly" if dur == WEEKLY_WINDOW_MS else "custom"), f"{qty}h", dur
            if unit.startswith("d"):
                dur = qty * 24 * 3600 * 1000
                if dur == DAILY_WINDOW_MS:
                    return "daily", "24h", DAILY_WINDOW_MS
                if dur == WEEKLY_WINDOW_MS:
                    return "weekly", "7d", WEEKLY_WINDOW_MS
                return "custom", f"{qty}d", dur
            if unit.startswith("w"):
                dur = qty * WEEKLY_CYCLE_MS if "WEEKLY_CYCLE_MS" in globals() else qty * WEEKLY_WINDOW_MS
                if dur == WEEKLY_WINDOW_MS:
                    return "weekly", "7d", WEEKLY_WINDOW_MS
                return "custom", f"{qty}w", dur
        if any(tok in low for tok in ("24h", "daily", "1d", "1_day")) or ("day" in low and "7" not in low and "week" not in low):
            return "daily", "24h", DAILY_WINDOW_MS
        if any(tok in low for tok in ("5h", "5_hour", "five_hour", "5小时", "short", "burst", "hour")):
            return "5h", "5h", FIVE_HOUR_WINDOW_MS
        if any(tok in low for tok in ("weekly", "7d", "7_day", "week", "每周", "周")):
            return "weekly", "7d", WEEKLY_WINDOW_MS
        return None

    # Check explicit window field BEFORE falling back to bucketId so e.g. window="24h"/"48h"/"14d" never falls back to bucketId!
    raw_win_str = str(window_raw or "").strip()
    if raw_win_str:
        from_window = _classify_text(raw_win_str)
        if from_window is not None:
            return from_window
        return "custom", raw_win_str[:16], None
    from_id = _classify_text(str(bucket_id or ""))
    if from_id is not None:
        return from_id
    return "5h", "5h", None


def _classify_group_pool_key(group: dict[str, Any]) -> str | None:
    group_id = str(group.get("groupId") or group.get("group_id") or "").strip()
    title = str(group.get("displayName") or group.get("display_name") or group.get("name") or group_id).strip()
    desc = str(group.get("description") or "").strip()
    raw_models = group.get("modelIds") or group.get("model_ids") or []
    model_names = [str(m) for m in raw_models if m] if isinstance(raw_models, list) else []
    bucket_hints = " ".join(
        str(b.get("bucketId") or b.get("bucket_id") or b.get("id") or "")
        for b in (group.get("buckets") or [])
        if isinstance(b, dict)
    )
    title_low = title.lower()
    joined = " ".join([group_id, title, desc, bucket_hints, *model_names]).lower()

    if ("claude" in joined or "gpt" in joined or "3p" in joined or "anthropic" in joined or "openai" in joined) and "gemini" not in title_low:
        return "shared_3p_pool"
    if "argon" in title_low and not any(tok in joined for tok in ("hydrogen", "helium", "neon", "flash")):
        return "shared_gemini_argon"
    if "carbon" in title_low and not any(tok in joined for tok in ("hydrogen", "helium", "neon", "flash")):
        return "shared_gemini_carbon"
    if any(tok in joined for tok in ("gemini", "neon", "helium", "hydrogen", "flash", "pro")):
        return "shared_gemini_main"
    if "3p" in joined or "third" in joined:
        return "shared_3p_pool"
    return None


def _classify_model_pool_key(model_id: str, label: str = "") -> str:
    hint = f"{model_id} {label}".lower()
    if any(tok in hint for tok in ("claude", "opus", "sonnet", "haiku", "gpt", "openai", "o1", "o3", "o4")):
        return "shared_3p_pool"
    return "shared_gemini_main"


def _normalize_bucket(raw_bucket: dict[str, Any], index: int, now_ms: int) -> dict[str, Any]:
    bid = str(raw_bucket.get("bucketId") or raw_bucket.get("bucket_id") or raw_bucket.get("id") or f"bucket-{index}")
    explicit_dur = raw_bucket.get("windowDurationMs")
    if explicit_dur is None and raw_bucket.get("windowSeconds") is not None:
        sec = _finite_number(raw_bucket.get("windowSeconds"))
        explicit_dur = sec * 1000.0 if sec is not None else None
    window_key, window_short, window_duration_ms = _infer_window_meta(
        raw_bucket.get("window") or raw_bucket.get("windowKey") or raw_bucket.get("windowShort"),
        bid,
        explicit_duration_ms=explicit_dur,
    )
    fraction = _parse_remaining_fraction(raw_bucket)
    reset_at_ms = parse_timestamp_ms(
        raw_bucket.get("resetAtMs") or raw_bucket.get("resetTimeIso") or raw_bucket.get("resetTime") or raw_bucket.get("reset_time")
    )
    is_reset_passed = bool(raw_bucket.get("isResetPassed") is True or (reset_at_ms is not None and reset_at_ms <= now_ms))
    remaining_pct = round(fraction * 100.0, 6) if fraction is not None else None
    out: dict[str, Any] = {
        "bucketId": bid,
        "windowKey": window_key,
        "windowShort": window_short,
        "remainingFraction": fraction,
        "remainingPct": remaining_pct,
        "isExhausted": fraction is not None and fraction <= 0.0,
        "resetAtMs": reset_at_ms,
        "isResetPassed": is_reset_passed,
    }
    if window_duration_ms is not None:
        out["windowDurationMs"] = window_duration_ms
    return out


def _extract_plan_tier_name(user_status_res: dict[str, Any] | None) -> tuple[str | None, str | None]:
    root = user_status_res or {}
    if isinstance(root.get("userStatus"), dict):
        root = root["userStatus"]
    elif isinstance(root.get("user_status"), dict):
        root = root["user_status"]
    plan_status = root.get("planStatus") or root.get("plan_status") or {}
    plan_info = plan_status.get("planInfo") or plan_status.get("plan_info") or {}
    user_tier = root.get("userTier") or root.get("user_tier") or {}
    raw_id = (
        user_tier.get("id")
        or plan_info.get("teamsTier")
        or plan_info.get("teams_tier")
        or plan_info.get("planName")
        or plan_info.get("plan_name")
        or user_tier.get("name")
    )
    info = normalize_subscription_tier(raw_id)
    tier_name = info["tierName"] or (str(user_tier.get("name")) if user_tier.get("name") else None)
    return (str(raw_id) if raw_id else None), tier_name


def _bucket_restriction_key(bucket: dict[str, Any]) -> tuple[int, float, float]:
    fraction = bucket["remainingFraction"]
    reset = bucket["resetAtMs"]
    if fraction is not None and not bucket["isResetPassed"]:
        # For exhausted active buckets, prefer the later reset so exhaustion is never cleared early.
        reset_tie = -(float(reset) if reset is not None else 0.0) if fraction <= 0.0 else (float(reset) if reset is not None else math.inf)
        return (0, float(fraction), reset_tie)
    if bucket["isResetPassed"]:
        return (1, float(fraction) if fraction is not None else 1.0, float(reset) if reset is not None else math.inf)
    return (2, 1.0, float(reset) if reset is not None else math.inf)


def _merge_pool_bucket(first: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    winner = first if _bucket_restriction_key(first) <= _bucket_restriction_key(second) else second
    return dict(winner)


def build_quota_snapshot(
    *,
    user_status_res: dict[str, Any] | None = None,
    quota_summary_res: dict[str, Any] | None = None,
    cascade_model_configs: list[dict[str, Any]] | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Normalize Host RPC / CloudCode quota responses into canonical pools."""
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    tier_id, tier_name = _extract_plan_tier_name(user_status_res)

    summary_root = quota_summary_res or {}
    if isinstance(summary_root.get("response"), dict):
        summary_root = summary_root["response"]
    raw_groups = summary_root.get("groups") if isinstance(summary_root.get("groups"), list) else []

    pools_by_key: dict[str, dict[str, Any]] = {}
    for g_idx, group in enumerate(raw_groups):
        if not isinstance(group, dict):
            continue
        pool_key = _classify_group_pool_key(group)
        if pool_key not in {"shared_gemini_main", "shared_3p_pool"}:
            continue
        raw_buckets = group.get("buckets") if isinstance(group.get("buckets"), list) else []
        buckets = [
            _normalize_bucket(b, b_idx, now)
            for b_idx, b in enumerate(raw_buckets)
            if isinstance(b, dict)
        ]
        if not buckets:
            continue
        if pool_key in pools_by_key:
            merged: dict[tuple[str, str | None], dict[str, Any]] = {}
            for bucket in pools_by_key[pool_key]["buckets"] + buckets:
                window = bucket["windowKey"]
                key = (window, bucket["bucketId"] if window == "custom" else None)
                previous = merged.get(key)
                merged[key] = _merge_pool_bucket(previous, bucket) if previous is not None else dict(bucket)
            buckets = list(merged.values())
        pools_by_key[pool_key] = {
            "poolKey": pool_key,
            "title": "Gemini" if pool_key == "shared_gemini_main" else "Claude / GPT",
            "buckets": buckets,
        }

    # Fallback: derive pools from cascadeModelConfigs if RetrieveUserQuotaSummary was absent/empty.
    configs = list(cascade_model_configs or [])
    if not configs and isinstance(user_status_res, dict):
        u_root = user_status_res.get("userStatus") or user_status_res.get("user_status") or user_status_res
        cfg_data = (u_root.get("cascadeModelConfigData") or u_root.get("cascade_model_config_data") or {}) if isinstance(u_root, dict) else {}
        raw_cfgs = cfg_data.get("clientModelConfigs") or cfg_data.get("client_model_configs") or []
        if isinstance(raw_cfgs, list):
            configs = [c for c in raw_cfgs if isinstance(c, dict)]

    if configs:
        for pool_key in ("shared_gemini_main", "shared_3p_pool"):
            if pool_key in pools_by_key:
                continue
            fractions: list[float] = []
            resets: list[int] = []
            for cfg in configs:
                mid = str(cfg.get("modelId") or (cfg.get("modelOrAlias") or {}).get("model") or "")
                label = str(cfg.get("label") or "")
                if _classify_model_pool_key(mid, label) != pool_key:
                    continue
                q_info = cfg.get("quotaInfo") or cfg.get("quota_info")
                if not isinstance(q_info, dict):
                    continue
                frac = _parse_remaining_fraction(q_info)
                if frac is not None:
                    fractions.append(frac)
                r_ms = parse_timestamp_ms(q_info.get("resetTime") or q_info.get("reset_time"))
                if r_ms is not None:
                    resets.append(r_ms)
            if fractions:
                min_frac = min(fractions)
                earliest_reset = min(resets) if resets else None
                bucket = {
                    "bucketId": f"{pool_key}-5h",
                    "windowKey": "5h",
                    "windowShort": "5h",
                    "remainingFraction": min_frac,
                    "remainingPct": round(min_frac * 100.0, 6),
                    "isExhausted": min_frac <= 0.0,
                    "resetAtMs": earliest_reset,
                    "isResetPassed": earliest_reset is not None and earliest_reset <= now,
                }
                pools_by_key[pool_key] = {
                    "poolKey": pool_key,
                    "title": "Gemini" if pool_key == "shared_gemini_main" else "Claude / GPT",
                    "buckets": [bucket],
                }

    ordered_pools = [
        pools_by_key[key]
        for key in ("shared_gemini_main", "shared_3p_pool")
        if key in pools_by_key
    ]
    return {
        "schemaVersion": 1,
        "fetchedAtMs": now,
        "planTierId": tier_id,
        "planTierName": tier_name,
        "pools": ordered_pools,
    }
