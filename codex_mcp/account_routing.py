"""Session-scoped Codex account binding resolution and immutable execution context."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from codex_mcp.account_pool import (
    DEFAULT_ACCOUNT_ID,
    AccountPoolStore,
    _auth_file_for_home,
    _decode_jwt_payload,
    _has_auth_file,
)


CODEX_ACCOUNT_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")


@dataclass(frozen=True, slots=True)
class ExecutionContext:
    """Immutable per-call/per-job execution identity frozen at admission."""

    session_key: str | None
    binding_mode: str  # "pinned" | "follow_global"
    account_id: str
    account_label: str
    codex_home: Path
    profile_fingerprint: str | None
    engine: str  # "codex" | "pi"

    @property
    def is_pinned(self) -> bool:
        return self.binding_mode == "pinned"


def validate_codex_account_id(value: Any, *, field: str = "prefs.codex_account_id") -> str | None:
    """Validate optional session-scoped codex_account_id; returns None when clearing to follow_global."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string or null.")
    cleaned = value.strip()
    if not cleaned:
        return None
    if cleaned == "__next__" or not CODEX_ACCOUNT_ID_PATTERN.fullmatch(cleaned):
        raise ValueError(f"{field} has invalid account id: {value!r}.")
    return cleaned


def compute_profile_fingerprint(
    account: dict[str, Any],
    *,
    live_account: dict[str, Any] | None = None,
) -> str | None:
    """Compute a stable non-secret identity hash from email/sub/account/home (never tokens)."""
    keys = ("email", "user_id", "userId", "account_id", "accountId", "id")
    raw_home = str(account.get("codex_home") or "").strip()
    auth_file = _auth_file_for_home(raw_home)
    try:
        auth = json.loads(auth_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        auth = {}
    if not isinstance(auth, dict):
        auth = {}
    tokens = auth.get("tokens")
    tokens = tokens if isinstance(tokens, dict) else {}
    token = tokens.get("id_token")
    claims = _decode_jwt_payload(token) if isinstance(token, str) else {}
    claims_identity = {"email": claims.get("email"), "user_id": claims.get("sub")}
    live = live_account if isinstance(live_account, dict) else {}
    fields: dict[str, str] = {}
    for prefix, identity in (("", live), ("auth.", auth), ("tokens.", tokens), ("claims.", claims_identity)):
        for key in keys:
            if identity.get(key):
                val = str(identity[key]).strip()
                fields[prefix + key] = val.casefold() if key == "email" else val
    try:
        resolved_home = str(auth_file.parent.resolve())
    except OSError:
        resolved_home = str(auth_file.parent)
    if resolved_home:
        fields["home"] = resolved_home.casefold() if "\\" in resolved_home else resolved_home
    if not fields:
        return None
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode("utf-8")).hexdigest()[:24]


