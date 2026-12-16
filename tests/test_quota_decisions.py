from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import run_server
from codex_mcp.client import CodexAppServerClient
from codex_mcp.quota_decisions import QuotaDecisionStore


class TestQuotaDecisions(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = self.enterContext(tempfile.TemporaryDirectory(prefix="codex-qd-"))
        self.enterContext(mock.patch.dict(os.environ, {
            "CODEX_TELEMETRY_FILE": str(Path(self.tmp) / "telemetry.jsonl"),
            "CODEX_QUOTA_DECISIONS_DB": str(Path(self.tmp) / "decisions.db"),
        }))
        self.client = CodexAppServerClient()
        self.client.set_prefs({"codex_enabled": True})
        self.client.agy_quota_provider = lambda: {"status": "healthy"}
        self.client._recovery_poll_sec = 0.05

    def tearDown(self) -> None:
        self.client.shutdown()

    def test_unverified_agy_needs_explicit_handback_and_persists_queued_choice(self):
        self.client.set_prefs({"account_rotation_enabled": False, "quota_exhausted_behavior": "auto_handback"})
        quota = {"available": True, "primary": {"remaining_percent": 4, "resets_at": int(time.time()) + 600}}
        for i, provider in enumerate((
            None, lambda: {"status": "unknown"}, mock.Mock(side_effect=RuntimeError("viewer offline")),
            lambda: {}, lambda: "healthy", lambda: {"status": "unexpected"},
        )):
            with self.subTest(provider=i):
                self.client.agy_quota_provider = provider
                session = f"chat:unknown-{i}"
                job = self.client.job_manager.create_job("codex_start_task", session_key=session)
                guard = self.client.evaluate_quota_guard(quota=quota, session_key=session)
                queued = self.client.task_status(job.job_id)
                self.assertFalse(queued["handback_to_antigravity"])
                self.assertEqual(queued["status"], "failed")
                for disposition in (guard["disposition"], queued["quota_disposition"]):
                    self.assertEqual(disposition["agy_availability"], "unknown")
                    self.assertEqual(disposition["action_required"], "ask_user_choice")
                    self.assertEqual(disposition["owner"], "awaiting_user_choice")
                    self.assertFalse(disposition["solo_antigravity_mode"])
                    self.assertEqual(disposition["available_choices"], ["handback_local", "wait_for_reset", "cancel_task"])
                decision_id = queued["quota_disposition"]["decision_id"]
                self.assertEqual(self.client._decision_store().get(decision_id)["state"], "pending")
                confirmed = self.client.resolve_quota_decision(decision_id, "handback_local", session_key=session)
                self.assertEqual(confirmed["outcome"], "accepted")

    def test_usage_limit_without_viewer_requires_confirmation_even_without_reset_time(self):
        self.client.agy_quota_provider = None
        self.client.set_prefs({"account_rotation_enabled": False})
        job = self.client.job_manager.create_job("codex_start_task", session_key="chat:no-viewer")
        with mock.patch.object(self.client, "_fetch_rate_limits_live", return_value={}):
            error = self.client._handle_usage_limit_error("usage limit exceeded", session_key="chat:no-viewer")
        status = self.client.task_status(job.job_id)
        self.assertFalse(status["handback_to_antigravity"])
        for disposition in (error.quota_disposition, status["quota_disposition"]):
            self.assertEqual(disposition["agy_availability"], "unknown")
            self.assertEqual(disposition["action_required"], "ask_user_choice")
            self.assertFalse(disposition["solo_antigravity_mode"])
            self.assertEqual(disposition["available_choices"], ["handback_local", "cancel_task"])

    def test_codex_quota_exhaustion_creates_deduped_decision_and_embeds_id(self) -> None:
        self.client.set_prefs({"quota_exhausted_behavior": "ask_user"}, session_key="chat:s1")
        reset = int(time.time()) + 1800
        quota = {
            "available": True,
            "primary": {"remaining_percent": 0, "used_percent": 100, "resets_at": reset},
        }
        with mock.patch.object(self.client, "get_cached_rate_limits", return_value=quota):
            first = run_server.handle_message(self.client, {
                "method": "tools/call",
                "params": {"name": "codex-ask", "arguments": {"prompt": "Analyze auth flow", "session_key": "chat:s1"}},
            })
            second = run_server.handle_message(self.client, {
                "method": "tools/call",
                "params": {"name": "codex-ask", "arguments": {"prompt": "Analyze auth flow", "session_key": "chat:s1"}},
            })
        self.assertTrue(first["isError"])
        self.assertTrue(second["isError"])
        d1 = first["structuredContent"]["quota_disposition"]
        d2 = second["structuredContent"]["quota_disposition"]
        self.assertTrue(d1["decision_id"].startswith("qd_"))
        self.assertEqual(d1["decision_id"], d2["decision_id"])
        self.assertIn(d1["decision_id"], first["content"][0]["text"])
        listed = self.client.list_quota_decisions(session_key="chat:s1")
        self.assertEqual(listed["active_count"], 1)
        self.assertEqual(listed["decisions"][0]["decision_id"], d1["decision_id"])
        self.assertTrue(listed["decisions"][0]["can_auto_resume"])
        self.assertEqual(listed["decisions"][0]["tool"], "codex_ask")
        self.assertRegex(listed["decisions"][0]["dedupe_key"], rf"^codex:chat:s1:plan:[0-9a-f]{{64}}:{reset}$")
        self.assertEqual(self.client._decision_store().get_resume_spec(d1["decision_id"])["tool"], "codex_ask")

    def test_decision_identity_covers_full_prompt_scope_and_sorted_paths(self):
        session = "chat:scopes"
        self.client.set_prefs({"quota_exhausted_behavior": "ask_user"}, session_key=session)
        reset = int(time.time()) + 3600
        quota = {"available": True, "primary": {"remaining_percent": 0, "resets_at": reset}}
        store = self.client._decision_store()
        baseline = {
            "prompt": "p" * 240 + "first", "cwd": self.tmp, "sandbox": "read-only",
            "allowed_paths": ["a.py"], "forbidden_paths": ["private", "cache"],
            "thread_id": "one", "session_key": session, "allow_high_cost_model": False,
        }

        def submit(**changes):
            with self.assertRaises(RuntimeError) as blocked:
                self.client.start_task(**{**baseline, **changes})
            return blocked.exception.quota_disposition["decision_id"]

        with mock.patch.object(self.client, "get_cached_rate_limits", return_value=quota):
            first = submit()
            second = submit(sandbox="workspace-write", allowed_paths=["b.py"])
            variants = [
                submit(sandbox="workspace-write"), submit(allowed_paths=["b.py"]), submit(thread_id="two"),
                submit(prompt="p" * 240 + "second"), submit(forbidden_paths=["other"]),
                submit(model="different"), submit(reasoning_effort="high"), submit(execution_track="direct"),
                submit(cwd=str(Path(self.tmp) / "another")),
            ]
            keys = [store.get(decision_id)["dedupe_key"] for decision_id in [first, second, *variants]]
            self.assertEqual(len(set(keys)), len(keys))
            reordered = submit(allowed_paths=["a.py", "b.py"])
            self.assertEqual(reordered, submit(allowed_paths=["b.py", "a.py"], forbidden_paths=["cache", "private"]))
        self.assertEqual(store.get_resume_spec(first)["args"], baseline)
        self.assertEqual(store.get_resume_spec(second)["args"], {
            **baseline, "sandbox": "workspace-write", "allowed_paths": ["b.py"],
        })

    def test_agy_zero_creates_persistent_decision_while_low_10pct_does_not(self) -> None:
        self.client.set_prefs({"quota_exhausted_behavior": "ask_user"}, session_key="chat:agy")
        self.client.agy_quota_provider = lambda: {
            "status": "low_no_standby", "geminiFiveHourPct": 8, "geminiWeeklyPct": 70,
            "secondaryPoolUsable": True, "resetsAtMs": int((time.time() + 600) * 1000),
            "resetsAtIso": "2026-12-13T13:00:00.000Z", "secondsUntilReset": 600, "resumeWaitSec": 630,
        }
        low_disp = self.client.agy_quota_disposition(session_key="chat:agy", guard={"paused": False})
        self.assertIsNotNone(low_disp)
        self.assertNotIn("decision_id", low_disp)
        self.assertEqual(self.client._decision_store().list_decisions(session_key="chat:agy"), [])

        # Repeated polls describe the same quota window even across a second boundary.
        reset_ms = int((time.time() + 1200) * 1000)
        self.client.agy_quota_provider = lambda: {
            "status": "exhausted_no_standby", "geminiFiveHourPct": 0, "geminiWeeklyPct": 70,
            "secondaryPoolUsable": True, "resetsAtMs": reset_ms,
            "resetsAtIso": "2026-12-13T13:10:00.000Z", "secondsUntilReset": 1200, "resumeWaitSec": 1230,
        }
        zero_disp = self.client.agy_quota_disposition(session_key="chat:agy", guard={"paused": False})
        self.assertIsNotNone(zero_disp)
        self.assertTrue(zero_disp["decision_id"].startswith("qd_"))
        # Second poll reuses the exact same record.
        zero_disp2 = self.client.agy_quota_disposition(session_key="chat:agy", guard={"paused": False})
        self.assertEqual(zero_disp["decision_id"], zero_disp2["decision_id"])
        items = self.client._decision_store().list_decisions(session_key="chat:agy")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["source"], "agy")
        # Unbound -> bound session transition reuses the exact same account-level AGY decision (no duplicate card).
        unbound = self.client.list_quota_decisions(session_key=None)
        bound = self.client.list_quota_decisions(session_key="chat:agy")
        self.assertEqual(len(unbound["decisions"]), 1)
        self.assertEqual(len(bound["decisions"]), 1)
        self.assertEqual(unbound["decisions"][0]["decision_id"], bound["decisions"][0]["decision_id"])

    def test_atomic_cas_between_sidebar_and_chat_applies_once(self) -> None:
        store = self.client._decision_store()
        rec = store.record_pending(
            dedupe_key="codex:chat:race:plan:1", source="codex", session_key="chat:race",
            stage="plan", reason="5h_quota_low",
            available_choices=["handback_local", "wait_for_reset", "cancel_task"],
            recommended_choice="wait_for_reset",
            resets_at=int(time.time()) + 3600,
        )
        # Concurrent sidebar vs chat resolution with different actions -> strictly 1 accepted, 1 conflict/stale.
        outcomes: list[str] = []
        barrier = threading.Barrier(2)

        def submit(tool_name: str, action: str) -> None:
            barrier.wait()
            reply = run_server.handle_message(self.client, {
                "method": "tools/call",
                "params": {
                    "name": tool_name,
                    "arguments": {
                        "decision_id": rec["decision_id"],
                        "action": action,
                        "expected_revision": rec["revision"],
                        "session_key": "chat:race",
                    },
                },
            })
            outcomes.append(reply["structuredContent"]["outcome"])

        t1 = threading.Thread(target=submit, args=("agy-codex-app-resolve-quota-decision", "wait_for_reset"))
        t2 = threading.Thread(target=submit, args=("agy-codex-resolve-quota-decision", "handback_local"))
        t1.start()
        t2.start()
        t1.join(5)
        t2.join(5)
        self.assertEqual(outcomes.count("accepted"), 1)
        self.assertEqual(len(outcomes), 2)
        self.assertTrue(any(o in {"conflict", "stale"} for o in outcomes))

        # Re-submitting the winning choice returns already_resolved.
        winning = store.get(rec["decision_id"])["choice"]
        again = self.client.resolve_quota_decision(rec["decision_id"], winning, resolved_by="chat")
        self.assertEqual(again["outcome"], "already_resolved")

    def test_unavailable_target_keeps_decision_pending(self) -> None:
        store = self.client._decision_store()
        rec = store.record_pending(
            dedupe_key="codex:chat:unavail:execute:1", source="codex", session_key="chat:unavail",
            stage="execute", reason="5h_quota_low",
            available_choices=["handback_local", "wait_for_reset", "cancel_task"],
        )
        self.client.agy_quota_provider = lambda: {"status": "exhausted_no_standby", "secondaryPoolUsable": False}
        res = self.client.resolve_quota_decision(rec["decision_id"], "handback_local", resolved_by="sidebar")
        self.assertEqual(res["outcome"], "unavailable")
        self.assertEqual(store.get(rec["decision_id"])["state"], "pending")

        agy_rec = store.record_pending(
            dedupe_key="agy:chat:unavail:1", source="agy", session_key="chat:unavail",
            available_choices=["offload_to_codex", "switch_secondary_pool", "cancel_task"],
        )
        # Even a legacy pending decision cannot change strategy when Codex is healthy.
        self.client.set_prefs({"codex_enabled": True}, session_key="chat:unavail")
        choices = self.client.list_quota_decisions(session_key="chat:unavail")["decisions"]
        for item in choices:
            self.assertNotIn("offload_to_codex", item["available_choices"])
            self.assertNotEqual(item.get("recommended_choice"), "offload_to_codex")
        res2 = self.client.resolve_quota_decision(agy_rec["decision_id"], "offload_to_codex", resolved_by="sidebar")
        self.assertEqual(res2["outcome"], "unavailable")
        res3 = self.client.resolve_quota_decision(agy_rec["decision_id"], "switch_secondary_pool", resolved_by="sidebar")
        self.assertEqual(res3["outcome"], "unavailable")
        self.assertEqual(store.get(agy_rec["decision_id"])["state"], "pending")

    def test_waiting_reset_persists_across_restart_and_auto_resumes_once(self) -> None:
        self.client.set_prefs({"quota_exhausted_behavior": "ask_user"}, session_key="chat:resume")
        due_reset = int(time.time()) - 5
        store = self.client._decision_store()
        rec = store.record_pending(
            dedupe_key="codex:chat:resume:execute:1", source="codex", session_key="chat:resume",
            stage="execute", reason="5h_quota_low", tool="codex_start_task", cwd=self.tmp,
            prompt_preview="Finish backend module",
            resets_at=due_reset,
            available_choices=["handback_local", "wait_for_reset", "cancel_task"],
            resume_spec={
                "tool": "codex_start_task",
                "args": {"prompt": "Finish backend module", "cwd": self.tmp, "session_key": "chat:resume"},
            },
        )
        # Resolve wait_for_reset while quota is still paused, then shut down before restart.
        paused_guard = {"paused": True, "primary_remaining_percent": 0}
        with mock.patch.object(self.client, "evaluate_quota_guard", return_value=paused_guard):
            res = self.client.resolve_quota_decision(rec["decision_id"], "wait_for_reset", resolved_by="sidebar")
            self.assertEqual(res["outcome"], "accepted")
            self.assertEqual(res["decision"]["state"], "waiting_reset")
            self.client.shutdown()

        # Simulate full server restart with a brand-new client pointing at the same SQLite DB.
        restarted = CodexAppServerClient()
        try:
            healthy_guard = {"paused": False, "strategy_tier": "normal", "primary_remaining_percent": 95}
            with (
                mock.patch.object(restarted, "evaluate_quota_guard", return_value=healthy_guard),
                mock.patch.object(restarted, "start_task", return_value={"job_id": "job-auto-1", "status": "running"}) as start_mock,
            ):
                progressed = restarted.check_waiting_decisions(allow_live_refresh=True)
                self.assertEqual(len(progressed), 1)
                self.assertEqual(progressed[0]["state"], "resolved")
                self.assertEqual(progressed[0]["resumed_job_id"], "job-auto-1")
                # Second check is idempotent and NEVER double-dispatches!
                progressed_again = restarted.check_waiting_decisions(allow_live_refresh=True)
                self.assertEqual(progressed_again, [])
                start_mock.assert_called_once()
        finally:
            restarted.shutdown()

    def test_orphaned_resuming_reconciled_on_restart_and_unknown_guard_does_not_auto_resume(self) -> None:
        store = self.client._decision_store()
        rec = store.record_pending(
            dedupe_key="codex:chat:orphan:execute:1", source="codex", session_key="chat:orphan",
            stage="execute", resets_at=int(time.time()) - 5,
            available_choices=["wait_for_reset", "cancel_task"],
            resume_spec={"tool": "codex_start_task", "args": {"prompt": "Finish", "cwd": self.tmp}},
        )
        with mock.patch.object(self.client, "evaluate_quota_guard", return_value={"paused": True}):
            self.client.resolve_quota_decision(rec["decision_id"], "wait_for_reset")
            self.client.shutdown()
        # Unknown guard (no verified primary_remaining_percent) must NOT supersede or auto-resume!
        restarted = CodexAppServerClient()
        try:
            unknown_guard = {"paused": False, "strategy_tier": "unknown", "primary_remaining_percent": None}
            with (
                mock.patch.object(restarted, "evaluate_quota_guard", return_value=unknown_guard),
                mock.patch.object(restarted, "_fetch_rate_limits_live", return_value={"available": False}),
                mock.patch.object(restarted, "start_task") as start_mock,
            ):
                self.assertEqual(restarted.check_waiting_decisions(allow_live_refresh=True), [])
                start_mock.assert_not_called()

            # Simulate crash mid-'resuming': startup reconciliation moves it to ready_to_resume instead of bricking.
            claimed = store.claim_for_resume(rec["decision_id"], expected_revision=store.get(rec["decision_id"])["revision"])
            self.assertEqual(claimed["state"], "resuming")
            restarted.start_recovery_watcher_if_needed()
            reconciled = store.get(rec["decision_id"])
            self.assertEqual(reconciled["state"], "ready_to_resume")
            self.assertEqual(restarted.resolve_quota_decision(rec["decision_id"], "dismiss")["outcome"], "accepted")
        finally:
            restarted.shutdown()

    def test_cancel_during_waiting_prevents_auto_resume_after_recovery(self) -> None:
        store = self.client._decision_store()
        rec = store.record_pending(
            dedupe_key="codex:chat:cancel:execute:1", source="codex", session_key="chat:cancel",
            stage="execute", resets_at=int(time.time()) - 5,
            available_choices=["wait_for_reset", "cancel_task"],
            resume_spec={"tool": "codex_start_task", "args": {"prompt": "Do work", "cwd": self.tmp}},
        )
        paused_guard = {"paused": True}
        with mock.patch.object(self.client, "evaluate_quota_guard", return_value=paused_guard):
            self.assertEqual(self.client.resolve_quota_decision(rec["decision_id"], "wait_for_reset")["outcome"], "accepted")
            cancelled = self.client.resolve_quota_decision(rec["decision_id"], "cancel_task", resolved_by="sidebar")
        self.assertEqual(cancelled["outcome"], "accepted")
        self.assertEqual(cancelled["decision"]["state"], "cancelled")
        self.assertFalse(cancelled["decision"]["auto_resume"])

        with (
            mock.patch.object(self.client, "evaluate_quota_guard", return_value={"paused": False}),
            mock.patch.object(self.client, "start_task") as start_mock,
        ):
            self.assertEqual(self.client.check_waiting_decisions(allow_live_refresh=True), [])
            start_mock.assert_not_called()

    def test_workspace_conflict_releases_claim_for_retry(self) -> None:
        store = self.client._decision_store()
        rec = store.record_pending(
            dedupe_key="codex:chat:retry:execute:1", source="codex", session_key="chat:retry",
            stage="execute", resets_at=int(time.time()) - 5,
            available_choices=["wait_for_reset", "cancel_task"],
            resume_spec={"tool": "codex_start_task", "args": {"prompt": "Do work", "cwd": self.tmp}},
        )
        with mock.patch.object(self.client, "evaluate_quota_guard", return_value={"paused": True}):
            self.client.resolve_quota_decision(rec["decision_id"], "wait_for_reset")
            self.client.shutdown()
        restarted = CodexAppServerClient()
        try:
            with (
                mock.patch.object(restarted, "evaluate_quota_guard", return_value={"paused": False, "strategy_tier": "normal", "primary_remaining_percent": 90}),
                mock.patch.object(restarted, "start_task", side_effect=RuntimeError("Workspace write conflict in repo")),
            ):
                restarted.check_waiting_decisions(allow_live_refresh=True)
            after = store.get(rec["decision_id"])
            self.assertEqual(after["state"], "waiting_reset")
            self.assertTrue(after["auto_resume"])
        finally:
            restarted.shutdown()

    def test_adopt_session_migrates_decisions_and_cli_fallback_works(self) -> None:
        self.client.set_prefs({"quota_exhausted_behavior": "ask_user"}, session_key="conv-temp123")
        store = self.client._decision_store()
        rec = store.record_pending(
            dedupe_key="codex:conv-temp123:plan:1", source="codex", session_key="conv-temp123",
            stage="plan", available_choices=["handback_local", "cancel_task"],
            resume_spec={"tool": "codex_ask", "args": {"prompt": "Plan", "session_key": "conv-temp123"}},
        )
        self.client.adopt_session_override("conv-temp123", "11111111-2222-3333-4444-555555555555")
        migrated = store.get(rec["decision_id"])
        self.assertEqual(migrated["session_key"], "11111111-2222-3333-4444-555555555555")
        self.assertIn(":11111111-2222-3333-4444-555555555555:", migrated["dedupe_key"])
        self.assertEqual(store.get_resume_spec(rec["decision_id"])["args"]["session_key"], "11111111-2222-3333-4444-555555555555")

        # Offline CLI list & resolve
        list_out = subprocess.check_output(
            [sys.executable, "-m", "codex_mcp.quota_decisions", "--db", str(store.db_path), "list",
             "--session", "11111111-2222-3333-4444-555555555555"],
            text=True,
        )
        parsed = json.loads(list_out)
        self.assertEqual(parsed["count"], 1)
        res_out = subprocess.check_output(
            [sys.executable, "-m", "codex_mcp.quota_decisions", "--db", str(store.db_path), "resolve",
             rec["decision_id"], "cancel_task"],
            text=True,
        )
        res_parsed = json.loads(res_out)
        self.assertEqual(res_parsed["outcome"], "accepted")
        self.assertEqual(res_parsed["decision"]["resolved_by"], "cli")

    def test_tools_list_registers_phase2_tools_with_expected_visibility_and_fast_lane(self) -> None:
        listed = run_server.handle_message(self.client, {"method": "tools/list", "params": {}})
        by_name = {tool["name"]: tool for tool in listed["tools"]}
        self.assertEqual(by_name["agy-codex-app-quota-decisions"]["_meta"]["ui"]["visibility"], ["app"])
        self.assertEqual(by_name["agy-codex-app-resolve-quota-decision"]["_meta"]["ui"]["visibility"], ["app"])
        self.assertNotIn("_meta", by_name["agy-codex-resolve-quota-decision"])
        self.assertIn("codex_app_quota_decisions", run_server.FAST_TOOLS)
        self.assertIn("codex_app_resolve_quota_decision", run_server.FAST_TOOLS)
        self.assertIn("codex_resolve_quota_decision", run_server.FAST_TOOLS)
        for agy_name in ("agy-app-overview", "agy-app-refresh-quota", "agy-app-switch-account", "agy-app-set-auto-switch"):
            self.assertEqual(by_name[agy_name]["_meta"]["ui"]["visibility"], ["app"])


if __name__ == "__main__":
    unittest.main()
