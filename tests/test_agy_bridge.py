from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock

import run_server
from codex_mcp import CodexAppServerClient, agy_bridge, agy_tools
from codex_mcp.agy.host_api import (
    LocalHostClient, create_conversation_with_prompt, detect_quota_block, get_conversation,
    resolve_sidecar_env_connection,
)
from codex_mcp.agy_bridge import AgyBridge


def message(tool, **args):
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": f"agy-app-{tool}", "arguments": args,
    }}


class TestHostConversation(unittest.TestCase):
    def test_sidecar_prefers_ipv4_http_unless_scheme_specified(self):
        for addr, origins in (
            ("localhost:4567", ["http://127.0.0.1:4567", "https://127.0.0.1:4567"]),
            ("https://localhost:4567", ["https://127.0.0.1:4567"]),
            ("http://localhost:4567", ["http://127.0.0.1:4567"]),
        ):
            with self.subTest(addr=addr):
                conn = resolve_sidecar_env_connection({"ANTIGRAVITY_LS_ADDRESS": addr, "ANTIGRAVITY_CSRF_TOKEN": "t"})
                self.assertEqual(conn["origins"], origins)

    def test_create_never_retries_ambiguous_failure_but_get_can_retry(self):
        post = mock.Mock(side_effect=[
            TimeoutError(),
            TimeoutError(),
            {"conversation": {"id": "source"}},
            {"conversation": {"id": "resumed-1"}},
        ])
        client = LocalHostClient("http://127.0.0.1:1", "t", fallback_origin="https://127.0.0.1:2", post_fn=post)
        self.assertFalse(create_conversation_with_prompt("continue", client=client)["launched"])
        post.assert_called_once()
        self.assertEqual(post.call_args.args[1], "/product.v1.ConversationService/CreateConversation")
        self.assertEqual(get_conversation(client, "source")["id"], "source")
        # Successful read fallback promotes working origin so subsequent non-retried CreateConversation succeeds.
        self.assertEqual(client.origin, "https://127.0.0.1:2")
        self.assertIsNone(client.fallback_origin)
        created = create_conversation_with_prompt("continue", client=client)
        self.assertTrue(created["launched"])
        self.assertEqual(created["conversation_id"], "resumed-1")
        self.assertEqual(
            [c.args[0] for c in post.call_args_list],
            ["http://127.0.0.1:1", "http://127.0.0.1:1", "https://127.0.0.1:2", "https://127.0.0.1:2"],
        )

    def test_rpc_fallback_promotes_origin_for_create_conversation(self):
        post = mock.Mock(side_effect=[
            ConnectionRefusedError(),
            {"userStatus": {"email": "new@example.test"}},
            {"conversation": {"id": "resumed-rpc"}},
        ])
        client = LocalHostClient("https://127.0.0.1:1", "t", fallback_origin="http://127.0.0.1:2", post_fn=post)
        self.assertEqual(client.rpc("GetUserStatus", {})["userStatus"]["email"], "new@example.test")
        self.assertEqual(client.origin, "http://127.0.0.1:2")
        self.assertIsNone(client.fallback_origin)
        created = create_conversation_with_prompt("continue", client=client)
        self.assertTrue(created["launched"])
        self.assertEqual(created["conversation_id"], "resumed-rpc")
        self.assertEqual(
            [c.args[0] for c in post.call_args_list],
            ["https://127.0.0.1:1", "http://127.0.0.1:2", "http://127.0.0.1:2"],
        )

    def test_real_agy_bridge_wraps_restart_release_for_remote_switch(self):
        finished: list[tuple[str, bool]] = []

        class _FakeSvc:
            def __init__(self, **_kw):
                pass

            def call(self, method, args):
                self.last = (method, args)
                return {
                    "schemaVersion": 1,
                    "status": "restart_scheduled",
                    "reason": None,
                    "targetEmail": "new@example.test",
                    "targetAccountId": "acct_new",
                    "targetMobileReady": True,
                    "targetRemoteSupported": True,
                    "remoteClientMode": "mobile_app",
                    "mobileRemoteGuardEnabled": False,
                    "expectedSwitchMode": "service_reload",
                    "switchMode": "service_reload",
                    "handoffUrl": "https://accounts.google.com/AccountChooser?Email=new%40example.test&continue=https%3A%2F%2Fantigravity.google.com%2F",
                    "confirmationId": None,
                    "rollback": "not_needed",
                }, "rel-remote-1"

            def finish_restart(self, release_id, *, go=True):
                finished.append((release_id, go))
                return True

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            bridge = AgyBridge(busy=lambda: False, data_dir=Path(tmp), service_factory=_FakeSvc)
            try:
                reply, release = agy_tools.call_tool(
                    "agy-remote-switch", {"accountId": "new@example.test", "confirm": True}, busy=False, bridge=bridge,
                )
                self.assertEqual(reply["structuredContent"]["status"], "restart_scheduled")
                self.assertIsNotNone(release)
                assert release is not None
                self.assertEqual(release.release_id, "rel-remote-1")
                self.assertTrue(bridge.finish_restart(release, go=True))
                self.assertEqual(finished, [("rel-remote-1", True)])
            finally:
                bridge.close()

    def test_environment_requires_project_and_nonempty_environment(self):
        client = mock.Mock(spec=LocalHostClient)
        client.call_product_service.return_value = {"conversation": {"id": "created"}}
        for project, environment, env, extra in (
            (None, "e", {}, {}), ("p", "  ", {}, {"projectId": "p"}),
            ("p", " e ", {}, {"projectId": "p", "environmentId": "e"}),
            (None, "e", {"ANTIGRAVITY_PROJECT_ID": "p"}, {"projectId": "p", "environmentId": "e"}),
        ):
            with self.subTest(project=project, environment=environment, env=env):
                result = create_conversation_with_prompt(
                    "continue", client=client, project_id=project, environment_id=environment, env=env,
                )
                self.assertEqual(result["conversation_id"], "created")
                client.call_product_service.assert_called_with(
                    "/product.v1.ConversationService/CreateConversation", {"prompt": [{"text": "continue"}], **extra},
                    timeout_sec=8.0, retry_fallback=False,
                )

    def test_get_conversation_is_closed_and_requires_id(self):
        client = mock.Mock(spec=LocalHostClient)
        fields = dict(id="source", projectId="p", environmentId="e", title="title", summary="summary",
                      updateTime="timestamp", runState="RUN_STATE_IDLE")
        client.call_product_service.side_effect = [
            {"conversation": {**fields, "private": "secret"}}, {"conversation": {"title": "unknown"}}, TimeoutError(),
        ]
        self.assertEqual(get_conversation(client, "source"), fields)
        client.call_product_service.assert_called_once_with(
            "/product.v1.ConversationService/GetConversation", {"conversationId": "source"}, timeout_sec=5.0,
        )
        self.assertIsNone(get_conversation(client, "source"))
        self.assertIsNone(get_conversation(client, "source"))

    def test_quota_block_reports_latest_user_step_and_absolute_error_index(self):
        now = 1_800_000_000_000
        traj = {"id": "source", "status": "ERROR", "stepOffset": 20, "lastModifiedMs": now, "steps": [
            {"userInput": {"text": "old"}}, {"userInput": {"text": "x" * 401}},
            {"timestamp": now, "errorMessage": {"error": {"code": "RESOURCE_EXHAUSTED", "model": "GEMINI_FLASH"}}},
        ]}
        observed = detect_quota_block([traj], now_ms=now, failure_window_ms=5000,
                                      host_quota_exhausted=lambda: False, include_secondary=True)
        self.assertEqual(observed, {"eventKey": "source:22", "cascadeId": "source", "stepIndex": 22,
                                   "lastUserPrompt": "x" * 400, "model": "GEMINI_FLASH", "pool": "gemini",
                                   "anyRunning": False, "idleVerified": True})


