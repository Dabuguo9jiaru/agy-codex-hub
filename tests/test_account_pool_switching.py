from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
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
        for weekly, tier in ((None, None), (0, None), (1, "tail"), (4.9, "tail"), (5.0, "normal")):
            with self.subTest(weekly=weekly):
                self.pool.update_runtime("b", {
                    "primary_remaining_percent": 0, "resets_at": 990, "primary_reset_trusted": True,
                    "secondary_remaining_percent": weekly, "secondary_resets_at": 1000,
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
                self.assertIsNone(auto["upcoming_reset"])
                for picker in (self.pool.pick_auto_switch_candidate, self.pool.pick_next_available_account):
                    selected = picker(self.configured, now_ts=1000, allow_tail_fallback=True)
                    self.assertEqual(selected and selected["tier"], tier)
                    if selected:
                        self.assertEqual(selected["weekly_remaining_percent"], weekly)
                if tier == "tail":
                    self.assertEqual(auto["fallback_candidate"]["weekly_remaining_percent"], weekly)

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
        self.client._in_flight_turns = 1
        with mock.patch.object(self.client, "_fetch_rate_limits_live", return_value={}):
            self.client._handle_usage_limit_error("usage limit exceeded")
        self.client._rotate_after_drain(self.client._release_turn())
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "b")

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


if __name__ == "__main__":
    unittest.main()
