from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from codex_mcp import agy_tools
from codex_mcp.agy.service import AgyService
from codex_mcp.agy.warmup import (
    AgyWarmupManager,
    normalize_agy_warmup_config,
    run_agy_primary_warmup_ping,
    sync_agy_os_schedule,
)
from codex_mcp.schedule_detector import (
    detect_agy_external_schedules,
    detect_codex_external_schedules,
    parse_cron_schedule,
    parse_rrule_schedule,
)
from codex_mcp.warmup import DailyWarmupManager


class ScheduleDetectorTests(unittest.TestCase):
    def test_cron_and_rrule_parsing(self) -> None:
        self.assertEqual(parse_cron_schedule("CRON_TZ=Asia/Shanghai 0 8 * * *"), ("每日 08:00", True))
        self.assertEqual(parse_cron_schedule("CRON_TZ=UTC 30 9 * * 1-5"), ("工作日 09:30", True))
        self.assertEqual(parse_cron_schedule("CRON_TZ=Asia/Shanghai 30 9 14,28 1,2 *"), ("1,2月14,28日 09:30", False))
        self.assertEqual(
            parse_rrule_schedule("RRULE:FREQ=WEEKLY;BYHOUR=9;BYMINUTE=30;BYDAY=SU,MO,TU,WE,TH,FR,SA"),
            ("每日 09:30", True),
        )
        self.assertEqual(
            parse_rrule_schedule("RRULE:FREQ=WEEKLY;BYHOUR=8;BYMINUTE=0;BYDAY=MO,TU,WE,TH,FR"),
            ("工作日 08:00", True),
        )
        self.assertEqual(
            parse_rrule_schedule("RRULE:FREQ=WEEKLY;BYHOUR=10;BYMINUTE=0;BYDAY=MO"),
            ("每周一 10:00", False),
        )

    def test_detect_agy_external_schedules_live_rpc_and_fallback(self) -> None:
        fake_client = mock.Mock()
        fake_client.rpc.return_value = {
            "sidecars": [
                {
                    "sidecarId": "daily-morning-greeting",
                    "config": {
                        "builtin": "schedule",
                        "displayName": "Daily Morning Greeting",
                        "args": ["CRON_TZ=Asia/Shanghai 0 8 * * *", "agentapi", "new-conversation", "--", "hi"],
                    },
                    "status": "SIDECAR_STATUS_RUNNING",
                    "userConfig": {"enabled": True},
                },
                {
                    "sidecarId": "monthly-reminder",
                    "config": {
                        "builtin": "schedule",
                        "displayName": "Monthly Reminder",
                        "args": ["CRON_TZ=Asia/Shanghai 30 9 14,28 1,2 *", "agentapi", "new-conversation", "--", "x"],
                    },
                    "status": "SIDECAR_STATUS_RUNNING",
                    "userConfig": {"enabled": True},
                },
                {
                    "sidecarId": "swarm/swarm_board",
                    "config": {"command": "node", "displayName": "Swarm"},
                    "status": "SIDECAR_STATUS_RUNNING",
                    "userConfig": {"enabled": True},
                },
            ]
        }
        live = detect_agy_external_schedules(connect_host_fn=lambda: fake_client)
        self.assertEqual(live["source"], "live_rpc")
        self.assertEqual(live["total_count"], 2)
        self.assertEqual(live["active_count"], 2)
        self.assertEqual(live["daily_active_count"], 1)
        self.assertTrue(live["warmup_redundant"])
        self.assertEqual(live["tasks"][0]["name"], "Daily Morning Greeting")
        self.assertEqual(live["tasks"][0]["schedule_label"], "每日 08:00")

        # Fallback to disk when host RPC fails.
        with tempfile.TemporaryDirectory() as tmp:
            cfg_dir = Path(tmp)
            sc_dir = cfg_dir / "sidecars" / "morning-check"
            sc_dir.mkdir(parents=True)
            (sc_dir / "sidecar.json").write_text(
                json.dumps({
                    "builtin": "schedule",
                    "display_name": "Morning Check",
                    "args": ["CRON_TZ=Asia/Shanghai 15 8 * * *", "agentapi", "new-conversation", "--", "check"],
                }),
                encoding="utf-8",
            )
            fallback = detect_agy_external_schedules(
                connect_host_fn=mock.Mock(side_effect=RuntimeError("offline")),
                config_dir=cfg_dir,
            )
            self.assertEqual(fallback["source"], "config_fallback")
            self.assertEqual(fallback["total_count"], 1)
            self.assertFalse(fallback["warmup_redundant"])
            self.assertIsNone(fallback["tasks"][0]["enabled"])
            self.assertEqual(fallback["tasks"][0]["schedule_label"], "每日 08:15")

    def test_detect_codex_external_schedules_automations_and_windows_tasks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home_a = Path(tmp) / "codex_a"
            home_b = Path(tmp) / "codex_b"
            (home_a / "automations" / "paused_job").mkdir(parents=True)
            (home_a / "automations" / "paused_job" / "automation.toml").write_text(
                'version = 1\nid = "paused_job"\nname = "每日巡检"\nstatus = "PAUSED"\n'
                'rrule = "RRULE:FREQ=WEEKLY;BYHOUR=9;BYMINUTE=30;BYDAY=SU,MO,TU,WE,TH,FR,SA"\n',
                encoding="utf-8",
            )
            (home_b / "automations" / "active_job").mkdir(parents=True)
            (home_b / "automations" / "active_job" / "automation.toml").write_text(
                'version = 1\nid = "active_job"\nname = "Daily Digest"\nstatus = "ACTIVE"\n'
                'rrule = "RRULE:FREQ=DAILY;BYHOUR=8;BYMINUTE=0"\n',
                encoding="utf-8",
            )
            fake_schtasks = mock.Mock(
                return_value=subprocess.CompletedProcess(
                    args=["schtasks"],
                    returncode=0,
                    stdout=(
                        '"\\AGYCodexHub-DailyWarmup-0800","21/12/2026 08:00","Ready"\n'
                        '"\\AGYCodexHub-AgyWarmup-0800","21/12/2026 08:00","Ready"\n'
                        '"\\CustomCodexSync","21/12/2026 09:00","Ready"\n'
                    ),
                    stderr="",
                )
            )
            accounts = [
                {"id": "a", "label": "A", "codex_home": str(home_a), "enabled": True},
                {"id": "b", "label": "B", "codex_home": str(home_b), "enabled": True},
            ]
            detected = detect_codex_external_schedules(accounts, include_os_tasks=True, schtasks_runner=fake_schtasks)
            self.assertEqual(detected["total_count"], 3)
            self.assertEqual(detected["active_count"], 2)
            self.assertEqual(detected["daily_active_count"], 2)
            self.assertTrue(detected["warmup_redundant"])
            names = [item["name"] for item in detected["tasks"]]
            self.assertIn("Daily Digest", names)
            self.assertIn("CustomCodexSync", names)
            self.assertNotIn("AGYCodexHub-DailyWarmup-0800", names)
            self.assertNotIn("AGYCodexHub-AgyWarmup-0800", names)

            # Paused-only account must NOT mark warmup_redundant=True.
            paused_only = detect_codex_external_schedules(
                [{"id": "a", "label": "A", "codex_home": str(home_a), "enabled": True}],
                include_os_tasks=False,
            )
            self.assertEqual(paused_only["total_count"], 1)
            self.assertEqual(paused_only["active_count"], 0)
            self.assertFalse(paused_only["warmup_redundant"])

            # Empty codex_home (default account) resolves via CODEX_HOME env / ~/.codex.
            with mock.patch.dict("os.environ", {"CODEX_HOME": str(home_b)}):
                default_env = detect_codex_external_schedules(
                    [{"id": "default", "label": "Default", "codex_home": "", "enabled": True}],
                    include_os_tasks=False,
                )
            self.assertEqual(default_env["daily_active_count"], 1)
            self.assertTrue(default_env["warmup_redundant"])


