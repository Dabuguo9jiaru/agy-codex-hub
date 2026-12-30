"""Unit tests for independent AGY account store, one-time migration, rollback, and safe auto-switch ranking."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from codex_mcp.agy.accounts import (
    BACKUP_DIRECT_REFRESH_COOLDOWN_MS,
    NativeAccountsManager,
    evaluate_direct_refresh_policy,
)
from codex_mcp.agy.auto_switch import (
    AutoSwitchController,
    RESET_CALIBRATION_GRACE_MS,
    WEEKLY_CYCLE_MS,
    is_surplus_abundant_pool,
    project_weekly_window,
    rank_auto_switch_candidates,
    select_auto_switch_candidate,
    sort_accounts_by_switch_order,
    upcoming_weekly_reset,
)
from codex_mcp.agy.cloudcode import CloudCodeError
from codex_mcp.agy.credentials import SystemCredentialStore
from codex_mcp.agy.service import AgyService


class _MemKeyring:
    def __init__(self) -> None:
        self.slots: dict[str, str] = {}

    def read(self, account: str) -> str | None:
        return self.slots.get(account)

    def write(self, account: str, secret: str) -> dict[str, object]:
        self.slots[account] = secret
        return {"ok": True}

    def delete(self, account: str) -> dict[str, object]:
        self.slots.pop(account, None)
        return {"ok": True}


def _acct(
    account_id: str,
    email: str,
    *,
    is_active: bool = False,
    w_pct: float = 50.0,
    w_reset: float | None = None,
    h_pct: float | None = 80.0,
    h_reset: float | None = None,
    updated_at: float = 1_000_000.0,
) -> dict:
    return {
        "accountId": account_id,
        "email": email,
        "isActive": is_active,
        "switchable": not is_active,
        "quotaUpdatedAtMs": updated_at,
        "pools": [{
            "poolKey": "shared_gemini_main",
            "label": "Gemini",
            "fiveHour": {"remainingPct": h_pct, "resetAtMs": h_reset, "isResetPassed": bool(h_reset is not None and h_reset <= updated_at)},
            "weekly": {"remainingPct": w_pct, "resetAtMs": w_reset, "isResetPassed": bool(w_reset is not None and w_reset <= updated_at)},
        }],
    }


class TestNativeAccountsAndAutoSwitch(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.data_dir = self.root / "data"
        self.home = self.root / "home"
        self.home.mkdir()
        self.keyring = _MemKeyring()
        self.cred = SystemCredentialStore(home_dir=self.home, platform="win32", keyring_backend=self.keyring)

    def test_one_time_readonly_migration_imports_accounts_and_skips_stale_error(self) -> None:
        legacy_path = self.root / "legacy_accounts_v1.json"
        legacy_path.write_text(json.dumps({
            "activeAccountEmail": "a@example.test",
            "accounts": {
                "a@example.test": {
                    "email": "a@example.test", "name": "Alice", "oauthSlot": "unified",
                    "credential": {"accessToken": "at-a", "refreshToken": "rt-a"},
                },
                "b@example.test": {
                    "email": "b@example.test", "name": "Bob", "oauthSlot": "classic",
                    "credential": {"accessToken": "at-b", "refreshToken": "rt-b"},
                },
            },
            "autoSwitchStatus": {
                "lastResult": {"ok": False, "error": "stale old v1.0.14 failure", "rolledBack": True},
            },
        }), encoding="utf-8")

        mgr = NativeAccountsManager(
            data_dir=self.data_dir,
            credential_store=self.cred,
            connect_host_fn=lambda: (_ for _ in ()).throw(RuntimeError("offline")),
            legacy_accounts_path=legacy_path,
            disable_legacy_migration=False,
        )
        state = mgr.get_overview_state()
        self.assertEqual(len(state["accounts"]), 2)
        self.assertFalse(state["directBackupQueryEnabled"])  # safe zero-direct-API default
        self.assertIsNone(state["switchStatus"]["lastResult"])  # old failure NOT imported

        # Weekly backfill must never re-import accounts added after migration.
        legacy_path.write_text(json.dumps({"accounts": {"c@example.test": {"email": "c@example.test"}}}), encoding="utf-8")
        state2 = mgr.get_overview_state()
        self.assertEqual(sorted(a["email"] for a in state2["accounts"]), ["a@example.test", "b@example.test"])

    def test_cloudcode_backoff_keeps_desktop_switchable_and_auth_failures_block(self) -> None:
        now = 1_800_000_000_000

        def refresh(rt, **kwargs):
            if rt == "oauth":
                raise CloudCodeError("oauth_invalid_grant", status=400, is_auth_invalid=True)
            return {"accessToken": rt, "refreshToken": rt, "expiresAt": now + 3600_000}

        def quota(at, **kwargs):
            if at == "suspended":
                raise CloudCodeError("cloudcode_auth_403", status=403, is_suspended=True)
            raise CloudCodeError(f"cloudcode_auth_{at}", status=int(at), is_cloudcode_forbidden=True)

        mgr = NativeAccountsManager(
            data_dir=self.data_dir, credential_store=self.cred, now_ms_fn=lambda: now,
            cloudcode_refresh_token_fn=refresh, cloudcode_quota_fn=quota, disable_legacy_migration=True,
        )
        store = mgr._load_store()
        store["settings"]["directBackupQueryEnabled"] = True
        for case in ("401", "403", "oauth", "suspended"):
            email = case + "@example.test"
            store["accounts"][email] = {"email": email, "credential": {"refreshToken": case}}
        mgr._save_store(store)
        svc = AgyService(data_dir=self.data_dir, accounts_manager=mgr, now_ms_fn=lambda: now)
        self.addCleanup(svc.close)
        for status in (401, 403):
            email = f"{status}@example.test"
            result = svc.refresh_quota(account_id=email)
            retry_at = now + 30 * 60_000
            self.assertEqual((result["status"], result["reason"], result["retryAtMs"]), ("failed", "refresh_failed", retry_at))
            self.assertTrue(result["account"]["switchable"])
            self.assertIsNone(result["account"]["switchBlockReason"])
            self.assertEqual(mgr._backoff_until_ms[email], retry_at)
            saved = json.loads(mgr.store_path.read_text(encoding="utf-8"))["accounts"][email]
            self.assertFalse(saved.get("authInvalid"))
            self.assertEqual(saved["backoffUntilMs"], retry_at)
            self.assertEqual(mgr.refresh_account_quota(email)["retryAtMs"], retry_at)

        self.assertEqual(mgr.refresh_account_quota("oauth@example.test")["reason"], "auth_invalid")
        self.assertEqual(mgr.refresh_account_quota("suspended@example.test")["reason"], "account_suspended")
        records = mgr._load_store()["accounts"]
        self.assertTrue(records["oauth@example.test"]["authInvalid"])
        self.assertTrue(records["suspended@example.test"]["suspended"])

    def test_load_repairs_only_cloudcode_auth_errors_and_persists_once(self) -> None:
        mgr = NativeAccountsManager(data_dir=self.data_dir, credential_store=self.cred, disable_legacy_migration=True)
        store = mgr._load_store()
        errors = ("cloudcode_auth_403", "cloudcode_quota_auth_403", "CloudCode_auth_401",
                  "cloudcode_quota_auth_401", "oauth_invalid_grant:invalid_grant", "suspended")
        for i, error in enumerate(errors):
            store["accounts"][f"{i}@example.test"] = {"authInvalid": True, "authError": error}
        mgr._save_store(store)
        with patch.object(mgr, "_save_store", wraps=mgr._save_store) as save:
            loaded = mgr._load_store()
            self.assertEqual(mgr._load_store(), loaded)
            save.assert_called_once()
        for i, error in enumerate(errors):
            rec = loaded["accounts"][f"{i}@example.test"]
            if error.lower().startswith("cloudcode_"):
                self.assertIs(rec["authInvalid"], False)
                self.assertIsNone(rec["authError"])
            else:
                self.assertEqual(rec, store["accounts"][f"{i}@example.test"])

    def test_legacy_backfill_only_adds_missing_gemini_weekly(self) -> None:
        legacy = self.root / "viewer.json"
        mgr = NativeAccountsManager(data_dir=self.data_dir, credential_store=self.cred, legacy_accounts_path=legacy)
        store = mgr._load_store()
        gemini = "shared_gemini_main"
        five = {"windowKey": "5h", "remainingPct": 73}
        weekly = {"windowShort": "7d", "remainingPct": 0, "resetAtMs": 6000}
        store["accounts"] = {
            "a@example.test": {
                "lastQuotaUpdatedAtMs": 5000, "credential": {"refreshToken": "current"},
                "quotaSnapshot": {"pools": [{"poolKey": gemini, "buckets": [five, {"windowKey": "weekly"}]}]},
                "weeklyAnchors": {"shared_3p_pool": {"observedRemainingPct": 40}},
            },
            "b@example.test": {"weeklyAnchors": {gemini: {"observedRemainingPct": 0}}},
            "c@example.test": {"quotaSnapshot": {"pools": [{"poolKey": gemini, "primaryBucket": {
                "windowKey": "weekly", "remainingPct": 94,
            }}]}},
            "d@example.test": {},
        }
        mgr._save_store(store)
        old = {
            "lastQuotaUpdatedAtMs": 1000, "credential": {"refreshToken": "old"},
            "quotaSnapshot": {"pools": [{"poolKey": gemini, "buckets": [{"windowKey": "5h", "remainingPct": 1}, weekly]}]},
        }
        original = json.dumps({"accounts": {f"{key}@example.test": old for key in "ABCDE"}})
        legacy.write_text(original, encoding="utf-8")
        with patch.object(mgr, "_save_store", wraps=mgr._save_store) as save:
            records = mgr._load_store()["accounts"]
            self.assertEqual(mgr._load_store()["accounts"], records)
            save.assert_called_once()
        self.assertEqual(legacy.read_text(encoding="utf-8"), original)
        self.assertEqual(records.keys(), store["accounts"].keys())
        rec = records["a@example.test"]
        self.assertEqual(rec["credential"], {"refreshToken": "current"})
        self.assertEqual(rec["lastQuotaUpdatedAtMs"], 5000)
        self.assertEqual(rec["quotaSnapshot"]["pools"][0]["buckets"], [five, weekly])
        self.assertEqual(rec["weeklyAnchors"][gemini]["observedRemainingPct"], 0)
        self.assertEqual(rec["weeklyAnchors"][gemini]["observedAtMs"], 1000)
        self.assertEqual(rec["weeklyAnchors"]["shared_3p_pool"]["observedRemainingPct"], 40)
        for email in ("b@example.test", "c@example.test"):
            self.assertEqual(records[email], store["accounts"][email])
        self.assertEqual(records["d@example.test"]["quotaSnapshot"]["pools"][0]["buckets"], [weekly])

    def test_restart_verification_wrong_account_and_timeout_rollback(self) -> None:
        now = [10_000_000]
        host_email = ["a@example.test"]
        host_pid = [100]

        class FakeHost:
            def rpc(self_h, method, body=None, timeout_sec=8.0):
                if method == "GetUserStatus":
                    return {"userStatus": {"email": host_email[0]}}
                return {}

        mgr = NativeAccountsManager(
            data_dir=self.data_dir,
            credential_store=self.cred,
            connect_host_fn=lambda: FakeHost(),
            get_host_pid_fn=lambda: host_pid[0],
            now_ms_fn=lambda: now[0],
            disable_legacy_migration=True,
        )
        store = mgr._load_store()
        store["activeAccountEmail"] = "a@example.test"
        store["accounts"] = {
            "a@example.test": {"email": "a@example.test", "accountScopeKey": "a", "oauthSlot": "classic", "credential": {"accessToken": "at-a", "refreshToken": "rt-a"}},
            "b@example.test": {"email": "b@example.test", "accountScopeKey": "b", "oauthSlot": "unified", "credential": {"accessToken": "at-b", "refreshToken": "rt-b"}},
        }
        mgr._save_store(store)

        res = mgr.switch_active_account("b@example.test", restart_client=lambda: {"ok": True}, host_pid=100)
        self.assertTrue(res["ok"])
        self.assertTrue(res["restartPending"])

        # Host restarts (new PID 200) after 30s but still reports a@example.test -> wrong account + rollback!
        host_pid[0] = 200
        now[0] += 30_000
        mgr.detect_current_active_account()
        last = mgr.get_overview_state()["switchStatus"]["lastResult"]
        self.assertFalse(last["ok"])
        self.assertEqual(last["reason"], "switch_wrong_account")
        self.assertTrue(last["rolledBack"])

        # Dismiss notice clears it cleanly
        mgr.dismiss_switch_notice()
        self.assertIsNone(mgr.get_overview_state()["switchStatus"]["lastResult"])

    def test_safe_mode_promotes_reset_passed_backup_without_direct_api(self) -> None:
        now = 2_000_000_000.0
        accounts = [
            _acct("active", "active@example.test", is_active=True, w_pct=50.0, w_reset=now + 5 * 86400_000, h_pct=5.0, h_reset=now + 3600_000, updated_at=now - 10_000),
            # Tail <5% account (must NOT be chosen as Tier 0!)
            _acct("tail", "tail@example.test", w_pct=0.61, w_reset=now + 2 * 86400_000, h_pct=100.0, h_reset=now - 1000, updated_at=now - 86400_000),
            # Weekly 0% but reset timestamp ALREADY PASSED (≈ 已重置) -> safe mode promotes it over tail!
            _acct("reset_ok", "guet.gemini@example.test", w_pct=0.0, w_reset=now - 3600_000, h_pct=0.0, h_reset=now - 3600_000, updated_at=now - 5 * 86400_000),
        ]
        # Safe mode (direct_backup_query_enabled=False): picks reset-passed account instead of blocking!
        picked = select_auto_switch_candidate(accounts, "active@example.test", now, direct_backup_query_enabled=False, for_proactive=False)
        self.assertIsNotNone(picked)
        self.assertEqual(picked["email"], "guet.gemini@example.test")

        # Confirmed positive >=5% standby still beats assumed-reset standby
        accounts.append(_acct("confirmed", "guet.lizhou@example.test", w_pct=41.0, w_reset=now + 5 * 86400_000, h_pct=82.0, h_reset=now + 7200_000, updated_at=now - 3600_000))
        picked2 = select_auto_switch_candidate(accounts, "active@example.test", now, direct_backup_query_enabled=False, for_proactive=False)
        self.assertEqual(picked2["email"], "guet.lizhou@example.test")

        # Tail candidate only returned when tail_only=True
        tail_pick = select_auto_switch_candidate(accounts, "active@example.test", now, direct_backup_query_enabled=False, tail_only=True)
        self.assertEqual(tail_pick["email"], "tail@example.test")
        self.assertAlmostEqual(tail_pick["weeklyRemainingPct"], 0.61, places=4)

        # Un-passed 0% account is NEVER promoted
        unpassed_only = [
            accounts[0],
            _acct("still_zero", "zero@example.test", w_pct=0.0, w_reset=now + 3600_000, h_pct=100.0, h_reset=now - 1000, updated_at=now - 10_000),
        ]
        self.assertIsNone(select_auto_switch_candidate(unpassed_only, "active@example.test", now, direct_backup_query_enabled=False))

    def test_dual_container_weekly_projection_rolls_multi_week_and_handles_rollback(self) -> None:
        t0 = 1_800_000_000_000.0
        win = {"windowKey": "weekly", "windowShort": "7d", "windowDurationMs": WEEKLY_CYCLE_MS, "resetAtMs": t0, "remainingPct": 0.0}

        # Before reset (and clock rollback)
        p_before = project_weekly_window(win, t0 - 1000)
        self.assertEqual(p_before["cyclesAdvanced"], 0)
        self.assertEqual(p_before["projectedNextResetAtMs"], int(t0))
        self.assertIsNone(p_before["lastPassedResetAtMs"])
        self.assertFalse(p_before["isProjected"])
        self.assertFalse(p_before["needsCalibration"])

        # Within 60s grace window right after t0 -> rolled, but NOT yet needing calibration
        p_grace = project_weekly_window(win, t0 + 30_000)
        self.assertEqual(p_grace["cyclesAdvanced"], 1)
        self.assertEqual(p_grace["lastPassedResetAtMs"], int(t0))
        self.assertEqual(p_grace["projectedNextResetAtMs"], int(t0 + WEEKLY_CYCLE_MS))
        self.assertTrue(p_grace["isProjected"])
        self.assertFalse(p_grace["needsCalibration"])

        # After 60s grace -> needsCalibration=True until calibrated for t0
        p_due = project_weekly_window(win, t0 + RESET_CALIBRATION_GRACE_MS + 1000)
        self.assertTrue(p_due["needsCalibration"])
        p_cal = project_weekly_window(win, t0 + RESET_CALIBRATION_GRACE_MS + 1000, last_calibrated_reset_at_ms=t0)
        self.assertFalse(p_cal["needsCalibration"])

        # 3+ weeks offline -> jumps straight to cycle 4 and needs calibration for t0 + 3*7d
        p_3w = project_weekly_window(win, t0 + 3 * WEEKLY_CYCLE_MS + 120_000, last_calibrated_reset_at_ms=t0)
        self.assertEqual(p_3w["cyclesAdvanced"], 4)
        self.assertEqual(p_3w["lastPassedResetAtMs"], int(t0 + 3 * WEEKLY_CYCLE_MS))
        self.assertEqual(p_3w["projectedNextResetAtMs"], int(t0 + 4 * WEEKLY_CYCLE_MS))
        self.assertTrue(p_3w["needsCalibration"])

        # Non-7d daily window must NOT roll 7 days
        daily_win = {"windowKey": "daily", "windowShort": "24h", "windowDurationMs": 24 * 3600 * 1000, "resetAtMs": t0}
        p_daily = project_weekly_window(daily_win, t0 + 2 * WEEKLY_CYCLE_MS)
        self.assertEqual(p_daily["cyclesAdvanced"], 0)
        self.assertFalse(p_daily["isProjected"])

    def test_direct_refresh_gate_blocks_exhausted_and_cached_even_with_manual_force(self) -> None:
        now = [1_800_000_000_000]
        cloud_calls: list[str] = []

        def fake_refresh_tok(rt, **kwargs):
            return {"accessToken": f"at-{rt}", "refreshToken": rt, "expiresAt": now[0] + 3600_000}

        def fake_cloud_quota(at, *, email, **kwargs):
            cloud_calls.append(email)
            return {
                "snapshot": {
                    "pools": [{
                        "poolKey": "shared_gemini_main",
                        "buckets": [
                            {"windowKey": "5h", "windowShort": "5h", "windowDurationMs": 5 * 3600_000, "remainingPct": 100.0, "resetAtMs": now[0] + 5 * 3600_000},
                            {"windowKey": "weekly", "windowShort": "7d", "windowDurationMs": WEEKLY_CYCLE_MS, "remainingPct": 100.0, "resetAtMs": now[0] + WEEKLY_CYCLE_MS},
                        ],
                    }]
                }
            }

        mgr = NativeAccountsManager(
            data_dir=self.data_dir,
            credential_store=self.cred,
            connect_host_fn=lambda: (_ for _ in ()).throw(RuntimeError("offline")),
            cloudcode_refresh_token_fn=fake_refresh_tok,
            cloudcode_quota_fn=fake_cloud_quota,
            now_ms_fn=lambda: now[0],
            disable_legacy_migration=True,
        )
        store = mgr._load_store()
        store["settings"]["directBackupQueryEnabled"] = True
        store["activeAccountEmail"] = "active@example.test"
        store["accounts"] = {
            "active@example.test": {"email": "active@example.test", "accountScopeKey": "act", "credential": {"refreshToken": "rt-act"}},
            "zero@example.test": {
                "email": "zero@example.test", "accountScopeKey": "zero", "credential": {"refreshToken": "rt-zero"},
                "quotaSnapshot": {"pools": [{"poolKey": "shared_gemini_main", "buckets": [
                    {"windowKey": "weekly", "windowShort": "7d", "windowDurationMs": WEEKLY_CYCLE_MS, "remainingPct": 0.0, "resetAtMs": now[0] + 3 * 86400_000},
                ]}]},
            },
            "cached@example.test": {
                "email": "cached@example.test", "accountScopeKey": "cached", "credential": {"refreshToken": "rt-cached"},
                "quotaSnapshot": {"pools": [{"poolKey": "shared_gemini_main", "buckets": [
                    {"windowKey": "weekly", "windowShort": "7d", "windowDurationMs": WEEKLY_CYCLE_MS, "remainingPct": 60.0, "resetAtMs": now[0] + 2 * 86400_000},
                ]}]},
            },
            "due@example.test": {
                "email": "due@example.test", "accountScopeKey": "due", "credential": {"refreshToken": "rt-due"},
                "quotaSnapshot": {"pools": [{"poolKey": "shared_gemini_main", "buckets": [
                    {"windowKey": "weekly", "windowShort": "7d", "windowDurationMs": WEEKLY_CYCLE_MS, "remainingPct": 0.0, "resetAtMs": now[0] - 120_000},
                ]}]},
            },
        }
        mgr._save_store(store)

        # Weekly exhausted before reset -> strictly skipped EVEN with manual=True, force=True
        r_zero = mgr.refresh_account_quota("zero@example.test", manual=True, force=True)
        self.assertFalse(r_zero["ok"])
        self.assertTrue(r_zero["skippedByPolicy"])
        self.assertEqual(r_zero["reason"], "weekly_exhausted_waiting_reset")
        self.assertEqual(cloud_calls, [])

        # Same-cycle positive cache -> strictly skipped to save CloudCode calls
        r_cached = mgr.refresh_account_quota("cached@example.test", manual=True, force=True)
        self.assertFalse(r_cached["ok"])
        self.assertTrue(r_cached["skippedByPolicy"])
        self.assertEqual(r_cached["reason"], "cycle_cache_valid")
        self.assertEqual(cloud_calls, [])

        # Weekly reset passed (>60s grace) -> allowed ONCE, updates Container A anchor, then blocked on retry
        r_due = mgr.refresh_account_quota("due@example.test", manual=True, force=True)
        self.assertTrue(r_due["ok"])
        self.assertEqual(cloud_calls, ["due@example.test"])

        # Immediate manual retry hits 10m cooldown (manual+force cannot bypass!)
        r_cd = mgr.refresh_account_quota("due@example.test", manual=True, force=True)
        self.assertFalse(r_cd["ok"])
        self.assertEqual(r_cd["reason"], "cooldown")
        self.assertEqual(cloud_calls, ["due@example.test"])

        # After cooldown expires, new cycle cache is valid -> still skipped without extra network call
        now[0] += BACKUP_DIRECT_REFRESH_COOLDOWN_MS + 5_000
        r_post = mgr.refresh_account_quota("due@example.test", manual=True, force=True)
        self.assertFalse(r_post["ok"])
        self.assertEqual(r_post["reason"], "cycle_cache_valid")
        self.assertEqual(cloud_calls, ["due@example.test"])

    def test_persisted_429_backoff_retries_until_weekly_calibration_succeeds(self) -> None:
        now = [1_800_000_000_000]
        calls = [0]
        passed = now[0] - 120_000

        def quota(at, **kwargs):
            calls[0] += 1
            if calls[0] == 1:
                raise CloudCodeError("rate limited", status=429, retry_after_ms=180_000)
            return {"snapshot": {"pools": [{"poolKey": "shared_gemini_main", "buckets": [
                {"windowKey": "weekly", "remainingPct": 88, "resetAtMs": passed + WEEKLY_CYCLE_MS},
            ]}]}}

        mgr = NativeAccountsManager(
            data_dir=self.data_dir,
            credential_store=self.cred,
            connect_host_fn=lambda: (_ for _ in ()).throw(RuntimeError("offline")),
            cloudcode_refresh_token_fn=lambda rt, **kw: {"accessToken": "at", "refreshToken": rt, "expiresAt": now[0] + 3600_000},
            cloudcode_quota_fn=quota,
            now_ms_fn=lambda: now[0],
            disable_legacy_migration=True,
        )
        store = mgr._load_store()
        store["settings"]["directBackupQueryEnabled"] = True
        store["activeAccountEmail"] = "active@example.test"
        store["accounts"] = {
            "active@example.test": {"email": "active@example.test", "accountScopeKey": "act", "credential": {"refreshToken": "rt-a"}},
            "due@example.test": {
                "email": "due@example.test", "accountScopeKey": "due", "credential": {"refreshToken": "rt-d"},
                "quotaSnapshot": {"pools": [{"poolKey": "shared_gemini_main", "buckets": [
                    {"windowKey": "weekly", "windowShort": "7d", "windowDurationMs": WEEKLY_CYCLE_MS, "remainingPct": 0.0, "resetAtMs": now[0] - 120_000},
                ]}]},
            },
        }
        mgr._save_store(store)

        res1 = mgr.refresh_account_quota("due@example.test", manual=False, force=False)
        self.assertEqual(res1["reason"], "rate_limited_429")
        self.assertEqual(calls[0], 1)
        failed = mgr._load_store()["accounts"]["due@example.test"]
        self.assertIsNone(failed.get("lastCalibratedResetAtMs"))
        self.assertEqual(failed["lastDirectRefreshAtMs"], now[0])

        # Simulate restart with fresh manager instance -> persisted backoffUntilMs blocks immediately!
        mgr2 = NativeAccountsManager(
            data_dir=self.data_dir,
            credential_store=self.cred,
            connect_host_fn=lambda: (_ for _ in ()).throw(RuntimeError("offline")),
            cloudcode_refresh_token_fn=lambda rt, **kw: {"accessToken": "at", "refreshToken": rt, "expiresAt": now[0] + 3600_000},
            cloudcode_quota_fn=quota,
            now_ms_fn=lambda: now[0] + 30_000,
            disable_legacy_migration=True,
        )
        res2 = mgr2.refresh_account_quota("due@example.test", manual=True, force=True)
        self.assertEqual(res2["reason"], "rate_limited_429")
        self.assertEqual(calls[0], 1)

        now[0] += 180_000
        self.assertEqual(mgr.refresh_account_quota("due@example.test")["reason"], "cooldown")
        now[0] += BACKUP_DIRECT_REFRESH_COOLDOWN_MS
        res3 = mgr.refresh_account_quota("due@example.test", manual=True, force=True)
        self.assertTrue(res3["ok"])
        self.assertEqual(calls[0], 2)
        self.assertEqual(mgr._load_store()["accounts"]["due@example.test"]["lastCalibratedResetAtMs"], passed)

    def test_reset_passed_missing_5h_pct_is_ready_only_when_assumptions_allowed(self) -> None:
        now = 2_000_000
        ready = _acct("ready", "ready@example.test", w_pct=5, w_reset=now + 1000, h_pct=None, h_reset=now)
        future = _acct("future", "future@example.test", w_reset=now + 1000, h_pct=None, h_reset=now + 1)
        tail = _acct("tail", "tail@example.test", w_pct=4.99, w_reset=now + 1000, h_pct=None, h_reset=now - 1)
        accounts = [future, tail, ready]
        ordered = sort_accounts_by_switch_order(accounts, None, now)
        self.assertEqual([a["switchGroup"] for a in ordered], ["ready", "tail_fallback", "unavailable"])
        ranked = rank_auto_switch_candidates(accounts, None, now)
        self.assertEqual([a["accountId"] for a in ranked], ["ready"])
        self.assertEqual(select_auto_switch_candidate(accounts, None, now)["accountId"], "ready")
        self.assertEqual(rank_auto_switch_candidates(accounts, None, now, tail_only=True)[0]["accountId"], "tail")
        self.assertEqual(rank_auto_switch_candidates(accounts, None, now, allow_assumed_five_hour_reset=False), [])
        self.assertIsNone(select_auto_switch_candidate(accounts, None, now, for_proactive=True))

    def test_host_5h_snapshot_uses_anchor_and_partial_weekly_keeps_missing_fields(self) -> None:
        email = "active@example.test"
        gemini = "shared_gemini_main"
        mgr = NativeAccountsManager(
            data_dir=self.data_dir, credential_store=self.cred, disable_legacy_migration=True,
            connect_host_fn=lambda: object(), now_ms_fn=lambda: 5000,
        )
        store = mgr._load_store()
        store["activeAccountEmail"] = email
        anchor = {"observedRemainingPct": 42, "observedResetAtMs": 6000, "observedAtMs": 1000}
        store["accounts"][email] = {"weeklyAnchors": {gemini: anchor}}
        mgr._save_store(store)
        with patch("codex_mcp.agy.accounts.fetch_host_quota_snapshot") as fetch:
            for bucket, pct, reset in [
                ({"windowKey": "5h", "remainingPct": 99}, 42, 6000),
                ({"windowKey": "weekly", "remainingPct": 0}, 0, 6000),
                ({"windowShort": "7d", "resetAtMs": 7000}, 0, 7000),
            ]:
                fetch.return_value = {"email": email, "snapshot": {"pools": [{"poolKey": gemini, "buckets": [bucket]}]}}
                self.assertTrue(mgr.refresh_account_quota(email)["ok"])
                rec = mgr._load_store()["accounts"][email]
                observed = rec["weeklyAnchors"][gemini]
                self.assertEqual((observed["observedRemainingPct"], observed["observedResetAtMs"]), (pct, reset))
                if bucket.get("windowKey") == "5h":
                    self.assertEqual(observed, anchor)
                    weekly = rec["quotaSnapshot"]["pools"][0]["buckets"][1]
                    self.assertEqual((weekly["remainingPct"], weekly["resetAtMs"]), (42, 6000))

    def test_surplus_orders_confirmed_then_assumed_then_warning_before_tail(self) -> None:
        now = 1_800_000_000_000
        accounts = [
            _acct("tail", "tail@example.test", w_pct=4.99, w_reset=now + 1),
            _acct("warn", "warn@example.test", w_pct=5, w_reset=now + 2),
            _acct("low", "low@example.test", w_pct=14.99, w_reset=now + 3),
            _acct("rich", "rich@example.test", w_pct=50, w_reset=now + 4),
            _acct("normal", "normal@example.test", w_pct=15, w_reset=now + 5),
            _acct("reset", "reset@example.test", w_pct=0, w_reset=now - 1),
        ]
        self.assertTrue(is_surplus_abundant_pool(accounts, None, now))
        self.assertFalse(is_surplus_abundant_pool(accounts, None, now, include_assumed_weekly_reset=False))
        ordered = sort_accounts_by_switch_order(accounts, None, now)
        self.assertEqual([(a["accountId"], a["switchGroup"]) for a in ordered], [
            ("rich", "ready"), ("normal", "ready"), ("reset", "assumed_reset"),
            ("warn", "low_weekly_warning"), ("low", "low_weekly_warning"), ("tail", "tail_fallback"),
        ])
        ranked = rank_auto_switch_candidates(accounts, None, now)
        self.assertEqual([a["accountId"] for a in ranked], [a["accountId"] for a in ordered[:-1]])
        self.assertEqual({a["selectionReason"] for a in ranked}, {"earliest_weekly_reset", "only_candidate"})
        self.assertEqual(select_auto_switch_candidate(accounts, None, now, tail_only=True)["accountId"], "tail")
        self.assertEqual(select_auto_switch_candidate(accounts, None, now, for_proactive=True)["accountId"], "rich")
        # Two assumed resets can demote warnings even if no confirmed healthy standby remains.
        assumed = accounts[:3] + [accounts[-1], _acct("reset2", "other@example.test", w_pct=0, w_reset=now - 2)]
        self.assertEqual(select_auto_switch_candidate(assumed, None, now)["accountId"], "reset2")
        self.assertIsNone(select_auto_switch_candidate(assumed, None, now, for_proactive=True))

    def test_surplus_requires_two_eligible_abundant_standbys(self) -> None:
        now = 1_800_000_000_000
        warn = dict(_acct("warn", "warn@example.test", w_pct=8, w_reset=now + 1), mobileReady=True)
        rich = dict(_acct("rich", "rich@example.test", w_pct=70, w_reset=now + 2), mobileReady=True)
        other = dict(_acct("other", "other@example.test", w_pct=50, w_reset=now + 3), mobileReady=True)
        for excluded in (
            dict(other, mobileReady=False), dict(other, remoteSupported=False), dict(other, autoSwitchEnabled=False),
            dict(other, quotaUpdatedAtMs=now + 1), dict(other, switchable=False), dict(other, isActive=True),
            dict(_acct("other", "other@example.test", w_pct=49.99), mobileReady=True),
            dict(_acct("other", "other@example.test", h_pct=10, h_reset=now + 1000), mobileReady=True),
        ):
            with self.subTest(excluded=excluded):
                accounts = [warn, rich, excluded]
                self.assertFalse(is_surplus_abundant_pool(accounts, None, now, require_mobile_ready=True))
                ordered = sort_accounts_by_switch_order(accounts, None, now, require_mobile_ready=True)
                self.assertEqual(next(a for a in ordered if a["accountId"] == "warn")["switchGroup"], "ready")
                for proactive in (False, True):
                    picked = select_auto_switch_candidate(accounts, None, now, require_mobile_ready=True, for_proactive=proactive)
                    self.assertEqual(picked["accountId"], "warn")
        self.assertTrue(is_surplus_abundant_pool([warn, rich, other], None, now, require_mobile_ready=True))
        self.assertFalse(is_surplus_abundant_pool([warn, rich, other], other["email"], now))
        other["pools"][0]["fiveHour"].update(remainingPct=0, resetAtMs=now - 1)
        self.assertTrue(is_surplus_abundant_pool([warn, rich, other], None, now))

    def test_canonical_7_tier_switch_order_and_on_demand_single_calibration(self) -> None:
        now = 2_000_000_000_000.0
        accounts = [
            _acct("u1", "unavail@example.test", w_pct=50.0, w_reset=now + 86400_000, h_pct=50.0, updated_at=now - 10_000),
            _acct("ex1", "exhausted@example.test", w_pct=0.0, w_reset=now + 2 * 86400_000, h_pct=100.0, updated_at=now - 10_000),
            _acct("fh1", "fiveh@example.test", w_pct=60.0, w_reset=now + 3 * 86400_000, h_pct=5.0, h_reset=now + 1800_000, updated_at=now - 10_000),
            _acct("tail1", "tail@example.test", w_pct=2.0, w_reset=now + 86400_000, h_pct=90.0, h_reset=now + 3600_000, updated_at=now - 10_000),
            _acct("ass2", "assumed_late@example.test", w_pct=0.0, w_reset=now - 1 * 86400_000, h_pct=0.0, h_reset=now - 1000, updated_at=now - 6 * 86400_000),
            _acct("ass1", "assumed_early@example.test", w_pct=0.0, w_reset=now - 3 * 86400_000, h_pct=0.0, h_reset=now - 1000, updated_at=now - 6 * 86400_000),
            _acct("r2", "ready_late@example.test", w_pct=80.0, w_reset=now + 5 * 86400_000, h_pct=90.0, updated_at=now - 3 * 3600_000),
            _acct("r1", "ready_early@example.test", w_pct=40.0, w_reset=now + 1 * 86400_000, h_pct=90.0, updated_at=now - 4 * 3600_000),
            _acct("act", "active@example.test", is_active=True, w_pct=50.0, w_reset=now + 4 * 86400_000, h_pct=50.0, updated_at=now - 5_000),
        ]
        accounts[0]["switchable"] = False  # u1 unavailable

        ordered = sort_accounts_by_switch_order(accounts, "active@example.test", now, low_quota_threshold_pct=10.0)
        self.assertEqual(
            [(a["accountId"], a["switchGroup"], a["switchRank"]) for a in ordered],
            [
                ("act", "active", 0),
                ("r1", "ready", 1),
                ("r2", "ready", 2),
                ("ass1", "assumed_reset", 3),
                ("ass2", "assumed_reset", 4),
                ("tail1", "tail_fallback", 5),
                ("fh1", "five_hour_limited", 6),
                ("ex1", "weekly_exhausted", 7),
                ("u1", "unavailable", 8),
            ],
        )

        # Even with direct_backup_query_enabled=True and >5min old same-cycle snapshot, r1 is STILL selected!
        picked = select_auto_switch_candidate(ordered, "active@example.test", now, direct_backup_query_enabled=True, for_proactive=False)
        self.assertEqual(picked["accountId"], "r1")

        # When no ready candidate exists, direct_backup_query_enabled=True still promotes ass1 for buffer switch,
        # but NEVER for proactive earliest-reset switch.
        no_ready = [a for a in ordered if a["switchGroup"] != "ready"]
        picked_buf = select_auto_switch_candidate(no_ready, "active@example.test", now, direct_backup_query_enabled=True, for_proactive=False)
        self.assertEqual(picked_buf["accountId"], "ass1")
        picked_pro = select_auto_switch_candidate(no_ready, "active@example.test", now, direct_backup_query_enabled=True, for_proactive=True)
        self.assertIsNone(picked_pro)

        # On-demand calibration in AgyService calibrates AT MOST ONE top-ranked assumed_reset candidate
        cal_calls: list[str] = []
        mgr = NativeAccountsManager(
            data_dir=self.data_dir / "svc",
            credential_store=self.cred,
            connect_host_fn=lambda: (_ for _ in ()).throw(RuntimeError("offline")),
            cloudcode_refresh_token_fn=lambda rt, **kw: {"accessToken": "at", "refreshToken": rt, "expiresAt": int(now) + 3600_000},
            cloudcode_quota_fn=lambda at, *, email, **kw: (cal_calls.append(email) or {"snapshot": {"pools": [{"poolKey": "shared_gemini_main", "buckets": [
                {"windowKey": "5h", "windowShort": "5h", "windowDurationMs": 5 * 3600_000, "remainingPct": 100.0, "resetAtMs": int(now) + 5 * 3600_000},
                {"windowKey": "weekly", "windowShort": "7d", "windowDurationMs": WEEKLY_CYCLE_MS, "remainingPct": 100.0, "resetAtMs": int(now) + WEEKLY_CYCLE_MS},
            ]}]}}),
            now_ms_fn=lambda: int(now),
            disable_legacy_migration=True,
        )
        s = mgr._load_store()
        s["settings"]["directBackupQueryEnabled"] = True
        s["activeAccountEmail"] = "active@example.test"
        s["accounts"] = {
            "active@example.test": {"email": "active@example.test", "accountScopeKey": "act", "credential": {"refreshToken": "rt-act"}},
            "warn@example.test": {
                "email": "warn@example.test", "accountScopeKey": "warn", "credential": {"refreshToken": "rt-w"},
                "quotaSnapshot": {"pools": [{"poolKey": "shared_gemini_main", "buckets": [
                    {"windowKey": "5h", "remainingPct": 90, "resetAtMs": int(now) + 3600_000},
                    {"windowKey": "weekly", "remainingPct": 10, "resetAtMs": int(now) + 86400_000},
                ]}]},
            },
            "ass1@example.test": {
                "email": "ass1@example.test", "accountScopeKey": "ass1", "credential": {"refreshToken": "rt-1"},
                "quotaSnapshot": {"pools": [{"poolKey": "shared_gemini_main", "buckets": [
                    {"windowKey": "weekly", "windowShort": "7d", "windowDurationMs": WEEKLY_CYCLE_MS, "remainingPct": 0.0, "resetAtMs": int(now) - 3 * 86400_000},
                ]}]},
            },
            "ass2@example.test": {
                "email": "ass2@example.test", "accountScopeKey": "ass2", "credential": {"refreshToken": "rt-2"},
                "quotaSnapshot": {"pools": [{"poolKey": "shared_gemini_main", "buckets": [
                    {"windowKey": "weekly", "windowShort": "7d", "windowDurationMs": WEEKLY_CYCLE_MS, "remainingPct": 0.0, "resetAtMs": int(now) - 1 * 86400_000},
                ]}]},
            },
        }
        mgr._save_store(s)
        svc = AgyService(data_dir=self.data_dir / "svc", accounts_manager=mgr, now_ms_fn=lambda: int(now))
        self.addCleanup(svc.close)
        mgr.save_settings({"mobileRemoteGuardEnabled": True})
        svc._calibrate_single_assumed_reset_candidate()
        self.assertEqual(cal_calls, [])  # no surplus among mobile-ready standbys
        mgr.save_settings({"mobileRemoteGuardEnabled": False})
        svc._calibrate_single_assumed_reset_candidate()
        self.assertEqual(cal_calls, ["ass1@example.test"])

    def test_review_regressions_anchors_legacy_rollback_proactive_and_store_safety(self) -> None:
        now = 2_000_000_000_000.0
        # 1. Partial snapshot missing weekly falls back to Container A weeklyAnchors (never triggers initial_unknown!)
        rec_anchor = {
            "email": "a@example.test",
            "credential": {"refreshToken": "rt-a"},
            "lastCalibratedResetAtMs": now - 120_000,
            "quotaSnapshot": {"pools": [{"poolKey": "shared_gemini_main", "buckets": [
                {"windowKey": "5h", "windowShort": "5h", "remainingPct": 80.0, "resetAtMs": now + 3600_000},
            ]}]},
            "weeklyAnchors": {
                "shared_gemini_main": {
                    "observedResetAtMs": int(now - 120_000),
                    "observedRemainingPct": 0.0,
                    "observedAtMs": int(now - 2 * 86400_000),
                    "windowDurationMs": WEEKLY_CYCLE_MS,
                    "source": "cloudcode",
                }
            },
        }
        pol_anchor = evaluate_direct_refresh_policy(rec_anchor, is_active=False, allow_direct=True, now_ms=now)
        self.assertFalse(pol_anchor["eligible"])
        self.assertEqual(pol_anchor["reason"], "already_calibrated")

        # 2. Legacy migrated snapshot using primaryBucket + remainingFraction=0 / 0.5 must enforce gate
        rec_legacy_zero = {
            "email": "lz@example.test",
            "credential": {"refreshToken": "rt-lz"},
            "quotaSnapshot": {"pools": [{"poolKey": "shared_gemini_main", "primaryBucket": {
                "windowKey": "weekly", "remainingFraction": 0.0, "resetAtMs": now + 86400_000,
            }}]},
        }
        pol_lz = evaluate_direct_refresh_policy(rec_legacy_zero, is_active=False, allow_direct=True, now_ms=now)
        self.assertFalse(pol_lz["eligible"])
        self.assertEqual(pol_lz["reason"], "weekly_exhausted_waiting_reset")

        rec_legacy_pos = {
            "email": "lp@example.test",
            "credential": {"refreshToken": "rt-lp"},
            "quotaSnapshot": {"pools": [{"poolKey": "shared_gemini_main", "primaryBucket": {
                "windowKey": "weekly", "remainingFraction": 0.5, "resetAtMs": now + 86400_000,
            }}]},
        }
        pol_lp = evaluate_direct_refresh_policy(rec_legacy_pos, is_active=False, allow_direct=True, now_ms=now)
        self.assertFalse(pol_lp["eligible"])
        self.assertEqual(pol_lp["reason"], "cycle_cache_valid")

        # 3. Unconfirmed window (missing windowDurationMs & windowKey/windowShort) must NOT roll
        p_unknown = project_weekly_window({"resetAtMs": now - 120_000}, now)
        self.assertEqual(p_unknown["cyclesAdvanced"], 0)
        self.assertFalse(p_unknown["isProjected"])

        # 4. Clock rollback: stale isResetPassed=True with future resetAtMs must NOT classify as assumed_reset
        rollback_acc = _acct("rb", "rb@example.test", w_pct=0.0, w_reset=now + 86400_000, h_pct=100.0, updated_at=now - 10_000)
        rollback_acc["pools"][0]["weekly"]["isResetPassed"] = True
        ordered_rb = sort_accounts_by_switch_order([rollback_acc], "active@example.test", now)
        self.assertEqual(ordered_rb[0]["switchGroup"], "weekly_exhausted")

        # 5. Tie-break alignment between sort_accounts_by_switch_order and select_auto_switch_candidate for assumed_reset
        ass_h_late = _acct("a_late", "a_late@example.test", w_pct=0.0, w_reset=now - 86400_000, h_pct=50.0, h_reset=now + 7200_000, updated_at=now - 2 * 86400_000)
        ass_h_early = _acct("b_early", "b_early@example.test", w_pct=0.0, w_reset=now - 86400_000, h_pct=50.0, h_reset=now + 1800_000, updated_at=now - 2 * 86400_000)
        ass_5h_blocked = _acct("0_blocked", "0_blocked@example.test", w_pct=0.0, w_reset=now - 2 * 86400_000, h_pct=0.0, h_reset=now + 1800_000, updated_at=now - 2 * 86400_000)
        ordered_ties = sort_accounts_by_switch_order([ass_5h_blocked, ass_h_late, ass_h_early], "active@example.test", now)
        self.assertEqual([a["accountId"] for a in ordered_ties], ["b_early", "a_late", "0_blocked"])
        self.assertEqual(ordered_ties[2]["switchGroup"], "five_hour_limited")
        picked_tie = select_auto_switch_candidate(ordered_ties, "active@example.test", now, direct_backup_query_enabled=True, for_proactive=False)
        self.assertEqual(picked_tie["accountId"], "b_early")

        # 6. Proactive switch must NOT trigger on assumed 5h reset alone (last observed h_pct=0, reset passed)
        pro_assumed_5h = _acct("p5", "p5@example.test", w_pct=70.0, w_reset=now + 86400_000, h_pct=0.0, h_reset=now - 60_000, updated_at=now - 3600_000)
        self.assertIsNone(select_auto_switch_candidate([pro_assumed_5h], "active@example.test", now, direct_backup_query_enabled=True, for_proactive=True))
        self.assertIsNotNone(select_auto_switch_candidate([pro_assumed_5h], "active@example.test", now, direct_backup_query_enabled=True, for_proactive=False))

        # 7. Corrupt store file on disk must NEVER be overwritten by _load_store() OR save_settings()
        corrupt_dir = self.data_dir / "corrupt"
        corrupt_dir.mkdir(parents=True, exist_ok=True)
        store_file = corrupt_dir / "agy-accounts-v1.json"
        store_file.write_text("{corrupt-json", encoding="utf-8")
        mgr_corrupt = NativeAccountsManager(data_dir=corrupt_dir, credential_store=self.cred, disable_legacy_migration=True)
        loaded = mgr_corrupt._load_store()
        self.assertEqual(loaded["accounts"], {})
        save_res = mgr_corrupt.save_settings({"directBackupQueryEnabled": True})
        self.assertFalse(save_res["ok"])
        self.assertEqual(store_file.read_text(encoding="utf-8"), "{corrupt-json")

        # 8. Missing 5h window on assumed_reset account must classify identically in sort AND candidate selection
        ass_no_5h = {
            "accountId": "no5h", "email": "no5h@example.test", "isActive": False, "switchable": True,
            "quotaUpdatedAtMs": now - 5 * 86400_000,
            "pools": [{"poolKey": "shared_gemini_main", "label": "Gemini", "fiveHour": None,
                       "weekly": {"remainingPct": 0.0, "resetAtMs": now - 2 * 86400_000, "isResetPassed": True,
                                  "projectedNextResetAtMs": now + 5 * 86400_000, "isProjected": True, "cyclesAdvanced": 1}}],
        }
        ass_full = _acct("full", "full@example.test", w_pct=0.0, w_reset=now - 1 * 86400_000, h_pct=50.0, h_reset=now + 3600_000, updated_at=now - 5 * 86400_000)
        ordered_5h = sort_accounts_by_switch_order([ass_full, ass_no_5h], "active@example.test", now)
        picked_5h = select_auto_switch_candidate(ordered_5h, "active@example.test", now, direct_backup_query_enabled=True, for_proactive=False)
        self.assertEqual(ordered_5h[0]["accountId"], "no5h")
        self.assertEqual(picked_5h["accountId"], "no5h")

        # 9. Non-7d window with isProjected=False must NEVER be force-rolled into 7d weeklyResetAtMs
        non_7d_acc = {
            "accountId": "n7d", "email": "n7d@example.test", "isActive": False, "switchable": True,
            "quotaUpdatedAtMs": now - 86400_000,
            "pools": [{"poolKey": "shared_gemini_main", "label": "Gemini",
                       "fiveHour": {"remainingPct": 80.0, "resetAtMs": now + 3600_000, "isResetPassed": False},
                       "weekly": {"remainingPct": 0.0, "resetAtMs": now - 3600_000, "isResetPassed": True,
                                  "projectedNextResetAtMs": now - 3600_000, "isProjected": False, "cyclesAdvanced": 0}}],
        }
        picked_n7d = select_auto_switch_candidate([non_7d_acc], "active@example.test", now, direct_backup_query_enabled=True, for_proactive=False)
        self.assertIsNotNone(picked_n7d)
        self.assertIsNone(picked_n7d["weeklyResetAtMs"])

        # 10. Migrated account with weekly snapshot but no weeklyAnchors preserves anchor across partial 5h-only refresh
        part_dir = self.data_dir / "partial_anchor"
        t_now = [int(now)]
        mgr_part = NativeAccountsManager(
            data_dir=part_dir,
            credential_store=self.cred,
            connect_host_fn=lambda: (_ for _ in ()).throw(RuntimeError("offline")),
            cloudcode_refresh_token_fn=lambda rt, **kw: {"accessToken": "at", "refreshToken": rt, "expiresAt": t_now[0] + 3600_000},
            cloudcode_quota_fn=lambda at, **kw: {"snapshot": {"pools": [{"poolKey": "shared_gemini_main", "buckets": [
                {"windowKey": "5h", "windowShort": "5h", "remainingPct": 90.0, "resetAtMs": t_now[0] + 3600_000},
            ]}]}},
            now_ms_fn=lambda: t_now[0],
            disable_legacy_migration=True,
        )
        sp = mgr_part._load_store()
        sp["settings"]["directBackupQueryEnabled"] = True
        sp["activeAccountEmail"] = "active@example.test"
        sp["accounts"] = {
            "active@example.test": {"email": "active@example.test", "accountScopeKey": "act", "credential": {"refreshToken": "rt-a"}},
            "legacy@example.test": {
                "email": "legacy@example.test", "accountScopeKey": "leg", "credential": {"refreshToken": "rt-l"},
                "quotaSnapshot": {"pools": [{"poolKey": "shared_gemini_main", "buckets": [
                    {"windowKey": "weekly", "windowShort": "7d", "windowDurationMs": WEEKLY_CYCLE_MS, "remainingPct": 0.0, "resetAtMs": t_now[0] - 120_000},
                ]}]},
            },
        }
        mgr_part._save_store(sp)
        r_first = mgr_part.refresh_account_quota("legacy@example.test", manual=True, force=True)
        self.assertTrue(r_first["ok"])
        partial = mgr_part._load_store()["accounts"]["legacy@example.test"]
        buckets = partial["quotaSnapshot"]["pools"][0]["buckets"]
        self.assertEqual(buckets[0]["remainingPct"], 90)
        self.assertEqual(buckets[1], sp["accounts"]["legacy@example.test"]["quotaSnapshot"]["pools"][0]["buckets"][0])
        anchor = partial["weeklyAnchors"]["shared_gemini_main"]
        self.assertEqual(anchor["observedRemainingPct"], 0)
        self.assertEqual(anchor["observedResetAtMs"], t_now[0] - 120_000)
        self.assertEqual(anchor["source"], "cached")
        self.assertIsNone(partial.get("lastCalibratedResetAtMs"))
        t_now[0] += BACKUP_DIRECT_REFRESH_COOLDOWN_MS + 5_000
        r_second = mgr_part.refresh_account_quota("legacy@example.test", manual=True, force=True)
        self.assertTrue(r_second["ok"])
        retried = mgr_part._load_store()["accounts"]["legacy@example.test"]
        self.assertEqual(retried["weeklyAnchors"]["shared_gemini_main"], anchor)
        self.assertIsNone(retried.get("lastCalibratedResetAtMs"))

    def test_review_round1_regressions_suspended_cross_pool_and_rotated_token(self) -> None:
        now = 1_800_000_000_000
        # 1. Suspended record with cloudcode_* authError must NOT be auto-healed
        mgr = NativeAccountsManager(data_dir=self.data_dir / "r1_sus", credential_store=self.cred, disable_legacy_migration=True)
        st = mgr._load_store()
        st["accounts"]["sus@example.test"] = {
            "email": "sus@example.test",
            "suspended": True,
            "authInvalid": True,
            "authError": "CloudCode_auth_403",
        }
        mgr._save_store(st)
        with patch.object(mgr, "_save_store", wraps=mgr._save_store) as save_spy:
            loaded = mgr._load_store()
            save_spy.assert_not_called()
        self.assertTrue(loaded["accounts"]["sus@example.test"]["suspended"])
        self.assertTrue(loaded["accounts"]["sus@example.test"]["authInvalid"])
        self.assertEqual(loaded["accounts"]["sus@example.test"]["authError"], "CloudCode_auth_403")

        # 2. Cross-pool partial snapshot (only shared_3p_pool returned while weeklyAnchors only had shared_3p_pool) preserves shared_gemini_main weekly
        mgr_cp = NativeAccountsManager(
            data_dir=self.data_dir / "r1_cp",
            credential_store=self.cred,
            disable_legacy_migration=True,
            connect_host_fn=lambda: object(),
            now_ms_fn=lambda: now,
        )
        st_cp = mgr_cp._load_store()
        st_cp["activeAccountEmail"] = "cp@example.test"
        st_cp["accounts"]["cp@example.test"] = {
            "email": "cp@example.test",
            "lastQuotaUpdatedAtMs": now - 60_000,
            "weeklyAnchors": {"shared_3p_pool": {"observedRemainingPct": 100.0, "observedResetAtMs": None, "observedAtMs": now - 60_000}},
            "quotaSnapshot": {"pools": [{"poolKey": "shared_gemini_main", "buckets": [
                {"windowKey": "weekly", "windowShort": "7d", "remainingPct": 41.0, "resetAtMs": now + 4 * 86400_000},
            ]}]},
        }
        mgr_cp._save_store(st_cp)
        with patch("codex_mcp.agy.accounts.fetch_host_quota_snapshot") as host_fetch:
            host_fetch.return_value = {
                "email": "cp@example.test",
                "snapshot": {"pools": [{"poolKey": "shared_3p_pool", "buckets": [{"windowKey": "5h", "remainingPct": 90.0}]}]},
            }
            self.assertTrue(mgr_cp.refresh_account_quota("cp@example.test")["ok"])
        cp_rec = mgr_cp._load_store()["accounts"]["cp@example.test"]
        from codex_mcp.agy.accounts import extract_weekly_bucket
        g_weekly = extract_weekly_bucket(cp_rec, "shared_gemini_main")
        self.assertIsNotNone(g_weekly)
        self.assertEqual(g_weekly["remainingPct"], 41.0)
        self.assertEqual(g_weekly["resetAtMs"], now + 4 * 86400_000)
        # Assert BOTH quotaSnapshot pool and weeklyAnchors preserved shared_gemini_main independently
        cp_gemini_pool = next(p for p in cp_rec["quotaSnapshot"]["pools"] if p["poolKey"] == "shared_gemini_main")
        self.assertEqual(cp_gemini_pool["buckets"][0]["remainingPct"], 41.0)
        self.assertEqual(cp_rec["weeklyAnchors"]["shared_gemini_main"]["observedRemainingPct"], 41.0)

        # 3. Rotated OAuth refreshToken is persisted BEFORE CloudCode is called, and survives 403 + stale OS keyring detect
        pre_call_saved_rt: list[str] = []

        def check_pre_saved_then_403(at, **kw):
            snap_rt = json.loads((self.data_dir / "r1_rot" / "agy-accounts-v1.json").read_text(encoding="utf-8"))["accounts"]["rot@example.test"]["credential"]["refreshToken"]
            pre_call_saved_rt.append(snap_rt)
            raise CloudCodeError("cloudcode_auth_403", status=403, is_cloudcode_forbidden=True)

        mgr_rot = NativeAccountsManager(
            data_dir=self.data_dir / "r1_rot",
            credential_store=self.cred,
            disable_legacy_migration=True,
            connect_host_fn=lambda: (_ for _ in ()).throw(RuntimeError("offline")),
            now_ms_fn=lambda: now,
            cloudcode_refresh_token_fn=lambda rt, **kw: {
                "accessToken": "new-at",
                "refreshToken": "rotated-rt",
                "expiresAt": now + 3600_000,
                "oauthSlot": "unified",
            },
            cloudcode_quota_fn=check_pre_saved_then_403,
        )
        st_rot = mgr_rot._load_store()
        st_rot["settings"]["directBackupQueryEnabled"] = True
        st_rot["accounts"]["rot@example.test"] = {
            "email": "rot@example.test",
            "credential": {"refreshToken": "old-rt"},
        }
        mgr_rot._save_store(st_rot)
        res_rot = mgr_rot.refresh_account_quota("rot@example.test")
        self.assertFalse(res_rot["ok"])
        self.assertEqual(res_rot["reason"], "refresh_failed")
        self.assertEqual(res_rot["retryAtMs"], now + 30 * 60_000)
        self.assertEqual(pre_call_saved_rt, ["rotated-rt"])
        rot_saved = mgr_rot._load_store()["accounts"]["rot@example.test"]
        self.assertEqual(rot_saved["credential"]["refreshToken"], "rotated-rt")
        self.assertEqual(rot_saved["credential"]["accessToken"], "new-at")
        self.assertFalse(rot_saved.get("authInvalid"))

        # Stale OS keyring returning old-rt during offline detect must NOT regress rotated-rt
        self.cred.active_cred = {"id_token_email": "rot@example.test", "token": {"refresh_token": "old-rt", "access_token": "old-at"}}
        mgr_rot.detect_current_active_account()
        self.assertEqual(mgr_rot._load_store()["accounts"]["rot@example.test"]["credential"]["refreshToken"], "rotated-rt")

        # 4. Suspended account with authInvalid/authError must NOT be cleared during offline OS credential detect
        self.cred.active_cred = {"id_token_email": "sus@example.test", "token": {"refresh_token": "rt-sus", "access_token": "at-sus"}}
        mgr_sus_det = NativeAccountsManager(
            data_dir=self.data_dir / "r1_sus",
            credential_store=self.cred,
            disable_legacy_migration=True,
            connect_host_fn=lambda: (_ for _ in ()).throw(RuntimeError("offline")),
            now_ms_fn=lambda: now,
        )
        mgr_sus_det.detect_current_active_account()
        sus_after = mgr_sus_det._load_store()["accounts"]["sus@example.test"]
        self.assertTrue(sus_after["suspended"])
        self.assertTrue(sus_after["authInvalid"])
        self.assertEqual(sus_after["authError"], "CloudCode_auth_403")

        # 5. Store read failure while persisting rotated token aborts before CloudCode is called
        cc_called: list[bool] = []
        mgr_fail_read = NativeAccountsManager(
            data_dir=self.data_dir / "r2_read_fail",
            credential_store=self.cred,
            disable_legacy_migration=True,
            now_ms_fn=lambda: now,
            cloudcode_refresh_token_fn=lambda rt, **kw: {"accessToken": "new-at", "refreshToken": "new-rt", "expiresAt": now + 3600_000},
            cloudcode_quota_fn=lambda at, **kw: (cc_called.append(True) or {"snapshot": {"pools": []}}),
        )
        st_fr = mgr_fail_read._load_store()
        st_fr["settings"]["directBackupQueryEnabled"] = True
        st_fr["accounts"]["fr@example.test"] = {"email": "fr@example.test", "credential": {"refreshToken": "old-rt"}}
        mgr_fail_read._save_store(st_fr)
        orig_load = mgr_fail_read._load_store
        load_calls = [0]

        def flaky_load():
            load_calls[0] += 1
            if load_calls[0] >= 3:
                return {"accounts": {}, "settings": {}, "switchStatus": {}, "_readFailed": True}
            return orig_load()

        with patch.object(mgr_fail_read, "_load_store", side_effect=flaky_load):
            res_fr = mgr_fail_read.refresh_account_quota("fr@example.test")
        self.assertFalse(res_fr["ok"])
        self.assertEqual(res_fr["reason"], "refresh_failed")
        self.assertEqual(cc_called, [])


class TestAutoSwitchManualPriorityAndPreChecks(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _make_controller(
        self,
        *,
        clock: list[int],
        view_fn,
        commit_fn,
        read_host_quota_fn=None,
    ) -> AutoSwitchController:
        def _probe(**kwargs):
            if kwargs.get("identity_only"):
                return {"activeEmail": (view_fn().get("active") or {}).get("email")}
            return {"trajectories": []}

        ctrl = AutoSwitchController(
            data_dir=self.data_dir,
            read_overview=view_fn,
            probe_trajectories=_probe,
            read_host_quota=read_host_quota_fn or (lambda v: next(
                (a for a in v["accounts"] if a["email"] == (v.get("active") or {}).get("email")), None
            )),
            commit_switch=commit_fn,
            now_ms_fn=lambda: clock[0],
            poll_interval_sec=3600.0,
            idle_required_ms=30_000,
            cooldown_ms=180_000,
        )
        ctrl.start = lambda: None  # keep ticks deterministic in unit tests
        self.addCleanup(ctrl.close)
        return ctrl

    def _acc(
        self,
        acc_id: str,
        email: str,
        *,
        active: bool = False,
        h_pct: float = 100.0,
        w_pct: float = 100.0,
        w_reset_offset_h: float = 100.0,
        now: int,
        base_now: int | None = None,
    ) -> dict:
        anchor = base_now if base_now is not None else now
        return {
            "accountId": acc_id,
            "email": email,
            "isActive": active,
            "switchable": not active,
            "hasRefreshToken": True,
            "quotaUpdatedAtMs": now - 5_000,
            "pools": [
                {
                    "poolKey": "shared_gemini_main",
                    "label": "Gemini",
                    "fiveHour": {"remainingPct": h_pct, "resetAtMs": anchor + 3 * 3600_000, "isResetPassed": False},
                    "weekly": {"remainingPct": w_pct, "resetAtMs": anchor + int(w_reset_offset_h * 3600_000), "isResetPassed": False},
                }
            ],
        }

    def test_default_proactive_off_and_legacy_config_migrates_to_off(self) -> None:
        # Legacy switcher-config.json saved proactiveEarliestReset=True without explicit flag -> migrates to False.
        (self.data_dir / "switcher-config.json").write_text(
            json.dumps({"schemaVersion": 1, "enabled": True, "proactiveEarliestReset": True, "lowQuotaThresholdPct": 10}),
            encoding="utf-8",
        )
        clock = [1_800_000_000_000]
        commits: list[dict] = []

        def view_fn():
            return {
                "active": {"email": "rank2@example.test", "source": "host_live"},
                "accounts": [
                    self._acc("r2", "rank2@example.test", active=True, h_pct=100.0, w_pct=100.0, w_reset_offset_h=160.0, now=clock[0]),
                    self._acc("r1", "rank1@example.test", active=False, h_pct=80.0, w_pct=75.0, w_reset_offset_h=96.0, now=clock[0]),
                ],
                "directBackupQueryEnabled": False,
                "switchPending": False,
            }

        ctrl = self._make_controller(clock=clock, view_fn=view_fn, commit_fn=lambda req: (commits.append(req) or {"status": "restart_scheduled"}))
        self.assertTrue(ctrl.state()["enabled"])
        self.assertFalse(ctrl.state()["proactiveEarliestReset"])

        # After cooldown & 40s continuous idle, healthy rank2 is NOT preempted by rank1.
        ctrl.record_commit("rank2@example.test", manual=True)
        clock[0] += 181_000
        ctrl.evaluate_once()
        clock[0] += 10_000
        ctrl.evaluate_once()
        clock[0] += 35_000
        ctrl.evaluate_once()
        self.assertEqual(commits, [])
        self.assertEqual(ctrl.state()["status"], "watching")

    def test_optional_proactive_toggle_and_manual_pin_protection(self) -> None:
        clock = [1_800_000_000_000]
        commits: list[dict] = []
        active_state = {"email": "rank2@example.test", "h_pct": 100.0, "w_pct": 100.0}

        def view_fn():
            return {
                "active": {"email": active_state["email"], "source": "host_live"},
                "accounts": [
                    self._acc("r2", "rank2@example.test", active=(active_state["email"] == "rank2@example.test"), h_pct=active_state["h_pct"], w_pct=active_state["w_pct"], w_reset_offset_h=160.0, now=clock[0]),
                    self._acc("r1", "rank1@example.test", active=(active_state["email"] == "rank1@example.test"), h_pct=80.0, w_pct=75.0, w_reset_offset_h=96.0, now=clock[0]),
                ],
                "directBackupQueryEnabled": False,
                "switchPending": False,
            }

        def commit_fn(req):
            err = req["check"](view_fn, "before_credential_write")
            if err:
                return {"status": "blocked", "reason": err}
            req["onCommit"]()
            commits.append(req)
            return {"status": "restart_scheduled"}

        ctrl = self._make_controller(clock=clock, view_fn=view_fn, commit_fn=commit_fn)
        ctrl.configure({"enabled": True, "proactiveEarliestReset": True})
        self.assertTrue(ctrl.state()["proactiveEarliestReset"])

        # Manual switch to rank2 pins rank2: proactive preemption stays blocked even with proactiveEarliestReset=True.
        ctrl.record_commit("rank2@example.test", manual=True)
        clock[0] += 181_000
        ctrl.evaluate_once()
        clock[0] += 10_000
        ctrl.evaluate_once()
        clock[0] += 35_000
        ctrl.evaluate_once()
        self.assertEqual(commits, [])

        # Once rank2 drops into low-quota buffer (5h <= 10%), protective switch commits and clears the manual pin.
        active_state["h_pct"] = 8.0
        clock[0] += 5_000
        ctrl.evaluate_once()
        self.assertEqual(len(commits), 1)
        self.assertEqual(commits[0]["targetEmail"], "rank1@example.test")
        self.assertIsNone(ctrl._config.get("manualPinnedEmail"))

        # Without a manual pin, proactive preemption DOES trigger after 30s idle when proactiveEarliestReset=True.
        commits.clear()
        active_state["email"] = "rank2@example.test"
        active_state["h_pct"] = 100.0
        ctrl.configure({"proactiveEarliestReset": True})  # clears pin
        clock[0] += 181_000
        ctrl.evaluate_once()  # starts idle timer
        clock[0] += 10_000
        ctrl.evaluate_once()
        clock[0] += 10_000
        ctrl.evaluate_once()
        clock[0] += 15_000
        ctrl.evaluate_once()
        self.assertEqual(len(commits), 1)
        self.assertEqual(commits[0]["targetEmail"], "rank1@example.test")

    def test_edge_triggered_buffer_arm_respects_manual_switch_into_low_account(self) -> None:
        base_now = 1_800_000_000_000
        clock = [base_now]
        commits: list[dict] = []
        active_state = {"h_pct": 8.0, "w_pct": 50.0}

        def view_fn():
            return {
                "active": {"email": "low@example.test", "source": "host_live"},
                "accounts": [
                    self._acc("low", "low@example.test", active=True, h_pct=active_state["h_pct"], w_pct=active_state["w_pct"], w_reset_offset_h=120.0, now=clock[0], base_now=base_now),
                    self._acc("bk", "bk@example.test", active=False, h_pct=90.0, w_pct=80.0, w_reset_offset_h=100.0, now=clock[0], base_now=base_now),
                ],
                "directBackupQueryEnabled": False,
                "switchPending": False,
            }

        def commit_fn(req):
            err = req["check"](view_fn, "before_credential_write")
            if err:
                return {"status": "blocked", "reason": err}
            req["onCommit"]()
            commits.append(req)
            return {"status": "restart_scheduled"}

        ctrl = self._make_controller(clock=clock, view_fn=view_fn, commit_fn=commit_fn)
        ctrl.configure({"enabled": True, "lowQuotaThresholdPct": 10})
        ctrl.record_commit("low@example.test", manual=True)
        clock[0] += 181_000

        # Account was already at 8% (<= 10%) on first observation -> stays on it across ticks.
        ctrl.evaluate_once()
        clock[0] += 10_000
        ctrl.evaluate_once()
        self.assertEqual(commits, [])

        # If it hits 0% exhaustion, confirmed quota_blocked STILL switches to protect the user.
        active_state["h_pct"] = 0.0
        clock[0] += 5_000
        ctrl.evaluate_once()  # unconfirmed 1st sample
        self.assertEqual(commits, [])
        clock[0] += 5_000
        ctrl.evaluate_once()  # confirmed 2nd sample -> commits
        self.assertEqual(len(commits), 1)
        self.assertEqual(commits[0]["targetEmail"], "bk@example.test")

        # Separate path: if it recovers healthy (60%) and later drops to 8%, edge-triggered buffer DOES fire.
        commits.clear()
        ctrl.record_commit("low@example.test", manual=True)
        active_state["h_pct"] = 8.0
        clock[0] += 181_000
        ctrl.evaluate_once()  # disarmed
        self.assertEqual(commits, [])
        active_state["h_pct"] = 60.0
        clock[0] += 5_000
        ctrl.evaluate_once()  # arms
        self.assertEqual(commits, [])
        active_state["h_pct"] = 9.0
        clock[0] += 5_000
        ctrl.evaluate_once()  # newly crossed -> switches
        self.assertEqual(len(commits), 1)

    def test_pre_check_aborts_on_buffer_recovery_and_normal_recovery_over_tail(self) -> None:
        # 1. low_quota_buffer recovers from 8% -> 65% before credential write => quota_block_recovered.
        clock = [1_800_000_000_000]
        active_state = {"h_pct": 80.0, "w_pct": 80.0}
        pre_check_reasons: list[str | None] = []

        def view_buf():
            return {
                "active": {"email": "a@example.test", "source": "host_live"},
                "accounts": [
                    self._acc("a", "a@example.test", active=True, h_pct=active_state["h_pct"], w_pct=active_state["w_pct"], w_reset_offset_h=120.0, now=clock[0]),
                    self._acc("b", "b@example.test", active=False, h_pct=90.0, w_pct=80.0, w_reset_offset_h=100.0, now=clock[0]),
                ],
                "directBackupQueryEnabled": False,
                "switchPending": False,
            }

        def commit_buf(req):
            # Simulate quota recovering right before pre_check executes.
            active_state["h_pct"] = 65.0
            reason = req["check"](view_buf, "before_credential_write")
            pre_check_reasons.append(reason)
            return {"status": "blocked", "reason": reason}

        ctrl = self._make_controller(clock=clock, view_fn=view_buf, commit_fn=commit_buf)
        ctrl.configure({"enabled": True, "lowQuotaThresholdPct": 10})
        ctrl.evaluate_once()  # healthy -> arms buffer
        active_state["h_pct"] = 8.0
        clock[0] += 5_000
        ctrl.evaluate_once()
        self.assertEqual(pre_check_reasons, ["quota_block_recovered"])

        # 2. tail_fallback chosen during quota_blocked, then a normal Tier 0 candidate recovers before commit => target_not_eligible.
        base_now = clock[0]
        normal_recovered = {"ready": False}
        tail_reasons: list[str | None] = []

        def view_tail():
            accs = [
                self._acc("a", "a@example.test", active=True, h_pct=0.0, w_pct=50.0, w_reset_offset_h=120.0, now=clock[0], base_now=base_now),
                self._acc("tail", "tail@example.test", active=False, h_pct=80.0, w_pct=3.0, w_reset_offset_h=90.0, now=clock[0], base_now=base_now),
            ]
            if normal_recovered["ready"]:
                accs.append(self._acc("norm", "norm@example.test", active=False, h_pct=90.0, w_pct=80.0, w_reset_offset_h=100.0, now=clock[0], base_now=base_now))
            return {
                "active": {"email": "a@example.test", "source": "host_live"},
                "accounts": accs,
                "directBackupQueryEnabled": False,
                "switchPending": False,
            }

        def commit_tail(req):
            normal_recovered["ready"] = True
            reason = req["check"](view_tail, "before_credential_write")
            tail_reasons.append(reason)
            return {"status": "blocked", "reason": reason}

        ctrl2 = self._make_controller(clock=clock, view_fn=view_tail, commit_fn=commit_tail)
        ctrl2.configure({"enabled": True})
        clock[0] += 5_000
        ctrl2.evaluate_once()  # 1st exhaustion sample (unconfirmed)
        clock[0] += 5_000
        ctrl2.evaluate_once()  # 2nd exhaustion sample -> attempts tail commit -> normal recovered -> blocked
        self.assertEqual(tail_reasons, ["target_not_eligible"])

    def test_review_round1_blockers_cooldown_arming_pin_rollback_and_final_probe_race(self) -> None:
        # 1. Healthy sample observed DURING cooldown must still arm buffer so drop after cooldown switches.
        base_now = 1_800_000_000_000
        clock = [base_now]
        active_state = {"h_pct": 60.0, "w_pct": 80.0}
        commits: list[dict] = []

        def view_cd():
            return {
                "active": {"email": "rank2@example.test", "source": "host_live"},
                "accounts": [
                    self._acc("r2", "rank2@example.test", active=True, h_pct=active_state["h_pct"], w_pct=active_state["w_pct"], w_reset_offset_h=160.0, now=clock[0], base_now=base_now),
                    self._acc("r1", "rank1@example.test", active=False, h_pct=85.0, w_pct=80.0, w_reset_offset_h=96.0, now=clock[0], base_now=base_now),
                ],
                "directBackupQueryEnabled": False,
                "switchPending": False,
            }

        def commit_cd(req):
            err = req["check"](view_cd, "before_credential_write")
            if err:
                return {"status": "blocked", "reason": err}
            req["onCommit"]()
            commits.append(req)
            return {"status": "restart_scheduled"}

        ctrl = self._make_controller(clock=clock, view_fn=view_cd, commit_fn=commit_cd)
        ctrl.configure({"enabled": True, "lowQuotaThresholdPct": 10})
        ctrl.record_commit("rank2@example.test", manual=True)
        # During 180s cooldown (at +60s), active is observed healthy (60%) -> arms buffer!
        clock[0] += 60_000
        ctrl.evaluate_once()
        self.assertEqual(commits, [])
        # By +181s (cooldown over), active dropped to 8% -> buffer was armed -> triggers switch!
        active_state["h_pct"] = 8.0
        clock[0] += 121_000
        ctrl.evaluate_once()
        self.assertEqual(len(commits), 1)
        self.assertEqual(commits[0]["targetEmail"], "rank1@example.test")

        # 2. Disabling proactiveEarliestReset during final summaries_only probe aborts before_restart!
        pro_reasons: list[str | None] = []
        ctrl_race = None

        def probe_race(**kwargs):
            if kwargs.get("identity_only"):
                return {"activeEmail": "rank2@example.test"}
            if kwargs.get("summaries_only") and ctrl_race is not None:
                ctrl_race.configure({"proactiveEarliestReset": False})
            return {"trajectories": []}

        def view_race():
            return {
                "active": {"email": "rank2@example.test", "source": "host_live"},
                "accounts": [
                    self._acc("r2", "rank2@example.test", active=True, h_pct=90.0, w_pct=90.0, w_reset_offset_h=160.0, now=clock[0], base_now=base_now),
                    self._acc("r1", "rank1@example.test", active=False, h_pct=90.0, w_pct=90.0, w_reset_offset_h=96.0, now=clock[0], base_now=base_now),
                ],
                "directBackupQueryEnabled": False,
                "switchPending": False,
            }

        def commit_race(req):
            reason = req["check"](view_race, "before_restart")
            pro_reasons.append(reason)
            return {"status": "blocked", "reason": reason}

        ctrl_race = AutoSwitchController(
            data_dir=self.data_dir / "race",
            read_overview=view_race,
            probe_trajectories=probe_race,
            read_host_quota=lambda v: v["accounts"][0],
            commit_switch=commit_race,
            now_ms_fn=lambda: clock[0],
            poll_interval_sec=3600.0,
            idle_required_ms=30_000,
            cooldown_ms=180_000,
        )
        ctrl_race.start = lambda: None
        self.addCleanup(ctrl_race.close)
        ctrl_race.configure({"enabled": True, "proactiveEarliestReset": True})
        ctrl_race.evaluate_once()
        clock[0] += 10_000
        ctrl_race.evaluate_once()
        clock[0] += 10_000
        ctrl_race.evaluate_once()
        clock[0] += 15_000
        ctrl_race.evaluate_once()
        self.assertEqual(pro_reasons, ["auto_switch_aborted"])

        # 3. Rollback via AgyService._compensate_restart restores original manualPinnedEmail!
        svc_dir = self.data_dir / "pin_rb"
        cred = SystemCredentialStore(platform="linux", home_dir=svc_dir / "home", disable_os_keyring=True)
        mgr = NativeAccountsManager(data_dir=svc_dir, credential_store=cred, disable_legacy_migration=True, now_ms_fn=lambda: clock[0])
        st = mgr._load_store()
        st["activeAccountEmail"] = "a@example.test"
        st["accounts"] = {
            "a@example.test": {"email": "a@example.test", "accountScopeKey": "acc-a", "credential": {"refreshToken": "rt-a"}},
            "b@example.test": {"email": "b@example.test", "accountScopeKey": "acc-b", "credential": {"refreshToken": "rt-b"}},
        }
        mgr._save_store(st)
        fake_exe = svc_dir / "Antigravity.exe"
        fake_exe.write_text("exe", encoding="utf-8")
        svc = AgyService(
            data_dir=svc_dir,
            accounts_manager=mgr,
            resolve_executable_fn=lambda: str(fake_exe),
            get_host_pid_fn=lambda _exe: 1234,
            capture_services_fn=lambda **_kwargs: None,
            relaunch_fn=lambda **_k: {"ok": False, "reason": "switch_failed"},
            now_ms_fn=lambda: clock[0],
        )
        svc.auto_switch.start = lambda: None
        self.addCleanup(svc.close)
        svc.auto_switch.configure({"enabled": True, "proactiveEarliestReset": True})
        svc.auto_switch.record_commit("a@example.test", manual=True)
        self.assertEqual(svc.auto_switch.current_manual_pin(), "a@example.test")

        # Attempt manual switch to B, then abort/fail restart -> rollback restores pin to A!
        res, release_id = svc.switch_account(account_id="b@example.test")
        self.assertEqual(res["status"], "restart_scheduled")
        self.assertIsNotNone(release_id)
        self.assertEqual(svc.auto_switch.current_manual_pin(), "b@example.test")
        svc.finish_restart(release_id, go=False)
        self.assertEqual(svc.auto_switch.current_manual_pin(), "a@example.test")

    def test_zero_threshold_drains_quota_to_zero_without_buffer_or_proactive_switch(self) -> None:
        base_now = 1_800_000_000_000
        clock = [base_now]
        active_state = {"h_pct": 60.0, "w_pct": 80.0}
        commits: list[dict] = []

        def view_fn():
            return {
                "active": {"email": "a@example.test", "source": "host_live"},
                "accounts": [
                    self._acc("a", "a@example.test", active=True, h_pct=active_state["h_pct"], w_pct=active_state["w_pct"], w_reset_offset_h=160.0, now=clock[0], base_now=base_now),
                    self._acc("b", "b@example.test", active=False, h_pct=90.0, w_pct=85.0, w_reset_offset_h=48.0, now=clock[0], base_now=base_now),
                ],
                "directBackupQueryEnabled": False,
                "switchPending": False,
            }

        def commit_fn(req):
            err = req["check"](view_fn, "before_credential_write")
            if err:
                return {"status": "blocked", "reason": err}
            req["onCommit"]()
            commits.append(req)
            return {"status": "restart_scheduled"}

        ctrl = self._make_controller(clock=clock, view_fn=view_fn, commit_fn=commit_fn)
        ctrl.configure({"enabled": True, "proactiveEarliestReset": True, "lowQuotaThresholdPct": 0})

        # Even with proactiveEarliestReset=True and B resetting much earlier, 0% buffer must NOT preempt early.
        for _ in range(5):
            ctrl.evaluate_once()
            clock[0] += 10_000
        self.assertEqual(commits, [])

        # Dropping to 1% 5H and 3% weekly still must NOT trigger buffer switch while > 0%.
        active_state["h_pct"] = 1.0
        active_state["w_pct"] = 3.0
        ctrl.evaluate_once()
        clock[0] += 10_000
        ctrl.evaluate_once()
        self.assertEqual(commits, [])

        # Once truly drained to 0%, confirmed exhaustion switches cleanly to B.
        active_state["h_pct"] = 0.0
        clock[0] += 5_000
        ctrl.evaluate_once()  # 1st exhaustion sample
        self.assertEqual(commits, [])
        clock[0] += 5_000
        ctrl.evaluate_once()  # 2nd confirmed sample -> commits
        self.assertEqual(len(commits), 1)
        self.assertEqual(commits[0]["targetEmail"], "b@example.test")

    def test_agy_auto_switch_enabled_defaults_persists_and_survives_reauth(self) -> None:
        optin_dir = self.data_dir / "optin"
        cred = SystemCredentialStore(platform="linux", home_dir=optin_dir / "home", disable_os_keyring=True)
        mgr = NativeAccountsManager(
            data_dir=optin_dir,
            credential_store=cred,
            connect_host_fn=lambda: (_ for _ in ()).throw(RuntimeError("offline")),
            disable_legacy_migration=True,
        )
        enroll = mgr.enroll_oauth_account(
            email="alpha@example.test",
            name="Alpha",
            refresh_token="rt-alpha-1",
        )
        self.assertTrue(enroll["ok"])

        ov = mgr.get_overview_state()
        acc = next(a for a in ov["accounts"] if a["email"] == "alpha@example.test")
        self.assertTrue(acc["autoSwitchEnabled"])

        res = mgr.set_account_auto_switch_enabled(acc["accountScopeKey"], False)
        self.assertTrue(res["ok"])
        self.assertEqual(res["email"], "alpha@example.test")
        self.assertFalse(res["autoSwitchEnabled"])

        # Reload from disk and re-authenticate; autoSwitchEnabled=False must be preserved.
        mgr2 = NativeAccountsManager(
            data_dir=optin_dir,
            credential_store=cred,
            connect_host_fn=lambda: (_ for _ in ()).throw(RuntimeError("offline")),
            disable_legacy_migration=True,
        )
        ov2 = mgr2.get_overview_state()
        self.assertFalse(next(a for a in ov2["accounts"] if a["email"] == "alpha@example.test")["autoSwitchEnabled"])

        reauth = mgr2.enroll_oauth_account(
            email="alpha@example.test",
            name="Alpha Renewed",
            refresh_token="rt-alpha-2",
        )
        self.assertTrue(reauth["ok"])
        self.assertTrue(reauth["existed"])
        ov3 = mgr2.get_overview_state()
        self.assertFalse(next(a for a in ov3["accounts"] if a["email"] == "alpha@example.test")["autoSwitchEnabled"])

        missing = mgr2.set_account_auto_switch_enabled("nonexistent@example.test", False)
        self.assertEqual(missing, {"ok": False, "reason": "account_not_found"})

    def test_agy_manual_only_excluded_from_candidates_ordering_and_upcoming_reset(self) -> None:
        now_ms = 1_700_000_000_000.0
        active = _acct("a", "active@example.test", is_active=True, w_pct=60.0, w_reset=now_ms + 72 * 3600_000, h_pct=50.0, updated_at=now_ms)
        excluded_ready = _acct("m1", "manual@example.test", w_pct=100.0, w_reset=now_ms + 12 * 3600_000, h_pct=100.0, updated_at=now_ms)
        excluded_ready["autoSwitchEnabled"] = False
        excluded_tail = _acct("m2", "manual-tail@example.test", w_pct=3.0, w_reset=now_ms + 10 * 3600_000, h_pct=100.0, updated_at=now_ms)
        excluded_tail["autoSwitchEnabled"] = False
        excluded_exhausted = _acct("m3", "manual-empty@example.test", w_pct=0.0, w_reset=now_ms + 2 * 3600_000, h_pct=0.0, updated_at=now_ms)
        excluded_exhausted["autoSwitchEnabled"] = False
        queued_ready = _acct("q1", "queued@example.test", w_pct=80.0, w_reset=now_ms + 48 * 3600_000, h_pct=80.0, updated_at=now_ms)
        accounts = [active, excluded_ready, excluded_tail, excluded_exhausted, queued_ready]

        ranked = rank_auto_switch_candidates(accounts, "active@example.test", now_ms)
        self.assertEqual([c["email"] for c in ranked], ["queued@example.test"])

        tail_ranked = rank_auto_switch_candidates(accounts, "active@example.test", now_ms, tail_only=True)
        self.assertEqual(tail_ranked, [])

        self.assertIsNone(upcoming_weekly_reset(accounts, "active@example.test", now_ms))

        ordered = sort_accounts_by_switch_order(accounts, "active@example.test", now_ms)
        groups = {a["email"]: a["switchGroup"] for a in ordered}
        self.assertEqual(groups["active@example.test"], "active")
        self.assertEqual(groups["queued@example.test"], "ready")
        self.assertEqual(groups["manual@example.test"], "manual_only")
        self.assertEqual(groups["manual-tail@example.test"], "manual_only")
        self.assertEqual(groups["manual-empty@example.test"], "manual_only")
        self.assertEqual([a["email"] for a in ordered[:2]], ["active@example.test", "queued@example.test"])

    def test_agy_active_manual_only_suppresses_proactive_but_auto_exits_on_exhaustion(self) -> None:
        base_now = 1_800_000_000_000
        clock = [base_now]
        commits: list[dict] = []
        active_state = {"h_pct": 80.0, "w_pct": 90.0}

        def view_fn():
            a = self._acc("m", "manual@example.test", active=True, h_pct=active_state["h_pct"], w_pct=active_state["w_pct"], w_reset_offset_h=160.0, now=clock[0], base_now=base_now)
            a["autoSwitchEnabled"] = False
            q = self._acc("q", "queued@example.test", active=False, h_pct=90.0, w_pct=90.0, w_reset_offset_h=24.0, now=clock[0], base_now=base_now)
            return {
                "active": {"email": "manual@example.test", "source": "host_live"},
                "accounts": [a, q],
                "directBackupQueryEnabled": False,
                "switchPending": False,
            }

        def commit_fn(req):
            err = req["check"](view_fn, "before_credential_write")
            if err:
                return {"status": "blocked", "reason": err}
            req["onCommit"]()
            commits.append(req)
            return {"status": "restart_scheduled"}

        ctrl = self._make_controller(clock=clock, view_fn=view_fn, commit_fn=commit_fn)
        ctrl.configure({"enabled": True, "proactiveEarliestReset": True, "lowQuotaThresholdPct": 10})

        # Even though queued@ resets much earlier, active manual-only account must NOT be preempted proactively.
        for _ in range(5):
            ctrl.evaluate_once()
            clock[0] += 10_000
        self.assertEqual(commits, [])

        # Once active manual-only account exhausts quota, auto-switch MUST exit to queued@ after 2-tick confirmation.
        active_state["h_pct"] = 0.0
        clock[0] += 5_000
        ctrl.evaluate_once()
        self.assertEqual(commits, [])
        clock[0] += 5_000
        ctrl.evaluate_once()
        self.assertEqual(len(commits), 1)
        self.assertEqual(commits[0]["targetEmail"], "queued@example.test")

    def test_agy_all_standbys_excluded_reports_blocked_no_candidates(self) -> None:
        base_now = 1_800_000_000_000
        clock = [base_now]
        commits: list[dict] = []

        def view_fn():
            a = self._acc("a", "active@example.test", active=True, h_pct=0.0, w_pct=50.0, w_reset_offset_h=96.0, now=clock[0], base_now=base_now)
            m = self._acc("m", "manual@example.test", active=False, h_pct=100.0, w_pct=100.0, w_reset_offset_h=12.0, now=clock[0], base_now=base_now)
            m["autoSwitchEnabled"] = False
            return {
                "active": {"email": "active@example.test", "source": "host_live"},
                "accounts": [a, m],
                "directBackupQueryEnabled": False,
                "switchPending": False,
            }

        ctrl = self._make_controller(clock=clock, view_fn=view_fn, commit_fn=lambda req: commits.append(req) or {"status": "restart_scheduled"})
        ctrl.configure({"enabled": True, "proactiveEarliestReset": True, "lowQuotaThresholdPct": 10})
        ctrl.evaluate_once()
        clock[0] += 5_000
        ctrl.evaluate_once()
        self.assertEqual(commits, [])
        st = ctrl.state(view_fn())
        self.assertEqual(st["status"], "blocked_no_candidates")
        self.assertEqual(st["reasonCode"], "no_eligible_candidates")
        self.assertIsNone(st["nextCandidate"])

    def test_explicit_quota_error_commits_with_nonzero_residual_and_still_aborts_real_recovery(self) -> None:
        # 1. Explicit "Individual quota reached" while 5h summary still reports 0.7% + mobileRemoteGuardEnabled=True
        #    MUST pass _pre_check and commit (reproduces real-world false quota_block_recovered abort).
        base_now = 1_800_000_000_000
        clock = [base_now]
        active_state = {"h_pct": 0.7, "w_pct": 26.0}
        commits: list[dict] = []
        pre_reasons: list[str | None] = []

        def view_nonzero():
            a = self._acc("a", "active@example.test", active=True, h_pct=active_state["h_pct"], w_pct=active_state["w_pct"], w_reset_offset_h=42.0, now=clock[0], base_now=base_now)
            a["mobileReady"] = True
            b = self._acc("b", "standby@example.test", active=False, h_pct=100.0, w_pct=49.0, w_reset_offset_h=10.0, now=clock[0], base_now=base_now)
            b["mobileReady"] = True
            return {
                "active": {"email": "active@example.test", "source": "host_live"},
                "accounts": [a, b],
                "directBackupQueryEnabled": False,
                "mobileRemoteGuardEnabled": True,
                "switchPending": False,
            }

        def probe_explicit(err_msg: str, cid: str = "chat-1"):
            def _probe(**kwargs):
                if kwargs.get("identity_only"):
                    return {"activeEmail": "active@example.test"}
                if kwargs.get("summaries_only"):
                    return {"trajectories": [{"id": cid, "status": "ERROR", "lastModifiedMs": clock[0]}]}
                return {
                    "trajectories": [{
                        "id": cid,
                        "status": "ERROR",
                        "lastModifiedMs": clock[0],
                        "model": "GEMINI_4_NEON_HIGH",
                        "steps": [
                            {"userInput": {"text": "continue"}},
                            {"timestamp": clock[0], "errorMessage": {"error": err_msg}},
                        ],
                    }]
                }
            return _probe

        def commit_ok(req):
            err = req["check"](view_nonzero, "before_credential_write")
            pre_reasons.append(err)
            if err:
                return {"status": "blocked", "reason": err}
            req["onCommit"]()
            commits.append(req)
            return {"status": "restart_scheduled"}

        ctrl = AutoSwitchController(
            data_dir=self.data_dir / "explicit-nonzero",
            read_overview=view_nonzero,
            probe_trajectories=probe_explicit(
                "Individual quota reached. Please upgrade your subscription to increase your limits. Resets in 1h46m16s."
            ),
            read_host_quota=lambda v: next(a for a in v["accounts"] if a["email"] == "active@example.test"),
            commit_switch=commit_ok,
            now_ms_fn=lambda: clock[0],
            poll_interval_sec=3600.0,
        )
        ctrl.start = lambda: None
        self.addCleanup(ctrl.close)
        ctrl.configure({"enabled": True, "lowQuotaThresholdPct": 8})

        ctrl.evaluate_once()  # 1st poll: unconfirmed
        self.assertEqual(commits, [])
        clock[0] += 5_000
        ctrl.evaluate_once()  # 2nd poll: confirmed -> commits despite 0.7% residual & mobileRemoteGuardEnabled
        self.assertEqual(pre_reasons, [None])
        self.assertEqual(len(commits), 1)
        self.assertEqual(commits[0]["targetEmail"], "standby@example.test")

        # 2. Explicit RESOURCE_EXHAUSTED with stale cached 15% (not yet refreshed to 0%) MUST also commit.
        commits.clear()
        pre_reasons.clear()
        active_state["h_pct"] = 15.0
        ctrl_stale = AutoSwitchController(
            data_dir=self.data_dir / "explicit-stale",
            read_overview=view_nonzero,
            probe_trajectories=probe_explicit("RESOURCE_EXHAUSTED", cid="chat-2"),
            read_host_quota=lambda v: next(a for a in v["accounts"] if a["email"] == "active@example.test"),
            commit_switch=commit_ok,
            now_ms_fn=lambda: clock[0],
            poll_interval_sec=3600.0,
        )
        ctrl_stale.start = lambda: None
        self.addCleanup(ctrl_stale.close)
        ctrl_stale.configure({"enabled": True, "lowQuotaThresholdPct": 8})
        ctrl_stale.evaluate_once()
        clock[0] += 5_000
        ctrl_stale.evaluate_once()
        self.assertEqual(pre_reasons, [None])
        self.assertEqual(len(commits), 1)

        # 3. Explicit RESOURCE_EXHAUSTED when window WAS 0% at detect and genuinely recovers to 100% before _pre_check
        #    MUST abort with quota_block_recovered AND consume the recovered eventKey so subsequent polls never
        #    re-trigger that old error while it remains inside failure_window_ms.
        recover_reasons: list[str | None] = []
        recover_commits: list[dict] = []
        active_state["h_pct"] = 0.0

        def commit_recover(req):
            active_state["h_pct"] = 100.0
            err = req["check"](view_nonzero, "before_credential_write")
            recover_reasons.append(err)
            if err:
                return {"status": "blocked", "reason": err}
            req["onCommit"]()
            recover_commits.append(req)
            return {"status": "restart_scheduled"}

        ctrl_rec = AutoSwitchController(
            data_dir=self.data_dir / "explicit-real-recovery",
            read_overview=view_nonzero,
            probe_trajectories=probe_explicit("RESOURCE_EXHAUSTED", cid="chat-3"),
            read_host_quota=lambda v: next(a for a in v["accounts"] if a["email"] == "active@example.test"),
            commit_switch=commit_recover,
            now_ms_fn=lambda: clock[0],
            poll_interval_sec=3600.0,
        )
        ctrl_rec.start = lambda: None
        self.addCleanup(ctrl_rec.close)
        ctrl_rec.configure({"enabled": True, "lowQuotaThresholdPct": 8})
        ctrl_rec.evaluate_once()
        clock[0] += 5_000
        ctrl_rec.evaluate_once()
        self.assertEqual(recover_reasons, ["quota_block_recovered"])
        self.assertEqual(recover_commits, [])
        # Continued polling inside failure_window_ms MUST NOT re-trigger the already-recovered eventKey!
        for _ in range(3):
            clock[0] += 5_000
            ctrl_rec.evaluate_once()
        self.assertEqual(recover_reasons, ["quota_block_recovered"])
        self.assertEqual(recover_commits, [])

        # 4. Candidate calibration (on_needs_refresh) reloads view during which active recovers 0% -> 100%:
        #    pre-refresh exhaustion baseline MUST be preserved so _pre_check still aborts with quota_block_recovered.
        cal_state = {"active_h": 0.0, "standby_calibrated": False}
        cal_reasons: list[str | None] = []
        cal_commits: list[dict] = []

        def view_cal():
            a = self._acc("a", "active@example.test", active=True, h_pct=cal_state["active_h"], w_pct=26.0, w_reset_offset_h=42.0, now=clock[0], base_now=base_now)
            a["mobileReady"] = True
            b = self._acc("b", "standby@example.test", active=False, h_pct=100.0, w_pct=49.0, w_reset_offset_h=10.0, now=clock[0], base_now=base_now)
            b["mobileReady"] = True
            if not cal_state["standby_calibrated"]:
                # Mark standby weekly reset passed so confirmed-only ranking triggers on_needs_refresh.
                b["pools"][0]["weekly"]["resetAtMs"] = base_now - 60_000
                b["pools"][0]["weekly"]["isResetPassed"] = True
            return {
                "active": {"email": "active@example.test", "source": "host_live"},
                "accounts": [a, b],
                "directBackupQueryEnabled": True,
                "mobileRemoteGuardEnabled": True,
                "switchPending": False,
            }

        def on_needs_refresh_cal():
            cal_state["standby_calibrated"] = True
            cal_state["active_h"] = 100.0

        def commit_cal(req):
            err = req["check"](view_cal, "before_credential_write")
            cal_reasons.append(err)
            if err:
                return {"status": "blocked", "reason": err}
            req["onCommit"]()
            cal_commits.append(req)
            return {"status": "restart_scheduled"}

        ctrl_cal = AutoSwitchController(
            data_dir=self.data_dir / "explicit-calibration-recovery",
            read_overview=view_cal,
            probe_trajectories=probe_explicit("RESOURCE_EXHAUSTED", cid="chat-4"),
            read_host_quota=lambda v: next(a for a in v["accounts"] if a["email"] == "active@example.test"),
            commit_switch=commit_cal,
            on_needs_refresh=on_needs_refresh_cal,
            now_ms_fn=lambda: clock[0],
            poll_interval_sec=3600.0,
        )
        ctrl_cal.start = lambda: None
        self.addCleanup(ctrl_cal.close)
        ctrl_cal.configure({"enabled": True, "lowQuotaThresholdPct": 8})
        ctrl_cal.evaluate_once()
        clock[0] += 5_000
        ctrl_cal.evaluate_once()
        self.assertEqual(cal_reasons, ["quota_block_recovered"])
        self.assertEqual(cal_commits, [])
        clock[0] += 5_000
        ctrl_cal.evaluate_once()
        self.assertEqual(cal_commits, [])

        # 5. Implicit (non-explicit) Gemini terminal error confirmed via host_quota_exhausted() (host_quota_checked=True):
        #    cached view is positive, live host read confirms 0%, then window recovers before _pre_check -> MUST abort.
        imp_state = {"cached_h": 15.0, "live_h": 0.0}
        imp_reasons: list[str | None] = []
        imp_commits: list[dict] = []

        def view_imp():
            a = self._acc("a", "active@example.test", active=True, h_pct=imp_state["cached_h"], w_pct=26.0, w_reset_offset_h=42.0, now=clock[0], base_now=base_now)
            a["mobileReady"] = True
            b = self._acc("b", "standby@example.test", active=False, h_pct=100.0, w_pct=49.0, w_reset_offset_h=10.0, now=clock[0], base_now=base_now)
            b["mobileReady"] = True
            return {
                "active": {"email": "active@example.test", "source": "host_live"},
                "accounts": [a, b],
                "directBackupQueryEnabled": False,
                "mobileRemoteGuardEnabled": True,
                "switchPending": False,
            }

        def read_host_imp(_view):
            return self._acc("a", "active@example.test", active=True, h_pct=imp_state["live_h"], w_pct=26.0, w_reset_offset_h=42.0, now=clock[0], base_now=base_now)

        def commit_imp(req):
            imp_state["cached_h"] = 100.0
            err = req["check"](view_imp, "before_credential_write")
            imp_reasons.append(err)
            if err:
                return {"status": "blocked", "reason": err}
            req["onCommit"]()
            imp_commits.append(req)
            return {"status": "restart_scheduled"}

        ctrl_imp = AutoSwitchController(
            data_dir=self.data_dir / "implicit-host-quota-recovery",
            read_overview=view_imp,
            probe_trajectories=probe_explicit("Request rejected by Gemini model endpoint", cid="chat-5"),
            read_host_quota=read_host_imp,
            commit_switch=commit_imp,
            now_ms_fn=lambda: clock[0],
            poll_interval_sec=3600.0,
        )
        ctrl_imp.start = lambda: None
        self.addCleanup(ctrl_imp.close)
        ctrl_imp.configure({"enabled": True, "lowQuotaThresholdPct": 8})
        ctrl_imp.evaluate_once()
        clock[0] += 5_000
        ctrl_imp.evaluate_once()
        self.assertEqual(imp_reasons, ["quota_block_recovered"])
        self.assertEqual(imp_commits, [])

        # 6. Pure quota-window exhaustion (non-explicit) recovering 0% -> 100% before _pre_check MUST still abort.
        win_reasons: list[str | None] = []
        active_state["h_pct"] = 0.0

        def commit_win_recover(req):
            active_state["h_pct"] = 100.0
            err = req["check"](view_nonzero, "before_credential_write")
            win_reasons.append(err)
            return {"status": "blocked", "reason": err} if err else {"status": "restart_scheduled"}

        ctrl_win = AutoSwitchController(
            data_dir=self.data_dir / "window-real-recovery",
            read_overview=view_nonzero,
            probe_trajectories=lambda **kw: (
                {"activeEmail": "active@example.test"} if kw.get("identity_only") else {"trajectories": []}
            ),
            read_host_quota=lambda v: next(a for a in v["accounts"] if a["email"] == "active@example.test"),
            commit_switch=commit_win_recover,
            now_ms_fn=lambda: clock[0],
            poll_interval_sec=3600.0,
        )
        ctrl_win.start = lambda: None
        self.addCleanup(ctrl_win.close)
        ctrl_win.configure({"enabled": True, "lowQuotaThresholdPct": 8})
        ctrl_win.evaluate_once()
        clock[0] += 5_000
        ctrl_win.evaluate_once()
        self.assertEqual(win_reasons, ["quota_block_recovered"])