def resolve_session_account_binding(
    prefs: dict[str, Any],
    account_pool: AccountPoolStore,
    *,
    session_key: str | None = None,
    require_usable: bool = False,
    allow_api_key: bool = False,
    persist_global: bool = False,
) -> tuple[dict[str, Any], dict[str, Any] | None, Path | None]:
    """Resolve effective Codex account for a session without silently falling back on broken pins.

    Returns ``(binding_view, resolved_account_dict_or_None, codex_home_Path_or_None)``.
    When ``require_usable=True`` and a pinned account is missing/disabled/unauthenticated,
    raises a fail-loud ``RuntimeError("CODEX_PINNED_ACCOUNT_UNAVAILABLE: ...")``.
    """
    configured = prefs.get("codex_accounts")
    accounts = account_pool.normalize_accounts(configured)
    by_id = {acc["id"]: acc for acc in accounts}
    global_active = account_pool.get_active_account(accounts, persist=persist_global)
    global_active_id = str(global_active["id"])
    global_active_label = str(global_active.get("label") or global_active_id)

    raw_pinned = prefs.get("codex_account_id") if session_key is not None or prefs.get("session_key") is not None else None
    pinned_id = raw_pinned.strip() if isinstance(raw_pinned, str) and raw_pinned.strip() else None

    if not pinned_id:
        auth_file = _auth_file_for_home(global_active.get("codex_home"))
        has_auth = allow_api_key or _has_auth_file(global_active.get("codex_home"))
        status = "ready" if has_auth else "no_auth"
        binding = {
            "mode": "follow_global",
            "pinned_account_id": None,
            "effective_account_id": global_active_id,
            "effective_account_label": global_active_label,
            "global_active_account_id": global_active_id,
            "global_active_account_label": global_active_label,
            "status": status,
        }
        return binding, global_active, auth_file.parent

    target = by_id.get(pinned_id)
    if target is None:
        binding = {
            "mode": "pinned",
            "pinned_account_id": pinned_id,
            "effective_account_id": None,
            "effective_account_label": pinned_id,
            "global_active_account_id": global_active_id,
            "global_active_account_label": global_active_label,
            "status": "missing",
        }
        if require_usable:
            raise RuntimeError(
                f"CODEX_PINNED_ACCOUNT_UNAVAILABLE: Pinned Codex account {pinned_id!r} no longer exists. "
                "Re-bind this conversation to another account or switch back to Follow Global."
            )
        return binding, None, None

    label = str(target.get("label") or pinned_id)
    auth_file = _auth_file_for_home(target.get("codex_home"))
    if not target.get("enabled", True):
        binding = {
            "mode": "pinned",
            "pinned_account_id": pinned_id,
            "effective_account_id": pinned_id,
            "effective_account_label": label,
            "global_active_account_id": global_active_id,
            "global_active_account_label": global_active_label,
            "status": "disabled",
        }
        if require_usable:
            raise RuntimeError(
                f"CODEX_PINNED_ACCOUNT_UNAVAILABLE: Pinned Codex account '{label}' ({pinned_id}) is disabled. "
                "Enable it, re-bind this conversation, or switch back to Follow Global."
            )
        return binding, target, auth_file.parent

    if not _has_auth_file(target.get("codex_home")):
        binding = {
            "mode": "pinned",
            "pinned_account_id": pinned_id,
            "effective_account_id": pinned_id,
            "effective_account_label": label,
            "global_active_account_id": global_active_id,
            "global_active_account_label": global_active_label,
            "status": "no_auth",
        }
        if require_usable:
            raise RuntimeError(
                f"CODEX_PINNED_ACCOUNT_UNAVAILABLE: Pinned Codex account '{label}' ({pinned_id}) has no valid auth.json credentials. "
                "Sign in again, re-bind this conversation, or switch back to Follow Global."
            )
        return binding, target, auth_file.parent

    binding = {
        "mode": "pinned",
        "pinned_account_id": pinned_id,
        "effective_account_id": pinned_id,
        "effective_account_label": label,
        "global_active_account_id": global_active_id,
        "global_active_account_label": global_active_label,
        "status": "ready",
    }
    return binding, target, auth_file.parent


def resolve_account_by_id(
    prefs: dict[str, Any],
    account_pool: AccountPoolStore,
    account_id: str,
) -> tuple[dict[str, Any], Path]:
    """Resolve an explicit account_id without falling back to global active account."""
    accounts = account_pool.normalize_accounts(prefs.get("codex_accounts"))
    target = next((a for a in accounts if a["id"] == account_id), None)
    if target is None:
        raise ValueError(f"Unknown Codex account id: {account_id!r}")
    return target, _auth_file_for_home(target.get("codex_home")).parent


__all__ = [
    "CODEX_ACCOUNT_ID_PATTERN",
    "DEFAULT_ACCOUNT_ID",
    "ExecutionContext",
    "compute_profile_fingerprint",
    "resolve_account_by_id",
    "resolve_session_account_binding",
    "validate_codex_account_id",
]
