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
        })
        # Legacy single `time` field still migrates cleanly
        legacy = warmup.normalize_daily_warmup_config({"enabled": True, "time": "07:30"})
        self.assertEqual(legacy["times"], ["07:30"])
        # Strict validation rejects bad times and >6 slots
        with self.assertRaises(ValueError):
            warmup.normalize_daily_warmup_config({"enabled": True, "times": ["25:00"]}, strict=True)
        with self.assertRaises(ValueError):
            warmup.normalize_daily_warmup_config(
                {"enabled": True, "times": ["07:00", "08:00", "09:00", "10:00", "11:00", "12:00", "13:00"]},
                strict=True,
            )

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


if __name__ == "__main__":
    unittest.main()
