"""Optional (off-by-default) CloudCode backup account quota query with strict rate limits.

No OAuth client secrets are stored in source; official Antigravity OAuth client pairs are
verified by SHA-256 against the locally installed Antigravity language server binary at runtime.
Zero third-party Python dependencies.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request

from .credentials import infer_oauth_slot
from .quota_parser import build_quota_snapshot, normalize_subscription_tier

OFFICIAL_OAUTH_CLIENT_PAIRS = (
    {
        "key": "antigravity_default",
        "oauthSlot": "classic",
        "clientIdSha256": "bf00c418024ba6bf606ccdc37120976e41bc429dd1d46ecf16a729aa532626ea",
        "clientSecretSha256": "1d2f041093fd95aa8995a038c711d50a7960da09a505381c09a745d6ad0ecc60",
    },
    {
        "key": "antigravity_enterprise",
        "oauthSlot": "unified",
        "clientIdSha256": "69dee430c4e956f6b672b99a846566d6a86814999fc3b3b050697c0d65ea80c3",
        "clientSecretSha256": "a2ddedc84850a9c48b7e01d61700848083bf0e10fb8d6c99c496803e8b48ced0",
    },
)

OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
CLOUDCODE_DAILY_URL = "https://daily-cloudcode-pa.googleapis.com"
CLOUDCODE_SANDBOX_URL = "https://daily-cloudcode-pa.sandbox.googleapis.com"
CLOUDCODE_PROD_URL = "https://cloudcode-pa.googleapis.com"

_CLIENT_ID_SUFFIX = b".apps.googleusercontent.com"
_CLIENT_SECRET_TAG = b"GOCSP" + b"X-"
_CLIENT_ID_RE = re.compile(rb"[0-9]{10,}-[a-z0-9_-]+\.apps\.googleusercontent\.com$")
_CLIENT_SECRET_RE = re.compile(rb"^[A-Za-z0-9_-]{35}$")
_SUSPENDED_RE = re.compile(
    r"account[_\s-]*suspended|service[_\s-]*disabled|account[_\s-]*disabled|tos[_\s-]*violation|"
    r"has been suspended|permanently disabled|ineligible[_\s-]*account",
    re.I,
)

_CACHED_PAIRS: tuple[str, list[dict[str, str]]] | None = None


class CloudCodeError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        is_auth_invalid: bool = False,
        is_cloudcode_forbidden: bool = False,
        is_suspended: bool = False,
        is_validation_required: bool = False,
        retry_after_ms: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.is_auth_invalid = is_auth_invalid
        self.is_cloudcode_forbidden = is_cloudcode_forbidden
        self.is_suspended = is_suspended
        self.is_validation_required = is_validation_required
        self.retry_after_ms = retry_after_ms


def detect_suspended_signal(text: str) -> str | None:
    match = _SUSPENDED_RE.search(text or "")
    return match.group(0) if match else None


def discover_language_server_binaries(
    *,
    platform: str | None = None,
    home_dir: Path | str | None = None,
    env: dict[str, str] | None = None,
) -> list[Path]:
    plat = platform or sys.platform
    home = Path(home_dir) if home_dir is not None else Path.home()
    source_env = env if env is not None else os.environ
    candidates: list[Path] = []
    if plat == "win32":
        local_app = Path(source_env.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
        pf = Path(source_env.get("ProgramFiles") or r"C:\Program Files")
        for root in (
            local_app / "Programs" / "Antigravity",
            local_app / "Programs" / "antigravity",
            pf / "Antigravity",
        ):
            candidates.append(root / "resources" / "bin" / "language_server.exe")
            candidates.append(root / "resources" / "app" / "extensions" / "antigravity" / "bin" / "language_server_windows_x64.exe")
    elif plat == "darwin":
        for app_root in (Path("/Applications/Antigravity.app"), home / "Applications" / "Antigravity.app"):
            candidates.append(app_root / "Contents" / "Resources" / "bin" / "language_server")
            candidates.append(app_root / "Contents" / "Resources" / "app" / "extensions" / "antigravity" / "bin" / "language_server_macos_arm")
            candidates.append(app_root / "Contents" / "Resources" / "app" / "extensions" / "antigravity" / "bin" / "language_server_macos_x64")
    else:
        for root in (Path("/opt/Antigravity"), Path("/usr/share/antigravity"), home / ".local" / "share" / "antigravity"):
            candidates.append(root / "resources" / "bin" / "language_server")
            candidates.append(root / "resources" / "app" / "extensions" / "antigravity" / "bin" / "language_server_linux_x64")
    return [p for p in candidates if p.is_file()]


def stream_scan_oauth_pairs(binary_path: Path | str) -> list[dict[str, str]]:
    """Stream-scan a local Antigravity binary for SHA-256 verified official OAuth client pairs."""
    path = Path(binary_path)
    if not path.is_file():
        return []
    wanted_ids = {spec["clientIdSha256"] for spec in OFFICIAL_OAUTH_CLIENT_PAIRS}
    wanted_secs = {spec["clientSecretSha256"] for spec in OFFICIAL_OAUTH_CLIENT_PAIRS}
    found_ids: dict[str, str] = {}
    found_secs: dict[str, str] = {}

    chunk_size = 4 * 1024 * 1024
    overlap = 512
    tail = b""
    try:
        with path.open("rb") as handle:
            while len(found_ids) < len(wanted_ids) or len(found_secs) < len(wanted_secs):
                chunk = handle.read(chunk_size)
                if not chunk:
                    break
                work = tail + chunk
                if len(found_ids) < len(wanted_ids):
                    pos = 0
                    while True:
                        idx = work.find(_CLIENT_ID_SUFFIX, pos)
                        if idx == -1:
                            break
                        window = work[max(0, idx - 64) : idx + len(_CLIENT_ID_SUFFIX)]
                        match = _CLIENT_ID_RE.search(window)
                        if match:
                            cand_bytes = match.group(0)
                            digest = hashlib.sha256(cand_bytes).hexdigest()
                            if digest in wanted_ids and digest not in found_ids:
                                found_ids[digest] = cand_bytes.decode("ascii")
                        pos = idx + len(_CLIENT_ID_SUFFIX)

                if len(found_secs) < len(wanted_secs):
                    pos = 0
                    while True:
                        idx = work.find(_CLIENT_SECRET_TAG, pos)
                        if idx == -1:
                            break
                        if idx + 35 <= len(work):
                            cand_bytes = work[idx : idx + 35]
                            if _CLIENT_SECRET_RE.fullmatch(cand_bytes):
                                digest = hashlib.sha256(cand_bytes).hexdigest()
                                if digest in wanted_secs and digest not in found_secs:
                                    found_secs[digest] = cand_bytes.decode("ascii")
                        pos = idx + len(_CLIENT_SECRET_TAG)
                tail = work[-overlap:] if len(work) > overlap else work
    except OSError:
        return []

    pairs: list[dict[str, str]] = []
    for spec in OFFICIAL_OAUTH_CLIENT_PAIRS:
        cid = found_ids.get(spec["clientIdSha256"])
        csec = found_secs.get(spec["clientSecretSha256"])
        if cid and csec:
            pairs.append({
                "key": spec["key"],
                "oauthSlot": spec["oauthSlot"],
                "clientId": cid,
                "clientSecret": csec,
                "source": "antigravity_host_binary",
            })
    return pairs


def resolve_oauth_client_pairs(
    *,
    oauth_slot: str | None = None,
    oauth_client_key: str | None = None,
    oauth_client_id: str | None = None,
    explicit_pairs: list[dict[str, str]] | None = None,
    binary_path: Path | str | None = None,
    env: dict[str, str] | None = None,
) -> list[dict[str, str]]:
    global _CACHED_PAIRS
    if explicit_pairs:
        pairs = list(explicit_pairs)
    else:
        src_env = env if env is not None else os.environ
        env_id = str(src_env.get("ANTIGRAVITY_OAUTH_CLIENT_ID") or src_env.get("AG_OAUTH_CLIENT_ID") or "").strip()
        env_sec = str(src_env.get("ANTIGRAVITY_OAUTH_CLIENT_SECRET") or src_env.get("AG_OAUTH_CLIENT_SECRET") or "").strip()
        if env_id and env_sec:
            pairs = [{
                "key": "environment",
                "oauthSlot": infer_oauth_slot(oauth_client_id=env_id),
                "clientId": env_id,
                "clientSecret": env_sec,
                "source": "environment",
            }]
        else:
            candidates = [Path(binary_path)] if binary_path else discover_language_server_binaries(env=src_env)
            pairs = []
            for cand in candidates:
                cand_key = str(cand)
                if _CACHED_PAIRS is not None and _CACHED_PAIRS[0] == cand_key:
                    pairs = list(_CACHED_PAIRS[1])
                    break
                scanned = stream_scan_oauth_pairs(cand)
                if scanned:
                    _CACHED_PAIRS = (cand_key, scanned)
                    pairs = list(scanned)
                    break

    if not pairs:
        return []

    pref_slot = str(oauth_slot or "").strip().lower()
    pref_key = str(oauth_client_key or "").strip() or (
        "antigravity_enterprise" if pref_slot == "unified" else ("antigravity_default" if pref_slot == "classic" else "")
    )
    pref_id = str(oauth_client_id or "").strip()

    def _score(item: dict[str, str]) -> int:
        item_slot = item.get("oauthSlot") or infer_oauth_slot(
            oauth_client_key=item.get("key"),
            oauth_client_id=item.get("clientId"),
        )
        if pref_id and item.get("clientId") == pref_id:
            return 3
        if pref_key and item.get("key") == pref_key:
            return 2
        if pref_slot and item_slot == pref_slot:
            return 1
        return 0

    return sorted(pairs, key=_score, reverse=True)


def _default_http_json(
    url: str,
    *,
    method: str = "POST",
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    timeout_sec: float = 12.0,
) -> dict[str, Any]:
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw_text = resp.read().decode("utf-8", errors="replace")
            retry_after = resp.headers.get("Retry-After")
            parsed = None
            try:
                parsed = json.loads(raw_text) if raw_text.strip() else {}
            except ValueError:
                parsed = None
            return {"ok": True, "status": int(resp.status), "json": parsed, "text": raw_text, "retryAfter": retry_after}
    except urllib.error.HTTPError as exc:
        raw_text = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        retry_after = exc.headers.get("Retry-After") if exc.headers else None
        parsed = None
        try:
            parsed = json.loads(raw_text) if raw_text.strip() else None
        except ValueError:
            parsed = None
        return {"ok": False, "status": int(exc.code), "json": parsed, "text": raw_text, "retryAfter": retry_after}


def _parse_retry_after_ms(raw: Any, default_ms: int = 120_000) -> int:
    if isinstance(raw, (int, float)) and raw > 0:
        return int(raw * 1000)
    if isinstance(raw, str) and raw.strip().isdigit():
        return max(15_000, int(raw.strip()) * 1000)
    return default_ms


def refresh_oauth_access_token(
    refresh_token: str,
    *,
    oauth_slot: str | None = None,
    oauth_client_key: str | None = None,
    oauth_client_id: str | None = None,
    explicit_pairs: list[dict[str, str]] | None = None,
    binary_path: Path | str | None = None,
    http_fn: Callable[..., dict[str, Any]] | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    pairs = resolve_oauth_client_pairs(
        oauth_slot=oauth_slot,
        oauth_client_key=oauth_client_key,
        oauth_client_id=oauth_client_id,
        explicit_pairs=explicit_pairs,
        binary_path=binary_path,
    )
    if not pairs:
        raise CloudCodeError("oauth_client_not_found")
    requester = http_fn or _default_http_json
    now_sec = (now_ms / 1000.0) if now_ms is not None else time.time()
    last_err: CloudCodeError | None = None

    for pair in pairs:
        form = urllib.parse.urlencode({
            "client_id": pair["clientId"],
            "client_secret": pair["clientSecret"],
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }).encode("utf-8")
        res = requester(
            OAUTH_TOKEN_URL,
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
            body=form,
            timeout_sec=10.0,
        )
        if res.get("ok") and isinstance(res.get("json"), dict) and res["json"].get("access_token"):
            data = res["json"]
            expires_in = int(data.get("expires_in") or 3600)
            exp_iso = datetime.fromtimestamp(int(now_sec + expires_in), tz=timezone.utc).isoformat().replace("+00:00", "Z")
            return {
                "accessToken": str(data["access_token"]),
                "refreshToken": str(data.get("refresh_token") or refresh_token),
                "expiresAt": exp_iso,
                "idToken": str(data.get("id_token") or ""),
                "oauthSlot": pair.get("oauthSlot") or infer_oauth_slot(oauth_client_key=pair.get("key"), oauth_client_id=pair["clientId"]),
                "oauthClientKey": pair["key"],
                "oauthClientId": pair["clientId"],
            }
        err_json = res.get("json") if isinstance(res.get("json"), dict) else {}
        err_code = str(err_json.get("error") or "").lower()
        status = res.get("status")
        if status == 429:
            raise CloudCodeError("rate_limited_429", status=429, retry_after_ms=_parse_retry_after_ms(res.get("retryAfter")))
        if err_code in {"unauthorized_client", "invalid_client"}:
            last_err = CloudCodeError(f"oauth_client_mismatch:{err_code}", status=status)
            continue
        if err_code == "invalid_grant":
            last_err = CloudCodeError(f"oauth_invalid_grant:{err_code}", status=status, is_auth_invalid=True)
            continue
        last_err = CloudCodeError(f"oauth_refresh_failed:{err_code or status}", status=status)

    raise last_err or CloudCodeError("oauth_refresh_failed")


def _extract_tier_from_load_code_assist(payload: dict[str, Any]) -> str:
    def pick(obj: Any) -> str | None:
        if isinstance(obj, str) and obj.strip():
            return obj.strip()
        if not isinstance(obj, dict):
            return None
        parts = [obj[k].strip() for k in ("id", "name", "displayName", "display_name") if isinstance(obj.get(k), str) and obj[k].strip()]
        org_priority = {"ENTERPRISE": 0, "TEAM_PREMIUM": 1, "TEAM_STANDARD": 2, "WORKSPACE": 3}
        best_org: tuple[int, str] | None = None
        recognized = None
        for part in parts:
            code = normalize_subscription_tier(part)["tierCode"]
            if code in org_priority:
                rank = org_priority[code]
                if best_org is None or rank < best_org[0]:
                    best_org = (rank, part)
            elif code and not recognized:
                recognized = part
        if best_org is not None:
            return best_org[1]
        description = obj.get("description")
        if isinstance(description, str) and description.strip():
            parts.append(description.strip())
        for mult_key in ("quotaMultiplier", "quota_multiplier", "tierMultiplier", "tier_multiplier", "multiplier"):
            val = obj.get(mult_key)
            if isinstance(val, (int, float)) and val in {5, 20}:
                parts.append(f"{int(val)}x")
                break
        if not parts:
            return None
        joined = " ".join(parts)
        if re.search(r"(?:(?:^|[^0-9])(20|5)\s*(?:[x×](?:[^a-z0-9]|$)|倍)|ultra[_\-\s]*(20|5)(?:[x×]|[^0-9]|$))", joined, re.I):
            return joined
        return recognized or parts[0]

    paid = payload.get("paidTier") or payload.get("paid_tier")
    current = payload.get("currentTier") or payload.get("current_tier")
    allowed = payload.get("allowedTiers") or payload.get("allowed_tiers") or []
    if not isinstance(allowed, list):
        allowed = []

    def is_active(tier: Any) -> bool:
        return isinstance(tier, dict) and any(
            tier.get(k) is True for k in ("isActive", "is_active", "selected", "isSubscribed", "is_subscribed", "entitled")
        )

    active_paid = next(
        (t for t in allowed if is_active(t) and normalize_subscription_tier(pick(t))["tierCode"] not in (None, "FREE")),
        None,
    )
    active_any = next((t for t in allowed if is_active(t)), None)
    default_tier = next((t for t in allowed if isinstance(t, dict) and (t.get("isDefault") is True or t.get("is_default") is True)), None)
    free_tier = next((t for t in allowed if isinstance(t, dict) and t.get("id") == "free-tier"), None)
    return (
        pick(paid)
        or pick(current)
        or pick(active_paid)
        or pick(active_any)
        or pick(default_tier)
        or pick(free_tier)
        or "free-tier"
    )


def fetch_account_quota_via_cloudcode(
    access_token: str,
    *,
    email: str = "",
    project_id: str = "",
    http_fn: Callable[..., dict[str, Any]] | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Query Google CloudCode internal quota endpoints (Daily -> Sandbox, never Prod for quota)."""
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    requester = http_fn or _default_http_json
    headers = {
        "Authorization": f"Bearer {access_token}",
        "User-Agent": "antigravity/2.40.0",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    resolved_project = project_id
    raw_tier_id: str | None = None
    for base_url in (CLOUDCODE_DAILY_URL, CLOUDCODE_SANDBOX_URL, CLOUDCODE_PROD_URL):
        body = {
            "metadata": {
                "ideName": "antigravity",
                "ideType": "ANTIGRAVITY",
                "pluginType": "GEMINI",
                "updateChannel": "stable",
            },
            "mode": "FULL_ELIGIBILITY_CHECK",
        }
        if resolved_project:
            body["cloudaicompanionProject"] = resolved_project
        try:
            res = requester(
                f"{base_url}/v1internal:loadCodeAssist",
                method="POST",
                headers=headers,
                body=json.dumps(body).encode("utf-8"),
                timeout_sec=10.0,
            )
        except Exception:
            continue
        if res.get("status") == 429:
            raise CloudCodeError("rate_limited_429", status=429, retry_after_ms=_parse_retry_after_ms(res.get("retryAfter")))
        if res.get("status") in {401, 403}:
            text = str(res.get("text") or "")
            low = text.lower()
            is_validation = any(tok in low for tok in ("validation_required", "verify your account", "validation_url"))
            sus = None if is_validation else detect_suspended_signal(text)
            raise CloudCodeError(
                f"cloudcode_auth_{res.get('status')}",
                status=res.get("status"),
                is_auth_invalid=False,
                is_cloudcode_forbidden=not bool(sus),
                is_suspended=bool(sus),
                is_validation_required=is_validation,
            )
        if res.get("ok") and isinstance(res.get("json"), dict):
            data = res["json"]
            raw_proj = data.get("cloudaicompanionProject") or data.get("cloudaicompanion_project")
            if isinstance(raw_proj, str) and raw_proj:
                resolved_project = raw_proj
            elif isinstance(raw_proj, dict) and raw_proj.get("id"):
                resolved_project = str(raw_proj["id"])
            raw_tier_id = _extract_tier_from_load_code_assist(data)
            break

    tier_info = normalize_subscription_tier(raw_tier_id)
    payload_bytes = json.dumps({"project": resolved_project} if resolved_project else {}).encode("utf-8")

    avail_res: dict[str, Any] | None = None
    summary_res: dict[str, Any] | None = None
    last_err: CloudCodeError | None = None

    for base_url in (CLOUDCODE_DAILY_URL, CLOUDCODE_SANDBOX_URL):
        cand_avail: dict[str, Any] | None = None
        cand_sum: dict[str, Any] | None = None
        req_exc: Exception | None = None
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_avail = pool.submit(
                requester,
                f"{base_url}/v1internal:fetchAvailableModels",
                method="POST",
                headers=headers,
                body=payload_bytes,
                timeout_sec=10.0,
            )
            f_sum = pool.submit(
                requester,
                f"{base_url}/v1internal:retrieveUserQuotaSummary",
                method="POST",
                headers=headers,
                body=payload_bytes,
                timeout_sec=10.0,
            )
            try:
                cand_avail = f_avail.result()
            except Exception as exc:
                req_exc = exc
            try:
                cand_sum = f_sum.result()
            except Exception as exc:
                if req_exc is None:
                    req_exc = exc

        for item in (cand_sum, cand_avail):
            if not isinstance(item, dict):
                continue
            if item.get("status") == 429:
                raise CloudCodeError("rate_limited_429", status=429, retry_after_ms=_parse_retry_after_ms(item.get("retryAfter")))
            if item.get("status") in {401, 403}:
                text = str(item.get("text") or "")
                low = text.lower()
                is_validation = any(tok in low for tok in ("validation_required", "verify your account", "validation_url"))
                sus = None if is_validation else detect_suspended_signal(text)
                raise CloudCodeError(
                    f"cloudcode_quota_auth_{item.get('status')}",
                    status=item.get("status"),
                    is_auth_invalid=False,
                    is_cloudcode_forbidden=not bool(sus),
                    is_suspended=bool(sus),
                    is_validation_required=is_validation,
                )

        if isinstance(cand_sum, dict) and cand_sum.get("ok"):
            avail_res, summary_res = cand_avail, cand_sum
            break
        if isinstance(cand_avail, dict) and cand_avail.get("ok") and avail_res is None:
            avail_res, summary_res = cand_avail, cand_sum
        if req_exc is not None:
            last_err = CloudCodeError(f"cloudcode_network_error:{req_exc}")
        else:
            st = (cand_sum or {}).get("status") or (cand_avail or {}).get("status")
            last_err = CloudCodeError(f"cloudcode_quota_http_{st}", status=(cand_sum or {}).get("status"))

    if avail_res is None and summary_res is None:
        raise last_err or CloudCodeError("cloudcode_quota_failed")

    models_obj = (avail_res.get("json") or {}).get("models") if (avail_res and avail_res.get("ok") and isinstance(avail_res.get("json"), dict)) else {}
    configs: list[dict[str, Any]] = []
    if isinstance(models_obj, dict):
        for model_key, model_val in models_obj.items():
            if not isinstance(model_val, dict):
                continue
            if any(model_val.get(flag) is True for flag in ("isInternal", "is_internal", "disabled", "isDisabled", "is_disabled")):
                continue
            configs.append({
                "modelId": model_key,
                "label": model_val.get("displayName") or model_val.get("display_name") or model_key,
                "modelOrAlias": {"model": model_val.get("model") or model_key},
                "quotaInfo": model_val.get("quotaInfo") or model_val.get("quota_info"),
            })

    resolved_tier_name = tier_info["tierName"] or raw_tier_id
    user_status_compat = {
        "userStatus": {
            "email": email,
            "userTier": {"id": raw_tier_id or resolved_tier_name, "name": resolved_tier_name} if resolved_tier_name else None,
            "cascadeModelConfigData": {"clientModelConfigs": configs},
        }
    }
    summary_json = summary_res.get("json") if (summary_res and summary_res.get("ok") and isinstance(summary_res.get("json"), dict)) else None
    snapshot = build_quota_snapshot(
        user_status_res=user_status_compat,
        quota_summary_res=summary_json,
        cascade_model_configs=configs,
        now_ms=now,
    )
    return {
        "ok": True,
        "projectId": resolved_project or None,
        "tierId": raw_tier_id,
        "tierName": resolved_tier_name,
        "snapshot": snapshot,
    }