class AgyPrimaryWarmupTests(unittest.TestCase):
    def test_normalize_and_sync_os_schedule(self) -> None:
        self.assertEqual(
            normalize_agy_warmup_config({"enabled": True, "times": ["13:00", "08:00", "08:00"]}, strict=True),
            {"enabled": True, "times": ["08:00", "13:00"]},
        )
        with self.assertRaises(ValueError):
            normalize_agy_warmup_config({"enabled": True, "times": ["25:99"]}, strict=True)

        calls: list[list[str]] = []

        def fake_runner(args: list[str]) -> subprocess.CompletedProcess[str]:
            calls.append(args)
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sync_on = sync_agy_os_schedule(
                {"enabled": True, "times": ["08:00", "13:00"]},
                data_dir=root,
                repo_root=root,
                tracked_tasks=["AGYCodexHub-AgyWarmup-0700"],
                runner=fake_runner,
            )
            self.assertTrue(sync_on["ok"])
            self.assertEqual(sync_on["mode"], "windows_schtasks")
            self.assertEqual(sync_on["tasks"], ["AGYCodexHub-AgyWarmup-0800", "AGYCodexHub-AgyWarmup-1300"])
            self.assertTrue(any("/Delete" in c and "AGYCodexHub-AgyWarmup-0700" in c for c in calls))

    def test_primary_warmup_ping_creates_and_archives_without_switching(self) -> None:
        rpc_calls: list[tuple[str, dict]] = []

        class FakeHost:
            def rpc(self, method, body=None, timeout_sec=8.0):
                if method == "GetUserStatus":
                    return {"userStatus": {"email": "primary@example.test"}}
                return {}

            def call_product_service(self, path, body=None, timeout_sec=8.0):
                rpc_calls.append((path, dict(body or {})))
                if path.endswith("CreateConversation"):
                    return {"conversation": {"id": "conv-warmup-1"}}
                return {"conversation": {"id": "conv-warmup-1", "annotations": {"archived": True}}}

        res = run_agy_primary_warmup_ping(connect_host_fn=lambda: FakeHost())
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["account_email"], "primary@example.test")
        self.assertEqual(res["conversation_id"], "conv-warmup-1")
        self.assertEqual(len(rpc_calls), 2)
        self.assertTrue(rpc_calls[0][0].endswith("CreateConversation"))
        self.assertEqual(rpc_calls[0][1]["model"], "flash")
        self.assertTrue(rpc_calls[1][0].endswith("UpdateConversation"))
        self.assertEqual(rpc_calls[1][1]["annotations"], {"archived": True})

        offline = run_agy_primary_warmup_ping(connect_host_fn=mock.Mock(side_effect=RuntimeError("no daemon")))
        self.assertEqual(offline["status"], "desktop_offline")

    def test_agy_warmup_manager_dedup_and_agy_tool_boundary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            ping_count = 0

            def fake_ping():
                nonlocal ping_count
                ping_count += 1
                return {
                    "status": "ok",
                    "account_email": "main@example.test",
                    "conversation_id": f"conv-{ping_count}",
                    "duration_ms": 42,
                    "error": None,
                }

            fake_ext = {
                "checked_at": 1_800_000_000,
                "source": "live_rpc",
                "total_count": 1,
                "active_count": 1,
                "daily_active_count": 1,
                "warmup_redundant": True,
                "tasks": [{
                    "id": "morning",
                    "name": "Morning Greeting",
                    "source": "antigravity_automation",
                    "enabled": True,
                    "running": True,
                    "schedule_label": "每日 08:00",
                    "covers_daily": True,
                }],
            }
            mgr = AgyWarmupManager(
                data_dir=data_dir,
                ping_executor=fake_ping,
                external_detector=lambda: fake_ext,
                os_syncer=lambda cfg, **_k: {"ok": True, "mode": "in_process_only", "synced_at": 1, "tasks": [], "error": None},
                now_provider=lambda: datetime(2026, 12, 20, 8, 1),
            )
            st = mgr.configure({"enabled": True, "times": ["08:00", "13:00"]})
            self.assertTrue(st["config"]["enabled"])
            self.assertEqual(st["next_slot"], "13:00")
            self.assertTrue(st["external_schedules"]["warmup_redundant"])

            # Scheduled due check fires once, second check is deduplicated.
            mgr._check_due_slots_once()
            mgr._check_due_slots_once()
            self.assertEqual(ping_count, 1)

            # Manual run bypasses daily dedup.
            manual = mgr.run_warmup(manual=True)
            self.assertTrue(manual["ok"])
            self.assertEqual(ping_count, 2)

            # Verify MCP tool schema boundary (`agy-app-warmup` & `agy-app-overview`).
            svc = AgyService(data_dir=data_dir, warmup_manager=mgr)
            self.addCleanup(svc.close)

            class FakeBridge:
                def call(self, method, args):
                    return svc.call(method, args)

            reply, release = agy_tools.call_tool(
                "agy-app-warmup",
                {"action": "configure", "enabled": False, "times": ["08:00"]},
                busy=False,
                bridge=FakeBridge(),
            )
            self.assertIsNone(release)
            sc = reply["structuredContent"]
            self.assertTrue(sc["ok"])
            self.assertFalse(sc["warmup"]["config"]["enabled"])
            self.assertTrue(sc["warmup"]["external_schedules"]["warmup_redundant"])

            # Invalid time length rejected by schema boundary.
            with self.assertRaises(ValueError):
                agy_tools.call_tool(
                    "agy-app-warmup",
                    {"action": "configure", "times": ["bad"]},
                    busy=False,
                    bridge=FakeBridge(),
                )

    def test_agy_warmup_defers_active_5h_window_and_respects_account_switch(self) -> None:
        from datetime import timezone

        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            tz = timezone.utc
            now_box = [datetime(2026, 12, 28, 13, 0, tzinfo=tz)]
            reset_1646 = int(datetime(2026, 12, 28, 16, 46, tzinfo=tz).timestamp())
            ping_count = 0
            host_snap: dict = {
                "ok": True,
                "email": "primary@example.test",
                "snapshot": {
                    "pools": [
                        {
                            "poolKey": "shared_gemini_main",
                            "buckets": [
                                {
                                    "windowKey": "5h",
                                    "remainingFraction": 0.4,
                                    "resetAtMs": reset_1646 * 1000,
                                    "isResetPassed": False,
                                }
                            ],
                        }
                    ]
                },
            }

            def fake_ping():
                nonlocal ping_count
                ping_count += 1
                return {
                    "status": "ok",
                    "account_email": host_snap["email"],
                    "conversation_id": f"conv-post-{ping_count}",
                    "duration_ms": 25,
                    "error": None,
                }

            mgr = AgyWarmupManager(
                data_dir=data_dir,
                ping_executor=fake_ping,
                quota_reader=lambda: host_snap,
                external_detector=lambda: {"checked_at": 1, "source": "none", "total_count": 0, "active_count": 0, "daily_active_count": 0, "warmup_redundant": False, "tasks": []},
                os_syncer=lambda cfg, **_k: {"ok": True, "mode": "in_process_only", "synced_at": 1, "tasks": [], "error": None},
                now_provider=lambda: now_box[0],
            )
            mgr.configure({"enabled": True, "times": ["08:00", "13:00"]})

            # At 13:00, active 5h window resets at 16:46 -> defer to 16:47 without pinging.
            res = mgr.run_warmup(slot="13:00", manual=False)
            self.assertTrue(res["ok"])
            self.assertTrue(res.get("deferred"))
            self.assertEqual(ping_count, 0)
            st = mgr.get_status()
            self.assertIsNotNone(st["pending_post_reset"])
            self.assertEqual(st["pending_post_reset"]["target_hhmm"], "16:47")

            # Verify AGY MCP contract projection includes pending_post_reset cleanly.
            svc = AgyService(data_dir=data_dir, warmup_manager=mgr)
            self.addCleanup(svc.close)

            class FakeBridge:
                def call(self, method, args):
                    return svc.call(method, args)

            tool_res, _ = agy_tools.call_tool("agy-app-warmup", {"action": "status"}, busy=False, bridge=FakeBridge())
            self.assertEqual(tool_res["structuredContent"]["warmup"]["pending_post_reset"]["target_hhmm"], "16:47")

            # At 16:47, if primary account switched to another email, safely skip without pinging!
            now_box[0] = datetime(2026, 12, 28, 16, 47, tzinfo=tz)
            host_snap["email"] = "other@example.test"
            host_snap["snapshot"]["pools"][0]["buckets"][0]["isResetPassed"] = True
            r_changed = mgr.run_due_post_reset()
            self.assertTrue(r_changed["skipped"])
            self.assertEqual(r_changed["reason"], "account_changed")
            self.assertEqual(ping_count, 0)
            self.assertIsNone(mgr.get_status()["pending_post_reset"])

            # Next day at 13:00, defer again, keep same account, and fire once at 16:47!
            now_box[0] = datetime(2026, 12, 29, 13, 0, tzinfo=tz)
            next_reset = int(datetime(2026, 12, 29, 16, 46, tzinfo=tz).timestamp())
            host_snap["email"] = "primary@example.test"
            host_snap["snapshot"]["pools"][0]["buckets"][0] = {
                "windowKey": "5h",
                "remainingFraction": 0.5,
                "resetAtMs": next_reset * 1000,
                "isResetPassed": False,
            }
            self.assertTrue(mgr.run_warmup(slot="13:00", manual=False).get("deferred"))
            now_box[0] = datetime(2026, 12, 29, 16, 47, tzinfo=tz)
            host_snap["snapshot"]["pools"][0]["buckets"][0]["isResetPassed"] = True
            r_fire = mgr.run_due_post_reset()
            self.assertTrue(r_fire["ok"])
            self.assertFalse(r_fire["skipped"])
            self.assertEqual(ping_count, 1)
            self.assertEqual(r_fire["run"]["deferred_from"], "13:00")
            self.assertIsNone(mgr.get_status()["pending_post_reset"])

    def test_codex_warmup_status_includes_external_schedules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            codex_home = root / "codex_home"
            (codex_home / "automations" / "job1").mkdir(parents=True)
            (codex_home / "automations" / "job1" / "automation.toml").write_text(
                'version = 1\nid = "job1"\nname = "Daily Codex Check"\nstatus = "ACTIVE"\n'
                'rrule = "RRULE:FREQ=DAILY;BYHOUR=8;BYMINUTE=0"\n',
                encoding="utf-8",
            )
            mgr = DailyWarmupManager(state_dir=root, repo_root=root)
            st = mgr.get_status(
                config={"enabled": False, "times": ["08:00"], "account_scope": "all", "account_ids": []},
                configured_accounts=[{"id": "default", "label": "Default", "codex_home": str(codex_home), "enabled": True}],
            )
            ext = st.get("external_schedules")
            self.assertIsInstance(ext, dict)
            self.assertTrue(ext["warmup_redundant"])
            self.assertEqual(ext["daily_active_count"], 1)
            self.assertEqual(ext["tasks"][0]["name"], "Daily Codex Check")


if __name__ == "__main__":
    unittest.main()
