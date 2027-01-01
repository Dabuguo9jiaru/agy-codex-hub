"""Unit tests for daily multi-slot minimal-token Codex warmup scheduler & OS task sync."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from codex_mcp import warmup
from codex_mcp.account_pool import AccountPoolStore
from codex_mcp.prefs import read_prefs, write_prefs


class TestDailyWarmup(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.prefs_path = self.root / "codex-mcp-dev-prefs.json"
        self.pool = AccountPoolStore(self.root / "codex-mcp-account-pool.json")
        self.home_a = self.root / "home-a"
        self.home_b = self.root / "home-b"
        for home in (self.home_a, self.home_b):
            home.mkdir(parents=True, exist_ok=True)
            (home / "auth.json").write_text(json.dumps({"tokens": {"account_id": home.name}}), encoding="utf-8")
        self.accounts = [
            {"id": "default", "label": "Work", "codex_home": str(self.home_a), "enabled": True, "priority": 1},
            {"id": "backup", "label": "Backup", "codex_home": str(self.home_b), "enabled": True, "priority": 2},
        ]

    def test_oneshot_watchdog_kills_silent_process_and_closes_pipes(self) -> None:
        for initialized in (False, True):
            with self.subTest(initialized=initialized), mock.patch.object(warmup.subprocess, "Popen") as popen:
                proc = popen.return_value
                killed = threading.Event()
                proc.kill.side_effect = killed.set
                replies = iter(['{"id":1}\n'] if initialized else [])

                def readline():
                    reply = next(replies, None)
                    if reply is not None:
                        return reply
                    self.assertTrue(killed.wait(2), "watchdog did not unblock readline")
                    return ""

                proc.stdout.readline.side_effect = readline
                result = warmup.probe_account_rate_limits_oneshot(
                    codex_exe="codex", codex_home=str(self.home_a), timeout_sec=0.1,
                )
                self.assertIsNone(result)
                proc.kill.assert_called_once()
                proc.wait.assert_called_once()
                proc.stdout.close.assert_called_once()
                proc.stdin.close.assert_called_once()

    def test_oneshot_preserves_fractional_quota_and_ordinary_usage(self) -> None:
        for allowed in (False, True, None):
            with self.subTest(allowed=allowed), mock.patch.object(warmup.subprocess, "Popen") as popen:
                limits = {"primary": {"usedPercent": 30.87654}, "secondary": {"usedPercent": 95.00001}}
                if allowed is not None:
                    limits["ordinaryUsageAllowed"] = allowed
                raw = {"rateLimits": limits, "ordinaryUsageAllowed": not allowed}
                popen.return_value.stdout.readline.side_effect = [
                    '{"id":1}\n', json.dumps({"id": 2, "result": raw}),
                ]
                quota = warmup.probe_account_rate_limits_oneshot(codex_exe="codex", codex_home=str(self.home_a))
                self.assertEqual(quota["primary"]["used_percent"], 30.87654)
                self.assertEqual(quota["primary"]["remaining_percent"], 69.12346)
                self.assertEqual(quota["secondary"]["used_percent"], 95.00001)
                self.assertEqual(quota["secondary"]["remaining_percent"], 4.99999)
                self.assertIs(quota["ordinary_usage_allowed"], True if allowed is None else allowed)

        quota = warmup._format_oneshot_rate_limits({"rateLimits": {
            "primary": {"usedPercent": -1.5}, "secondary": {"usedPercent": 100.5},
        }})
        for window, used in (("primary", 0), ("secondary", 100)):
            self.assertIs(type(quota[window]["used_percent"]), int)
            self.assertIs(type(quota[window]["remaining_percent"]), int)
            self.assertEqual(quota[window]["used_percent"], used)
            self.assertEqual(quota[window]["remaining_percent"], 100 - used)

    def test_config_normalization_multi_slot_and_validation(self) -> None:
        cfg = warmup.normalize_daily_warmup_config(
            {"enabled": True, "times": ["13:15", "08:00", "08:00"], "account_scope": "selected", "account_ids": ["backup", "backup"]},
            strict=True,
        )
        self.assertEqual(cfg, {
            "enabled": True,
            "times": ["08:00", "13:15"],
            "account_scope": "selected",
            "account_ids": ["backup"],
            "relay_enabled": True,
            "relay_threshold_percent": 50,
        })
        active_only = warmup.normalize_daily_warmup_config(
            {"enabled": True, "times": ["08:00"], "account_scope": "active_only", "relay_enabled": False, "relay_threshold_percent": 40},
            strict=True,
        )
        self.assertEqual(active_only["account_scope"], "active_only")
        self.assertFalse(active_only["relay_enabled"])
        self.assertEqual(active_only["relay_threshold_percent"], 40)
        # Legacy single `time` field still migrates cleanly
        legacy = warmup.normalize_daily_warmup_config({"enabled": True, "time": "07:30"})
        self.assertEqual(legacy["times"], ["07:30"])
        # Strict validation rejects bad times, >6 slots, and invalid relay threshold
        with self.assertRaises(ValueError):
            warmup.normalize_daily_warmup_config({"enabled": True, "times": ["25:00"]}, strict=True)
        with self.assertRaises(ValueError):
            warmup.normalize_daily_warmup_config(
                {"enabled": True, "times": ["07:00", "08:00", "09:00", "10:00", "11:00", "12:00", "13:00"]},
                strict=True,
            )
        with self.assertRaises(ValueError):
            warmup.normalize_daily_warmup_config({"relay_threshold_percent": 10}, strict=True)
        with self.assertRaises(ValueError):
            warmup.normalize_daily_warmup_config({"relay_threshold_percent": 90}, strict=True)

    def test_prefs_roundtrip_daily_warmup(self) -> None:
        updated = write_prefs(
            self.prefs_path,
            {"daily_warmup": {"enabled": True, "times": ["08:00", "14:00"], "account_scope": "all", "account_ids": []}},
        )
        self.assertEqual(updated["daily_warmup"]["times"], ["08:00", "14:00"])
        self.assertTrue(updated["daily_warmup"]["enabled"])
        reloaded = read_prefs(self.prefs_path)
        self.assertEqual(reloaded["daily_warmup"], updated["daily_warmup"])

    def test_os_schedule_create_edit_and_disable_multi_slot(self) -> None:
        calls: list[list[str]] = []

        def fake_schtasks(args: list[str]) -> subprocess.CompletedProcess[str]:
            calls.append(args)
            return subprocess.CompletedProcess(args=["schtasks", *args], returncode=0, stdout="SUCCESS", stderr="")

        mgr = warmup.DailyWarmupManager(
            state_dir=self.root,
            repo_root=self.root,
            account_pool=self.pool,
            os_sync_runner=fake_schtasks,
        )

        # 1. Enable with 2 slots -> creates 2 Windows scheduled tasks & writes launcher
        sync1 = mgr.sync_schedule({"enabled": True, "times": ["08:00", "13:30"], "account_scope": "all", "account_ids": []})
        self.assertTrue(sync1["ok"])
        self.assertEqual(sync1["tasks"], ["AGYCodexHub-DailyWarmup-0800", "AGYCodexHub-DailyWarmup-1330"])
        self.assertTrue((self.root / warmup.WARMUP_LAUNCHER_FILENAME).is_file())
        create_cmds = [c for c in calls if c[0] == "/Create"]
        self.assertEqual(len(create_cmds), 2)

        # 2. Edit slots (remove 13:30, add 18:00) -> deletes 1330, creates/updates 0800 and 1800
        calls.clear()
        sync2 = mgr.sync_schedule({"enabled": True, "times": ["08:00", "18:00"], "account_scope": "all", "account_ids": []})
        self.assertTrue(sync2["ok"])
        self.assertEqual(sync2["tasks"], ["AGYCodexHub-DailyWarmup-0800", "AGYCodexHub-DailyWarmup-1800"])
        deleted = [c[2] for c in calls if c[0] == "/Delete"]
        self.assertEqual(deleted, ["AGYCodexHub-DailyWarmup-1330"])

        # 3. Disable -> deletes ALL remaining tasks
        calls.clear()
        sync3 = mgr.sync_schedule({"enabled": False, "times": ["08:00", "18:00"], "account_scope": "all", "account_ids": []})
        self.assertTrue(sync3["ok"])
        self.assertEqual(sync3["tasks"], [])
        deleted_all = sorted(c[2] for c in calls if c[0] == "/Delete")
        self.assertEqual(deleted_all, ["AGYCodexHub-DailyWarmup-0800", "AGYCodexHub-DailyWarmup-1800"])

    def test_multi_account_execution_dedup_per_slot_and_quota_refresh(self) -> None:
        executed: list[str] = []
        probed_homes: list[str] = []
        current_now = [datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)]

        def fake_exec(*, codex_exe: str, codex_home: str, model=None, timeout_sec=90.0):
            executed.append(codex_home)
            return {"status": "ok", "model": "default", "duration_ms": 120, "error": None}

        def fake_probe(*, codex_exe: str, codex_home: str, timeout_sec=15.0):
            probed_homes.append(codex_home)
            warmed_this_home = codex_home in executed
            return {
                "available": True,
                "mode": "chatgpt_official",
                "primary": {
                    "used_percent": 1 if warmed_this_home else 0,
                    "remaining_percent": 99 if warmed_this_home else 100,
                    "window_minutes": 300,
                    "resets_at": 1797760000 if warmed_this_home else 1797750000,
                },
                "secondary": {"used_percent": 1, "remaining_percent": 99, "window_minutes": 10080, "resets_at": 1798346000},
                "fetched_at": int(current_now[0].timestamp()),
            }

        cfg = {"enabled": True, "times": ["08:00", "13:00"], "account_scope": "all", "account_ids": []}
        mgr = warmup.DailyWarmupManager(
            state_dir=self.root,
            repo_root=self.root,
            account_pool=self.pool,
            warmup_executor=fake_exec,
            quota_prober=fake_probe,
            now_provider=lambda: current_now[0],
        )

        # First scheduled run at 08:00 executes both accounts and updates quota pool
        res1 = mgr.run_warmup(slot="08:00", manual=False, config_override=cfg, configured_accounts=self.accounts)
        self.assertTrue(res1["ok"])
        self.assertEqual(len(executed), 2)
        self.assertGreaterEqual(len(probed_homes), 2)
        self.assertEqual(self.pool.get_runtime("default")["resets_at"], 1797760000)
        self.assertEqual(self.pool.get_runtime("backup")["resets_at"], 1797760000)

        # Second scheduled trigger for SAME slot 08:00 on SAME day is deduplicated (zero extra calls!)
        res2 = mgr.run_warmup(slot="08:00", manual=False, config_override=cfg, configured_accounts=self.accounts)
        self.assertTrue(res2["ok"])
        self.assertEqual(len(executed), 2)
        self.assertTrue(all(r["status"] == "already_ran" for r in res2["results"]))

        # Different slot 13:00 after the previous 5h reset (1797760000 = 09:46:40 UTC) DOES run cleanly
        current_now[0] = datetime(2026, 12, 20, 13, 0, tzinfo=timezone.utc)
        res3 = mgr.run_warmup(slot="13:00", manual=False, config_override=cfg, configured_accounts=self.accounts)
        self.assertTrue(res3["ok"])
        self.assertEqual(len(executed), 4)

        # Selected scope only runs chosen account at 18:00
        current_now[0] = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)
        sel_cfg = {"enabled": True, "times": ["18:00"], "account_scope": "selected", "account_ids": ["backup"]}
        res4 = mgr.run_warmup(slot="18:00", manual=False, config_override=sel_cfg, configured_accounts=self.accounts)
        self.assertTrue(res4["ok"])
        self.assertEqual(len(executed), 5)
        self.assertEqual(executed[-1], str(self.home_b))

        current_now[0] = datetime(2026, 12, 20, 17, 0, tzinfo=timezone.utc)
        status = mgr.get_status(config=sel_cfg, configured_accounts=self.accounts)
        self.assertEqual(status["target_account_ids"], ["backup"])
        self.assertEqual(status["next_slot"], "18:00")
        self.assertIn("backup", status["today_by_account"])

    def test_mid_slot_reset_defers_slot_and_warms_once_after_reset(self) -> None:
        """Reported scenario: 08:00 ran, silent reset shifted 5h reset to 16:46, 13:00 defers to 16:47."""
        tz = timezone.utc
        now_box = [datetime(2026, 12, 28, 8, 0, tzinfo=tz)]
        executed: list[tuple[str, datetime]] = []
        schtasks_calls: list[list[str]] = []
        live_quota: dict[str, dict] = {
            "default": {
                "available": True,
                "account_id": "default",
                "primary": {"used_percent": 0, "remaining_percent": 100, "window_minutes": 300, "resets_at": int(datetime(2026, 12, 28, 13, 0, tzinfo=tz).timestamp())},
                "fetched_at": int(datetime(2026, 12, 28, 8, 0, tzinfo=tz).timestamp()),
            }
        }

        def fake_exec(*, codex_exe: str, codex_home: str, model=None, timeout_sec=90.0):
            executed.append((codex_home, now_box[0]))
            return {"status": "ok", "model": "default", "duration_ms": 80, "error": None}

        def fake_schtasks(args: list[str]) -> subprocess.CompletedProcess[str]:
            schtasks_calls.append(list(args))
            return subprocess.CompletedProcess(args=["schtasks", *args], returncode=0, stdout="SUCCESS", stderr="")

        single_account = [self.accounts[0]]
        cfg = {"enabled": True, "times": ["08:00", "13:00"], "account_scope": "all", "account_ids": []}
        mgr = warmup.DailyWarmupManager(
            state_dir=self.root,
            repo_root=self.root,
            account_pool=self.pool,
            account_quota_refresher=lambda aid: live_quota.get(aid),
            warmup_executor=fake_exec,
            quota_prober=lambda **_k: live_quota["default"],
            os_sync_runner=fake_schtasks,
            now_provider=lambda: now_box[0],
        )

        # 1. 08:00: floating idle 100% + 5h ahead must NOT falsely defer; executes immediately.
        r_0800 = mgr.run_warmup(slot="08:00", manual=False, config_override=cfg, configured_accounts=single_account)
        self.assertTrue(r_0800["ok"])
        self.assertEqual(len(executed), 1)

        # 2. 11:46 silent reset shifts active 5h reset to 16:46 (remaining 23%).
        reset_1646 = int(datetime(2026, 12, 28, 16, 46, tzinfo=tz).timestamp())
        now_box[0] = datetime(2026, 12, 28, 13, 0, tzinfo=tz)
        live_quota["default"] = {
            "available": True,
            "account_id": "default",
            "primary": {"used_percent": 77, "remaining_percent": 23, "window_minutes": 300, "resets_at": reset_1646},
            "fetched_at": int(now_box[0].timestamp()),
        }
        r_1300 = mgr.run_warmup(slot="13:00", manual=False, config_override=cfg, configured_accounts=single_account)
        self.assertTrue(r_1300["ok"])
        self.assertEqual(len(executed), 1)  # Zero wasted ping at 13:00!
        self.assertEqual(r_1300["results"][0]["status"], "deferred")
        self.assertEqual(r_1300["results"][0]["deferred_until"], reset_1646 + 60)

        # Repeating 13:00 inside the 2-min scheduler window is deduplicated immediately.
        r_1300_dup = mgr.run_warmup(slot="13:00", manual=False, config_override=cfg, configured_accounts=single_account)
        self.assertEqual(r_1300_dup["results"][0]["status"], "already_ran")
        self.assertEqual(len(executed), 1)

        # One-shot XML OS task registered with separate prefix.
        self.assertTrue(any("/XML" in c and warmup.OS_POST_RESET_TASK_NAME in c for c in schtasks_calls))

        # Status exposes pending deferred entry alongside earlier 08:00 success.
        st = mgr.get_status(config=cfg, configured_accounts=single_account)
        self.assertIn("default", st["deferred_by_account"])
        self.assertEqual(st["deferred_by_account"]["default"]["target_hhmm"], "16:47")
        self.assertEqual(st["deferred_by_account"]["default"]["source_slot"], "13:00")

        # 3. 16:46:30 (still 30s before buffer expires): does not fire early.
        now_box[0] = datetime(2026, 12, 28, 16, 46, 30, tzinfo=tz)
        r_early = mgr.run_due_post_reset(config_override=cfg, configured_accounts=single_account)
        self.assertTrue(r_early["skipped"])
        self.assertEqual(len(executed), 1)

        # 4. 16:47:00: window has rolled over -> executes ONCE, clears deferred_runs, deletes one-shot task.
        now_box[0] = datetime(2026, 12, 28, 16, 47, 0, tzinfo=tz)
        live_quota["default"] = {
            "available": True,
            "account_id": "default",
            "primary": {"used_percent": 0, "remaining_percent": 100, "window_minutes": 300, "resets_at": reset_1646},
            "fetched_at": int(now_box[0].timestamp()),
        }
        schtasks_calls.clear()
        r_post = mgr.run_due_post_reset(config_override=cfg, configured_accounts=single_account)
        self.assertTrue(r_post["ok"])
        self.assertFalse(r_post["skipped"])
        self.assertEqual(len(executed), 2)
        self.assertEqual(r_post["results"][0]["status"], "ok")
        self.assertEqual(r_post["results"][0]["deferred_from"], "13:00")
        self.assertEqual(r_post["results"][0]["slot"], "16:47")
        self.assertTrue(any("/Delete" in c and warmup.OS_POST_RESET_TASK_NAME in c for c in schtasks_calls))

        # Second due check is a no-op; deferred_by_account is empty.
        r_post_2 = mgr.run_due_post_reset(config_override=cfg, configured_accounts=single_account)
        self.assertTrue(r_post_2["skipped"])
        self.assertEqual(len(executed), 2)
        st_after = mgr.get_status(config=cfg, configured_accounts=single_account)
        self.assertEqual(st_after["deferred_by_account"], {})

    def test_post_reset_edge_cases_next_slot_cover_already_active_and_reconcile(self) -> None:
        tz = timezone.utc
        now_box = [datetime(2026, 12, 28, 10, 0, tzinfo=tz)]
        executed: list[str] = []
        live_quota: dict[str, dict] = {}
        single_account = [self.accounts[0]]

        cfg_3slots = {"enabled": True, "times": ["08:00", "10:00", "13:00"], "account_scope": "all", "account_ids": []}
        mgr = warmup.DailyWarmupManager(
            state_dir=self.root,
            repo_root=self.root,
            account_pool=self.pool,
            prefs_provider=lambda: {"daily_warmup": cfg_3slots, "codex_accounts": single_account},
            account_quota_refresher=lambda aid: live_quota.get(aid),
            warmup_executor=lambda **k: (executed.append(k["codex_home"]) or {"status": "ok", "model": "default", "duration_ms": 10, "error": None}),
            quota_prober=lambda **_k: live_quota.get("default"),
            now_provider=lambda: now_box[0],
        )

        # Case A: At 10:00, resets_at=13:00 is already covered by the 13:00 slot -> skipped, no deferred entry.
        reset_1300 = int(datetime(2026, 12, 28, 13, 0, tzinfo=tz).timestamp())
        live_quota["default"] = {
            "available": True,
            "account_id": "default",
            "primary": {"used_percent": 15, "remaining_percent": 85, "window_minutes": 300, "resets_at": reset_1300},
            "fetched_at": int(now_box[0].timestamp()),
        }
        r_1000 = mgr.run_warmup(slot="10:00", manual=False, config_override=cfg_3slots, configured_accounts=single_account)
        self.assertEqual(r_1000["results"][0]["status"], "skipped")
        self.assertEqual(r_1000["results"][0]["reason"], "active_5h_window_covered_by_next_slot")
        self.assertEqual(mgr.get_status(config=cfg_3slots, configured_accounts=single_account)["deferred_by_account"], {})

        # Case B: At 13:00, normal warmup succeeds; then at 15:00 an off-cycle silent reset shifts reset to 20:00
        # (past the final daily slot) -> reconcile_observed_reset schedules ONE post-reset warmup at 20:01!
        now_box[0] = datetime(2026, 12, 28, 13, 0, tzinfo=tz)
        live_quota["default"] = {
            "available": True,
            "account_id": "default",
            "primary": {"used_percent": 0, "remaining_percent": 100, "window_minutes": 300, "resets_at": reset_1300},
            "fetched_at": int(now_box[0].timestamp()),
        }
        r_1300 = mgr.run_warmup(slot="13:00", manual=False, config_override=cfg_3slots, configured_accounts=single_account)
        self.assertEqual(r_1300["results"][0]["status"], "ok")
        self.assertEqual(len(executed), 1)

        # Normal 18:00 reset (= 13:00 + 5h) must NOT trigger off-cycle reconciliation.
        now_box[0] = datetime(2026, 12, 28, 14, 0, tzinfo=tz)
        reset_1800 = int(datetime(2026, 12, 28, 18, 0, tzinfo=tz).timestamp())
        self.assertFalse(mgr.reconcile_observed_reset("default", resets_at=reset_1800, primary_remaining=80, primary_used=20))

        # Off-cycle silent reset at 15:00 -> resets_at=20:00 DOES schedule one post-reset run at 20:01.
        now_box[0] = datetime(2026, 12, 28, 15, 0, tzinfo=tz)
        reset_2000 = int(datetime(2026, 12, 28, 20, 0, tzinfo=tz).timestamp())
        self.assertTrue(mgr.reconcile_observed_reset("default", resets_at=reset_2000, primary_remaining=90, primary_used=10))
        self.assertEqual(
            mgr.get_status(config=cfg_3slots, configured_accounts=single_account)["deferred_by_account"]["default"]["target_hhmm"],
            "20:01",
        )

        # Case C: If user already chatted at 20:00:20 and started a fresh window (resets_at=01:00 next day),
        # due post-reset warmup at 20:01 skips cleanly without wasting a ping!
        now_box[0] = datetime(2026, 12, 28, 20, 1, tzinfo=tz)
        reset_next_0100 = int(datetime(2026, 12, 29, 1, 0, tzinfo=tz).timestamp())
        live_quota["default"] = {
            "available": True,
            "account_id": "default",
            "primary": {"used_percent": 5, "remaining_percent": 95, "window_minutes": 300, "resets_at": reset_next_0100},
            "fetched_at": int(now_box[0].timestamp()),
        }
        r_skip = mgr.run_due_post_reset(config_override=cfg_3slots, configured_accounts=single_account)
        self.assertEqual(r_skip["results"][0]["status"], "skipped")
        self.assertEqual(r_skip["results"][0]["reason"], "already_active_after_reset")
        self.assertEqual(len(executed), 1)

        # Case D: Manual warmup clears any pending deferred entry and executes immediately.
        now_box[0] = datetime(2026, 12, 28, 15, 30, tzinfo=tz)
        reset_2030 = int(datetime(2026, 12, 28, 20, 30, tzinfo=tz).timestamp())
        self.assertTrue(mgr.reconcile_observed_reset("default", resets_at=reset_2030, primary_remaining=70, primary_used=30))
        self.assertIn("default", mgr.get_status(config=cfg_3slots, configured_accounts=single_account)["deferred_by_account"])
        r_man = mgr.run_warmup(manual=True, config_override=cfg_3slots, configured_accounts=single_account)
        self.assertTrue(r_man["ok"])
        self.assertEqual(len(executed), 2)
        self.assertEqual(mgr.get_status(config=cfg_3slots, configured_accounts=single_account)["deferred_by_account"], {})

    def test_isolated_env_empty_windows_launcher_timeout_and_scoped_post_reset(self) -> None:
        # 1. Empty codex_home inherits CODEX_HOME from os.environ (matching account_pool & runtime).
        with mock.patch.dict("os.environ", {"CODEX_HOME": "/custom/work/codex", "OPENAI_API_KEY": "secret"}, clear=False):
            env_default = warmup._isolated_codex_env("")
            env_explicit = warmup._isolated_codex_env("/explicit/home")
        self.assertEqual(env_default.get("CODEX_HOME"), "/custom/work/codex")
        self.assertNotIn("OPENAI_API_KEY", env_default)
        self.assertEqual(env_explicit.get("CODEX_HOME"), "/explicit/home")

        # 2. Empty rateLimits payload (no primary and no secondary) reports available=False.
        empty_fmt = warmup._format_oneshot_rate_limits({"rateLimits": {"primary": None, "secondary": None}})
        self.assertFalse(empty_fmt["available"])
        self.assertIsNone(empty_fmt["primary"])
        self.assertIsNone(empty_fmt["secondary"])

        # 3. Launcher spawning a silent grandchild inheriting stdout still obeys hard timeout.
        launcher = self.root / "fake_launcher.py"
        launcher.write_text(
            "import subprocess, sys, time\n"
            "if '--grandchild' in sys.argv:\n"
            "    time.sleep(30)\n"
            "    sys.exit(0)\n"
            "subprocess.Popen([sys.executable, __file__, '--grandchild'], stdout=sys.stdout)\n"
            "time.sleep(30)\n",
            encoding="utf-8",
        )
        wrapper = self.root / ("fake_launcher.cmd" if sys.platform == "win32" else "fake_launcher.sh")
        if sys.platform == "win32":
            wrapper.write_text(f'@"{sys.executable}" "{launcher}" %*\n', encoding="utf-8")
        else:
            wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{launcher}" "$@"\n', encoding="utf-8")
            wrapper.chmod(0o755)
        t0 = time.monotonic()
        probed = warmup.probe_account_rate_limits_oneshot(
            codex_exe=str(wrapper), codex_home=str(self.home_a), timeout_sec=0.8,
        )
        elapsed = time.monotonic() - t0
        self.assertIsNone(probed)
        self.assertLess(elapsed, 4.0)

        # 3b. Even if watchdog has NOT fired yet when finally runs (e.g. delayed timer),
        # cleanup terminates process tree before touching stdout and returns promptly.
        real_timer = warmup.threading.Timer
        with mock.patch.object(
            warmup.threading, "Timer",
            side_effect=lambda _delay, fn, *a, **k: real_timer(30.0, fn, *a, **k),
        ):
            t1 = time.monotonic()
            probed_no_wd = warmup.probe_account_rate_limits_oneshot(
                codex_exe=str(wrapper), codex_home=str(self.home_a), timeout_sec=0.6,
            )
            elapsed_no_wd = time.monotonic() - t1
        self.assertIsNone(probed_no_wd)
        self.assertLess(elapsed_no_wd, 4.0)

        # 4. _inspect_account_5h_snapshot reads cached runtime via pool.get_runtime without probing.
        tz = timezone.utc
        now_dt = datetime(2026, 12, 28, 12, 0, tzinfo=tz)
        now_ts = int(now_dt.timestamp())
        self.pool.record_account_quota(
            "default",
            primary_remaining=70, primary_used=30,
            secondary_remaining=90, secondary_used=10,
            resets_at=now_ts + 3600, secondary_resets_at=now_ts + 5 * 86400,
            plan_type="plus", paused=False, reason=None, primary_reset_trusted=True,
        )
        self.pool.update_runtime("default", {"last_checked_at": now_ts - 10})
        prober_calls = []
        cfg = {"enabled": True, "times": ["08:00", "13:00"], "account_scope": "all", "account_ids": []}
        mgr = warmup.DailyWarmupManager(
            state_dir=self.root,
            repo_root=self.root,
            account_pool=self.pool,
            prefs_provider=lambda: {"daily_warmup": cfg, "codex_accounts": self.accounts},
            warmup_executor=lambda **_k: {"status": "ok", "model": "default", "duration_ms": 5, "error": None},
            quota_prober=lambda **k: (prober_calls.append(k) or None),
            now_provider=lambda: now_dt,
        )
        snap = mgr._inspect_account_5h_snapshot(
            pool=self.pool, accounts_cfg=self.accounts, account_id="default",
            codex_exe="codex", codex_home=str(self.home_a), is_active=True, now_ts=now_ts,
        )
        self.assertIsNotNone(snap)
        self.assertEqual(snap["resets_at"], now_ts + 3600)
        self.assertEqual(prober_calls, [])

        # 5. Scoped run_due_post_reset(account_ids=["default"]) does NOT delete "backup"'s pending deferred run.
        state = {
            "runs": {},
            "deferred_runs": {
                "default": {
                    "account_id": "default", "label": "Work", "source_date": "2026-12-28",
                    "source_slot": "08:00", "resets_at": now_ts - 120, "run_at": now_ts - 60,
                    "target_date": "2026-12-28", "target_hhmm": "11:59", "status": "scheduled",
                },
                "backup": {
                    "account_id": "backup", "label": "Backup", "source_date": "2026-12-28",
                    "source_slot": "08:00", "resets_at": now_ts + 1800, "run_at": now_ts + 1860,
                    "target_date": "2026-12-28", "target_hhmm": "12:31", "status": "scheduled",
                },
            },
            "last_by_account": {},
            "last_batch": None,
            "os_sync": {},
        }
        mgr._state_path.write_text(json.dumps(state), encoding="utf-8")
        mgr.run_due_post_reset(account_ids=["default"], config_override=cfg, configured_accounts=self.accounts)
        after_deferred = mgr.get_status(config=cfg, configured_accounts=self.accounts)["deferred_by_account"]
        self.assertNotIn("default", after_deferred)
        self.assertIn("backup", after_deferred)

    def test_default_codex_exe_resolution_avoids_bare_codex_winerror2(self) -> None:
        fake_native = self.root / "codex.exe"
        fake_native.write_text("", encoding="utf-8")
        with mock.patch("codex_mcp.discovery.find_codex_exe", return_value=str(fake_native)) as finder:
            mgr = warmup.DailyWarmupManager(state_dir=self.root, repo_root=self.root)
            resolved = mgr._codex_exe_provider()
        self.assertEqual(resolved, str(fake_native))
        finder.assert_called_once()

        # Bare "codex" in _codex_exec_argv resolves via _resolve_default_codex_exe,
        # while an existing explicit .cmd wrapper on Windows uses cmd.exe /d /s /c.
        with mock.patch.object(warmup, "_resolve_default_codex_exe", return_value=str(fake_native)):
            self.assertEqual(warmup._codex_exec_argv("codex", ["exec"]), [str(fake_native), "exec"])

        cmd_wrapper = self.root / "codex.cmd"
        cmd_wrapper.write_text("@echo off\n", encoding="utf-8")
        with mock.patch.object(warmup.sys, "platform", "win32"):
            argv = warmup._codex_exec_argv(str(cmd_wrapper), ["exec", "--ephemeral"])
        self.assertEqual(argv[:5], ["cmd.exe", "/d", "/s", "/c", str(cmd_wrapper)])
        self.assertEqual(argv[5:], ["exec", "--ephemeral"])

    def test_active_only_scope_and_relay_candidate_selection(self) -> None:
        home_c = self.root / "home_c"
        home_c.mkdir()
        (home_c / "auth.json").write_text(json.dumps({"tokens": {"account_id": "acc-c"}}), encoding="utf-8")
        accounts = [
            *self.accounts,
            {"id": "manual", "label": "ManualOnly", "codex_home": str(home_c), "enabled": True, "auto_switch_enabled": False},
        ]
        # active_only resolves strictly to active account
        cfg = warmup.normalize_daily_warmup_config({"enabled": True, "times": ["08:00"], "account_scope": "active_only"})
        targets = warmup.resolve_warmup_target_accounts(cfg, accounts, active_account_id="default")
        self.assertEqual([a["id"] for a in targets], ["default"])

        # pick_relay_warmup_candidate selects Rank-1 auto-switch eligible standby (even with unknown/stale quota)
        # and ignores manual_only accounts
        cand = self.pool.pick_relay_warmup_candidate(accounts, now_ts=1_796_000_000)
        self.assertIsNotNone(cand)
        self.assertEqual(cand["id"], "backup")

        # If backup is manual_only or weekly_exhausted, no candidate is returned (manual_only is never touched)
        self.pool.record_account_quota(
            "backup",
            primary_remaining=100,
            primary_used=0,
            secondary_remaining=0,
            secondary_used=100,
            resets_at=1_796_010_000,
            secondary_resets_at=1_796_500_000,
            plan_type="plus",
            paused=True,
            reason="weekly_quota_exhausted",
        )
        self.assertIsNone(self.pool.pick_relay_warmup_candidate(accounts, now_ts=1_796_000_000))

    def test_relay_pre_warmup_idempotency_active_skip_probe_guard_and_tibo_bus(self) -> None:
        from codex_mcp.account_pool import compute_quota_account_fingerprint
        from codex_mcp.tibo_monitor import TiboResetMonitor

        (self.home_b / "auth.json").write_text(
            json.dumps({"tokens": {"account_id": "acc-b-1", "user_id": "usr-b-1", "id_token": ""}}), encoding="utf-8",
        )
        # Verify auth-first fingerprint parity across live_account (missing email & camelCase alias) vs standalone warmup
        fp_standalone = compute_quota_account_fingerprint(str(self.home_b))
        fp_matching_live = compute_quota_account_fingerprint(
            str(self.home_b), fallback_account={"accountId": "acc-b-1", "userId": "usr-b-1", "email": "b@example.org"},
        )
        fp_contradicting_live = compute_quota_account_fingerprint(
            str(self.home_b), fallback_account={"account_id": "acc-b-OTHER"},
        )
        self.assertIsNotNone(fp_standalone)
        self.assertEqual(fp_standalone, fp_matching_live)
        self.assertNotEqual(fp_standalone, fp_contradicting_live)

        now_dt = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
        now_ts = int(now_dt.timestamp())
        active_reset = now_ts + 3 * 3600

        # Active account is at 45% (<= 50% relay threshold); standby backup has stale 2d-old snapshot
        self.pool.record_account_quota(
            "default", primary_remaining=45, primary_used=55, secondary_remaining=90, secondary_used=10,
            resets_at=active_reset, secondary_resets_at=now_ts + 6 * 86400, plan_type="plus", paused=False, reason=None,
        )
        self.pool.record_account_quota(
            "backup", primary_remaining=100, primary_used=0, secondary_remaining=62, secondary_used=38,
            resets_at=now_ts - 86400, secondary_resets_at=now_ts + 3 * 86400, plan_type="plus", paused=False, reason=None,
        )
        # Seed a locked Tibo baseline for backup before off-cycle weekly reset
        tibo = TiboResetMonitor(self.root / "codex-mcp-tibo-cache.json")
        tibo.observe_quota(
            account_id="backup", account_label="Backup", account_fingerprint=fp_standalone,
            secondary={"remaining_percent": 100, "resets_at": now_ts + 3 * 86400, "window_minutes": 10080},
            observed_at=now_ts - 3600,
        )

        warmup_calls: list[str] = []
        probe_responses: list[dict | None] = [
            # 1st probe: backup 5h is idle (resets_at=None, remaining=100%) and weekly shifted +96h -> triggers Tibo!
            {
                "available": True,
                "primary": {"used_percent": 0, "remaining_percent": 100, "resets_at": None, "window_minutes": 300},
                "secondary": {"used_percent": 0, "remaining_percent": 100, "resets_at": now_ts + 7 * 86400, "window_minutes": 10080},
                "fetched_at": now_ts,
            },
            # 2nd probe (post-warmup refresh): backup 5h now ticking
            {
                "available": True,
                "primary": {"used_percent": 0, "remaining_percent": 100, "resets_at": now_ts + 5 * 3600, "window_minutes": 300},
                "secondary": {"used_percent": 0, "remaining_percent": 100, "resets_at": now_ts + 7 * 86400, "window_minutes": 10080},
                "fetched_at": now_ts + 5,
            },
        ]

        def fake_prober(**_k):
            return probe_responses.pop(0) if probe_responses else None

        def fake_executor(**k):
            warmup_calls.append(k["codex_home"])
            return {"status": "ok", "model": "default", "duration_ms": 12, "error": None}

        prefs = {
            "account_rotation_enabled": True,
            "daily_warmup": {"enabled": False, "times": ["08:00"], "account_scope": "active_only", "account_ids": [], "relay_enabled": True, "relay_threshold_percent": 50},
            "codex_accounts": self.accounts,
        }
        mgr = warmup.DailyWarmupManager(
            state_dir=self.root, repo_root=self.root, account_pool=self.pool,
            prefs_provider=lambda: prefs, warmup_executor=fake_executor,
            quota_prober=fake_prober, now_provider=lambda: now_dt,
        )

        # Trigger 1: standby idle -> warms backup once, feeds Tibo reset bus, records last_relay
        res1 = mgr.run_relay_warmup_check(
            active_account_id="default", active_5h_resets_at=active_reset,
            active_5h_remaining_percent=45, min_remaining_percent=5.0,
        )
        self.assertEqual(res1["status"], "ok")
        self.assertEqual(len(warmup_calls), 1)
        self.assertEqual(mgr.get_status()["last_relay"]["status"], "ok")
        # Tibo detected the zero-usage locked weekly shift on standby backup via the warmup probe bus!
        with mock.patch("codex_mcp.tibo_monitor.time.time", return_value=float(now_ts)):
            tibo_status = tibo.get_status()
        self.assertTrue(tibo_status["has_alert"])
        self.assertEqual(tibo_status["inferred_reset"]["account_id"], "backup")
        self.assertEqual(tibo_status["inferred_reset"]["detection_basis"], "cycle_shift_only")

        # Trigger 2 (same active 5h cycle at 30%): idempotently skipped, NEVER warms twice
        res2 = mgr.run_relay_warmup_check(
            active_account_id="default", active_5h_resets_at=active_reset,
            active_5h_remaining_percent=30, min_remaining_percent=5.0,
        )
        self.assertTrue(res2.get("skipped"))
        self.assertEqual(res2.get("reason"), "already_ran")
        self.assertEqual(len(warmup_calls), 1)

        # Trigger 3 (new active 5h cycle, standby already ticking 5h): skipped_active_5h, zero warmup calls
        new_active_reset = active_reset + 5 * 3600
        self.pool.record_account_quota(
            "default", primary_remaining=40, primary_used=60, secondary_remaining=80, secondary_used=20,
            resets_at=new_active_reset, secondary_resets_at=now_ts + 6 * 86400, plan_type="plus", paused=False, reason=None,
        )
        probe_responses.append({
            "available": True,
            "primary": {"used_percent": 10, "remaining_percent": 90, "resets_at": now_ts + 2 * 3600, "window_minutes": 300},
            "secondary": {"used_percent": 10, "remaining_percent": 90, "resets_at": now_ts + 7 * 86400, "window_minutes": 10080},
            "fetched_at": now_ts,
        })
        res3 = mgr.run_relay_warmup_check(
            active_account_id="default", active_5h_resets_at=new_active_reset,
            active_5h_remaining_percent=40, min_remaining_percent=5.0,
        )
        self.assertEqual(res3["status"], "skipped_active_5h")
        self.assertEqual(len(warmup_calls), 1)

        # Trigger 4 (another cycle, probe fails): NEVER assumes idle -> probe_failed + 30m cooldown
        cycle4_reset = new_active_reset + 5 * 3600
        self.pool.record_account_quota(
            "default", primary_remaining=40, primary_used=60, secondary_remaining=80, secondary_used=20,
            resets_at=cycle4_reset, secondary_resets_at=now_ts + 6 * 86400, plan_type="plus", paused=False, reason=None,
        )
        self.pool.record_account_quota(
            "backup", primary_remaining=100, primary_used=0, secondary_remaining=90, secondary_used=10,
            resets_at=now_ts - 60, secondary_resets_at=now_ts + 7 * 86400, plan_type="plus", paused=False, reason=None,
        )
        res4 = mgr.run_relay_warmup_check(
            active_account_id="default", active_5h_resets_at=cycle4_reset,
            active_5h_remaining_percent=40, min_remaining_percent=5.0,
        )
        self.assertEqual(res4["status"], "probe_failed")
        self.assertEqual(len(warmup_calls), 1)
        res4_retry = mgr.run_relay_warmup_check(
            active_account_id="default", active_5h_resets_at=cycle4_reset,
            active_5h_remaining_percent=35, min_remaining_percent=5.0,
        )
        self.assertTrue(res4_retry.get("skipped"))
        self.assertEqual(res4_retry.get("reason"), "failure_cooldown")

        # Trigger 5 (candidate changes B -> C within SAME active 5h cycle after B already succeeded):
        # idempotency key is strictly per active 5h window, so C is NOT warmed again in the same cycle.
        home_c = self.root / "home_c_relay"
        home_c.mkdir()
        (home_c / "auth.json").write_text(json.dumps({"tokens": {"account_id": "acc-c-1"}}), encoding="utf-8")
        prefs["codex_accounts"] = [
            self.accounts[0],
            {**self.accounts[1], "auto_switch_enabled": False},
            {"id": "backup_c", "label": "BackupC", "codex_home": str(home_c), "enabled": True, "auto_switch_enabled": True},
        ]
        self.pool.record_account_quota(
            "default", primary_remaining=45, primary_used=55, secondary_remaining=90, secondary_used=10,
            resets_at=active_reset, secondary_resets_at=now_ts + 6 * 86400, plan_type="plus", paused=False, reason=None,
        )
        res5 = mgr.run_relay_warmup_check(
            active_account_id="default", active_5h_resets_at=active_reset,
            active_5h_remaining_percent=45, min_remaining_percent=5.0,
        )
        self.assertTrue(res5.get("skipped"))
        self.assertEqual(res5.get("reason"), "already_ran")
        self.assertEqual(len(warmup_calls), 1)

        # Trigger 6 (fresh <3m cached idle standby that is ACTUALLY ticking on live server):
        # relay ALWAYS forces a live probe and skips warmup instead of trusting stale idle cache.
        cycle6_reset = cycle4_reset + 5 * 3600
        self.pool.record_account_quota(
            "default", primary_remaining=40, primary_used=60, secondary_remaining=80, secondary_used=20,
            resets_at=cycle6_reset, secondary_resets_at=now_ts + 6 * 86400, plan_type="plus", paused=False, reason=None,
        )
        self.pool.record_account_quota(
            "backup_c", primary_remaining=100, primary_used=0, secondary_remaining=95, secondary_used=5,
            resets_at=now_ts + 5 * 3600, secondary_resets_at=now_ts + 7 * 86400, plan_type="plus", paused=False, reason=None,
        )
        self.pool.update_runtime("backup_c", {"last_checked_at": now_ts - 60})
        probe_responses.append({
            "available": True,
            "primary": {
                "used_percent": 0, "remaining_percent": 100,
                "resets_at": datetime.fromtimestamp(now_ts + 2 * 3600, tz=timezone.utc).isoformat(),
                "window_minutes": 300,
            },
            "secondary": {"used_percent": 10, "remaining_percent": 90, "resets_at": now_ts + 7 * 86400, "window_minutes": 10080},
            "fetched_at": now_ts,
        })
        res6 = mgr.run_relay_warmup_check(
            active_account_id="default", active_5h_resets_at=cycle6_reset,
            active_5h_remaining_percent=40, min_remaining_percent=5.0,
        )
        self.assertEqual(res6["status"], "skipped_active_5h")
        self.assertEqual(len(warmup_calls), 1)

        # Trigger 7 (bidirectional non-duplication): 1 minute after relay warmed backup (resets_at = now+4h59m,
        # remaining=100%), scheduled warmup slot MUST detect active 5h via relay_runs recent_ok_ran_at and NOT double-fire!
        t_sched = datetime.fromtimestamp(now_ts + 60, tz=timezone.utc)
        t_sched_ts = int(t_sched.timestamp())
        sched_execs: list[str] = []
        sched_cfg = {
            "enabled": True, "times": [t_sched.strftime("%H:%M")], "account_scope": "all",
            "account_ids": [], "relay_enabled": True, "relay_threshold_percent": 50,
        }
        mgr_sched = warmup.DailyWarmupManager(
            state_dir=self.root, repo_root=self.root, account_pool=self.pool,
            prefs_provider=lambda: {"daily_warmup": sched_cfg, "codex_accounts": self.accounts},
            warmup_executor=lambda **k: (sched_execs.append(k["codex_home"]) or {"status": "ok", "model": "default", "duration_ms": 5, "error": None}),
            quota_prober=lambda **_k: {
                "available": True,
                "primary": {"used_percent": 0, "remaining_percent": 100, "resets_at": now_ts + 5 * 3600, "window_minutes": 300},
                "secondary": {"used_percent": 0, "remaining_percent": 100, "resets_at": now_ts + 7 * 86400, "window_minutes": 10080},
                "fetched_at": t_sched_ts,
            },
            now_provider=lambda: t_sched,
        )
        # Active default is at 45% (active 5h); backup was warmed 1 min ago by relay (still 100% remaining, 4h59m left!)
        sched_res = mgr_sched.run_warmup(slot=t_sched.strftime("%H:%M"), manual=False, config_override=sched_cfg, configured_accounts=self.accounts)
        by_acc = {r["account_id"]: r for r in sched_res["results"]}
        self.assertIn(by_acc["backup"]["status"], ("deferred", "skipped"))
        self.assertNotIn(str(self.home_b), sched_execs)

    def test_cross_path_in_progress_mutual_exclusion_and_legacy_4field_preserve(self) -> None:
        now_dt = datetime(2026, 12, 28, 14, 0, tzinfo=timezone.utc)
        now_ts = int(now_dt.timestamp())
        today_str = now_dt.strftime("%Y-%m-%d")
        active_reset = now_ts + 3 * 3600

        self.pool.record_account_quota(
            "default", primary_remaining=40, primary_used=60, secondary_remaining=90, secondary_used=10,
            resets_at=active_reset, secondary_resets_at=now_ts + 6 * 86400, plan_type="plus", paused=False, reason=None,
        )
        cfg = {
            "enabled": True, "times": ["14:00"], "account_scope": "all",
            "account_ids": [], "relay_enabled": True, "relay_threshold_percent": 50,
        }
        exec_calls: list[str] = []
        mgr = warmup.DailyWarmupManager(
            state_dir=self.root, repo_root=self.root, account_pool=self.pool,
            prefs_provider=lambda: {"account_rotation_enabled": True, "daily_warmup": cfg, "codex_accounts": self.accounts},
            warmup_executor=lambda **k: (exec_calls.append(k["codex_home"]) or {"status": "ok", "model": "default", "duration_ms": 5, "error": None}),
            quota_prober=lambda **_k: {
                "available": True,
                "primary": {"used_percent": 0, "remaining_percent": 100, "resets_at": None, "window_minutes": 300},
                "secondary": {"used_percent": 0, "remaining_percent": 100, "resets_at": now_ts + 7 * 86400, "window_minutes": 10080},
                "fetched_at": now_ts,
            },
            now_provider=lambda: now_dt,
        )

        # 1. Fresh scheduled in_progress on backup blocks concurrent relay warmup
        mgr._state_path.write_text(json.dumps({
            "runs": {
                f"{today_str}|14:00|backup": {
                    "account_id": "backup", "slot": "14:00", "date": today_str,
                    "status": "in_progress", "ran_at": now_ts - 5, "manual": False,
                },
            },
            "relay_runs": {},
        }), encoding="utf-8")
        r_relay = mgr.run_relay_warmup_check(
            active_account_id="default", active_5h_resets_at=active_reset,
            active_5h_remaining_percent=40, min_remaining_percent=5.0,
        )
        self.assertTrue(r_relay.get("skipped"))
        self.assertEqual(r_relay.get("reason"), "warmup_in_progress")
        self.assertEqual(exec_calls, [])

        # 2. Fresh relay in_progress on backup blocks concurrent scheduled warmup on backup
        mgr._state_path.write_text(json.dumps({
            "runs": {},
            "relay_runs": {
                f"default|{active_reset}": {
                    "relay_key": f"default|{active_reset}", "active_account_id": "default",
                    "target_account_id": "backup", "status": "in_progress",
                    "ran_at": now_ts - 5, "updated_at": now_ts - 5,
                },
            },
        }), encoding="utf-8")
        r_sched = mgr.run_warmup(slot="14:00", manual=False, config_override=cfg, configured_accounts=self.accounts)
        by_acc = {r["account_id"]: r for r in r_sched["results"]}
        self.assertEqual(by_acc["backup"]["status"], "skipped")
        self.assertEqual(by_acc["backup"]["reason"], "relay_in_progress")
        self.assertNotIn(str(self.home_b), exec_calls)

        # 3. Verify backward-compatible DEFAULT_ACCOUNT_ID export on codex_mcp.warmup
        self.assertEqual(warmup.DEFAULT_ACCOUNT_ID, "default")

    def test_pick_warmed_window_candidate_prefers_active_standby_when_active_dormant_with_guardrails(self) -> None:
        now_ts = int(datetime(2027, 1, 2, 4, 0, tzinfo=timezone.utc).timestamp())
        # A (default) reset 12m ago and is dormant; B (backup) was relay-warmed 3h ago and expires in 2h.
        self.pool.set_active_account("default", self.accounts)
        self.pool.record_account_quota(
            "default", primary_remaining=100, primary_used=0, secondary_remaining=73, secondary_used=27,
            resets_at=now_ts - 720, secondary_resets_at=now_ts + 6 * 86400, plan_type="plus", paused=False, reason=None,
        )
        self.pool.record_account_quota(
            "backup", primary_remaining=100, primary_used=0, secondary_remaining=84, secondary_used=16,
            resets_at=now_ts + 2 * 3600, secondary_resets_at=now_ts + 6 * 86400 + 4800, plan_type="plus", paused=False, reason=None,
        )
        self.pool.update_runtime("backup", {"last_checked_at": now_ts - 300})

        # Even with 5H buffer = 0% (drain mode), picks warmed standby B!
        cand = self.pool.pick_warmed_window_candidate(self.accounts, now_ts=now_ts, min_remaining_percent=0.0)
        self.assertIsNotNone(cand)
        self.assertEqual(cand["id"], "backup")
        self.assertEqual(cand["selection_reason"], "warmed_5h_window")
        self.assertEqual(cand["five_hour_resets_at"], now_ts + 2 * 3600)

        # Guardrail 1: If A is still actively ticking (not dormant), never switch early!
        self.pool.record_account_quota(
            "default", primary_remaining=70, primary_used=30, secondary_remaining=73, secondary_used=27,
            resets_at=now_ts + 2 * 3600, secondary_resets_at=now_ts + 6 * 86400, plan_type="plus", paused=False, reason=None,
        )
        self.assertIsNone(self.pool.pick_warmed_window_candidate(self.accounts, now_ts=now_ts, min_remaining_percent=0.0))

        # Restore A dormant; Guardrail 2: Standby with <20m left in 5h window is skipped.
        self.pool.record_account_quota(
            "default", primary_remaining=100, primary_used=0, secondary_remaining=73, secondary_used=27,
            resets_at=now_ts - 720, secondary_resets_at=now_ts + 6 * 86400, plan_type="plus", paused=False, reason=None,
        )
        self.pool.update_runtime("backup", {"resets_at": now_ts + 10 * 60})
        self.assertIsNone(self.pool.pick_warmed_window_candidate(self.accounts, now_ts=now_ts, min_remaining_percent=0.0))

        # Guardrail 3: Standby with low weekly (<15%) is protected.
        self.pool.update_runtime("backup", {"resets_at": now_ts + 2 * 3600, "secondary_remaining_percent": 12, "secondary_used_percent": 88})
        self.assertIsNone(self.pool.pick_warmed_window_candidate(self.accounts, now_ts=now_ts, min_remaining_percent=0.0))

        # Guardrail 4: Active with urgent expiring weekly (<24h & >10% left) stays on active.
        self.pool.update_runtime("backup", {"secondary_remaining_percent": 84, "secondary_used_percent": 16})
        self.pool.update_runtime("default", {"secondary_resets_at": now_ts + 12 * 3600, "secondary_remaining_percent": 40})
        self.assertIsNone(self.pool.pick_warmed_window_candidate(self.accounts, now_ts=now_ts, min_remaining_percent=0.0))

        # Guardrail 5: Manual pin window blocks switch.
        self.pool.update_runtime("default", {"secondary_resets_at": now_ts + 6 * 86400})
        self.pool.mark_manual_switch(now_ts=now_ts)
        self.assertIsNone(self.pool.pick_warmed_window_candidate(self.accounts, now_ts=now_ts, min_remaining_percent=0.0))

    def test_active_only_scheduled_warmup_respects_single_window_and_defers_or_skips(self) -> None:
        now_dt = datetime(2027, 1, 2, 8, 0, tzinfo=timezone.utc)
        now_ts = int(now_dt.timestamp())
        self.pool.set_active_account("default", self.accounts)
        # Active A is dormant; standby B has active 5h window expiring at 10:00 (2h left, before 13:00 next slot).
        self.pool.record_account_quota(
            "default", primary_remaining=100, primary_used=0, secondary_remaining=80, secondary_used=20,
            resets_at=now_ts - 600, secondary_resets_at=now_ts + 6 * 86400, plan_type="plus", paused=False, reason=None,
        )
        self.pool.record_account_quota(
            "backup", primary_remaining=90, primary_used=10, secondary_remaining=85, secondary_used=15,
            resets_at=now_ts + 2 * 3600, secondary_resets_at=now_ts + 6 * 86400, plan_type="plus", paused=False, reason=None,
        )
        cfg = {
            "enabled": True, "times": ["08:00", "13:00"], "account_scope": "active_only",
            "account_ids": [], "relay_enabled": True, "relay_threshold_percent": 50,
        }
        exec_calls: list[str] = []
        preferred_calls: list[str] = []

        def _prefer(target_id: str) -> None:
            preferred_calls.append(target_id)
            self.pool.set_active_account(target_id, self.accounts)

        mgr = warmup.DailyWarmupManager(
            state_dir=self.root, repo_root=self.root, account_pool=self.pool,
            prefs_provider=lambda: {"account_rotation_enabled": True, "daily_warmup": cfg, "codex_accounts": self.accounts},
            warmup_executor=lambda **k: (exec_calls.append(k["codex_home"]) or {"status": "ok", "model": "default", "duration_ms": 5, "error": None}),
            quota_prober=lambda **_k: {
                "available": True,
                "primary": {"used_percent": 0, "remaining_percent": 100, "resets_at": None, "window_minutes": 300},
                "secondary": {"used_percent": 20, "remaining_percent": 80, "resets_at": now_ts + 6 * 86400, "window_minutes": 10080},
                "fetched_at": now_ts,
            },
            on_prefer_active_account=_prefer,
            now_provider=lambda: now_dt,
        )
        res = mgr.run_warmup(slot="08:00", manual=False, config_override=cfg, configured_accounts=self.accounts)
        self.assertEqual(exec_calls, [])
        self.assertEqual(preferred_calls, ["backup"])
        self.assertEqual(self.pool.get_active_account(self.accounts, persist=False)["id"], "backup")
        self.assertEqual(res["results"][0]["status"], "deferred")
        self.assertEqual(res["results"][0]["reason"], "standby_active_5h_window")
        self.assertEqual(res["results"][0]["covered_by_account_id"], "backup")
        state_disk = json.loads(mgr._state_path.read_text(encoding="utf-8"))
        self.assertIn("backup", state_disk["deferred_runs"])
        self.assertEqual(state_disk["deferred_runs"]["backup"]["resets_at"], now_ts + 2 * 3600)

        # Case B: Standby window lasts past 13:00 (e.g. 13:30) -> skipped (no deferred run needed).
        self.pool.set_active_account("default", self.accounts)
        self.pool.update_runtime("backup", {"resets_at": now_ts + 5 * 3600 + 1800})
        # Use a fresh slot day so slot isn't already_ran
        next_day = datetime(2027, 1, 3, 8, 0, tzinfo=timezone.utc)
        next_ts = int(next_day.timestamp())
        self.pool.update_runtime("default", {"resets_at": next_ts - 600})
        self.pool.update_runtime("backup", {"resets_at": next_ts + 4 * 3600 + 59 * 60})
        mgr._now_provider = lambda: next_day
        res_b = mgr.run_warmup(slot="08:00", manual=False, config_override=cfg, configured_accounts=self.accounts)
        self.assertEqual(exec_calls, [])
        self.assertEqual(res_b["results"][0]["status"], "skipped")
        self.assertEqual(res_b["results"][0]["reason"], "standby_active_5h_window")

        # Case C: Standby has <60m remaining (e.g. 30m) -> proceed to warm A normally!
        day3 = datetime(2027, 1, 4, 8, 0, tzinfo=timezone.utc)
        day3_ts = int(day3.timestamp())
        self.pool.set_active_account("default", self.accounts)
        self.pool.update_runtime("default", {"resets_at": day3_ts - 600})
        self.pool.update_runtime("backup", {"resets_at": day3_ts + 30 * 60})
        mgr._now_provider = lambda: day3
        res_c = mgr.run_warmup(slot="08:00", manual=False, config_override=cfg, configured_accounts=self.accounts)
        self.assertEqual(res_c["results"][0]["status"], "ok")
        self.assertEqual(exec_calls, [str(self.home_a)])

        # Case D: account_scope="all" is unaffected and warms dormant A even when B has 3h active window.
        day4 = datetime(2027, 1, 5, 8, 0, tzinfo=timezone.utc)
        day4_ts = int(day4.timestamp())
        self.pool.set_active_account("default", self.accounts)
        self.pool.update_runtime("default", {"resets_at": day4_ts - 600})
        self.pool.update_runtime("backup", {"resets_at": day4_ts + 3 * 3600})
        mgr._now_provider = lambda: day4
        cfg_all = {**cfg, "account_scope": "all"}
        exec_calls.clear()
        res_d = mgr.run_warmup(slot="08:00", manual=False, config_override=cfg_all, configured_accounts=self.accounts)
        by_acc_d = {r["account_id"]: r for r in res_d["results"]}
        self.assertEqual(by_acc_d["default"]["status"], "ok")
        self.assertIn(str(self.home_a), exec_calls)

    def test_active_only_post_reset_cancels_when_pool_already_has_active_window_or_inactive(self) -> None:
        now_dt = datetime(2027, 1, 2, 10, 35, tzinfo=timezone.utc)
        now_ts = int(now_dt.timestamp())
        self.pool.set_active_account("default", self.accounts)
        # Active A just reset (dormant), while standby B was relay-warmed and still has 3h left.
        self.pool.record_account_quota(
            "default", primary_remaining=100, primary_used=0, secondary_remaining=80, secondary_used=20,
            resets_at=now_ts - 120, secondary_resets_at=now_ts + 6 * 86400, plan_type="plus", paused=False, reason=None,
        )
        self.pool.record_account_quota(
            "backup", primary_remaining=100, primary_used=0, secondary_remaining=85, secondary_used=15,
            resets_at=now_ts + 3 * 3600, secondary_resets_at=now_ts + 6 * 86400, plan_type="plus", paused=False, reason=None,
        )
        self.pool.update_runtime("backup", {"last_checked_at": now_ts - 600})
        cfg = {
            "enabled": True, "times": ["08:00", "13:00"], "account_scope": "active_only",
            "account_ids": [], "relay_enabled": True, "relay_threshold_percent": 50,
        }
        exec_calls: list[str] = []
        mgr = warmup.DailyWarmupManager(
            state_dir=self.root, repo_root=self.root, account_pool=self.pool,
            prefs_provider=lambda: {"daily_warmup": cfg, "codex_accounts": self.accounts},
            warmup_executor=lambda **k: (exec_calls.append(k["codex_home"]) or {"status": "ok", "model": "default", "duration_ms": 5, "error": None}),
            quota_prober=lambda **_k: {
                "available": True,
                "primary": {"used_percent": 0, "remaining_percent": 100, "resets_at": None, "window_minutes": 300},
                "secondary": {"used_percent": 20, "remaining_percent": 80, "resets_at": now_ts + 6 * 86400, "window_minutes": 10080},
                "fetched_at": now_ts,
            },
            now_provider=lambda: now_dt,
        )
        mgr._state_path.write_text(json.dumps({
            "runs": {},
            "deferred_runs": {
                "default": {
                    "account_id": "default", "date": "2027-01-02", "source_slot": "08:00",
                    "resets_at": now_ts - 120, "run_at": now_ts - 60, "target_hhmm": "10:34",
                    "next_slot_ts": now_ts + 2 * 3600 + 25 * 60, "created_at": now_ts - 3600,
                    "status": "pending", "retries": 0,
                },
            },
            "relay_runs": {},
        }), encoding="utf-8")

        res = mgr.run_due_post_reset(config_override=cfg, configured_accounts=self.accounts)
        self.assertEqual(exec_calls, [])
        self.assertEqual(res["results"][0]["status"], "skipped")
        self.assertEqual(res["results"][0]["reason"], "pool_already_has_active_5h_window")
        self.assertEqual(res["results"][0]["covered_by_account_id"], "backup")

        # Case B: If active switched to backup while default had a pending deferred_run, default is pruned and never warmed!
        self.pool.set_active_account("backup", self.accounts)
        self.pool.update_runtime("backup", {"resets_at": now_ts - 600})
        mgr._state_path.write_text(json.dumps({
            "runs": {},
            "deferred_runs": {
                "default": {
                    "account_id": "default", "date": "2027-01-02", "source_slot": "08:00",
                    "resets_at": now_ts - 120, "run_at": now_ts - 60, "target_hhmm": "10:34",
                    "next_slot_ts": now_ts + 2 * 3600 + 25 * 60, "created_at": now_ts - 3600,
                    "status": "pending", "retries": 0,
                },
            },
            "relay_runs": {},
        }), encoding="utf-8")
        res_inactive = mgr.run_due_post_reset(config_override=cfg, configured_accounts=self.accounts)
        self.assertTrue(res_inactive["skipped"])
        self.assertEqual(exec_calls, [])

    def test_relay_warmup_dedupes_1s_jitter_and_legacy_exact_key(self) -> None:
        now_dt = datetime(2027, 1, 2, 1, 0, tzinfo=timezone.utc)
        now_ts = int(now_dt.timestamp())
        active_reset = now_ts + 3 * 3600 + 17  # odd second
        self.pool.set_active_account("default", self.accounts)
        self.pool.record_account_quota(
            "default", primary_remaining=47, primary_used=53, secondary_remaining=80, secondary_used=20,
            resets_at=active_reset - 1, secondary_resets_at=now_ts + 6 * 86400, plan_type="plus", paused=False, reason=None,
        )
        cfg = {
            "enabled": True, "times": ["08:00", "13:00"], "account_scope": "active_only",
            "account_ids": [], "relay_enabled": True, "relay_threshold_percent": 50,
        }
        probe_calls: list[str] = []
        mgr = warmup.DailyWarmupManager(
            state_dir=self.root, repo_root=self.root, account_pool=self.pool,
            prefs_provider=lambda: {"account_rotation_enabled": True, "daily_warmup": cfg, "codex_accounts": self.accounts},
            quota_prober=lambda **k: (probe_calls.append(k["codex_home"]) or None),
            now_provider=lambda: now_dt,
        )
        # Pre-seed legacy exact-second key 1 second away from active_reset - 1!
        mgr._state_path.write_text(json.dumps({
            "runs": {},
            "relay_runs": {
                f"default|{active_reset}": {
                    "relay_key": f"default|{active_reset}",
                    "active_account_id": "default",
                    "active_5h_resets_at": active_reset,
                    "target_account_id": "backup",
                    "status": "ok",
                    "ran_at": now_ts - 120,
                    "updated_at": now_ts - 110,
                },
            },
        }), encoding="utf-8")

        res = mgr.run_relay_warmup_check(
            active_account_id="default",
            active_5h_resets_at=active_reset - 1,
            active_5h_remaining_percent=47,
            min_remaining_percent=0.0,
        )
        self.assertTrue(res.get("skipped"))
        self.assertEqual(res.get("reason"), "already_ran")
        self.assertEqual(probe_calls, [])

    def test_20s_tick_runs_even_when_warmup_disabled_and_caches_recent_ok_and_preturn_0ms_switch(self) -> None:
        import os
        import time
        from codex_mcp.client import CodexAppServerClient

        now_dt = datetime(2027, 1, 2, 4, 0, tzinfo=timezone.utc)
        now_ts = int(now_dt.timestamp())

        # 1. _check_due_slots_once invokes on_prefer_active_account(None) even when daily_warmup.enabled=False!
        tick_calls: list[str | None] = []
        disabled_cfg = {
            "enabled": False, "times": ["08:00"], "account_scope": "active_only",
            "account_ids": [], "relay_enabled": True, "relay_threshold_percent": 50,
        }
        mgr = warmup.DailyWarmupManager(
            state_dir=self.root, repo_root=self.root, account_pool=self.pool,
            prefs_provider=lambda: {"daily_warmup": disabled_cfg, "codex_accounts": self.accounts},
            on_prefer_active_account=lambda target: tick_calls.append(target),
            now_provider=lambda: now_dt,
        )
        mgr._check_due_slots_once()
        self.assertEqual(tick_calls, [None])

        # 2. get_recent_ok_ran_at hits mtime/size cache without re-reading disk, and refreshes on file update.
        mgr._state_path.write_text(json.dumps({
            "runs": {},
            "relay_runs": {
                "default|1000": {
                    "target_account_id": "backup", "status": "ok", "ran_at": now_ts - 1800,
                },
            },
        }), encoding="utf-8")
        with mock.patch.object(mgr, "_load_state_unlocked", wraps=mgr._load_state_unlocked) as spy_load:
            self.assertEqual(mgr.get_recent_ok_ran_at("backup", now_ts=now_ts), now_ts - 1800)
            self.assertEqual(mgr.get_recent_ok_ran_at("backup", now_ts=now_ts), now_ts - 1800)
            self.assertEqual(spy_load.call_count, 1)
            # Mutate file size/mtime -> cache invalidates and reloads.
            mgr._state_path.write_text(json.dumps({
                "runs": {},
                "relay_runs": {
                    "default|1000": {
                        "target_account_id": "backup", "status": "ok", "ran_at": now_ts - 600,
                    },
                    "extra_pad": {"note": "change_size"},
                },
            }), encoding="utf-8")
            self.assertEqual(mgr.get_recent_ok_ran_at("backup", now_ts=now_ts), now_ts - 600)
            self.assertEqual(spy_load.call_count, 2)

        # 3. End-to-end 0ms pre-turn switch inside CodexAppServerClient._ensure_codex_enabled
        #    (both sync call and async job excluding itself, while honoring pinned & concurrent work guards).
        state_dir = self.root / "client_preturn"
        state_dir.mkdir(parents=True, exist_ok=True)
        telemetry_file = state_dir / "telemetry.json"
        sidebar_file = state_dir / "sidebar.json"
        prefs_file = state_dir / "codex-mcp-dev-prefs.json"
        prefs_file.write_text(json.dumps({
            "schema_version": 4,
            "codex_enabled": True,
            "account_rotation_enabled": True,
            "quota_guard_5h_min_remaining_percent": 0,
            "codex_accounts": self.accounts,
        }), encoding="utf-8")
        with mock.patch.dict(os.environ, {
            "CODEX_TELEMETRY_FILE": str(telemetry_file),
            "CODEX_SIDEBAR_STATE_FILE": str(sidebar_file),
        }, clear=False):
            client = CodexAppServerClient()
            try:
                client.warmup_manager.stop_scheduler()
                if client.warmup_manager._thread is not None:
                    client.warmup_manager._thread.join(timeout=2.0)
                now_real = int(time.time())
                client.account_pool.set_active_account("default", self.accounts)
                client.account_pool.record_account_quota(
                    "default", primary_remaining=100, primary_used=0, secondary_remaining=75, secondary_used=25,
                    resets_at=now_real - 600, secondary_resets_at=now_real + 6 * 86400, plan_type="plus", paused=False, reason=None,
                )
                client.account_pool.record_account_quota(
                    "backup", primary_remaining=100, primary_used=0, secondary_remaining=85, secondary_used=15,
                    resets_at=now_real + 2 * 3600, secondary_resets_at=now_real + 6 * 86400, plan_type="plus", paused=False, reason=None,
                )
                client.account_pool.update_runtime("backup", {"last_checked_at": now_real - 300})

                # 3a. Pinned call MUST NOT switch global active account.
                with mock.patch.object(client, "evaluate_quota_guard", return_value={"paused": False}):
                    client._ensure_codex_enabled(client.get_prefs(), account_id="default")
                self.assertEqual(client.account_pool.get_active_account(self.accounts, persist=False)["id"], "default")

                # 3b. Async job entering _ensure_codex_enabled (only itself registered as running) switches in 0ms!
                job_self = client.job_manager.create_job("codex_start_task", for_worker=True)
                client._job_context.job = job_self
                try:
                    with mock.patch.object(client, "evaluate_quota_guard", return_value={"paused": False}):
                        client._ensure_codex_enabled(client.get_prefs())
                finally:
                    client._job_context.job = None
                    client.job_manager.release_worker(job_self)
                    client.job_manager.complete(job_self, {})
                self.assertEqual(client.account_pool.get_active_account(self.accounts, persist=False)["id"], "backup")

                # 3c. If another concurrent job is already running, MUST NOT switch!
                client.account_pool.set_active_account("default", self.accounts)
                client.account_pool._state["last_auto_rotated_at"] = 0
                client.account_pool._state["manual_pin_until"] = 0
                other_job = client.job_manager.create_job("codex_start_task", for_worker=True)
                try:
                    with mock.patch.object(client, "evaluate_quota_guard", return_value={"paused": False}):
                        client._ensure_codex_enabled(client.get_prefs())
                finally:
                    client.job_manager.release_worker(other_job)
                    client.job_manager.complete(other_job, {})
                self.assertEqual(client.account_pool.get_active_account(self.accounts, persist=False)["id"], "default")
            finally:
                client.shutdown()


if __name__ == "__main__":
    unittest.main()
