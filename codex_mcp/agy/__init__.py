"""Native zero-dependency Python AGY account management and smart auto-switching engine."""

from __future__ import annotations

from .accounts import NativeAccountsManager, normalize_email
from .auto_switch import (
    DEFAULT_LOW_QUOTA_THRESHOLD_PCT,
    PROACTIVE_MIN_EARLIER_MS,
    TAIL_WEEKLY_THRESHOLD_PCT,
    AutoSwitchController,
    evaluate_gemini_eligibility,
    is_fresh_account,
    rank_auto_switch_candidates,
    select_auto_switch_candidate,
)
from .credentials import SystemCredentialStore, infer_oauth_slot
from .oauth_login import AgyOAuthLoginManager
from .service import AgyService

__all__ = [
    "AgyOAuthLoginManager",
    "AgyService",
    "AutoSwitchController",
    "DEFAULT_LOW_QUOTA_THRESHOLD_PCT",
    "NativeAccountsManager",
    "PROACTIVE_MIN_EARLIER_MS",
    "SystemCredentialStore",
    "TAIL_WEEKLY_THRESHOLD_PCT",
    "evaluate_gemini_eligibility",
    "infer_oauth_slot",
    "is_fresh_account",
    "normalize_email",
    "rank_auto_switch_candidates",
    "select_auto_switch_candidate",
]
