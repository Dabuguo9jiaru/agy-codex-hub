"""Unit tests for daily multi-slot minimal-token Codex warmup scheduler & OS task sync."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import tempfile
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
        fixed_now = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)

        def fake_exec(*, codex_exe: str, codex_home: str, model=None, timeout_sec=90.0):
            executed.append(codex_home)
            return {"status": "ok", "model": "default", "duration_ms": 120, "error": None}

        def fake_probe(*, codex_exe: str, codex_home: str, timeout_sec=15.0):
            probed_homes.append(codex_home)
            return {
                "available": True,
                "mode": "chatgpt_official",
                "primary": {"used_percent": 1, "remaining_percent": 99, "window_minutes": 300, "resets_at": 1797760000},
                "secondary": {"used_percent": 1, "remaining_percent": 99, "window_minutes": 10080, "resets_at": 1798346000},
                "fetched_at": 1797742000,
            }

        cfg = {"enabled": True, "times": ["08:00", "13:00"], "account_scope": "all", "account_ids": []}
        mgr = warmup.DailyWarmupManager(
            state_dir=self.root,
            repo_root=self.root,
            account_pool=self.pool,
            warmup_executor=fake_exec,
            quota_prober=fake_probe,
            now_provider=lambda: fixed_now,
        )

        # First scheduled run at 08:00 executes both accounts and updates quota pool
        res1 = mgr.run_warmup(slot="08:00", manual=False, config_override=cfg, configured_accounts=self.accounts)
        self.assertTrue(res1["ok"])
        self.assertEqual(len(executed), 2)
        self.assertEqual(len(probed_homes), 2)
        self.assertEqual(self.pool.get_runtime("default")["resets_at"], 1797760000)
        self.assertEqual(self.pool.get_runtime("backup")["resets_at"], 1797760000)

        # Second scheduled trigger for SAME slot 08:00 on SAME day is deduplicated (zero extra calls!)
        res2 = mgr.run_warmup(slot="08:00", manual=False, config_override=cfg, configured_accounts=self.accounts)
        self.assertTrue(res2["ok"])
        self.assertEqual(len(executed), 2)
        self.assertTrue(all(r["status"] == "already_ran" for r in res2["results"]))

        # Different slot 13:00 on the same day DOES run cleanly
        res3 = mgr.run_warmup(slot="13:00", manual=False, config_override=cfg, configured_accounts=self.accounts)
        self.assertTrue(res3["ok"])
        self.assertEqual(len(executed), 4)

        # Selected scope only runs chosen account
        sel_cfg = {"enabled": True, "times": ["18:00"], "account_scope": "selected", "account_ids": ["backup"]}
        res4 = mgr.run_warmup(slot="18:00", manual=False, config_override=sel_cfg, configured_accounts=self.accounts)
        self.assertTrue(res4["ok"])
        self.assertEqual(len(executed), 5)
        self.assertEqual(executed[-1], str(self.home_b))

        status = mgr.get_status(config=sel_cfg, configured_accounts=self.accounts)
        self.assertEqual(status["target_account_ids"], ["backup"])
        self.assertEqual(status["next_slot"], "18:00")
        self.assertIn("backup", status["today_by_account"])


if __name__ == "__main__":
    unittest.main()
