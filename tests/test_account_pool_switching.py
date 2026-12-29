from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import run_server
from codex_mcp.account_pool import AccountPoolStore, MANUAL_PIN_SEC
from codex_mcp.client import CodexAppServerClient
from codex_mcp.telemetry import TelemetryStore


class AccountPoolSwitchingReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.pool_path = self.root / "accounts.json"

        self.home_a = self.root / "home_a"
        self.home_b = self.root / "home_b"
        self.home_c = self.root / "home_c"
        for h in (self.home_a, self.home_b, self.home_c):
            h.mkdir(parents=True, exist_ok=True)
        (self.home_a / "auth.json").write_text(json.dumps({"token": "a"}), encoding="utf-8")
        (self.home_b / "auth.json").write_text(json.dumps({"token": "b"}), encoding="utf-8")
        # Deliberately no auth.json in home_c.

        self.pool = AccountPoolStore(self.pool_path)
        self.configured = [
            {"id": "a", "label": "Account A", "codex_home": str(self.home_a), "enabled": True, "priority": 1},
            {"id": "b", "label": "Account B", "codex_home": str(self.home_b), "enabled": True, "priority": 2},
            {"id": "c", "label": "Account C", "codex_home": str(self.home_c), "enabled": True, "priority": 3},
        ]
        self.pool.set_active_account("a", self.configured)

    def tearDown(self):
        self.tmp.cleanup()

    def test_screenshot_standbys_and_fresh_cycle(self):
        now = 1_800_000_000
        hour, day = 3600, 86400
        due = now + 3 * hour + 3 * 60
        emails = {"a": "guet.lizhou@gmail.com", "b": "lizhouya1123@icloud.com", "c": "guet.gemini@gmail.com"}
        for key, primary, weekly, reset in [
            ("a", 69, 53, now + 5 * day + 15 * hour),
            ("b", 0, 1, now + 2 * day + 7 * hour),
            ("c", 0, 0, due),
        ]:
            home = getattr(self, "home_" + key)
            claims = base64.urlsafe_b64encode(json.dumps({"email": emails[key]}).encode()).decode()
            (home / "auth.json").write_text(json.dumps({"tokens": {"id_token": f"test.{claims}.test"}}))
            self.pool.update_runtime(key, {
                "primary_remaining_percent": primary, "secondary_remaining_percent": weekly,
                "resets_at": now + hour if primary else now - 1,
                "secondary_resets_at": reset, "last_checked_at": now - 60,
            })
        status = self.pool.build_status(self.configured, rotation_enabled=True, now_ts=now)["auto_switch"]
        self.assertIsNone(status["next_candidate"])
        self.assertEqual(status["fallback_candidate"]["email"], emails["b"])
        self.assertEqual(status["fallback_candidate"]["weekly_remaining_percent"], 1)
        self.assertEqual(status["upcoming_reset"], {
            "id": "c", "label": "Account C", "email": emails["c"], "weekly_resets_at": due,
        })
        self.pool.update_runtime("c", {"secondary_remaining_percent": 100, "secondary_resets_at": due + 7 * day})
        candidate = self.pool.pick_auto_switch_candidate(self.configured, now_ts=due)
        self.assertEqual(candidate["id"], "c")
        active = {"account_id": "a", "primary": {"remaining_percent": 69},
                  "secondary": {"remaining_percent": 53, "resets_at": due + 5.5 * day}}
        self.assertFalse(self.pool.proactive_switch_ready("a", active, candidate, min_remaining_percent=5, now_ts=due))

    def test_both_pickers_use_raw_tiers_and_strict_five_hour_buffer(self):
        (self.home_c / "auth.json").write_text('{"token":"c"}')
        for key, weekly, reset in (("b", 4.9, 1200), ("c", 5.0, 1400)):
            self.pool.update_runtime(key, {
                "primary_remaining_percent": 11, "secondary_remaining_percent": weekly,
                "secondary_resets_at": reset,
            })
        for pick in (self.pool.pick_auto_switch_candidate, self.pool.pick_next_available_account):
            args = dict(now_ts=1000, min_remaining_percent=10)
            normal = pick(self.configured, **args, allow_tail_fallback=True)
            self.assertEqual((normal["id"], normal["tier"]), ("c", "normal"))
            self.assertIsNone(pick(self.configured, **args, exclude_ids={"c"}))
            tail = pick(self.configured, **args, exclude_ids={"c"}, allow_tail_fallback=True)
            self.assertEqual((tail["id"], tail["tier"]), ("b", "tail"))
            self.assertIsNone(pick(self.configured, now_ts=1000, min_remaining_percent=11, allow_tail_fallback=True))
        self.assertEqual(self.pool.pick_fallback_candidate(self.configured, now_ts=1000)["id"], "b")

    def test_missing_weekly_and_passed_resets_never_manufacture_healthy_quota(self):
        # Active weekly cycle (secondary_resets_at > now_ts): only verified positive weekly balances get tiers.
        for weekly, tier in ((None, None), (0, None), (1, "tail"), (4.9, "tail"), (5.0, "normal")):
            with self.subTest(phase="active_cycle", weekly=weekly):
                self.pool.update_runtime("b", {
                    "primary_remaining_percent": 0, "resets_at": 990, "primary_reset_trusted": True,
                    "secondary_remaining_percent": weekly, "secondary_resets_at": 2000,
                    "last_checked_at": 950,
                })
                status = self.pool.build_status(self.configured, rotation_enabled=True, now_ts=1000)
                auto = status["auto_switch"]
                row = next(item for item in status["accounts"] if item["id"] == "b")
                self.assertEqual(row["effective_secondary_remaining"], weekly)
                self.assertEqual(row["effective_primary_remaining"], 100)
                self.assertEqual(status["healthy_accounts"], int(tier == "normal"))
                self.assertEqual(auto["next_candidate"] is not None, tier == "normal")
                self.assertEqual(auto["fallback_candidate"] is not None, tier == "tail")
                for picker in (self.pool.pick_auto_switch_candidate, self.pool.pick_next_available_account):
                    selected = picker(self.configured, now_ts=1000, allow_tail_fallback=True)
                    self.assertEqual(selected and selected["tier"], tier)
                    if selected:
                        self.assertEqual(selected["weekly_remaining_percent"], weekly)
                if tier == "tail":
                    self.assertEqual(auto["fallback_candidate"]["weekly_remaining_percent"], weekly)

        # Passed weekly reset (assumed_reset): NEVER bypass calibration even if prior cycle had positive balance.
        for old_weekly in (0, 20.0):
            with self.subTest(phase="passed_weekly", old_weekly=old_weekly):
                self.pool.update_runtime("b", {
                    "primary_remaining_percent": 80, "resets_at": 2000, "primary_reset_trusted": True,
                    "secondary_remaining_percent": old_weekly, "secondary_resets_at": 1000,
                    "last_checked_at": 950, "secondary_last_checked_at": 950,
                })
                status = self.pool.build_status(self.configured, rotation_enabled=True, now_ts=1000)
                row = next(item for item in status["accounts"] if item["id"] == "b")
                self.assertEqual(row["switch_group"], "assumed_reset")
                self.assertIsNone(status["auto_switch"]["next_candidate"])
                self.assertIsNone(status["auto_switch"]["fallback_candidate"])
                self.assertIsNone(self.pool.pick_auto_switch_candidate(self.configured, now_ts=1000, allow_tail_fallback=True))
                cal = self.pool.pick_calibration_candidate(self.configured, now_ts=1000)
                self.assertIsNotNone(cal)
                self.assertEqual(cal["id"], "b")

    def test_weekly_exhausted_pause_enters_assumed_reset_when_weekly_resets_before_5h(self):
        now = 2_000_000_000
        self.pool.record_account_quota(
            "b",
            primary_remaining=80, primary_used=20,
            secondary_remaining=0, secondary_used=100,
            resets_at=now + 3600,
            secondary_resets_at=now - 60,
            plan_type="plus",
            paused=True,
            reason="weekly_quota_exhausted",
            triggered_at=now - 3600,
        )
        # Ensure observation timestamp predates the passed weekly reset.
        self.pool.update_runtime("b", {"last_checked_at": now - 3600, "secondary_last_checked_at": now - 3600})
        self.assertTrue(self.pool.get_runtime("b")["paused"])
        unlocked = self.pool.clear_expired_pauses(now_ts=now)
        self.assertIn("b", unlocked)
        status = self.pool.build_status(self.configured, rotation_enabled=True, now_ts=now)
        row_b = next(item for item in status["accounts"] if item["id"] == "b")
        self.assertFalse(row_b["paused"])
        self.assertEqual(row_b["switch_group"], "assumed_reset")
        cal = self.pool.pick_calibration_candidate(self.configured, now_ts=now)
        self.assertIsNotNone(cal)
        self.assertEqual(cal["id"], "b")

    def test_assumed_reset_ranks_after_ready_without_inventing_weekly_quota(self):
        now = 1_800_000_000
        cycle = 7 * 86400
        observed = now - cycle - 60
        (self.home_c / "auth.json").write_text('{"token":"c"}')
        self.pool.update_runtime("b", {
            "primary_remaining_percent": 80, "secondary_remaining_percent": 0,
            "secondary_resets_at": observed, "last_checked_at": observed - 1,
        })
        self.pool.update_runtime("c", {
            "primary_remaining_percent": 80, "secondary_remaining_percent": 60,
            "secondary_resets_at": now + cycle,
        })
        status = self.pool.build_status(self.configured, rotation_enabled=True, now_ts=now)
        self.assertEqual([(a["switch_group"], a["switch_rank"]) for a in status["accounts"]], [
            ("active", 0), ("ready", 1), ("assumed_reset", 2),
        ])
        standby = status["accounts"][2]
        self.assertEqual(standby["secondary_resets_at"], observed)
        self.assertEqual(standby["projected_weekly_resets_at"], observed + 2 * cycle)
        self.assertEqual(standby["effective_secondary_remaining"], 0)
        self.assertEqual(status["healthy_accounts"], 1)
        self.assertEqual(self.pool.pick_calibration_candidate(self.configured, now_ts=now)["id"], "b")
        self.assertIsNone(self.pool.pick_calibration_candidate(self.configured, now_ts=now, exclude_ids={"b"}))

    def test_atomic_save_rollback_on_os_replace_failure(self):
        # Seed existing last_activated_at on B and existing manual_pin_until to verify exact rollback.
        self.pool.update_runtime("b", {"last_activated_at": 12345})
        self.pool._state["manual_pin_until"] = 9999999999
        self.pool._save_locked(strict=True)

        with mock.patch("codex_mcp.account_pool.os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(RuntimeError):
                self.pool.set_active_account("b", self.configured, manual_pin_sec=MANUAL_PIN_SEC)

        # In-memory state and on-disk state must both remain rolled back to "a", original timestamp & pin.
        self.assertEqual(self.pool.get_active_account(self.configured)["id"], "a")
        self.assertEqual(self.pool.get_runtime("b")["last_activated_at"], 12345)
        self.assertEqual(self.pool._state["manual_pin_until"], 9999999999)
        reloaded = AccountPoolStore(self.pool_path)
        self.assertEqual(reloaded.get_active_account(self.configured)["id"], "a")
        self.assertEqual(reloaded.get_runtime("b")["last_activated_at"], 12345)
        self.assertEqual(reloaded._state["manual_pin_until"], 9999999999)
        # Ensure no stray temp files were left behind.
        leftovers = [p for p in self.root.iterdir() if p.suffix == ".tmp"]
        self.assertEqual(leftovers, [])

    def test_set_active_account_with_manual_pin_commits_in_single_atomic_replace_and_survives_reload(self):
        real_replace = os.replace
        calls = 0

        def counting_replace(src, dst):
            nonlocal calls
            calls += 1
            return real_replace(src, dst)

        with mock.patch("codex_mcp.account_pool.os.replace", side_effect=counting_replace):
            self.pool.set_active_account("b", self.configured, manual_pin_sec=MANUAL_PIN_SEC)

        self.assertEqual(calls, 1)
        reloaded = AccountPoolStore(self.pool_path)
        self.assertEqual(reloaded.get_active_account(self.configured)["id"], "b")
        self.assertIsNotNone(reloaded.manual_pin_until())

    def test_build_status_best_alt_honors_custom_min_remaining_percent(self):
        now = time.time()
        self.pool.update_runtime("a", {"primary_remaining_percent": 3.0, "secondary_remaining_percent": 50.0})
        self.pool.update_runtime(
            "b",
            {
                "primary_remaining_percent": 12.0,
                "secondary_remaining_percent": 60.0,
                "secondary_resets_at": now + 3600,
            },
        )
        configured_ab = [acc for acc in self.configured if acc["id"] in {"a", "b"}]
        # With default 5% guard, B (12%) is eligible as best_alt.
        status_default = self.pool.build_status(configured_ab, rotation_enabled=True, min_remaining_percent=5.0)
        self.assertEqual(status_default["best_account_id"], "b")

        # With custom 20% guard, B (12%) must be excluded from best_alt.
        status_strict = self.pool.build_status(configured_ab, rotation_enabled=True, min_remaining_percent=20.0)
        self.assertIsNone(status_strict["best_account_id"])

    def test_earliest_reset_timestamp_handles_dual_exhaustion_and_unknown_weekly(self):
        now = time.time()
        # Account A: both 5h and weekly exhausted -> must return max(5h_reset, weekly_reset).
        self.pool.update_runtime(
            "a",
            {
                "paused": True,
                "primary_remaining_percent": 0.0,
                "resets_at": now + 3600,
                "secondary_remaining_percent": 0.0,
                "secondary_resets_at": now + 86400,
                "last_checked_at": now,
            },
        )
        # Account B: weekly exhausted with unknown reset time -> must NOT report premature 5h reset.
        self.pool.update_runtime(
            "b",
            {
                "paused": True,
                "primary_remaining_percent": 0.0,
                "resets_at": now + 1800,
                "secondary_remaining_percent": 0.0,
                "secondary_resets_at": None,
                "last_checked_at": now,
            },
        )
        configured_ab = [acc for acc in self.configured if acc["id"] in {"a", "b"}]

        reset_ts, acc_id = self.pool.earliest_reset_timestamp(configured_ab, now_ts=now)
        self.assertEqual(acc_id, "a")
        self.assertAlmostEqual(reset_ts, now + 86400, delta=1.0)

        # If A also has unknown weekly reset, earliest_reset_timestamp must return (None, None).
        self.pool.update_runtime(
            "a",
            {
                "paused": True,
                "primary_remaining_percent": 0.0,
                "resets_at": now + 3600,
                "secondary_remaining_percent": 0.0,
                "secondary_resets_at": None,
                "last_checked_at": now,
            },
        )
        self.assertEqual(self.pool.earliest_reset_timestamp(configured_ab, now_ts=now), (None, None))

    def test_build_status_preserves_weekly_pause_and_reset_after_5h_window_expires(self):
        # Account B: both 5h (1100) and weekly (2200) exhausted.
        # Account C: 5h (1100) and weekly exhausted with unknown reset time.
        self.pool.update_runtime(
            "b",
            {
                "paused": True,
                "primary_remaining_percent": 0.0,
                "resets_at": 1100,
                "secondary_remaining_percent": 0.0,
                "secondary_resets_at": 2200,
                "last_checked_at": 900,
            },
        )
        self.pool.update_runtime(
            "c",
            {
                "paused": True,
                "primary_remaining_percent": 0.0,
                "resets_at": 1100,
                "secondary_remaining_percent": 0.0,
                "secondary_resets_at": None,
                "last_checked_at": 900,
            },
        )

        # At t=1000 (before 5h expires): earliest reset is 2200 on B; neither B nor C is best_alt.
        st_before = self.pool.build_status(self.configured, rotation_enabled=True, now_ts=1000)
        self.assertEqual(st_before["earliest_resets_at"], 2200)
        self.assertEqual(st_before["earliest_reset_account_id"], "b")
        self.assertIsNone(st_before["best_account_id"])

        # At t=1101 (after 5h expires, before weekly 2200): B must STAY paused with earliest_resets_at=2200,
        # and C (unknown weekly reset) must NOT become best_account_id!
        st_mid = self.pool.build_status(self.configured, rotation_enabled=True, now_ts=1101)
        self.assertEqual(st_mid["earliest_resets_at"], 2200)
        self.assertEqual(st_mid["earliest_reset_account_id"], "b")
        self.assertIsNone(st_mid["best_account_id"])
        b_item = next(item for item in st_mid["accounts"] if item["id"] == "b")
        self.assertTrue(b_item["paused"])
        self.assertTrue(b_item["weekly_exhausted"])
        c_item = next(item for item in st_mid["accounts"] if item["id"] == "c")
        self.assertTrue(c_item["weekly_exhausted"])

        # A passed weekly reset clears the pause but needs a new reading before automatic use.
        st_after = self.pool.build_status(self.configured, rotation_enabled=True, now_ts=2201)
        self.assertIsNone(st_after["best_account_id"])
        self.pool.update_runtime("b", {"secondary_remaining_percent": 100, "secondary_resets_at": 3000})
        self.assertEqual(self.pool.build_status(self.configured, rotation_enabled=True, now_ts=2201)["best_account_id"], "b")
        b_after = next(item for item in st_after["accounts"] if item["id"] == "b")
        self.assertFalse(b_after["paused"])


class ClientManualSwitchAndPinTests(unittest.TestCase):
    def setUp(self):
        self._env_patcher = mock.patch.dict(os.environ, {"CODEX_ALLOW_API_KEY": "0"}, clear=False)
        self._env_patcher.start()
        self.addCleanup(self._env_patcher.stop)
        self.cwd = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(self.cwd)
        self.home_a = self.root / "home_a"
        self.home_b = self.root / "home_b"
        self.home_c = self.root / "home_c"
        for h in (self.home_a, self.home_b, self.home_c):
            h.mkdir(parents=True, exist_ok=True)
        (self.home_a / "auth.json").write_text('{"tokens":{"access_token":"a"}}', encoding="utf-8")
        (self.home_b / "auth.json").write_text('{"tokens":{"access_token":"b"}}', encoding="utf-8")
        # home_c deliberately has NO auth.json

        self.enterContext(mock.patch.dict(os.environ, {
            "CODEX_TELEMETRY_FILE": str(self.root / "telemetry.jsonl"),
            "CODEX_QUOTA_DECISIONS_DB": str(self.root / "decisions.db"),
        }))
        self.client = CodexAppServerClient(sys.executable)
        self.client.agy_quota_provider = lambda: {"status": "healthy"}
        self.client.telemetry = TelemetryStore(self.root / "telemetry.jsonl")
        self.client.account_pool = AccountPoolStore(self.root / "accounts.json")
        self.client._quota_cache_path = self.root / "quota-cache.json"
        self.client._quota_guard_path = self.root / "quota-guard.json"
        self.client._quota_cache = None
        self.client._quota_guard_state = None
        self.addCleanup(self.client.shutdown)

        self.client.set_prefs(
            {
                "codex_enabled": True,
                "codex_accounts": [
                    {"id": "a", "label": "A", "codex_home": str(self.home_a), "enabled": True, "priority": 1},
                    {"id": "b", "label": "B", "codex_home": str(self.home_b), "enabled": True, "priority": 2},
                    {"id": "c", "label": "C", "codex_home": str(self.home_c), "enabled": True, "priority": 3},
                ],
                "account_rotation_enabled": True,
                "account_proactive_earliest_reset": True,
            }
        )
        self.client.switch_account("a")

    def test_proactive_preference_and_one_hour_lead_are_both_required(self):
        reset = int(time.time()) + 86400
        self.client._account = {"type": "chatgpt"}
        self.client._proc = mock.Mock(poll=mock.Mock(return_value=None))
        raw = {"rateLimits": {
            "primary": {"usedPercent": 10}, "secondary": {"usedPercent": 20, "resetsAt": reset},
        }}
        with mock.patch.object(self.client, "ensure_started"), mock.patch.object(self.client, "_request", return_value=raw):
            self.client._fetch_rate_limits_live()
        for enabled, lead, expected in ((False, 7200, "a"), (True, 3599, "a"), (True, 3600, "b")):
            self.client.set_prefs({"account_proactive_earliest_reset": enabled})
            self.client.account_pool.update_runtime("b", {
                "primary_remaining_percent": 80, "secondary_remaining_percent": 60,
                "secondary_resets_at": reset - lead,
            })
            auto = self.client.get_accounts_status()["auto_switch"]
            self.assertTrue(auto["enabled"])
            self.assertIs(auto["proactive_earliest_reset"], enabled)
            self.client._maybe_proactive_rotate_earliest_reset()
            self.assertEqual(self.client.get_accounts_status()["active_account_id"], expected)

    def _assumed_standby(self):
        now = int(time.time())
        self.client.account_pool.update_runtime("b", {
            "primary_remaining_percent": 80, "secondary_remaining_percent": 0,
            "secondary_resets_at": now - 30, "last_checked_at": now - 60,
        })
        return {
            "available": True, "ordinary_usage_allowed": True,
            "primary": {"remaining_percent": 75, "resets_at": now + 600},
            "secondary": {"remaining_percent": 55, "resets_at": now + 86400},
        }

    def test_usage_limit_calibrates_unlocked_before_withdrawing_jobs(self):
        quota = self._assumed_standby()
        lock_states = []

        def probe(**kwargs):
            lock_states.append(self.client._lifecycle_lock._is_owned())
            return quota

        with mock.patch("codex_mcp.warmup.probe_account_rate_limits_oneshot", side_effect=probe) as oneshot, \
             mock.patch.object(self.client, "_fetch_rate_limits_live", return_value={}), \
             mock.patch.object(self.client, "withdraw_queued_jobs") as withdraw:
            self.assertIsNone(self.client.get_accounts_status()["best_account_id"])
            oneshot.assert_not_called()
            error = self.client._handle_usage_limit_error("usage limit exceeded")
            withdraw.assert_not_called()
        self.assertEqual(lock_states, [False])
        oneshot.assert_called_once_with(codex_exe=self.client.codex_exe, codex_home=str(self.home_b), timeout_sec=8.0)
        self.assertEqual(error.quota_disposition["rotation_state"], "rotated")
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "b")
        saved = self.client.account_pool.get_runtime("b")
        self.assertEqual((saved["primary_remaining_percent"], saved["secondary_remaining_percent"]), (75, 55))
        self.assertEqual(saved["resets_at"], quota["primary"]["resets_at"])
        self.assertEqual(saved["secondary_resets_at"], quota["secondary"]["resets_at"])
        self.assertFalse(saved["paused"])

    def test_admission_calibrates_only_for_global_failover_not_pinned_or_polling(self):
        quota = self._assumed_standby()
        pinned = self.client.set_prefs({"codex_account_id": "a"}, session_key="chat:pinned")
        self.client._quota_cache = (time.monotonic(), {
            "available": True, "account_id": "a", "primary": {"remaining_percent": 0},
        })
        with mock.patch("codex_mcp.warmup.probe_account_rate_limits_oneshot", return_value=quota) as probe:
            self.assertTrue(self.client.evaluate_quota_guard(_defer_withdrawal=True)["paused"])
            with self.assertRaises(RuntimeError):
                self.client._ensure_codex_enabled(pinned, "chat:pinned")
            probe.assert_not_called()
            self.client._ensure_codex_enabled(self.client.get_prefs())
            probe.assert_called_once()
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "b")

    def test_inflight_calibration_is_deduplicated_and_discarded_after_disable(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor

        quota = self._assumed_standby()
        started, finish = threading.Event(), threading.Event()

        def probe(**kwargs):
            started.set()
            finish.wait(5)
            return quota

        with mock.patch.object(self.client, "_fetch_rate_limits_live", return_value={}), \
             mock.patch("codex_mcp.warmup.probe_account_rate_limits_oneshot", side_effect=probe) as oneshot, \
             ThreadPoolExecutor(max_workers=1) as worker:
            pending = worker.submit(self.client._handle_usage_limit_error, "usage limit exceeded")
            try:
                self.assertTrue(started.wait(5))
                self.client._handle_usage_limit_error("usage limit exceeded")
                self.client.set_account_enabled("b", False)
            finally:
                finish.set()
            pending.result(timeout=5)
            oneshot.assert_called_once()
        self.assertEqual(self.client.account_pool.get_runtime("b")["secondary_remaining_percent"], 0)
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "a")

    def test_failed_calibration_is_throttled_and_ordinary_block_is_not_eligible(self):
        blocked = {**self._assumed_standby(), "ordinary_usage_allowed": False}
        with mock.patch.object(self.client, "_fetch_rate_limits_live", return_value={}), \
             mock.patch("codex_mcp.warmup.probe_account_rate_limits_oneshot", side_effect=[None, blocked]) as probe:
            for _ in range(2):
                self.client._handle_usage_limit_error("usage limit exceeded")
            probe.assert_called_once()
            with mock.patch("codex_mcp.client.time.monotonic", return_value=time.monotonic() + 61):
                self.client._handle_usage_limit_error("usage limit exceeded")
            self.assertEqual(probe.call_count, 2)
        saved = self.client.account_pool.get_runtime("b")
        self.assertTrue(saved["paused"])
        self.assertFalse(saved["ordinary_usage_allowed"])
        self.assertEqual(saved["reason"], "ordinary_usage_blocked")
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "a")

    def test_refresh_all_reports_partial_failure_and_returns_one_session_status(self):
        tool = "codex-app-accounts-status"
        for refresh_all_val in (True, False):
            with self.subTest(refresh_all=refresh_all_val):
                with self.assertRaisesRegex(ValueError, "refresh_all.*refresh_account_id"):
                    run_server._call_tool(
                        self.client, tool, {"refresh_all": refresh_all_val, "refresh_account_id": "b"},
                    )
        accounts = self.client.get_prefs()["codex_accounts"]
        accounts.append({"id": "d", "label": "Disabled", "codex_home": str(self.home_b), "enabled": False})
        self.client.set_prefs({"codex_accounts": accounts})
        with mock.patch.object(self.client, "get_rate_limits", return_value={"available": True}) as live, \
             mock.patch("codex_mcp.warmup.probe_account_rate_limits_oneshot", side_effect=TimeoutError) as probe, \
             mock.patch.object(self.client, "get_accounts_status", wraps=self.client.get_accounts_status) as status:
            result = run_server._call_tool(self.client, tool, {"refresh_all": True, "session_key": "chat:all"})
        live.assert_called_once_with(force=True, _defer_withdrawal=True, auto_switch=False)
        probe.assert_called_once_with(codex_exe=self.client.codex_exe, codex_home=str(self.home_b))
        status.assert_called_once_with(session_key="chat:all")
        self.assertEqual(result["refreshed_count"], 1)
        self.assertEqual(result["failed_accounts"], ["b"])
        self.assertTrue(result["quota_refreshed"])
        self.assertEqual(result["active_account_id"], "a")

    def test_refresh_account_quota_preserves_queued_jobs_waiting_for_rotation(self):
        now = int(time.time())
        self.client.set_prefs({"codex_enabled": True, "account_rotation_enabled": True})
        self.client.account_pool.update_runtime("b", {
            "primary_remaining_percent": 90, "secondary_remaining_percent": 80,
            "resets_at": now + 3600, "secondary_resets_at": now + 3 * 86400, "last_checked_at": now,
        })
        rt_a = self.client._runtime_for("a")
        with rt_a.state_lock:
            rt_a.in_flight_turns = 1
        job = self.client.job_manager.create_job("codex_run_task", metadata={"session_key": "s1"})
        job["account_id"] = "a"
        job["claimed"] = False
        raw_low_a = {
            "rateLimits": {
                "primary": {"usedPercent": 98, "resetsAt": now + 1800},
                "secondary": {"usedPercent": 10, "resetsAt": now + 5 * 86400},
            }
        }
        with mock.patch.object(self.client, "_ensure_runtime_started"), \
             mock.patch.object(self.client, "_call_request", return_value=raw_low_a):
            res = self.client.refresh_account_quota("a")
        self.assertTrue(res["quota_refreshed"])
        self.assertEqual(res["active_account_id"], "a")
        self.assertEqual(job["status"], "running")
        self.assertFalse(job.get("handback_to_antigravity"))

    def test_concurrent_calibration_dedup_waits_without_withdrawing_queued_jobs(self):
        now = int(time.time())
        self.client.set_prefs({"codex_enabled": True, "account_rotation_enabled": True})
        self.client.account_pool.update_runtime("b", {
            "primary_remaining_percent": 80, "secondary_remaining_percent": 0,
            "resets_at": now + 3600, "secondary_resets_at": now - 60,
            "last_checked_at": now - 3600, "secondary_last_checked_at": now - 3600,
        })
        job = self.client.job_manager.create_job("codex_run_task", metadata={"session_key": "s-wait"})
        job["account_id"] = "a"
        job["claimed"] = False

        probe_started = threading.Event()
        release_probe = threading.Event()
        probe_calls = 0

        def fake_probe(**_kw):
            nonlocal probe_calls
            probe_calls += 1
            probe_started.set()
            release_probe.wait(timeout=3.0)
            return {
                "available": True, "mode": "chatgpt_official", "plan_type": "plus",
                "primary": {"used_percent": 5, "remaining_percent": 95, "resets_at": now + 5 * 3600},
                "secondary": {"used_percent": 10, "remaining_percent": 90, "resets_at": now + 6 * 86400},
                "fetched_at": now,
            }

        results: list[object] = []

        def trigger_limit():
            try:
                err = self.client._handle_usage_limit_error(
                    "You've hit your usage limit",
                    stage="execute", session_key="s-wait", admitted=True,
                )
                results.append(err)
            except BaseException as exc:  # pragma: no cover
                results.append(exc)

        with mock.patch.object(self.client, "_fetch_rate_limits_live", return_value={}), \
             mock.patch("codex_mcp.warmup.probe_account_rate_limits_oneshot", side_effect=fake_probe):
            t1 = threading.Thread(target=trigger_limit)
            t1.start()
            self.assertTrue(probe_started.wait(timeout=2.0))
            t2 = threading.Thread(target=trigger_limit)
            t2.start()
            t2.join(timeout=2.0)
            # Also verify a concurrent default get_rate_limits(force=True) does NOT withdraw queued jobs.
            raw_low_a = {
                "rateLimits": {
                    "primary": {"usedPercent": 98, "resetsAt": now + 1800},
                    "secondary": {"usedPercent": 10, "resetsAt": now + 5 * 86400},
                }
            }
            with mock.patch.object(self.client, "_ensure_runtime_started"), \
                 mock.patch.object(self.client, "_call_request", return_value=raw_low_a):
                self.client.get_rate_limits(force=True)
            # Neither concurrent caller nor get_rate_limits may withdraw queued jobs while calibrating.
            self.assertEqual(job["status"], "running")
            self.assertFalse(job.get("handback_to_antigravity"))
            release_probe.set()
            t1.join(timeout=5.0)
        self.assertEqual(probe_calls, 1)
        self.assertEqual(job["status"], "running")
        self.assertFalse(job.get("handback_to_antigravity"))
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "b")

    def test_standby_probe_rejects_profile_swap_and_stale_overwrite(self):
        now = int(time.time())
        home_b2 = self.root / "home_b2"
        home_b2.mkdir(parents=True, exist_ok=True)
        (home_b2 / "auth.json").write_text('{"tokens":{"access_token":"b2"}}', encoding="utf-8")

        # Case 1: Profile CODEX_HOME swapped during probe -> stale result must be discarded.
        def probe_while_swapping(**_kw):
            accs = self.client.get_prefs()["codex_accounts"]
            for acc in accs:
                if acc["id"] == "b":
                    acc["codex_home"] = str(home_b2)
            self.client.set_prefs({"codex_accounts": accs})
            return {
                "available": True, "mode": "chatgpt_official", "plan_type": "plus",
                "primary": {"used_percent": 1, "remaining_percent": 99, "resets_at": now + 3600},
                "secondary": {"used_percent": 1, "remaining_percent": 99, "resets_at": now + 5 * 86400},
                "fetched_at": now,
            }

        with mock.patch("codex_mcp.warmup.probe_account_rate_limits_oneshot", side_effect=probe_while_swapping):
            self.client.refresh_account_quota("b")
        rt_b = self.client.account_pool.get_runtime("b") or {}
        self.assertIsNone(rt_b.get("primary_remaining_percent"))

        # Case 2: Newer exhausted observation written during probe -> older probe must NOT overwrite it.
        def probe_while_newer_exhausted(**_kw):
            self.client.account_pool.record_account_quota(
                "b",
                primary_remaining=0, primary_used=100,
                secondary_remaining=0, secondary_used=100,
                resets_at=now + 3600, secondary_resets_at=now + 5 * 86400,
                plan_type="plus", paused=True, reason="weekly_quota_exhausted",
            )
            return {
                "available": True, "mode": "chatgpt_official", "plan_type": "plus",
                "primary": {"used_percent": 0, "remaining_percent": 100, "resets_at": now + 3600},
                "secondary": {"used_percent": 0, "remaining_percent": 100, "resets_at": now + 5 * 86400},
                "fetched_at": now,
            }

        with mock.patch("codex_mcp.warmup.probe_account_rate_limits_oneshot", side_effect=probe_while_newer_exhausted):
            self.client.refresh_account_quota("b")
        rt_b2 = self.client.account_pool.get_runtime("b") or {}
        self.assertEqual(rt_b2.get("secondary_remaining_percent"), 0)
        self.assertTrue(rt_b2.get("paused"))

    def test_wrapup_reserve_applied_once_in_status_rotation_guard_and_disabled_sync(self):
        self.client.set_prefs({
            "quota_guard_5h_min_remaining_percent": 5, "handback_wrapup_owner": "codex",
            "codex_wrapup_reserve_percent": 3,
        })
        self.client.account_pool.update_runtime("b", {"primary_remaining_percent": 8, "secondary_remaining_percent": 80})
        auto = self.client.get_accounts_status()["auto_switch"]
        self.assertEqual(auto["low_quota_threshold_percent"], 5)
        self.assertEqual(auto["effective_low_quota_threshold_percent"], 8)
        self.assertIsNone(auto["next_candidate"])
        with self.assertRaisesRegex(RuntimeError, "No other healthy"):
            self.client.switch_to_best_account()
        self.client.account_pool.update_runtime("b", {"primary_remaining_percent": 9})
        guard = self.client.evaluate_quota_guard(quota={"available": True, "primary": {"remaining_percent": 7}})
        self.assertEqual(guard["threshold_percent"], 8)
        self.assertEqual(guard["next_available_account"], "b")
        self.client.set_prefs({"codex_enabled": False})
        raw = {"rateLimits": {"primary": {"usedPercent": 93}}}
        with mock.patch.object(self.client, "ensure_started"), mock.patch.object(self.client, "_request", return_value=raw):
            self.client._fetch_rate_limits_live()
        self.assertTrue(self.client.account_pool.get_runtime("a")["paused"])

    def test_official_fractional_quota_survives_parsing_persistence_and_switching(self):
        now = int(time.time())
        raw = {"rateLimits": {
            "primary": {"usedPercent": 30.87654, "resetsAt": now + 3600},
            "secondary": {"usedPercent": 95.1, "resetsAt": now + 86400},
        }}
        self.client._account = {"type": "chatgpt"}
        with mock.patch.object(self.client, "ensure_started"), mock.patch.object(
            self.client, "_request", return_value=raw,
        ):
            quota = self.client.get_rate_limits(force=True)
        self.assertEqual(quota["secondary"]["remaining_percent"], 4.9)
        self.assertFalse(quota["reset_eligible_hint"])
        self.client.switch_account("b")
        saved = AccountPoolStore(self.root / "accounts.json").get_runtime("a")
        self.assertEqual(saved["primary_used_percent"], 30.87654)
        self.assertEqual(saved["primary_remaining_percent"], 69.12346)
        self.assertEqual(saved["secondary_used_percent"], 95.1)
        self.assertEqual(saved["secondary_remaining_percent"], 4.9)
        auto = self.client.get_accounts_status()["auto_switch"]
        self.assertIsNone(auto["next_candidate"])
        self.assertEqual(auto["fallback_candidate"]["account_id"], "a")
        self.assertEqual(auto["fallback_candidate"]["weekly_remaining_percent"], 4.9)

    def test_official_weekly_precision_near_five_and_zero_stays_in_tail(self):
        now = int(time.time())
        for used, expected in ((95.00001, 4.99999), (99.99999, 0.00001)):
            with self.subTest(used=used):
                self.client.switch_account("a")
                raw = {"rateLimits": {
                    "primary": {"usedPercent": 20, "resetsAt": now + 3600},
                    "secondary": {"usedPercent": used, "resetsAt": now + 86400},
                }}
                with mock.patch.object(self.client, "ensure_started"), mock.patch.object(
                    self.client, "_request", return_value=raw,
                ):
                    quota = self.client._fetch_rate_limits_live()
                self.assertEqual(quota["secondary"]["used_percent"], used)
                self.assertEqual(quota["secondary"]["remaining_percent"], expected)
                self.assertFalse(quota["reset_eligible_hint"])
                self.client.switch_account("b")
                auto = self.client.get_accounts_status()["auto_switch"]
                self.assertIsNone(auto["next_candidate"])
                self.assertIsNone(auto["upcoming_reset"])
                self.assertEqual(auto["fallback_candidate"]["weekly_remaining_percent"], expected)

    def test_official_quota_clamps_and_keeps_whole_values_as_integers(self):
        with mock.patch.object(self.client, "ensure_started"), mock.patch.object(
            self.client, "_request", return_value={"rateLimits": {
                "primary": {"usedPercent": -1.5}, "secondary": {"usedPercent": 100.5},
            }},
        ):
            quota = self.client._fetch_rate_limits_live()
        self.assertTrue(quota["reset_eligible_hint"])
        for name, used in (("primary", 0), ("secondary", 100)):
            self.assertIs(type(quota[name]["used_percent"]), int)
            self.assertIs(type(quota[name]["remaining_percent"]), int)
            self.assertEqual(quota[name]["used_percent"], used)
            self.assertEqual(quota[name]["remaining_percent"], 100 - used)

    def test_guard_reserves_tail_for_exhaustion_and_real_blocks_including_drain(self):
        self.client.account_pool.update_runtime("b", {"primary_remaining_percent": 90, "secondary_remaining_percent": 4.9})
        now = int(time.time())
        for primary, weekly, allowed, emergency in [
            (5, 53, True, False), (0, 53, True, True), (69, 0, True, True), (4, 53, False, True),
        ]:
            quota = {
                "available": True, "ordinary_usage_allowed": allowed,
                "primary": {"remaining_percent": primary, "resets_at": now + 300},
                "secondary": {"remaining_percent": weekly, "resets_at": now + 600},
            }
            guard = self.client.evaluate_quota_guard(quota=quota)
            self.assertIs(guard["can_rotate"], emergency)
            self.assertIs(guard["disposition"]["solo_antigravity_mode"], not emergency)
            self.assertIs(self.client.evaluate_quota_guard(quota={})["can_rotate"], emergency)
        old = self.client._global_runtime()
        old.in_flight_turns = 1
        with mock.patch.object(self.client, "_fetch_rate_limits_live", return_value={}):
            self.client._handle_usage_limit_error("usage limit exceeded")
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "b")
        self.assertEqual(old.in_flight_turns, 1)
        self.client._release_turn(runtime=old)

    def test_manual_switch_via_app_tool_rejects_disabled_and_missing_auth_even_with_force(self):
        # Missing auth.json must fail even with force=True in ChatGPT mode (explicitly isolate CODEX_ALLOW_API_KEY).
        with mock.patch.dict(os.environ, {"CODEX_ALLOW_API_KEY": "0"}, clear=False):
            with self.assertRaises(RuntimeError):
                run_server._call_tool(
                    self.client,
                    "codex-app-accounts-switch",
                    {"account_id": "c", "force": True},
                )
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "a")

        # Disabled account must raise ValueError even if auth.json exists.
        self.client.update_account_config("b", enabled=False)
        with self.assertRaises(ValueError):
            run_server._call_tool(
                self.client,
                "codex-app-accounts-switch",
                {"account_id": "b", "force": True},
            )
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "a")

        # API-key mode still permits switching to an account without auth.json.
        self.client.update_account_config("b", enabled=True)
        with mock.patch.dict(os.environ, {"CODEX_ALLOW_API_KEY": "1"}):
            res = run_server._call_tool(self.client, "codex-app-accounts-switch", {"account_id": "c"})
        self.assertEqual(res["active_account"]["id"], "c")

    def test_switch_account_reads_fresh_prefs_under_lifecycle_lock_blocking_concurrent_disable(self):
        import threading

        # Hold _lifecycle_lock while starting switch_account("b") in a worker thread, then disable "b"
        # before releasing _lifecycle_lock. switch_account must observe the disabled state under the lock.
        started = threading.Event()
        errors: list[Exception] = []

        def run_switch():
            started.set()
            try:
                self.client.switch_account("b", require_auth=True, manual_pin=True)
            except Exception as exc:
                errors.append(exc)

        with self.client._lifecycle_lock:
            worker = threading.Thread(target=run_switch)
            worker.start()
            self.assertTrue(started.wait(2))
            # Give worker a moment to block on _lifecycle_lock, then disable "b" while we hold the lock.
            time.sleep(0.05)
            self.client.set_prefs(
                {
                    "codex_accounts": [
                        {"id": "a", "label": "A", "codex_home": str(self.home_a), "enabled": True, "priority": 1},
                        {"id": "b", "label": "B", "codex_home": str(self.home_b), "enabled": False, "priority": 2},
                        {"id": "c", "label": "C", "codex_home": str(self.home_c), "enabled": True, "priority": 3},
                    ]
                }
            )
        worker.join(timeout=3)
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], ValueError)
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "a")

    def test_only_bare_id_can_remove_an_account(self):
        client = mock.Mock()
        tool = "codex-app-accounts-remove"
        for bad in ({"unexpected": False}, {"enabled": None}, {"enabled": 0}, {"enabled": "true"},
                    {"priority": None}, {"priority": True}, {"priority": 0}, {"priority": 100},
                    {"priority": 1.0}, {"enabled": False, "priority": None}, {"account_id": ""}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                run_server._call_tool(client, tool, {"account_id": "a", **bad})
        client.remove_account.assert_not_called()
        client.update_account_config.assert_not_called()
        for priority in (1, 99):
            run_server._call_tool(client, tool, {"account_id": "a", "priority": priority, "enabled": False})
            client.update_account_config.assert_called_with("a", enabled=False, priority=priority)
        client.remove_account.assert_not_called()
        run_server._call_tool(client, tool, {"account_id": "a"})
        client.remove_account.assert_called_once_with("a")

    def test_last_enabled_account_is_protected_on_every_write(self):
        self.client.set_account_enabled("a", False)
        self.client.set_account_enabled("c", False)
        pool = self.client.account_pool
        accounts = self.client.get_prefs()["codex_accounts"]
        self.assertEqual(pool.get_active_account(accounts)["id"], "b")
        disabled = [{**acc, "enabled": False} for acc in accounts]
        with self.assertRaisesRegex(ValueError, "enabled"):
            self.client.set_account_enabled("b", False)
        with self.assertRaisesRegex(ValueError, "enabled"):
            self.client.remove_account("b")
        with self.assertRaisesRegex(ValueError, "enabled"):
            self.client.set_prefs({"codex_accounts": disabled})
        with self.assertRaisesRegex(ValueError, "enabled"):
            pool.get_active_account(disabled)
        with self.assertRaisesRegex(ValueError, "disabled"):
            pool.set_active_account("a", accounts)
        self.assertEqual(self.client.get_prefs()["codex_accounts"], accounts)

    def test_remove_active_account_falls_back_to_first_enabled_not_disabled_remaining_zero(self):
        # Order: a (active), b (disabled), c (enabled) -> removing a must activate c, NOT disabled b!
        self.client.update_account_config("b", enabled=False)
        res = self.client.remove_account("a")
        self.assertEqual(res["pool"]["active_account_id"], "c")
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "c")

    def test_evaluate_quota_guard_pauses_when_weekly_zero_with_unknown_reset_time(self):
        quota = {
            "available": True,
            "fetched_at": int(time.time()),
            "ordinary_usage_allowed": True,
            "primary": {"used_percent": 5.0, "remaining_percent": 95.0, "resets_at": int(time.time()) + 3600},
            "secondary": {"used_percent": 100.0, "remaining_percent": 0.0, "resets_at": None},
        }
        guard = self.client.evaluate_quota_guard(quota=quota)
        self.assertTrue(guard["paused"])
        self.assertEqual(guard["reason"], "weekly_quota_exhausted")
        self.assertIsNone(guard["resets_at"])
        self.assertIsNone(guard["seconds_until_reset"])

    def test_weekly_pause_without_reset_survives_restart_unavailable_and_incomplete_quota(self):
        now = int(time.time())
        quota = {
            "available": True, "fetched_at": now,
            "primary": {"remaining_percent": 90, "resets_at": now + 3600},
            "secondary": {"remaining_percent": 0, "resets_at": None},
        }
        self.client.evaluate_quota_guard(quota=quota)
        self.client._quota_guard_state = None
        self.client._load_quota_guard_disk_state()
        incomplete = {**quota, "fetched_at": now + 1, "secondary": {}}
        for snapshot in ({}, {"available": False}, incomplete, {**incomplete, "primary": {"remaining_percent": 3}}):
            paused = self.client.evaluate_quota_guard(quota=snapshot)
            self.assertTrue(paused["paused"])
            self.assertEqual(paused["reason"], "weekly_quota_exhausted")
            self.assertIsNone(paused["resets_at"])
            self.assertIsNone(paused["seconds_until_reset"])
        job = self.client.job_manager.create_job("codex_start_task")
        self.client._job_context.job = job
        try:
            with self.assertRaisesRegex(RuntimeError, "CODEX_QUOTA_PAUSED"):
                self.client._admit_job(self.client.get_prefs())
            self.assertFalse(job["claimed"])
        finally:
            self.client._job_context.__dict__.clear()
        recovered = self.client.evaluate_quota_guard(quota={**incomplete, "secondary": {"remaining_percent": 1}})
        self.assertTrue(recovered["auto_resumed"])
        self.assertFalse(recovered["paused"])

    def test_manual_switch_sets_pin_blocking_proactive_switch_but_allowing_quota_failover(self):
        now = time.time()
        candidate_reset = int(now) + 3600
        self.client.account_pool.update_runtime(
            "a",
            {
                "primary_remaining_percent": 80.0,
                "secondary_remaining_percent": 70.0,
                "secondary_resets_at": candidate_reset,
                "last_checked_at": now,
            },
        )
        self.client.account_pool.update_runtime(
            "b",
            {
                "primary_remaining_percent": 75.0,
                "secondary_remaining_percent": 70.0,
                "secondary_resets_at": candidate_reset + 16 * 3600,
                "last_checked_at": now,
            },
        )

        # User manually switches to B via app tool -> sets 180s manual_pin_until.
        switched = run_server._call_tool(self.client, "codex-app-accounts-switch", {"account_id": "b"})
        self.assertEqual(switched["active_account"]["id"], "b")
        pin_until = switched["pool"].get("manual_pin_until")
        self.assertIsNotNone(pin_until)
        self.assertGreater(pin_until, now + MANUAL_PIN_SEC - 10)

        # Proactive earliest-reset switch back to A must be blocked during manual pin window.
        self.client._account = {"type": "chatgpt"}
        self.client._proc = mock.Mock(poll=mock.Mock(return_value=None))
        raw_b = {
            "rateLimits": {
                "primary": {"usedPercent": 25, "resetsAt": candidate_reset + 16 * 3600},
                "secondary": {"usedPercent": 30, "resetsAt": candidate_reset + 16 * 3600},
            }
        }
        with mock.patch.object(self.client, "ensure_started"), mock.patch.object(
            self.client, "_request", return_value=raw_b
        ):
            self.client.get_rate_limits(force=True)
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "b")

        # However, hard quota_blocked failover must STILL be allowed immediately (and clears pin).
        low_quota = {
            "available": True,
            "fetched_at": int(time.time()),
            "primary": {"used_percent": 98.0, "remaining_percent": 2.0, "resets_at": int(now) + 3600},
            "secondary": {"used_percent": 30.0, "remaining_percent": 70.0, "resets_at": candidate_reset + 16 * 3600},
        }
        self.client._quota_cache = (time.monotonic(), low_quota)
        with mock.patch.object(self.client, "_execute_turn", return_value={"text": "ran on A"}):
            result = self.client.run_with_handoff(
                "codex_ask",
                lambda: self.client.ask(cwd=self.cwd, prompt="Check"),
                handoff_sec=2,
            )
        self.assertEqual(result["text"], "ran on A")
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "a")
        self.assertIsNone(self.client.account_pool.manual_pin_until())

    def test_zero_5h_buffer_drains_quota_to_zero_without_proactive_preemption_or_reserve(self):
        from codex_mcp.prefs import effective_codex_guard_threshold

        now = time.time()
        earlier_reset = int(now) + 3600
        later_reset = int(now) + 24 * 3600
        self.client.account_pool.update_runtime(
            "a",
            {
                "primary_remaining_percent": 60.0,
                "secondary_remaining_percent": 70.0,
                "secondary_resets_at": later_reset,
                "last_checked_at": now,
            },
        )
        self.client.account_pool.update_runtime(
            "b",
            {
                "primary_remaining_percent": 90.0,
                "secondary_remaining_percent": 80.0,
                "secondary_resets_at": earlier_reset,
                "last_checked_at": now,
            },
        )
        # Even if legacy handback_wrapup_owner == "codex", buffer == 0 must yield effective 0%.
        self.client.set_prefs({
            "quota_guard_5h_min_remaining_percent": 0,
            "handback_wrapup_owner": "codex",
            "codex_wrapup_reserve_percent": 4,
        })
        self.assertEqual(effective_codex_guard_threshold(self.client.get_prefs()), (0.0, 0.0, 0.0))

        # Status must report proactive_earliest_reset=False when buffer is 0.
        status = self.client.get_accounts_status()
        self.assertFalse(status["auto_switch"]["proactive_earliest_reset"])

        # Proactive earliest-reset rotation must NOT switch away while account A still has quota!
        self.client._account = {"type": "chatgpt"}
        self.client._proc = mock.Mock(poll=mock.Mock(return_value=None))
        raw_a_healthy = {
            "rateLimits": {
                "primary": {"usedPercent": 40, "resetsAt": int(now) + 1800},
                "secondary": {"usedPercent": 30, "resetsAt": later_reset},
            }
        }
        with mock.patch.object(self.client, "ensure_started"), mock.patch.object(
            self.client, "_request", return_value=raw_a_healthy
        ):
            self.client.get_rate_limits(force=True)
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "a")

        # At 1% remaining: stays on A (not paused, not switched).
        raw_a_one = {
            "rateLimits": {
                "primary": {"usedPercent": 99, "resetsAt": int(now) + 1800},
                "secondary": {"usedPercent": 30, "resetsAt": later_reset},
            }
        }
        with mock.patch.object(self.client, "ensure_started"), mock.patch.object(
            self.client, "_request", return_value=raw_a_one
        ):
            res_one = self.client.get_rate_limits(force=True)
        self.assertFalse(res_one["quota_guard"]["paused"])
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "a")

        # Lowering buffer from 5% -> 0% while previously paused at 3% immediately clears stale 5h_quota_low pause.
        self.client.set_prefs({"quota_guard_5h_min_remaining_percent": 5, "handback_wrapup_owner": "antigravity"})
        three_pct_quota = {
            "available": True,
            "account_id": "a",
            "fetched_at": int(now),
            "ordinary_usage_allowed": True,
            "primary": {"used_percent": 97, "remaining_percent": 3, "resets_at": int(now) + 1800},
            "secondary": {"used_percent": 30, "remaining_percent": 70, "resets_at": later_reset},
        }
        self.client._quota_cache = (time.monotonic(), three_pct_quota)
        paused_at_5 = self.client.evaluate_quota_guard(quota=three_pct_quota)
        self.assertTrue(paused_at_5["paused"])
        self.client.set_prefs({"quota_guard_5h_min_remaining_percent": 0})
        unlocked_at_0 = self.client.evaluate_quota_guard(quota=three_pct_quota)
        self.assertFalse(unlocked_at_0["paused"])

        # At 0% remaining: now exhausted -> pauses & hot-swaps to B!
        raw_a_zero = {
            "rateLimits": {
                "primary": {"usedPercent": 100, "resetsAt": int(now) + 1800},
                "secondary": {"usedPercent": 30, "resetsAt": later_reset},
            }
        }
        with mock.patch.object(self.client, "ensure_started"), mock.patch.object(
            self.client, "_request", return_value=raw_a_zero
        ):
            res_zero = self.client.get_rate_limits(force=True)
        self.assertTrue(res_zero["quota_guard"]["paused"])
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "b")

    def test_codex_auto_switch_enabled_queue_exclusion_manual_entry_and_exhaustion_exit(self):
        import run_server

        now = time.time()
        # Ensure existing account C has valid auth.json so we have: A (active, queued), B (excluded), C (queued).
        cur_accounts = list(self.client.get_prefs()["codex_accounts"])
        acc_c = next(a for a in cur_accounts if a["id"] == "c")
        home_c = Path(acc_c["codex_home"])
        home_c.mkdir(parents=True, exist_ok=True)
        (home_c / "auth.json").write_text('{"tokens":{}}', encoding="utf-8")
        self.client.set_prefs({"quota_guard_5h_min_remaining_percent": 5})

        # Toggle B out of the smart-switch queue via MCP app tool.
        upd = run_server._call_tool(
            self.client,
            "codex-app-accounts-remove",
            {"account_id": "b", "auto_switch_enabled": False},
        )
        self.assertTrue(upd["ok"])
        by_id = {x["id"]: x for x in upd["pool"]["accounts"]}
        self.assertTrue(by_id["a"]["auto_switch_enabled"])
        self.assertFalse(by_id["b"]["auto_switch_enabled"])
        self.assertTrue(by_id["c"]["auto_switch_enabled"])
        self.assertEqual(upd["pool"]["auto_switch_accounts"], 2)

        # B resets much earlier and has higher quota than C, yet pickers MUST skip B and select C.
        self.client.account_pool.update_runtime(
            "a",
            {"primary_remaining_percent": 60.0, "secondary_remaining_percent": 70.0, "secondary_resets_at": int(now) + 96 * 3600, "last_checked_at": now},
        )
        self.client.account_pool.update_runtime(
            "b",
            {"primary_remaining_percent": 100.0, "secondary_remaining_percent": 100.0, "secondary_resets_at": int(now) + 12 * 3600, "last_checked_at": now},
        )
        self.client.account_pool.update_runtime(
            "c",
            {"primary_remaining_percent": 80.0, "secondary_remaining_percent": 80.0, "secondary_resets_at": int(now) + 48 * 3600, "last_checked_at": now},
        )
        st = self.client.get_accounts_status()
        self.assertEqual(st["best_account_id"], "c")
        self.assertEqual(st["auto_switch"]["next_candidate"]["account_id"], "c")

        # Paused excluded standby B must NOT drive earliest_reset_timestamp.
        self.client.account_pool.update_runtime(
            "b", {"primary_remaining_percent": 0.0, "resets_at": int(now) + 600, "secondary_remaining_percent": 50.0, "paused": True, "last_checked_at": now},
        )
        self.client.account_pool.update_runtime(
            "c", {"primary_remaining_percent": 0.0, "resets_at": int(now) + 1800, "secondary_remaining_percent": 50.0, "paused": True, "last_checked_at": now},
        )
        ts, aid = self.client.account_pool.earliest_reset_timestamp(self.client.get_prefs()["codex_accounts"], now_ts=now)
        self.assertEqual((ts, aid), (int(now) + 1800, "c"))

        # Restore C healthy & B healthy.
        self.client.account_pool.update_runtime(
            "b", {"primary_remaining_percent": 100.0, "resets_at": None, "secondary_remaining_percent": 100.0, "secondary_resets_at": int(now) + 72 * 3600, "paused": False, "last_checked_at": now},
        )
        self.client.account_pool.update_runtime(
            "c", {"primary_remaining_percent": 80.0, "resets_at": None, "secondary_remaining_percent": 80.0, "secondary_resets_at": int(now) + 24 * 3600, "paused": False, "last_checked_at": now},
        )

        # Manual switch & per-session pin into excluded B MUST succeed.
        self.client.set_prefs({"codex_account_id": "b"}, session_key="chat:manual-pin")
        self.assertEqual(self.client.get_account_binding("chat:manual-pin")["status"], "ready")
        switched = self.client.switch_account("b", require_auth=True, manual_pin=True)
        self.assertEqual(switched["active_account"]["id"], "b")

        # Even after manual_pin_until expires, proactive earliest-reset must NOT preempt active excluded B.
        with self.client.account_pool._lock:
            self.client.account_pool._state["manual_pin_until"] = 0
            self.client.account_pool._state["last_auto_rotated_at"] = 0
        self.client._account = {"type": "chatgpt"}
        self.client._proc = mock.Mock(poll=mock.Mock(return_value=None))
        raw_b_healthy = {
            "rateLimits": {
                "primary": {"usedPercent": 20, "resetsAt": int(now) + 3600},
                "secondary": {"usedPercent": 10, "resetsAt": int(now) + 72 * 3600},
            }
        }
        with mock.patch.object(self.client, "ensure_started"), mock.patch.object(
            self.client, "_request", return_value=raw_b_healthy
        ):
            self.client.get_rate_limits(force=True)
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "b")

        # When active excluded B exhausts quota, auto-rotation MUST exit to queued C.
        raw_b_zero = {
            "rateLimits": {
                "primary": {"usedPercent": 100, "resetsAt": int(now) + 3600},
                "secondary": {"usedPercent": 10, "resetsAt": int(now) + 72 * 3600},
            }
        }
        with mock.patch.object(self.client, "ensure_started"), mock.patch.object(
            self.client, "_request", return_value=raw_b_zero
        ):
            res_zero = self.client.get_rate_limits(force=True)
        self.assertTrue(res_zero["quota_guard"]["paused"])
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "c")

    def test_agy_aligned_surplus_priority_unsynced_group_and_non_switching_refresh(self):
        now = int(time.time())
        home_d = self.root / "home_d"
        home_d.mkdir(parents=True, exist_ok=True)
        (self.home_c / "auth.json").write_text('{"tokens":{"access_token":"c"}}', encoding="utf-8")
        (home_d / "auth.json").write_text('{"tokens":{"access_token":"d"}}', encoding="utf-8")
        self.client.set_prefs(
            {
                "codex_accounts": [
                    {"id": "a", "label": "Active", "codex_home": str(self.home_a), "enabled": True, "priority": 1},
                    {"id": "b", "label": "Warn10", "codex_home": str(self.home_b), "enabled": True, "priority": 1},
                    {"id": "c", "label": "Abund1", "codex_home": str(self.home_c), "enabled": True, "priority": 9},
                    {"id": "d", "label": "Abund2", "codex_home": str(home_d), "enabled": True, "priority": 9},
                ],
                "account_rotation_enabled": True,
                "quota_guard_5h_min_remaining_percent": 5,
            }
        )
        self.client.switch_account("a")

        # Unsynced standbys are marked unavailable (never falsely ranked ready).
        st_unsynced = self.client.get_accounts_status()
        by_id_unsynced = {acc["id"]: acc for acc in st_unsynced["accounts"]}
        self.assertEqual(by_id_unsynced["b"]["switch_group"], "unavailable")
        self.assertIsNone(st_unsynced["best_account_id"])

        # Refreshing standby B via codex-app-accounts-status does NOT switch active account A.
        probed_b = {
            "available": True,
            "mode": "chatgpt_official",
            "plan_type": "plus",
            "primary": {"used_percent": 5, "remaining_percent": 95, "resets_at": now + 3600},
            "secondary": {"used_percent": 90, "remaining_percent": 10, "resets_at": now + 24 * 3600},
            "reset_credits_available": 0,
            "fetched_at": now,
        }
        with mock.patch("codex_mcp.warmup.probe_account_rate_limits_oneshot", return_value=probed_b):
            refreshed = run_server._call_tool(
                self.client, "codex-app-accounts-status", {"refresh_account_id": "b"}
            )
        self.assertTrue(refreshed["quota_refreshed"])
        self.assertEqual(refreshed["active_account_id"], "a")
        self.assertEqual(refreshed["best_account_id"], "b")
        self.assertEqual({x["id"]: x for x in refreshed["accounts"]}["b"]["switch_group"], "ready")

        # Once >=2 abundant (>=50%) standbys exist (C, D), warning standby B (10% < 15%) drops to
        # low_weekly_warning behind C and D even though B resets earlier and has manual priority=1.
        self.client.account_pool.update_runtime(
            "c", {"primary_remaining_percent": 100.0, "secondary_remaining_percent": 90.0, "secondary_resets_at": now + 72 * 3600, "last_checked_at": now},
        )
        self.client.account_pool.update_runtime(
            "d", {"primary_remaining_percent": 100.0, "secondary_remaining_percent": 80.0, "secondary_resets_at": now + 96 * 3600, "last_checked_at": now},
        )
        st_surplus = self.client.get_accounts_status()
        self.assertEqual(st_surplus["best_account_id"], "c")
        self.assertEqual([x["id"] for x in st_surplus["accounts"]], ["a", "c", "d", "b"])
        by_id = {x["id"]: x for x in st_surplus["accounts"]}
        self.assertEqual(by_id["c"]["switch_group"], "ready")
        self.assertEqual(by_id["d"]["switch_group"], "ready")
        self.assertEqual(by_id["b"]["switch_group"], "low_weekly_warning")

        # UI removes P1 priority dropdown and exposes AGY-style per-account Refresh button.
        shared_src = (Path(__file__).resolve().parents[1] / "ui" / "src" / "shared.ts").read_text(encoding="utf-8")
        self.assertNotIn("data-acc-pri=", shared_src)
        self.assertIn("data-acc-refresh=", shared_src)


if __name__ == "__main__":
    unittest.main()