class TestAvailability(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {
            "CODEX_TELEMETRY_FILE": str(Path(self.temp.name) / "telemetry.jsonl"),
            "CODEX_QUOTA_DECISIONS_DB": str(Path(self.temp.name) / "decisions.db"),
        }))
        self.bridge = AgyBridge(lambda: False, data_dir=Path(self.temp.name))
        self.addCleanup(self.bridge.close)
        self.client = mock.Mock()
        self.client.has_active_codex_work.return_value = True

    def test_claim_owner_dual_lock_exclusion_rollback_and_release(self):
        data_dir = Path(self.temp.name)

        def acquire_raw_lock(filename):
            handle = (data_dir / filename).open("a+b")
            try:
                if os.name == "nt":
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BaseException:
                handle.close()
                raise
            return handle

        # 1. Holding primary lock alone rejects _claim_owner.
        with acquire_raw_lock("codex-mcp-owner.lock"):
            with self.assertRaisesRegex(agy_bridge.BridgeUnavailable, "^duplicate_owner$"):
                agy_bridge._claim_owner(data_dir).close()

        # 2. Holding legacy lock rejects _claim_owner AND immediately releases primary lock.
        with acquire_raw_lock("codex-dev-owner.lock"):
            with self.assertRaisesRegex(agy_bridge.BridgeUnavailable, "^duplicate_owner$"):
                agy_bridge._claim_owner(data_dir).close()
            # Primary lock must have been rolled back cleanly.
            with acquire_raw_lock("codex-mcp-owner.lock"):
                pass

        # 3. Normal claim acquires both locks and close() releases both independently.
        owner = agy_bridge._claim_owner(data_dir)
        owner.close()
        with acquire_raw_lock("codex-mcp-owner.lock"):
            pass
        with acquire_raw_lock("codex-dev-owner.lock"):
            pass

    def assert_unavailable(self, reason):
        response = run_server.handle_message(
            self.client, message("overview", includeAutoSwitch=True), agy_bridge=self.bridge,
        )["structuredContent"]
        self.assertFalse(response["available"])
        self.assertFalse(response["viewerAvailable"])
        self.assertIsNone(response["viewerVersion"])
        self.assertEqual(response["unavailableReason"], reason)
        self.assertEqual(response["viewerError"], reason)
        self.assertEqual(response["accounts"], [])
        self.assertEqual(response["active"], {"email": None, "source": "none"})
        self.assertEqual(response["switchState"], {
            "status": "idle", "targetEmail": None, "rollback": "not_needed", "messageCode": None,
        })
        self.assertFalse(response["directBackupQueryEnabled"])
        self.assertTrue(response["codexBusy"])
        self.assertEqual(response["autoSwitch"]["reasonCode"], reason)
        self.assertEqual(run_server.handle_message(self.client, {"method": "ping"}), {})

    @mock.patch.dict(os.environ, {"CODEX_AGY_SWITCHER": " OFF "})
    def test_disabled_by_env(self):
        self.bridge.start_background()
        self.assert_unavailable("disabled_by_env")

    def test_codex_busy_checks_jobs_and_turns(self):
        client = CodexAppServerClient()
        self.addCleanup(client.shutdown)
        self.assertFalse(client.has_active_codex_work())
        job = client.job_manager.create_job("codex_run_task")
        self.assertTrue(client.has_active_codex_work())
        client.job_manager.complete(job, {})
        self.assertFalse(client.has_active_codex_work())
        with client._state_lock:
            client._in_flight_turns = 1
        self.assertTrue(client.has_active_codex_work())

    def test_in_process_restart_reservation_blocks_jobs_until_released(self):
        client = CodexAppServerClient()
        self.addCleanup(client.shutdown)
        self.assertTrue(client.reserve_agy_restart_window("commit"))
        client.release_agy_restart_window("wrong-token")
        with self.assertRaisesRegex(RuntimeError, "AGY Desktop restart"):
            client.run_with_handoff("codex_ask", lambda: {}, handoff_sec=0)
        client.release_agy_restart_window("commit")
        client._admit_job(client.get_prefs())
        self.assertEqual(client.run_with_handoff("codex_ask", lambda: {"text": "ok"}, handoff_sec=0), {"text": "ok"})

    def test_projection_drops_raw_errors_oauth_paths_and_private_release_fields(self):
        sidecar = mock.Mock()
        sidecar.call.return_value = ({
            "viewerAvailable": True, "viewerError": "C:\\private\\viewer.js", "releaseId": "private-release",
            "active": {"email": "ok@example.test", "source": "host_live", "oauth": "OAuth-secret"},
            "accounts": [{
                "accountId": "backup", "email": "backup@example.test", "name": "ya29.private",
                "tierLabel": "/home/private/viewer.js", "credential": {"refreshToken": "OAuth-secret"},
                "pools": [{
                    "poolKey": "shared_gemini_main", "label": "private-label", "weekly": {
                        "remainingPct": 83, "resetAtMs": 123, "isResetPassed": False, "error": "secret-stack",
                    },
                }],
            }],
            "switchState": {"status": "failed", "messageCode": "secret-stack"},
            "autoSwitch": {"reasonCode": "OAuth-secret", "nextCandidate": {"email": "path/evil@test.dev"}},
        }, None)
        reply = run_server.handle_message(self.client, message("overview", includeAutoSwitch=True), agy_bridge=sidecar)
        data = reply["structuredContent"]
        for secret in ("releaseId", "private-release", "OAuth-secret", "private", "ya29", "secret-stack", "credential"):
            self.assertNotIn(secret, json.dumps(reply))
        self.assertEqual(data["accounts"][0]["pools"][0]["label"], "Gemini")
        self.assertEqual(data["accounts"][0]["pools"][0]["weekly"]["remainingPct"], 83)
        self.assertIsNone(data["switchState"]["messageCode"])
        self.assertIsNone(data["autoSwitch"]["reasonCode"])
        sidecar.call.return_value = ({
            "status": "already_active", "targetEmail": "ok@example.test",
            "handoffUrl": "https://accounts.google.com/AccountChooser?access_token=OAuth-secret",
        }, None)
        reply = run_server.handle_message(self.client, message("switch-account", accountId="backup"), agy_bridge=sidecar)
        self.assertIsNone(reply["structuredContent"]["handoffUrl"])
        self.assertNotIn("OAuth-secret", json.dumps(reply))

    def test_projection_filters_unknown_policy_and_preserves_skip_reasons(self):
        account = {"accountId": "b", "email": "b@example.test", "switchRank": True, "switchGroup": "private",
                   "directRefreshPolicy": {"eligible": True, "reason": "private"}}
        projected = agy_tools._account(account)
        self.assertNotIn("switchRank", projected)
        self.assertNotIn("switchGroup", projected)
        self.assertNotIn("directRefreshPolicy", projected)
        for reason in ("weekly_exhausted_waiting_reset", "weekly_exhausted_unknown_reset", "cycle_cache_valid",
                       "already_calibrated", "cooldown", "stale_discarded"):
            data = agy_tools._project("refresh_quota", {"status": "skipped", "reason": reason, "retryAtMs": 123},
                                      {"accountId": "b"}, False, None)
            self.assertEqual((data["status"], data["reason"], data["retryAtMs"]), ("skipped", reason, 123))

    def test_overview_only_projects_safe_versions_from_available_viewers(self):
        bridge = mock.Mock()
        for available, version, expected in (
            (True, "1.0.28", "1.0.28"),
            (True, "1.0.28-beta.1", "1.0.28-beta.1"),
            (True, "1.0.28-rc.10", "1.0.28-rc.10"),
            (True, "1.0.0-" + "a" * 26, "1.0.0-" + "a" * 26),
            (True, "1.0.0-" + "a" * 27, None),
            (True, "01.0.28", None),
            (True, "1.0.28-beta..1", None),
            (True, "1.0.28-01", None),
            (True, "1.0", None),
            (True, "1.0.28\n", None),
            (True, "1.0.28-../../private", None),
            (True, 123, None),
            (False, "1.0.28", None),
        ):
            with self.subTest(available=available, version=version):
                bridge.call.return_value = ({"viewerAvailable": available, "viewerVersion": version}, None)
                reply, _ = agy_tools.call_tool("agy-app-overview", {}, busy=False, bridge=bridge)
                self.assertEqual(reply["structuredContent"]["viewerVersion"], expected)

    def test_switch_failure_codes_are_filtered_in_overview_and_switch_result(self):
        bridge = mock.Mock()
        for code, expected in (
            ("switch_wrong_account", "switch_wrong_account"),
            ("switch_verify_timeout", "switch_verify_timeout"),
            ("arbitrary_error", None),
        ):
            with self.subTest(code=code):
                bridge.call.return_value = ({
                    "viewerAvailable": True, "switchState": {"status": "failed", "messageCode": code},
                }, None)
                reply, _ = agy_tools.call_tool("agy-app-overview", {}, busy=False, bridge=bridge)
                self.assertEqual(reply["structuredContent"]["switchState"]["messageCode"], expected)
                bridge.call.return_value = ({"status": "failed", "reason": code}, None)
                reply, _ = agy_tools.call_tool(
                    "agy-app-switch-account", {"accountId": "backup"}, busy=False, bridge=bridge,
                )
                self.assertEqual(reply["structuredContent"]["reason"], expected)

    def test_set_auto_switch_projects_proactive_independently(self):
        for args, enabled, proactive in (
            ({"proactiveEarliestReset": True}, False, True),
            ({"enabled": True, "proactiveEarliestReset": False}, True, False),
            ({"enabled": True}, True, False),
        ):
            with self.subTest(args=args):
                bridge = mock.Mock()
                bridge.call.return_value = ({"autoSwitch": {
                    **args, "proactiveEarliestResetExplicit": True, "manualPinnedEmail": "pinned@example.test",
                }}, None)
                reply, _ = agy_tools.call_tool("agy-app-set-auto-switch", args, busy=False, bridge=bridge)
                bridge.call.assert_called_once_with("set_auto_switch", args)
                state = reply["structuredContent"]["autoSwitch"]
                self.assertIs(state["enabled"], enabled)
                self.assertIs(state["proactiveEarliestReset"], proactive)
                self.assertNotIn("proactiveEarliestResetExplicit", state)
                self.assertNotIn("manualPinnedEmail", state)
        self.assertFalse(agy_tools._auto({"enabled": True, "proactiveEarliestReset": 1})["proactiveEarliestReset"])

    def test_resume_settings_and_result_project_without_pending_context(self):
        bridge = mock.Mock()
        args = {"autoResumeAfterSwitch": False}
        result = dict(status="dispatched", sourceConversationId="source", resumedConversationId="new",
                      targetEmail="new@example.test", atMs=1_800_000_000_000, reason=None)
        bridge.call.return_value = ({**args, "autoSwitch": {
            **args, "pendingAutoResume": {"lastUserPrompt": "private"},
            "lastAutoResume": {**result, "lastUserPrompt": "private"},
        }}, None)
        reply, _ = agy_tools.call_tool("agy-app-set-auto-switch", args, busy=False, bridge=bridge)
        bridge.call.assert_called_once_with("set_auto_switch", args)
        data = reply["structuredContent"]
        self.assertFalse(data["autoResumeAfterSwitch"])
        self.assertFalse(data["autoSwitch"]["autoResumeAfterSwitch"])
        self.assertEqual(data["autoSwitch"]["lastAutoResume"], result)
        self.assertNotIn("private", json.dumps(data))
        with self.assertRaises(ValueError):
            agy_tools.call_tool("agy-app-set-auto-switch", {"autoResumeAfterSwitch": 1}, busy=False, bridge=bridge)
        self.assertTrue(agy_tools._auto({})["autoResumeAfterSwitch"])
        self.assertFalse(agy_tools._project("remote_status", {}, {}, False, None)["remotePreferFullRestart"])

    def test_set_auto_switch_accepts_direct_backup_query_alone_or_with_settings(self):
        for args in (
            {"directBackupQueryEnabled": True},
            {"directBackupQueryEnabled": False, "enabled": True},
            {"directBackupQueryEnabled": True, "lowQuotaThresholdPct": 15},
            {"directBackupQueryEnabled": True, "enabled": False, "lowQuotaThresholdPct": 15},
        ):
            with self.subTest(args=args):
                bridge = mock.Mock()
                value = args["directBackupQueryEnabled"]
                bridge.call.return_value = ({"directBackupQueryEnabled": value}, None)
                reply, _ = agy_tools.call_tool("agy-app-set-auto-switch", args, busy=False, bridge=bridge)
                bridge.call.assert_called_once_with("set_auto_switch", args)
                self.assertIs(reply["structuredContent"]["directBackupQueryEnabled"], value)

    def test_set_auto_switch_requires_boolean_direct_backup_query(self):
        bridge = mock.Mock()
        tool = "agy-app-set-auto-switch"
        for value in (1, 0, "true", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                agy_tools.call_tool(tool, {"directBackupQueryEnabled": value}, busy=False, bridge=bridge)
        bridge.call.assert_not_called()
        for raw in ({}, {"directBackupQueryEnabled": 1}, {"directBackupQueryEnabled": "true"}):
            with self.subTest(raw=raw):
                bridge.call.return_value = (raw, None)
                reply, _ = agy_tools.call_tool(tool, {"directBackupQueryEnabled": True}, busy=False, bridge=bridge)
                self.assertNotIn("directBackupQueryEnabled", reply["structuredContent"])

    def test_smart_switch_threshold_and_closed_projections(self):
        bridge = mock.Mock()
        tool = "agy-app-set-auto-switch"
        for value in (-1, 51, True, "10", float("nan"), float("inf"), -float("inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                agy_tools.call_tool(tool, {"lowQuotaThresholdPct": value}, busy=False, bridge=bridge)
        bridge.call.assert_not_called()
        fallback = {
            "accountId": "tail", "email": "lizhouya1123@icloud.com", "weeklyRemainingPct": 4.9,
            "selectionReason": "only_candidate", "weeklyResetAtMs": 2000, "fiveHourResetAtMs": None,
        }
        upcoming = {"accountId": "reset", "email": "guet.gemini@gmail.com", "weeklyResetAtMs": 1000}
        for value in (0, 10, 22.5, 50):
            bridge.call.return_value = ({"autoSwitch": {
                "enabled": True, "lowQuotaThresholdPct": value, "reasonCode": "only_tail_fallback",
                "fallbackCandidate": {**fallback, "credential": "secret"},
                "upcomingReset": {**upcoming, "extra": "secret"},
                "lastEvent": {"trigger": "low_quota_buffer", "reasonCode": "low_quota_buffer",
                              "outcome": "verified", "atMs": 123},
            }}, None)
            reply, _ = agy_tools.call_tool(tool, {"lowQuotaThresholdPct": value}, busy=False, bridge=bridge)
            state = reply["structuredContent"]["autoSwitch"]
            self.assertEqual(state["lowQuotaThresholdPct"], value)
            self.assertEqual(state["fallbackCandidate"], fallback)
            self.assertEqual(state["upcomingReset"], upcoming)
            self.assertEqual(state["reasonCode"], "only_tail_fallback")
            self.assertEqual(state["lastEvent"]["trigger"], "low_quota_buffer")
        invalid = agy_tools._auto({
            "fallbackCandidate": {**fallback, "weeklyRemainingPct": 5},
            "upcomingReset": {**upcoming, "weeklyResetAtMs": float("inf")},
        })
        self.assertIsNone(invalid["fallbackCandidate"])
        self.assertIsNone(invalid["upcomingReset"])

    def test_offload_advice_projection_is_closed_and_sanitized(self):
        sidecar = mock.Mock()
        sidecar.call.return_value = ({
            "viewerAvailable": True,
            "offloadAdvice": {
                "status": "low_no_standby", "geminiFiveHourPct": 12.5, "geminiWeeklyPct": 143,
                "hasEligibleStandby": "true", "secondaryPoolUsable": True,
                "recommendedStrategy": "codex_first", "diagnostic": "secret-path",
            },
        }, None)
        reply = run_server.handle_message(self.client, message("overview"), agy_bridge=sidecar)
        self.assertEqual(reply["structuredContent"]["offloadAdvice"], {
            "status": "low_no_standby", "geminiFiveHourPct": 12.5, "geminiWeeklyPct": 100,
            "hasEligibleStandby": False, "secondaryPoolUsable": True, "recommendedStrategy": None,
        })
        sidecar.call.return_value[0]["offloadAdvice"].update(
            status="secret-status", geminiFiveHourPct=float("nan"), geminiWeeklyPct=True,
            recommendedStrategy="secret-strategy", secondaryPoolUsable=1,
        )
        reply = run_server.handle_message(self.client, message("overview"), agy_bridge=sidecar)
        self.assertEqual(reply["structuredContent"]["offloadAdvice"], {
            "status": "unknown", "geminiFiveHourPct": None, "geminiWeeklyPct": None,
            "hasEligibleStandby": False, "secondaryPoolUsable": False, "recommendedStrategy": None,
        })
        sidecar.call.return_value = ({
            "viewerAvailable": True,
            "offloadAdvice": {
                "status": "low_no_standby", "geminiFiveHourPct": 8, "geminiWeeklyPct": 60,
                "hasEligibleStandby": False, "secondaryPoolUsable": True, "recommendedStrategy": "codex_first",
                "thresholdPct": 10, "limitingPool": "gemini", "limitingWindow": "5h",
                "resetsAtMs": 1_800_000_000_000, "resetsAtIso": "2027-01-15T08:00:00.000Z",
                "secondsUntilReset": 600, "resumeWaitSec": 630,
                "secondaryFiveHourPct": 95, "secondaryWeeklyPct": 140,
                "secretField": "dropped",
            },
        }, None)
        reply = run_server.handle_message(self.client, message("overview"), agy_bridge=sidecar)
        self.assertEqual(reply["structuredContent"]["offloadAdvice"], {
            "status": "low_no_standby", "geminiFiveHourPct": 8, "geminiWeeklyPct": 60,
            "hasEligibleStandby": False, "secondaryPoolUsable": True, "recommendedStrategy": None,
            "thresholdPct": 10, "limitingPool": "gemini", "limitingWindow": "5h",
            "resetsAtMs": 1_800_000_000_000, "resetsAtIso": "2027-01-15T08:00:00.000Z",
            "secondsUntilReset": 600, "resumeWaitSec": 630,
            "secondaryFiveHourPct": 95, "secondaryWeeklyPct": 100,
        })
        sidecar.call.return_value = ({
            "viewerAvailable": True,
            "offloadAdvice": {
                "status": "low_no_standby", "geminiFiveHourPct": 5, "geminiWeeklyPct": 50,
                "hasEligibleStandby": False, "secondaryPoolUsable": False, "recommendedStrategy": "codex_first",
                "resetsAtMs": 9_999_999_999_999_999, "resetsAtIso": "2026-99-99T00:00:00.000Z",
                "secondsUntilReset": 99_999_999, "resumeWaitSec": 10,
            },
        }, None)
        reply = run_server.handle_message(self.client, message("overview"), agy_bridge=sidecar)
        self.assertEqual(reply["structuredContent"]["offloadAdvice"]["resetsAtMs"], None)
        self.assertEqual(reply["structuredContent"]["offloadAdvice"]["resetsAtIso"], None)
        self.assertEqual(reply["structuredContent"]["offloadAdvice"]["secondsUntilReset"], None)
        self.assertEqual(reply["structuredContent"]["offloadAdvice"]["resumeWaitSec"], None)

    def test_agy_quota_provider_is_nonblocking_single_flight_and_caches_only_advice(self):
        entered, release = threading.Event(), threading.Event()
        raw = {
            "viewerAvailable": True,
            "active": {"email": "private@example.test"},
            "offloadAdvice": {
                "status": "exhausted_no_standby", "geminiFiveHourPct": 0, "credential": "secret",
            },
        }

        def overview(*_):
            entered.set()
            release.wait(5)
            return raw, None

        sidecar = mock.Mock()
        sidecar.call.side_effect = overview
        provider = run_server._cached_agy_quota_provider(sidecar)
        thread = threading.Thread
        workers = []

        def capture_thread(**kwargs):
            worker = thread(**kwargs)
            workers.append(worker)
            return worker

        with mock.patch.object(run_server.threading, "Thread", side_effect=capture_thread):
            try:
                self.assertIsNone(provider())
                self.assertTrue(entered.wait(2))
                self.assertIsNone(provider())
                sidecar.call.assert_called_once_with("get_overview", {})
            finally:
                release.set()
                for worker in workers:
                    worker.join(5)
        advice = provider()
        self.assertEqual(advice["status"], "exhausted_no_standby")
        self.assertNotIn("secret", json.dumps(advice))
        self.assertNotIn("private@example.test", json.dumps(advice))
        advice["status"] = "healthy"
        self.assertEqual(provider()["status"], "exhausted_no_standby")
        sidecar.call.assert_called_once()

    def test_agy_quota_provider_returns_stale_snapshot_while_refreshing(self):
        entered, release = threading.Event(), threading.Event()
        calls = 0

        def overview(*_):
            nonlocal calls
            calls += 1
            if calls == 1:
                return {"viewerAvailable": True, "offloadAdvice": {"status": "exhausted_no_standby"}}, None
            entered.set()
            release.wait(5)
            return {"viewerAvailable": True, "offloadAdvice": {"status": "healthy"}}, None

        sidecar = mock.Mock()
        sidecar.call.side_effect = overview
        provider = run_server._cached_agy_quota_provider(sidecar, ttl_sec=0.01)
        thread = threading.Thread
        workers = []

        def capture_thread(**kwargs):
            worker = thread(**kwargs)
            workers.append(worker)
            return worker

        with mock.patch.object(run_server.threading, "Thread", side_effect=capture_thread):
            try:
                self.assertIsNone(provider())
                workers[-1].join(5)
                self.assertEqual(provider()["status"], "exhausted_no_standby")
                time.sleep(0.03)
                # Cache expired: stale value is preserved while refresh runs in background.
                stale = provider()
                self.assertEqual(stale["status"], "exhausted_no_standby")
                self.assertTrue(entered.wait(2))
            finally:
                release.set()
                for worker in workers:
                    worker.join(5)
        self.assertEqual(provider()["status"], "healthy")

    def test_expired_agy_advice_only_preserves_exhaustion_on_refresh_failure(self):
        thread = threading.Thread
        for initial in ("healthy", "standby_available", "low_no_standby", "exhausted_no_standby"):
            with self.subTest(initial=initial):
                workers = []

                def capture_thread(**kwargs):
                    worker = thread(**kwargs)
                    workers.append(worker)
                    return worker

                sidecar = mock.Mock()
                sidecar.call.side_effect = [
                    ({"viewerAvailable": True, "offloadAdvice": {"status": initial}}, None),
                    RuntimeError("transient bridge failure"),
                    RuntimeError("still unavailable"),
                ]
                provider = run_server._cached_agy_quota_provider(sidecar, ttl_sec=15)
                expected = initial if initial == "exhausted_no_standby" else "unknown"
                with (
                    mock.patch.object(run_server.threading, "Thread", side_effect=capture_thread),
                    mock.patch.object(run_server.time, "monotonic", return_value=100) as clock,
                ):
                    self.assertIsNone(provider())
                    workers[-1].join(5)
                    self.assertEqual(provider()["status"], initial)
                    for stamp in (116, 132):
                        clock.return_value = stamp
                        self.assertEqual(provider()["status"], expected)
                        workers[-1].join(5)
                        self.assertEqual(provider()["status"], expected)
                    self.assertEqual(sidecar.call.call_count, 3)

    def test_refresh_quota_never_echoes_an_unverified_account_id(self):
        sidecar = mock.Mock()
        opaque = "nYm6SEpR2v5sFMN0VKM.eV8-HbQqRO1aMhJ_f3nD"
        for result, bridge in (
            ({"status": "failed", "reason": "account_not_found", "accountId": opaque}, sidecar),
            ({"status": "blocked", "accountId": opaque}, sidecar),
            ({}, None),
        ):
            with self.subTest(status=result.get("status", "unavailable")):
                sidecar.call.return_value = result, None
                reply = run_server.handle_message(
                    self.client, message("refresh-quota", accountId=opaque), agy_bridge=bridge,
                )
                self.assertEqual(reply["structuredContent"]["accountId"], "")
                self.assertNotIn(opaque, json.dumps(reply))

    def test_refresh_quota_uses_only_a_verified_and_sanitized_returned_account_id(self):
        sidecar = mock.Mock()
        for account_id in ("acct_1234", "sk-secret", "1//secret", "ya29.secret", "eyJpayload", "x" * 65):
            with self.subTest(account_id=account_id):
                sidecar.call.return_value = ({
                    "status": "updated", "accountId": account_id,
                    "account": {"accountId": account_id, "email": "saved@example.test"},
                }, None)
                reply = run_server.handle_message(
                    self.client, message("refresh-quota", accountId=account_id), agy_bridge=sidecar,
                )
                expected = "acct_1234" if account_id == "acct_1234" else ""
                self.assertEqual(reply["structuredContent"]["accountId"], expected)
                if not expected:
                    self.assertNotIn(account_id, json.dumps(reply))


class TestNativeInProcessBridge(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.data = self.directory / "data"
        self.home = self.directory / "home"
        self.home.mkdir()
        self.fake_exe = self.directory / "Antigravity.exe"
        self.fake_exe.write_text("fake", encoding="utf-8")
        self.events_log: list[str] = []
        self.busy = threading.Event()
        self.client = mock.Mock()
        self.client.has_active_codex_work.side_effect = self.busy.is_set

        from codex_mcp.agy.accounts import NativeAccountsManager
        from codex_mcp.agy.credentials import SystemCredentialStore
        from codex_mcp.agy.service import AgyService

        def make_service(**kwargs):
            cred = SystemCredentialStore(home_dir=self.home, disable_os_keyring=True)

            class FakeHost:
                def rpc(self_h, method, body=None, timeout_sec=8.0):
                    if method == "GetUserStatus":
                        return {"userStatus": {"email": "first@example.test", "name": "First"}}
                    if method == "RetrieveUserQuotaSummary":
                        return {"groups": [{"groupId": "gemini", "displayName": "Gemini", "buckets": [
                            {"bucketId": "g5", "window": "5h", "remainingFraction": 0.5, "resetTime": "2099-01-01T05:00:00Z"},
                            {"bucketId": "g7", "window": "weekly", "remainingFraction": 0.8, "resetTime": "2099-01-07T00:00:00Z"},
                        ]}]}
                    if method == "GetAllCascadeTrajectories":
                        return {"trajectorySummaries": {}}
                    return {}

            mgr = NativeAccountsManager(
                data_dir=kwargs["data_dir"],
                credential_store=cred,
                connect_host_fn=lambda: FakeHost(),
                get_host_pid_fn=lambda: 1234,
                disable_legacy_migration=True,
            )
            store = mgr._load_store()
            store["activeAccountEmail"] = "first@example.test"
            store["accounts"] = {
                "first@example.test": {
                    "email": "first@example.test", "accountScopeKey": "first", "name": "First",
                    "oauthSlot": "classic", "credential": {"accessToken": "at1", "refreshToken": "rt1"},
                    "lastQuotaUpdatedAtMs": int(time.time() * 1000),
                    "quotaSnapshot": {"pools": [{"poolKey": "shared_gemini_main", "buckets": [
                        {"windowKey": "5h", "remainingFraction": 0.5, "remainingPct": 50.0, "resetAtMs": int(time.time() * 1000) + 7200_000, "isResetPassed": False},
                        {"windowKey": "weekly", "remainingFraction": 0.8, "remainingPct": 80.0, "resetAtMs": int(time.time() * 1000) + 5 * 86400_000, "isResetPassed": False},
                    ]}]},
                },
                "backup+test@example.test": {
                    "email": "backup+test@example.test", "accountScopeKey": "backup", "name": "Backup",
                    "oauthSlot": "unified", "credential": {"accessToken": "at2", "refreshToken": "rt2"},
                    "lastQuotaUpdatedAtMs": int(time.time() * 1000),
                    "quotaSnapshot": {"pools": [{"poolKey": "shared_gemini_main", "buckets": [
                        {"windowKey": "5h", "remainingFraction": 1.0, "remainingPct": 100.0, "resetAtMs": int(time.time() * 1000) + 18000_000, "isResetPassed": False},
                        {"windowKey": "weekly", "remainingFraction": 0.9, "remainingPct": 90.0, "resetAtMs": int(time.time() * 1000) + 2 * 86400_000, "isResetPassed": False},
                    ]}]},
                },
            }
            mgr._save_store(store)

            def fake_relaunch(**r_kwargs):
                self.events_log.append("mock-relaunch")
                return {"ok": True, "relaunching": True}

            return AgyService(
                data_dir=kwargs["data_dir"],
                is_codex_busy=kwargs["is_codex_busy"],
                reserve_restart=kwargs.get("reserve_restart"),
                release_restart=kwargs.get("release_restart"),
                accounts_manager=mgr,
                connect_host_fn=lambda: FakeHost(),
                resolve_executable_fn=lambda: str(self.fake_exe),
                get_host_pid_fn=lambda _exe=None: 1234,
                capture_services_fn=lambda **_kwargs: None,
                relaunch_fn=fake_relaunch,
            )

        self.make_service = make_service
        self.bridge = AgyBridge(self.client.has_active_codex_work, data_dir=self.data, service_factory=make_service)
        self.addCleanup(self.bridge.close)

    def overview(self, bridge=None):
        return run_server.handle_message(
            self.client, message("overview", includeAutoSwitch=True), agy_bridge=bridge or self.bridge,
        )["structuredContent"]

    def test_profile_owner_lock_released_on_shutdown(self):
        peer = AgyBridge(self.busy.is_set, data_dir=self.data, service_factory=self.make_service)
        self.addCleanup(peer.close)
        view = self.overview()
        self.assertTrue(view["available"])
        self.assertEqual(view["engineMode"], "native")
        self.assertIsNone(view["viewerVersion"])
        self.assertEqual(self.overview(peer)["unavailableReason"], "duplicate_owner")
        self.bridge.close()
        self.assertTrue(self.overview(peer)["available"])

    def test_persisted_auto_switch_starts_in_background_and_respects_codex_busy(self):
        self.data.mkdir(parents=True, exist_ok=True)
        (self.data / "switcher-config.json").write_text('{"enabled": true}', encoding="utf-8")
        self.busy.set()
        self.bridge.start_background()
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and self.client.has_active_codex_work.call_count == 0:
            time.sleep(0.02)
        view = self.overview()
        self.assertTrue(view["codexBusy"])
        self.assertTrue(view["autoSwitch"]["enabled"])
        self.assertEqual(view["autoSwitch"]["reasonCode"], "deferred_codex_busy")
        self.assertEqual(self.events_log, [])

    def test_response_flush_precedes_relaunch_and_broken_stdout_aborts(self):
        flush_entered = threading.Event()
        flush_gate = threading.Event()

        class HeldFlush(io.BytesIO):
            def flush(self):
                flush_entered.set()
                if not flush_gate.wait(5):
                    raise AssertionError("flush gate timed out")

        output = HeldFlush()
        with (
            mock.patch.object(run_server.sys, "stdout", SimpleNamespace(buffer=output)),
            mock.patch.object(self.bridge, "finish_restart", wraps=self.bridge.finish_restart) as finish,
            ThreadPoolExecutor(max_workers=1) as threads,
        ):
            future = threads.submit(
                run_server._dispatch_request, self.client, message("switch-account", accountId="backup"),
                None, self.bridge,
            )
            try:
                self.assertTrue(flush_entered.wait(5))
                self.assertEqual(self.events_log, [])
                finish.assert_not_called()
                reply = json.loads(output.getvalue())
                self.assertEqual(reply["result"]["structuredContent"]["status"], "restart_scheduled")
            finally:
                flush_gate.set()
            future.result(timeout=5)
            finish.assert_called_once()
            self.assertTrue(finish.call_args.kwargs["go"])
        self.assertEqual(self.events_log, ["mock-relaunch"])

    def test_relaunch_failure_compensates_once_and_clears_pending(self):
        service = self.make_service(data_dir=self.data, is_codex_busy=self.busy.is_set)
        self.addCleanup(service.close)
        manager = service.manager
        for response, reason in (
            ({"ok": False, "reason": "worker_stage_failed"}, "worker_stage_failed"),
            (OSError("relaunch failed"), "switch_failed"),
        ):
            with self.subTest(reason=reason):
                result, release = service.switch_account(account_id="backup")
                self.assertEqual(result["status"], "restart_scheduled")
                snapshot = service._staged_restarts[release]["preSnapshot"]
                self.assertIsNotNone(snapshot)
                with (
                    mock.patch.object(service, "_relaunch", side_effect=[response]) as launch,
                    mock.patch.object(manager.cred_store, "restore_snapshot",
                                      wraps=manager.cred_store.restore_snapshot) as restore,
                    mock.patch.object(manager, "_invalidate_os_cache", wraps=manager._invalidate_os_cache) as invalidate,
                    mock.patch.object(manager, "_record_switch_failure", wraps=manager._record_switch_failure) as fail,
                ):
                    self.assertFalse(service.finish_restart(release, go=True))
                    self.assertFalse(service.finish_restart(release, go=False))
                    launch.assert_called_once()
                    restore.assert_called_once_with(snapshot)
                    invalidate.assert_called_once()
                    fail.assert_called_once()
                    self.assertEqual(fail.call_args.args[-2:], (reason, True))
                state = service.get_overview()["switchState"]
                self.assertEqual(state["status"], "failed")
                self.assertEqual(state["messageCode"], reason)
                self.assertEqual(state["rollback"], "reported_restored")

    def test_broken_stdout_aborts_staged_restart(self):
        output = io.BytesIO()
        with (
            mock.patch.object(output, "flush", side_effect=BrokenPipeError),
            mock.patch.object(run_server.sys, "stdout", SimpleNamespace(buffer=output)),
            mock.patch.object(self.bridge, "finish_restart", wraps=self.bridge.finish_restart) as finish,
        ):
            with self.assertRaises(BrokenPipeError):
                run_server._dispatch_request(
                    self.client, message("switch-account", accountId="backup"), agy_bridge=self.bridge,
                )
        finish.assert_called_once()
        self.assertFalse(finish.call_args.kwargs["go"])
        self.assertEqual(self.events_log, [])
        self.assertEqual(self.overview()["switchState"]["messageCode"], "switch_aborted")

    def test_remove_account_blocks_active_and_removes_standby(self):
        blocked = run_server.handle_message(
            self.client, message("remove-account", accountId="first"), agy_bridge=self.bridge,
        )["structuredContent"]
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["reason"], "cannot_remove_active")

        removed = run_server.handle_message(
            self.client, message("remove-account", accountId="backup"), agy_bridge=self.bridge,
        )["structuredContent"]
        self.assertEqual(removed["status"], "removed")
        self.assertEqual(removed["removedEmail"], "backup+test@example.test")
        emails = [a["email"] for a in self.overview()["accounts"]]
        self.assertEqual(emails, ["first@example.test"])

    def test_set_auto_switch_toggles_account_queue_membership(self):
        before = self.overview()
        backup = next(a for a in before["accounts"] if a["email"] == "backup+test@example.test")
        self.assertTrue(backup["autoSwitchEnabled"])

        reply = run_server.handle_message(
            self.client,
            message("set-auto-switch", autoSwitchAccountId="backup", autoSwitchEnabled=False),
            agy_bridge=self.bridge,
        )["structuredContent"]
        self.assertEqual(
            reply["updatedAccountAutoSwitch"],
            {
                "accountId": "backup",
                "email": "backup+test@example.test",
                "autoSwitchEnabled": False,
            },
        )
        after = self.overview()
        backup_after = next(a for a in after["accounts"] if a["email"] == "backup+test@example.test")
        self.assertFalse(backup_after["autoSwitchEnabled"])
