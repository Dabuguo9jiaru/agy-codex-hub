from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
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
        codex_home = Path(self.tmp) / "codex-home"
        codex_home.mkdir()
        (codex_home / "auth.json").write_text('{"tokens":{"access_token":"dummy"}}', encoding="utf-8")
        self.enterContext(mock.patch.dict(os.environ, {
            "CODEX_HOME": str(codex_home),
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
                    self.assertEqual(disposition["available_choices"], ["handback_local", "wait_for_reset", "manual_resume", "cancel_task"])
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
            self.assertEqual(disposition["available_choices"], ["handback_local", "manual_resume", "cancel_task"])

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
        self.assertEqual(store.get_resume_spec(first)["args"], {**baseline, "execution_engine": "codex"})
        self.assertEqual(store.get_resume_spec(second)["args"], {
            **baseline, "execution_engine": "codex", "sandbox": "workspace-write", "allowed_paths": ["b.py"],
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

    def waiting(self, key, *, tool="codex_ask", resets_at=None, job_id=None):
        store = self.client._decision_store()
        row = store.record_pending(
            dedupe_key=key, source="codex", session_key="chat:source", resets_at=resets_at, job_id=job_id,
            available_choices=["wait_for_reset", "cancel_task"],
            resume_spec={"tool": tool, "args": {"prompt": "resume", "cwd": self.tmp, "acceptance_criteria": "ok"}},
        )
        return store.resolve(row["decision_id"], "wait_for_reset")["decision"]

    def healthy(self):
        return mock.patch.object(self.client, "evaluate_quota_guard", return_value={
            "paused": False, "strategy_tier": "normal", "primary_remaining_percent": 90,
        })

    def test_scheduler_sees_due_rows_beyond_ui_limit(self):
        store = self.client._decision_store()
        self.waiting("latest", resets_at=100)
        self.waiting("unknown")
        for i in range(51):
            self.waiting(f"due-{i}", resets_at=i + 1)
        self.waiting("future", resets_at=101)
        self.assertEqual(len(store.list_decisions()), 50)
        self.assertEqual([row["dedupe_key"] for row in store.list_due_waiting_decisions(100)],
                         ["unknown", *(f"due-{i}" for i in range(51)), "latest"])

    def test_cancel_after_reservation_prevents_all_worker_starts(self):
        store = self.client._decision_store()
        mark = store.mark_resumed
        seen = []

        def cancel_first(decision_id, **kwargs):
            job = self.client.job_manager.jobs[kwargs["resumed_job_id"]]
            seen.append(job)
            self.client.resolve_quota_decision(decision_id, "cancel_task")
            return mark(decision_id, **kwargs)

        with self.healthy(), mock.patch.object(store, "mark_resumed", side_effect=cancel_first), \
                mock.patch.object(self.client, "_start_job_worker") as worker:
            for tool in ("codex_start_task", "codex_run_task", "codex_review", "codex_ask", "codex_generate_image"):
                with self.subTest(tool=tool):
                    row = self.waiting(tool, tool=tool)
                    self.assertEqual(self.client.check_waiting_decisions(), [])
                    self.assertEqual(store.get(row["decision_id"])["state"], "cancelled")
                    self.assertEqual(seen[-1]["status"], "cancelled")
                    self.assertFalse(self.client.job_manager._active_workers)
                    self.assertNotIn(seen[-1].job_id, self.client.job_manager.jobs)
            worker.assert_not_called()

    def cli_cancel(self, decision_id):
        offline = QuotaDecisionStore(self.client._decision_store().db_path)
        result = offline.resolve(decision_id, "cancel_task", resolved_by="cli")
        self.assertEqual(result["outcome"], "accepted")
        self.assertEqual(result["decision"]["state"], "cancelled")
        return result["decision"]["resumed_job_id"]

    def test_cli_cancel_after_publish_prevents_worker_dispatch(self):
        row = self.waiting("before-dispatch", tool="codex_start_task")
        store = self.client._decision_store()
        publish = store.mark_resumed

        def publish_then_cancel(decision_id, **kwargs):
            committed = publish(decision_id, **kwargs)
            self.cli_cancel(decision_id)
            return committed

        with (
            self.healthy(),
            mock.patch.object(store, "mark_resumed", side_effect=publish_then_cancel),
            mock.patch.object(self.client, "_start_job_worker") as launch,
        ):
            self.client.check_waiting_decisions()
        launch.assert_not_called()
        job_id = store.get(row["decision_id"])["resumed_job_id"]
        status = self.client.task_status(job_id)
        self.assertTrue(status["cancel_requested"])
        self.assertEqual(status["status"], "cancelled")
        self.assertFalse(self.client.job_manager._active_workers)

    def test_cli_cancel_in_worker_preflight_prevents_turn(self):
        row = self.waiting("preflight")
        launch = self.client._start_job_worker

        def cancel_during_preflight(job, runner, **kwargs):
            return launch(job, runner, preflight=lambda: self.cli_cancel(row["decision_id"]))

        with (
            self.healthy(),
            mock.patch.object(self.client, "_ensure_recovery_watcher"),
            mock.patch.object(self.client, "_start_job_worker", side_effect=cancel_during_preflight),
            mock.patch.object(self.client, "ask") as ask,
        ):
            self.client.check_waiting_decisions()
        ask.assert_not_called()
        decision = self.client._decision_store().get(row["decision_id"])
        self.assertEqual(decision["state"], "cancelled")
        self.assertEqual(self.client.task_status(decision["resumed_job_id"])["status"], "cancelled")

    def test_progress_reconciles_cli_cancel_even_without_watcher(self):
        row = self.waiting("progress")
        continued = threading.Event()

        def turn(**kwargs):
            self.cli_cancel(row["decision_id"])
            kwargs["progress_cb"]("thread", "turn", None, None, "inProgress", "working")
            continued.set()
            return {"text": "late success"}

        with (
            self.healthy(),
            mock.patch.object(self.client, "_ensure_recovery_watcher"),
            mock.patch.object(self.client, "_execute_turn", side_effect=turn),
            mock.patch.object(self.client, "_try_interrupt") as interrupt,
        ):
            done, = self.client.check_waiting_decisions()
            status = self.client.task_status(done["resumed_job_id"], 3)
        self.assertFalse(continued.is_set())
        self.assertTrue(status["cancel_requested"])
        interrupt.assert_called_once_with("thread", "turn")
        self.assertEqual(status["status"], "cancelled")
        self.assertIsNone(status["result"])

    def test_watcher_interrupts_silent_turn_after_offline_cancel_and_exits(self):
        row = self.waiting("silent")
        running = threading.Event()
        interrupted = threading.Event()
        draining = threading.Event()
        progress = self.client._job_progress

        def observe_progress(**fields):
            progress(**fields)
            if fields.get("turn_id"):
                running.set()

        def rpc(method, params, **kwargs):
            if method == "thread/start":
                return {"thread": {"id": "silent-thread"}}
            if method == "turn/start":
                return {"turn": {"id": "silent-turn"}}
            self.assertEqual(method, "turn/interrupt")
            self.assertEqual(params, {"threadId": "silent-thread", "turnId": "silent-turn"})
            interrupted.set()
            return {}

        def observe_step(*args):
            draining.set()

        with (
            self.healthy(),
            mock.patch.object(self.client, "ensure_started"),
            mock.patch.object(self.client, "_request", side_effect=rpc),
            mock.patch.object(self.client, "_job_progress", side_effect=observe_progress),
            mock.patch.object(self.client, "_job_step", side_effect=observe_step),
        ):
            done, = self.client.check_waiting_decisions()
            self.assertTrue(running.wait(3))
            self.assertFalse(self.client._decision_store().has_waiting_decisions())
            watcher = self.client._recovery_thread
            self.assertIsNotNone(watcher)
            queue = self.client._thread_queues["silent-thread"]
            try:
                self.assertEqual(self.cli_cancel(row["decision_id"]), done["resumed_job_id"])
                self.assertTrue(interrupted.wait(3))
                # A last event can arrive before the interrupt is acknowledged.
                queue.put({"method": "item/started", "params": {"item": {"type": "commandExecution"}}})
                self.assertTrue(draining.wait(3))
                self.assertTrue(self.client.job_manager.active_resumed_jobs())
                self.assertEqual(self.client._in_flight_turns, 1)
            finally:
                queue.put({
                    "method": "turn/completed",
                    "params": {"turn": {"id": "silent-turn", "status": "interrupted"}},
                })
            status = self.client.task_status(done["resumed_job_id"], 3)
            watcher.join(3)
        self.assertTrue(status["cancel_requested"])
        self.assertEqual(status["status"], "cancelled")
        self.assertFalse(watcher.is_alive())
        self.assertEqual(self.client.job_manager.active_resumed_jobs(), [])

    def test_mcp_replays_cli_cancellation_for_original_and_resumed_jobs(self):
        original = self.client.job_manager.create_job("codex_ask")
        row = self.waiting("replay", job_id=original.job_id)
        entered = threading.Event()
        release = threading.Event()

        def turn(**kwargs):
            entered.set()
            release.wait(5)
            return {"text": "late success"}

        with (
            self.healthy(),
            mock.patch.object(self.client, "_ensure_recovery_watcher"),
            mock.patch.object(self.client, "_execute_turn", side_effect=turn),
        ):
            done, = self.client.check_waiting_decisions()
            try:
                self.assertTrue(entered.wait(3))
                job_id = self.cli_cancel(row["decision_id"])
                self.assertFalse(self.client.task_status(job_id)["cancel_requested"])
                replay = self.client.resolve_quota_decision(row["decision_id"], "cancel_task")
                self.assertEqual(replay["outcome"], "already_resolved")
                self.assertTrue(replay["cancelled_job"])
                self.assertTrue(self.client.task_status(job_id)["cancel_requested"])
                self.assertEqual(original["status"], "cancelled")
            finally:
                release.set()
            self.assertEqual(self.client.task_status(done["resumed_job_id"], 3)["status"], "cancelled")

    def test_image_resume_commits_before_start_and_cancels_both_jobs(self):
        store = self.client._decision_store()
        row = self.waiting("image", tool="codex_generate_image", job_id="old")
        observed = []

        def worker(job, runner, **kwargs):
            observed.append(store.get(row["decision_id"]))
            runner()

        with self.healthy(), mock.patch.object(self.client, "_start_job_worker", side_effect=worker), \
                mock.patch.object(self.client, "generate_image") as generate:
            done, = self.client.check_waiting_decisions()
        self.assertEqual(observed, [done])
        self.assertEqual(done["state"], "resolved")
        self.assertIn(done["resumed_job_id"], self.client.job_manager.jobs)
        self.assertEqual(generate.call_args.kwargs["variants"], 2)
        with mock.patch.object(self.client, "cancel_task", wraps=self.client.cancel_task) as cancel:
            result = self.client.resolve_quota_decision(row["decision_id"], "cancel_task")
        self.assertEqual(result["decision"]["state"], "cancelled")
        self.assertEqual(cancel.call_args_list, [mock.call("old"), mock.call(done["resumed_job_id"])])

    def test_failed_resume_commit_releases_capacity_before_dispatch(self):
        row = self.waiting("db-failure")
        store = self.client._decision_store()
        with (
            self.healthy(),
            mock.patch.object(store, "mark_resumed", side_effect=sqlite3.OperationalError("locked")),
            mock.patch.object(self.client, "_start_job_worker") as worker,
        ):
            failed, = self.client.check_waiting_decisions()
        worker.assert_not_called()
        self.assertEqual(failed["state"], "action_failed")
        self.assertEqual(failed["decision_id"], row["decision_id"])
        self.assertEqual(failed["resolution_note"], "locked")
        self.assertFalse(self.client.job_manager._active_workers)
        self.assertFalse(self.client.job_manager.jobs)

    def test_failed_worker_launch_does_not_leave_a_resolved_decision(self):
        self.waiting("worker-failure")
        with (
            self.healthy(),
            mock.patch.object(self.client, "_ensure_recovery_watcher"),
            mock.patch.object(threading.Thread, "start", side_effect=RuntimeError("no workers")),
        ):
            failed, = self.client.check_waiting_decisions()
        self.assertEqual(failed["state"], "action_failed")
        self.assertEqual(failed["resolution_note"], "no workers")
        self.assertFalse(self.client.job_manager._active_workers)

    def test_adoption_invalidates_old_revision_and_propagates_database_errors(self):
        store = self.client._decision_store()
        row = self.waiting("move")
        key = row["decision_id"]
        claimed = store.claim_for_resume(key, expected_revision=row["revision"])
        self.assertIsNone(store.mark_resumed(key, expected_revision=row["revision"], resumed_job_id="stale"))
        with mock.patch("codex_mcp.quota_decisions.time.time", return_value=claimed["updated_at"] + 1):
            self.assertEqual(store.adopt_session("chat:source", "chat:target"), 1)
        moved = store.get(key)
        self.assertEqual(moved["revision"], claimed["revision"] + 1)
        self.assertGreater(moved["updated_at"], claimed["updated_at"])
        self.assertEqual(moved["state"], "waiting_reset")
        self.assertEqual(store.adopt_session("chat:source", "chat:target"), 0)
        self.assertEqual(store.get(key), moved)
        with mock.patch.object(store, "adopt_session", side_effect=sqlite3.OperationalError("locked")):
            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                self.client.adopt_session_override("conv-source", "chat:target")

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
                mock.patch.object(restarted, "start_task", wraps=restarted.start_task) as start_mock,
                mock.patch.object(restarted, "run_task", return_value={"text": "done"}),
                mock.patch("codex_mcp.jobs.uuid.uuid4", return_value=mock.Mock(hex="job-auto-1")),
            ):
                progressed = restarted.check_waiting_decisions(allow_live_refresh=True)
                self.assertEqual(len(progressed), 1)
                self.assertEqual(progressed[0]["state"], "resolved")
                self.assertEqual(progressed[0]["resumed_job_id"], "job-auto-1")
                self.assertEqual(restarted.task_status("job-auto-1", 3)["status"], "completed")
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

    def test_recovery_watcher_and_withdraw_queued_do_not_deadlock(self) -> None:
        self.client._recovery_poll_sec = 0.01
        self.client.set_prefs({"quota_exhausted_behavior": "ask_user"}, session_key="chat:lock")
        errors: list[BaseException] = []
        barrier = threading.Barrier(2)

        def watcher_spam() -> None:
            try:
                barrier.wait(timeout=2)
                for _ in range(30):
                    self.client._ensure_recovery_watcher()
                    _ = self.client.job_manager.active_resumed_jobs()
                    _ = self.client._decision_store().has_waiting_decisions()
            except BaseException as exc:
                errors.append(exc)

        def withdraw_spam() -> None:
            try:
                barrier.wait(timeout=2)
                for i in range(30):
                    job = self.client.job_manager.create_job(
                        "codex_run_task", session_key="chat:lock", cwd=self.tmp, prompt=f"task-{i}",
                    )
                    self.client.withdraw_queued_jobs(
                        reason="5h_quota_low", resets_at=int(time.time()) + 300,
                        resets_at_iso="2026-12-20T00:00:00+00:00", _agy_availability="usable",
                    )
                    self.assertEqual(job["status"], "failed")
            except BaseException as exc:
                errors.append(exc)

        t1 = threading.Thread(target=watcher_spam, daemon=True)
        t2 = threading.Thread(target=withdraw_spam, daemon=True)
        t1.start()
        t2.start()
        t1.join(timeout=5)
        t2.join(timeout=5)
        self.assertFalse(t1.is_alive(), "watcher thread deadlocked with withdraw_queued")
        self.assertFalse(t2.is_alive(), "withdraw_queued thread deadlocked with recovery watcher")
        self.assertEqual(errors, [])

    def test_active_resumed_decision_survives_terminal_pruning_until_finished(self) -> None:
        store = self.client._decision_store()
        active_row = self.waiting("long-running-resumed", tool="codex_start_task")
        claimed = store.claim_for_resume(active_row["decision_id"], expected_revision=active_row["revision"])
        resumed = store.mark_resumed(
            active_row["decision_id"], expected_revision=claimed["revision"], resumed_job_id="job-long-1",
        )
        self.assertEqual(resumed["state"], "resolved")

        # Create 115 newer terminal decisions to trigger _prune_locked (> _MAX_TERMINAL_ROWS = 100).
        for idx in range(115):
            extra = store.record_pending(
                dedupe_key=f"codex:chat:prune:{idx}", source="codex", session_key="chat:prune",
                available_choices=["handback_local", "cancel_task"],
            )
            store.resolve(extra["decision_id"], "handback_local")
        # Trigger another record_pending so _prune_locked executes after all 115 terminal updates.
        trigger = store.record_pending(
            dedupe_key="codex:chat:prune:trigger", source="codex", session_key="chat:prune",
            available_choices=["handback_local", "cancel_task"],
        )
        store.resolve(trigger["decision_id"], "handback_local")

        # Active resumed decision MUST still exist and accept offline CLI cancel_task!
        still_there = store.get(active_row["decision_id"])
        self.assertIsNotNone(still_there)
        self.assertEqual(still_there["resumed_job_id"], "job-long-1")

        # Verify a second active resumed decision becomes prunable once mark_resume_finished() runs.
        second = self.waiting("finished-resumed", tool="codex_start_task")
        c2 = store.claim_for_resume(second["decision_id"], expected_revision=second["revision"])
        store.mark_resumed(second["decision_id"], expected_revision=c2["revision"], resumed_job_id="job-done-2")
        self.assertTrue(store.mark_resume_finished(second["decision_id"], resumed_job_id="job-done-2"))
        # Backdate updated_at slightly so it is older than the 100 newest terminal rows.
        with store._connect(immediate=True) as conn:
            conn.execute("UPDATE quota_decisions SET updated_at = 1.0 WHERE id = ?", (second["decision_id"],))
        after_finish = store.record_pending(
            dedupe_key="codex:chat:prune:after", source="codex", session_key="chat:prune",
            available_choices=["handback_local", "cancel_task"],
        )
        store.resolve(after_finish["decision_id"], "handback_local")
        self.assertIsNone(store.get(second["decision_id"]))
        self.assertEqual(self.cli_cancel(active_row["decision_id"]), "job-long-1")

    def test_transient_sqlite_error_during_in_turn_progress_does_not_abort_turn(self) -> None:
        row = self.waiting("transient-db-err")
        store = self.client._decision_store()
        orig_cancelled_ids = store.cancelled_decision_ids
        in_turn_calls = 0

        def flaky_cancelled_ids(ids):
            nonlocal in_turn_calls
            job = self.client._current_job()
            if job is not None and job.get("turn_started"):
                in_turn_calls += 1
                if in_turn_calls == 1:
                    raise sqlite3.OperationalError("database is locked")
            return orig_cancelled_ids(ids)

        def rpc(method, params, **kwargs):
            if method == "thread/start":
                return {"thread": {"id": "flaky-db-thread"}}
            if method == "turn/start":
                def push_events():
                    q = self.client._thread_queues["flaky-db-thread"]
                    q.put({"method": "item/started", "params": {"item": {"type": "commandExecution"}}})
                    q.put({
                        "method": "item/completed",
                        "params": {"item": {"type": "agentMessage", "phase": "final_answer", "text": "ok after lock"}},
                    })
                    q.put({"method": "turn/completed", "params": {"turn": {"id": "flaky-turn", "status": "completed"}}})
                threading.Timer(0.02, push_events).start()
                return {"turn": {"id": "flaky-turn"}}
            raise AssertionError(f"Unexpected RPC {method}")

        with (
            self.healthy(),
            mock.patch.object(self.client, "_ensure_recovery_watcher"),
            mock.patch.object(self.client, "ensure_started"),
            mock.patch.object(self.client, "_request", side_effect=rpc),
            mock.patch.object(store, "cancelled_decision_ids", side_effect=flaky_cancelled_ids),
        ):
            done, = self.client.check_waiting_decisions()
            status = self.client.task_status(done["resumed_job_id"], 3)
        self.assertGreaterEqual(in_turn_calls, 1)
        self.assertEqual(status["status"], "completed")
        self.assertEqual(status["result"]["text"], "ok after lock")

    def test_mid_turn_exception_interrupts_or_resets_before_releasing_write_scope(self) -> None:
        self.client._turn_interrupt_drain_sec = 0.05
        order: list[str] = []
        orig_guard = self.client._write_scope_guard

        @mock.MagicMock
        def unused():
            pass

        from contextlib import contextmanager

        @contextmanager
        def tracked_write_guard(*args, **kwargs):
            with orig_guard(*args, **kwargs):
                try:
                    yield
                finally:
                    order.append("write_scope_released")

        def rpc(method, params, **kwargs):
            if method == "thread/start":
                return {"thread": {"id": "crash-thread"}}
            if method == "turn/start":
                def push_item():
                    self.client._thread_queues["crash-thread"].put(
                        {"method": "item/started", "params": {"item": {"type": "commandExecution"}}}
                    )
                threading.Timer(0.01, push_item).start()
                return {"turn": {"id": "crash-turn"}}
            if method == "turn/interrupt":
                order.append("turn_interrupted")
                self.client._thread_queues["crash-thread"].put(
                    {"method": "turn/completed", "params": {"turn": {"id": "crash-turn", "status": "interrupted"}}}
                )
                return {}
            raise AssertionError(f"Unexpected RPC {method}")

        with (
            mock.patch.object(self.client, "ensure_started"),
            mock.patch.object(self.client, "_ensure_codex_enabled"),
            mock.patch.object(self.client, "_request", side_effect=rpc),
            mock.patch.object(self.client, "_write_scope_guard", side_effect=tracked_write_guard),
            mock.patch.object(self.client, "_job_step", side_effect=RuntimeError("boom in callback")),
        ):
            with self.assertRaisesRegex(RuntimeError, "boom in callback"):
                self.client.run_task(prompt="Modify repo", cwd=self.tmp, sandbox="workspace-write")

        self.assertEqual(order, ["turn_interrupted", "write_scope_released"])
        self.assertNotIn("active_turn_id", self.client._threads.get("crash-thread", {}))

    def test_handback_and_wait_transition_telemetry_states_and_enforce_wrapup_reserve(self) -> None:
        from codex_mcp.prefs import effective_codex_guard_threshold

        # 1. Antigravity wrap-up reserves 0% Codex quota; Codex wrap-up adds reserve onto 5h dispatch threshold.
        self.client.set_prefs({"quota_guard_5h_min_remaining_percent": 5})
        self.client.set_prefs(
            {
                "handback_wrapup_owner": "antigravity",
                "codex_wrapup_reserve_percent": 4,
            },
            session_key="chat:agy-wrap",
        )
        eff_agy, base_agy, res_agy = effective_codex_guard_threshold(self.client.get_prefs("chat:agy-wrap"))
        self.assertEqual((eff_agy, base_agy, res_agy), (5.0, 5.0, 0.0))

        self.client.set_prefs(
            {
                "handback_wrapup_owner": "codex",
                "codex_wrapup_reserve_percent": 4,
                "quota_exhausted_behavior": "auto_handback",
            },
            session_key="chat:codex-wrap",
        )
        eff_cdx, base_cdx, res_cdx = effective_codex_guard_threshold(self.client.get_prefs("chat:codex-wrap"))
        self.assertEqual((eff_cdx, base_cdx, res_cdx), (9.0, 5.0, 4.0))

        # At 7% 5h remaining (70% weekly), chat:agy-wrap (threshold 5%) is NOT paused, while chat:codex-wrap (threshold 9%) IS paused!
        future_reset = int(time.time()) + 1800
        seven_pct_quota = {
            "available": True,
            "account_id": "default",
            "ordinary_usage_allowed": True,
            "primary": {"remaining_percent": 7, "used_percent": 93, "resets_at": future_reset},
            "secondary": {"remaining_percent": 70, "used_percent": 30, "resets_at": future_reset + 86400},
            "fetched_at": int(time.time()),
        }
        self.client._quota_cache = (time.monotonic(), seven_pct_quota)
        guard_agy = self.client.evaluate_quota_guard(quota=seven_pct_quota, session_key="chat:agy-wrap")
        self.assertFalse(guard_agy["paused"])
        guard_cdx = self.client.evaluate_quota_guard(quota=seven_pct_quota, session_key="chat:codex-wrap")
        self.assertTrue(guard_cdx["paused"])
        self.assertEqual(guard_cdx["threshold_percent"], 9.0)
        self.assertEqual(guard_cdx["wrapup_reserve_percent"], 4.0)

        # 2. Choosing wait_for_reset transitions telemetry record to 'waiting_reset' (not counted as hard failure).
        cid_wait = self.client.telemetry.start_call(
            tool="codex_start_task",
            model="gpt-6.3-astra",
            reasoning_effort="high",
            sandbox="workspace-write",
            cwd=self.tmp,
            prompt="Long task waiting for reset",
            job_id="job-wait-1",
            session_key="chat:wait-state",
        )
        self.client.telemetry.record_step(cid_wait, "reasoning", "Completed initial analysis")
        self.client.telemetry.finish_call(
            cid_wait,
            status="failed",
            duration_ms=1200,
            error="CODEX_QUOTA_EXCEEDED: usage limit hit",
        )
        dec_wait = self.client._decision_store().record_pending(
            dedupe_key="codex:chat:wait-state:execute:1",
            source="codex",
            session_key="chat:wait-state",
            stage="execute",
            job_id="job-wait-1",
            cwd=self.tmp,
            resets_at=future_reset,
            resets_at_iso="2026-12-20T01:31:30+00:00",
            available_choices=["handback_local", "wait_for_reset", "cancel_task"],
            resume_spec={"tool": "codex_start_task", "args": {"prompt": "Long task", "cwd": self.tmp}},
        )
        with mock.patch.object(self.client, "_ensure_recovery_watcher"):
            res_wait = self.client.resolve_quota_decision(
                dec_wait["decision_id"], "wait_for_reset", session_key="chat:wait-state",
            )
        self.assertEqual(res_wait["outcome"], "accepted")
        snap_wait = self.client.get_telemetry(session_key="chat:wait-state", session_only=True)
        self.assertEqual(snap_wait["history"][0]["status"], "waiting_reset")
        self.assertEqual(snap_wait["stats"]["failed_count"], 0)

        # 3. Choosing handback_local with Antigravity owner wraps up locally (0 Codex turns) and sets status='handed_back'.
        cid_hb = self.client.telemetry.start_call(
            tool="codex_run_task",
            model="gpt-6.3-astra",
            reasoning_effort="high",
            sandbox="workspace-write",
            cwd=self.tmp,
            prompt="Backend refactor handed back",
            thread_id="th-hb-1",
            job_id="job-hb-1",
            session_key="chat:agy-wrap",
        )
        self.client.telemetry.record_step(cid_hb, "fileChange", "Updated codex_mcp/client.py")
        self.client.telemetry.finish_call(
            cid_hb,
            status="failed",
            duration_ms=2500,
            changed_files=[{"path": "codex_mcp/client.py", "status": "M"}],
            error="CODEX_QUOTA_EXCEEDED: usage limit hit",
        )
        dec_hb = self.client._decision_store().record_pending(
            dedupe_key="codex:chat:agy-wrap:execute:1",
            source="codex",
            session_key="chat:agy-wrap",
            stage="execute",
            job_id="job-hb-1",
            thread_id="th-hb-1",
            cwd=self.tmp,
            available_choices=["handback_local", "cancel_task"],
        )
        with mock.patch.object(self.client, "_execute_turn") as exec_turn_mock:
            res_hb = self.client.resolve_quota_decision(
                dec_hb["decision_id"], "handback_local", session_key="chat:agy-wrap",
            )
        exec_turn_mock.assert_not_called()
        self.assertEqual(res_hb["outcome"], "accepted")
        self.assertEqual(res_hb["wrapup"]["owner"], "antigravity")
        self.assertFalse(res_hb["wrapup"]["used_reserved_quota"])
        self.assertIn("codex_mcp/client.py", res_hb["wrapup"]["summary"])
        snap_hb = self.client.get_telemetry(session_key="chat:agy-wrap", session_only=True)
        self.assertEqual(snap_hb["history"][0]["status"], "handed_back")
        self.assertEqual(snap_hb["history"][0]["wrapup_owner"], "antigravity")

        # 4. Choosing handback_local with Codex owner uses the reserved 5h margin for read-only wrap-up,
        #    and degrades cleanly to Antigravity wrap-up if weekly quota is hard-exhausted.
        self.client._quota_guard_state = {"paused": True, "account_id": "default", "reason": "5h_quota_low"}
        self.client._quota_cache = (time.monotonic(), seven_pct_quota)
        cid_cdx = self.client.telemetry.start_call(
            tool="codex_run_task",
            model="gpt-6.3-astra",
            reasoning_effort="high",
            sandbox="workspace-write",
            cwd=self.tmp,
            prompt="Codex wrap-up task",
            thread_id="th-cdx-1",
            job_id="job-cdx-1",
            session_key="chat:codex-wrap",
        )
        self.client.telemetry.finish_call(cid_cdx, status="failed", error="CODEX_QUOTA_PAUSED: 5h guard")
        dec_cdx = self.client._decision_store().record_pending(
            dedupe_key="codex:chat:codex-wrap:execute:1",
            source="codex",
            session_key="chat:codex-wrap",
            stage="execute",
            job_id="job-cdx-1",
            thread_id="th-cdx-1",
            cwd=self.tmp,
            available_choices=["handback_local", "cancel_task"],
        )
        with mock.patch.object(
            self.client,
            "_execute_turn",
            return_value={"text": "已完成接口封装（修改 client.py）；剩余单测请反重力继续完成。"},
        ) as wrap_turn:
            res_cdx = self.client.resolve_quota_decision(
                dec_cdx["decision_id"], "handback_local", session_key="chat:codex-wrap",
            )
        wrap_turn.assert_called_once()
        self.assertEqual(wrap_turn.call_args.kwargs["sandbox"], "read-only")
        self.assertEqual(wrap_turn.call_args.kwargs["reasoning_effort"], "low")
        self.assertEqual(res_cdx["wrapup"]["owner"], "codex")
        self.assertTrue(res_cdx["wrapup"]["used_reserved_quota"])
        snap_cdx = self.client.get_telemetry(session_key="chat:codex-wrap", session_only=True)
        self.assertEqual(snap_cdx["history"][0]["status"], "handed_back")
        self.assertEqual(snap_cdx["history"][0]["wrapup_owner"], "codex")
        self.assertIn("已完成接口封装", snap_cdx["history"][0]["wrapup_summary"])

        # Hard weekly exhaustion degrades Codex wrap-up safely to local Antigravity summary
        self.client._quota_guard_state = {"paused": True, "account_id": "default", "reason": "weekly_quota_exhausted"}
        degraded = self.client._perform_handback_wrapup(
            prefs=self.client.get_prefs("chat:codex-wrap"),
            cwd=self.tmp,
            thread_id="th-cdx-1",
            session_key="chat:codex-wrap",
        )
        self.assertEqual(degraded["owner"], "antigravity")
        self.assertEqual(degraded["requested_owner"], "codex")
        self.assertEqual(degraded["fallback_reason"], "no_remaining_wrapup_quota")

        # 5. Legacy failed CODEX_QUOTA_* record in telemetry.jsonl with an already-resolved handback decision
        #    projects cleanly as 'handed_back' on read.
        cid_legacy = self.client.telemetry.start_call(
            tool="codex_start_task",
            model="gpt-6.3-astra",
            reasoning_effort="high",
            sandbox="workspace-write",
            cwd=self.tmp,
            prompt="Historical interrupted job",
            job_id="job-legacy-1",
            session_key="chat:legacy-proj",
        )
        self.client.telemetry.finish_call(
            cid_legacy, status="failed", error="CODEX_QUOTA_EXCEEDED: historical limit",
        )
        dec_legacy = self.client._decision_store().record_pending(
            dedupe_key="codex:chat:legacy-proj:execute:1",
            source="codex",
            session_key="chat:legacy-proj",
            stage="execute",
            job_id="job-legacy-1",
            available_choices=["handback_local", "cancel_task"],
        )
        self.client._decision_store().resolve(dec_legacy["decision_id"], "handback_local", resolved_by="chat")
        snap_legacy = self.client.get_telemetry(session_key="chat:legacy-proj", session_only=True)
        self.assertEqual(snap_legacy["history"][0]["status"], "handed_back")
        self.assertTrue(snap_legacy["history"][0]["wrapup_summary"])

    def test_exhausted_quota_suppresses_auto_refresh_until_recorded_reset_time(self) -> None:
        now = time.time()
        # 1. Weekly exhausted with future weekly reset and fresh probe (<15m): suppresses auto-refresh
        weekly_exhausted = {
            "available": True,
            "account_id": "default",
            "fetched_at": int(now - 600),
            "ordinary_usage_allowed": False,
            "primary": {"remaining_percent": 52, "used_percent": 48, "resets_at": int(now - 60)},
            "secondary": {"remaining_percent": 0, "used_percent": 100, "resets_at": int(now + 3600)},
        }
        self.client._quota_cache = (time.monotonic() - 600, weekly_exhausted)
        with mock.patch.object(self.client, "_fetch_rate_limits_live") as live_mock:
            res = self.client.get_rate_limits(force=False)
            live_mock.assert_not_called()
            self.assertEqual(res["secondary"]["remaining_percent"], 0)
            self.assertEqual(res["next_auto_refresh_at"], int(weekly_exhausted["fetched_at"] + 900))

        # 1b. Once the 15m silent-reset probe interval elapses, auto-refresh runs a live probe
        weekly_probe_due = {
            **weekly_exhausted,
            "fetched_at": int(now - 905),
        }
        self.client._quota_cache = (time.monotonic() - 905, weekly_probe_due)
        with mock.patch.object(self.client, "_fetch_rate_limits_live", return_value=weekly_probe_due) as live_mock:
            self.client.get_rate_limits(force=False)
            live_mock.assert_called_once()

        # 1c. When recorded reset is sooner than the 15m probe window, next_auto_refresh_at caps at resets_at
        weekly_reset_soon = {
            **weekly_exhausted,
            "fetched_at": int(now - 60),
            "secondary": {"remaining_percent": 0, "used_percent": 100, "resets_at": int(now + 120)},
        }
        self.client._quota_cache = (time.monotonic() - 60, weekly_reset_soon)
        with mock.patch.object(self.client, "_fetch_rate_limits_live") as live_mock:
            res = self.client.get_rate_limits(force=False)
            live_mock.assert_not_called()
            self.assertEqual(res["next_auto_refresh_at"], int(weekly_reset_soon["secondary"]["resets_at"]))

        # Manual force=True still triggers live refresh
        self.client._quota_cache = (time.monotonic() - 60, weekly_exhausted)
        with mock.patch.object(self.client, "_fetch_rate_limits_live", return_value=weekly_exhausted) as live_mock:
            self.client.get_rate_limits(force=True)
            live_mock.assert_called_once()

        # 2. Once recorded weekly reset time has passed, auto-refresh resumes immediately
        weekly_reset_passed = {
            **weekly_exhausted,
            "secondary": {"remaining_percent": 0, "used_percent": 100, "resets_at": int(now - 10)},
        }
        self.client._quota_cache = (time.monotonic() - 5, weekly_reset_passed)
        with mock.patch.object(self.client, "_fetch_rate_limits_live", return_value={"available": True, "account_id": "default"}) as live_mock:
            self.client.get_rate_limits(force=False)
            live_mock.assert_called_once()

        # 3. Weekly > 0 but 5h exhausted with future 5h reset -> suppresses within 15m, probes after 15m
        five_h_exhausted = {
            "available": True,
            "account_id": "default",
            "fetched_at": int(now - 600),
            "ordinary_usage_allowed": True,
            "primary": {"remaining_percent": 0, "used_percent": 100, "resets_at": int(now + 1800)},
            "secondary": {"remaining_percent": 40, "used_percent": 60, "resets_at": int(now + 86400)},
        }
        self.client._quota_cache = (time.monotonic() - 600, five_h_exhausted)
        with mock.patch.object(self.client, "_fetch_rate_limits_live") as live_mock:
            res = self.client.get_rate_limits(force=False)
            live_mock.assert_not_called()
            self.assertEqual(res["next_auto_refresh_at"], int(five_h_exhausted["fetched_at"] + 900))

        five_h_probe_due = {**five_h_exhausted, "fetched_at": int(now - 905)}
        self.client._quota_cache = (time.monotonic() - 905, five_h_probe_due)
        with mock.patch.object(self.client, "_fetch_rate_limits_live", return_value=five_h_probe_due) as live_mock:
            self.client.get_rate_limits(force=False)
            live_mock.assert_called_once()

        # 4. Weekly > 0 and 5h > 0 with stale cache (>120s) -> refreshes normally
        healthy_stale = {
            "available": True,
            "account_id": "default",
            "fetched_at": int(now - 600),
            "ordinary_usage_allowed": True,
            "primary": {"remaining_percent": 50, "used_percent": 50, "resets_at": int(now + 1800)},
            "secondary": {"remaining_percent": 40, "used_percent": 60, "resets_at": int(now + 86400)},
        }
        self.client._quota_cache = (time.monotonic() - 600, healthy_stale)
        with mock.patch.object(self.client, "_fetch_rate_limits_live", return_value=healthy_stale) as live_mock:
            self.client.get_rate_limits(force=False)
            live_mock.assert_called_once()

    def test_live_quota_recovery_clears_persisted_pause_even_when_codex_disabled(self) -> None:
        now = int(time.time())
        self.client.set_prefs({"codex_enabled": False})
        stale_pause = {
            "paused": True,
            "account_id": "default",
            "threshold_percent": 5.0,
            "triggered_at": now - 3600,
            "resets_at": now + 3 * 86400,
            "resets_at_iso": "2026-12-20T01:31:30+00:00",
            "reset_estimated": False,
            "primary_remaining_percent": 52,
            "primary_used_percent": 48,
            "reason": "weekly_quota_exhausted",
        }
        with self.client._lifecycle_lock:
            self.client._set_quota_guard_state_locked(stale_pause)
        self.assertTrue(self.client._quota_guard_path.is_file())
        self.assertTrue(self.client.is_codex_quota_known_unavailable())

        # Defense-in-depth: even before live reconciliation clears disk pause, a fresher recovered cache unlocks reads
        recovered_cache = {
            "available": True,
            "account_id": "default",
            "ordinary_usage_allowed": True,
            "primary": {"remaining_percent": 100, "used_percent": 0, "resets_at": now + 5 * 3600},
            "secondary": {"remaining_percent": 99, "used_percent": 1, "resets_at": now + 7 * 86400},
            "fetched_at": now,
        }
        self.client._quota_cache = (time.monotonic(), recovered_cache)
        self.assertFalse(self.client.is_codex_quota_known_unavailable())
        cached_guard = self.client._read_cached_quota_guard({**self.client.get_prefs(), "codex_enabled": True})
        self.assertFalse(cached_guard["paused"])
        self.assertEqual(cached_guard["strategy_tier"], "normal")

        # Live refresh while codex_enabled=False must also clear persisted pause state on disk and in memory
        with (
            mock.patch.object(self.client, "ensure_started"),
            mock.patch.object(
                self.client,
                "_request",
                return_value={
                    "ordinaryUsageAllowed": True,
                    "rateLimits": {
                        "planType": "plus",
                        "primary": {"usedPercent": 0, "windowDurationMins": 300, "resetsAt": now + 5 * 3600},
                        "secondary": {"usedPercent": 1, "windowDurationMins": 10080, "resetsAt": now + 7 * 86400},
                    },
                    "rateLimitResetCredits": {"availableCount": 1, "credits": []},
                },
            ),
        ):
            payload = self.client._fetch_rate_limits_live()
        self.assertTrue(payload["available"])
        self.assertNotIn("next_auto_refresh_at", payload)
        self.assertIsNone(self.client._quota_guard_state)
        self.assertFalse(self.client._quota_guard_path.is_file())
        self.assertFalse(self.client.is_codex_quota_known_unavailable())

    def test_manual_resume_choice_pauses_cleanly_without_auto_resume(self) -> None:
        self.client.set_prefs({"quota_exhausted_behavior": "ask_user"}, session_key="chat:manual")
        reset = int(time.time()) + 14400
        quota = {
            "available": True,
            "primary": {"remaining_percent": 0, "used_percent": 100, "resets_at": reset},
        }
        with mock.patch.object(self.client, "get_cached_rate_limits", return_value=quota):
            blocked = run_server.handle_message(self.client, {
                "method": "tools/call",
                "params": {"name": "codex-ask", "arguments": {"prompt": "Fix settlement", "session_key": "chat:manual"}},
            })
        self.assertTrue(blocked["isError"])
        disp = blocked["structuredContent"]["quota_disposition"]
        self.assertEqual(disp["available_choices"], ["handback_local", "wait_for_reset", "manual_resume", "cancel_task"])
        self.assertIn("manual_resume", blocked["content"][0]["text"])
        self.assertIn("do NOT call schedule or hand back locally", blocked["content"][0]["text"])

        # Also attach a linked continuity task to verify manual_resume prevents background orphan auto-resume.
        store = self.client._decision_store()
        logical_id = "lt_manual123456"
        store.upsert_continuity_task(
            logical_id, job_id="job_manual", session_key="chat:manual", tool="codex_run_task", engine="codex",
            binding_mode="follow_global", state="pending", current_account_id="default",
            resume_spec={"tool": "codex_run_task", "args": {"prompt": "Fix settlement", "cwd": self.tmp}},
            checkpoint={"cwd": self.tmp, "baseline_status_map": {}, "checkpoint_status_map": {}, "allowed_paths": None, "files_modified": [], "uncertain_commands": []},
        )
        rec = store.record_pending(
            dedupe_key=f"codex:chat:manual:execute:sig:{reset}:{logical_id}",
            source="codex",
            session_key="chat:manual",
            stage="execute",
            reason="usage_limit_exceeded",
            resets_at=reset,
            available_choices=["handback_local", "wait_for_reset", "manual_resume", "cancel_task"],
            recommended_choice="handback_local",
            resume_spec={"tool": "codex_run_task", "args": {"prompt": "Fix settlement", "cwd": self.tmp}},
        )

        reply = run_server.handle_message(self.client, {
            "method": "tools/call",
            "params": {
                "name": "agy-codex-resolve-quota-decision",
                "arguments": {
                    "decision_id": rec["decision_id"],
                    "action": "manual_resume",
                    "expected_revision": rec["revision"],
                    "session_key": "chat:manual",
                },
            },
        })
        self.assertFalse(reply.get("isError"))
        payload = reply["structuredContent"]
        self.assertEqual(payload["outcome"], "accepted")
        self.assertEqual(payload["decision"]["state"], "resolved")
        self.assertEqual(payload["decision"]["choice"], "manual_resume")
        self.assertFalse(payload["decision"]["auto_resume"])
        self.assertIn("Paused for manual reply", payload["next_hint"])
        # Linked continuity task is cancelled so recovery watcher will never auto-resume behind user's back.
        self.assertEqual(store.get_continuity_task(logical_id)["state"], "cancelled")
        self.assertEqual(store.list_recoverable_continuity_tasks(session_key="chat:manual"), [])
        self.assertFalse(store.has_waiting_decisions())

        # Switching an already-waiting decision to manual_resume also revokes auto-resume cleanly.
        waiting_row = self.waiting("codex:chat:manual:wait_to_manual", resets_at=reset)
        switched = self.client.resolve_quota_decision(
            waiting_row["decision_id"], "manual_resume", expected_revision=waiting_row["revision"],
            resolved_by="sidebar", session_key="chat:source",
        )
        self.assertEqual(switched["outcome"], "accepted")
        self.assertEqual(switched["decision"]["state"], "resolved")
        self.assertEqual(switched["decision"]["choice"], "manual_resume")
        self.assertFalse(switched["decision"]["auto_resume"])

    def test_pool_earliest_standby_reset_drives_disposition_and_auto_rotates_on_recovery(self) -> None:
        now = int(time.time())
        active_home = Path(self.tmp) / "codex-active"
        standby_home = Path(self.tmp) / "codex-standby"
        manual_home = Path(self.tmp) / "codex-manual"
        for home in (active_home, standby_home, manual_home):
            home.mkdir(parents=True, exist_ok=True)
            (home / "auth.json").write_text('{"tokens":{"id_token":""}}', encoding="utf-8")

        accounts = [
            {"id": "default", "label": "guet.gemini@gmail.com", "codex_home": str(active_home), "enabled": True, "auto_switch_enabled": True},
            {"id": "lizhou112358", "label": "lizhou112358", "codex_home": str(standby_home), "enabled": True, "auto_switch_enabled": True},
            {"id": "manual_only", "label": "manual_only", "codex_home": str(manual_home), "enabled": True, "auto_switch_enabled": False},
        ]
        self.client.set_prefs({
            "codex_accounts": accounts,
            "account_rotation_enabled": True,
            "quota_exhausted_behavior": "ask_user",
        })
        self.client.account_pool.set_active_account("default", accounts)

        active_reset = now + 3 * 3600 + 54 * 60   # 3h 54m (06:05)
        standby_reset = now + 1 * 3600 + 34 * 60  # 1h 34m (03:45)
        manual_reset = now + 20 * 60              # 20m, must be ignored (auto_switch_enabled=False)
        weekly_reset = now + 6 * 86400

        self.client.account_pool.record_account_quota(
            "lizhou112358",
            primary_remaining=0, primary_used=100,
            secondary_remaining=78, secondary_resets_at=weekly_reset,
            resets_at=standby_reset, plan_type="plus",
            paused=True, reason="5h_quota_low", triggered_at=now - 3600,
            primary_reset_trusted=True,
        )
        self.client.account_pool.record_account_quota(
            "manual_only",
            primary_remaining=0, primary_used=100,
            secondary_remaining=90, secondary_resets_at=weekly_reset,
            resets_at=manual_reset, plan_type="plus",
            paused=True, reason="5h_quota_low", triggered_at=now - 600,
            primary_reset_trusted=True,
        )

        active_quota = {
            "available": True,
            "account_id": "default",
            "primary": {"remaining_percent": 0, "used_percent": 100, "resets_at": active_reset},
            "secondary": {"remaining_percent": 84, "used_percent": 16, "resets_at": weekly_reset},
            "fetched_at": now,
        }
        with mock.patch.object(self.client, "get_cached_rate_limits", return_value=active_quota):
            blocked = run_server.handle_message(self.client, {
                "method": "tools/call",
                "params": {"name": "codex-ask", "arguments": {"prompt": "Finish fix", "session_key": "chat:pool-reset"}},
            })
        self.assertTrue(blocked["isError"])
        disp = blocked["structuredContent"]["quota_disposition"]
        # Must report standby's earlier 1h34m reset (NOT active's 3h54m and NOT manual-only's 20m).
        self.assertEqual(disp["resets_at"], standby_reset)
        self.assertTrue(disp["reset_is_standby"])
        self.assertEqual(disp["reset_account_id"], "lizhou112358")
        self.assertEqual(disp["reset_account_label"], "lizhou112358")
        self.assertEqual(disp["active_resets_at"], active_reset)
        self.assertEqual(disp["recommended_choice"], "wait_for_reset")
        self.assertIn("lizhou112358", blocked["content"][0]["text"])
        # Active account's own persisted pause state stays anchored to 06:05 (active_reset).
        active_rt = self.client._runtime_for("default")
        self.assertEqual(active_rt.quota_guard_state["resets_at"], active_reset)
        # Persisted decision also records standby_reset (03:45) so recovery watcher wakes up early.
        dec = self.client._decision_store().get(disp["decision_id"])
        self.assertEqual(dec["resets_at"], standby_reset)

        # Pinned session on default MUST still use active_reset (06:05), never standby_reset.
        self.client.set_prefs({"codex_account_id": "default"}, session_key="chat:pinned-only")
        with mock.patch.object(self.client, "get_cached_rate_limits", return_value=active_quota):
            pinned_guard = self.client.evaluate_quota_guard(session_key="chat:pinned-only")
        self.assertEqual(pinned_guard["resets_at"], active_reset)
        self.assertFalse(pinned_guard.get("reset_is_standby", False))
        self.assertEqual(pinned_guard["disposition"]["recommended_choice"], "handback_local")

        # When standby's 03:45 reset arrives while active is still paused until 06:05,
        # check_waiting_decisions must auto-rotate to lizhou112358 and resume the waiting decision.
        with mock.patch.object(self.client, "_ensure_recovery_watcher"):
            resolved = self.client.resolve_quota_decision(
                dec["decision_id"], "wait_for_reset", expected_revision=dec["revision"],
                resolved_by="chat", session_key="chat:pool-reset",
            )
        self.assertEqual(resolved["outcome"], "accepted")
        # Simulate time passing standby_reset while active_reset is still in the future.
        self.client.account_pool.update_runtime("lizhou112358", {"resets_at": now - 10, "paused": True})
        with self.client._decision_store()._connect(immediate=True) as conn:
            conn.execute("UPDATE quota_decisions SET resets_at = ? WHERE id = ?", (now - 10, dec["decision_id"]))

        recovered_standby_quota = {
            "available": True,
            "account_id": "lizhou112358",
            "primary": {"remaining_percent": 100, "used_percent": 0, "resets_at": now + 5 * 3600},
            "secondary": {"remaining_percent": 78, "used_percent": 22, "resets_at": weekly_reset},
            "fetched_at": now,
        }
        dispatched: list[tuple[dict, dict]] = []

        def fake_dispatch(claimed, spec):
            dispatched.append((claimed, spec))
            return self.client._decision_store().mark_resumed(
                claimed["decision_id"], expected_revision=claimed["revision"], resumed_job_id="job_standby_resumed",
            )

        with (
            mock.patch.object(
                self.client,
                "get_cached_rate_limits",
                side_effect=lambda **kw: recovered_standby_quota if kw.get("account_id") == "lizhou112358" else active_quota,
            ),
            mock.patch.object(self.client, "_dispatch_resumed_codex_spec", side_effect=fake_dispatch),
        ):
            progressed = self.client.check_waiting_decisions(allow_live_refresh=True, sources={"codex"})

        self.assertEqual(self.client.account_pool.get_active_account(accounts)["id"], "lizhou112358")
        self.assertEqual(len(progressed), 1)
        self.assertEqual(progressed[0]["resumed_job_id"], "job_standby_resumed")
        self.assertEqual(len(dispatched), 1)

    def test_auth_identity_extracts_account_username_from_id_and_access_tokens(self) -> None:
        import base64
        from codex_mcp.account_pool import _read_auth_identity

        def make_jwt(claims: dict) -> str:
            seg = base64.urlsafe_b64encode(json.dumps(claims).encode("utf-8")).decode("ascii").rstrip("=")
            return f"eyJhbGciOiJub25lIn0.{seg}.sig"

        home1 = Path(self.tmp) / "auth-id-tok"
        home1.mkdir(parents=True, exist_ok=True)
        (home1 / "auth.json").write_text(json.dumps({
            "tokens": {
                "id_token": make_jwt({
                    "email": "guet.gemini@gmail.com",
                    "name": "Zhou Li",
                    "https://api.openai.com/auth": {"chatgpt_plan_type": "plus"},
                }),
            },
        }), encoding="utf-8")
        ident1 = _read_auth_identity(str(home1))
        self.assertEqual(ident1, {"email": "guet.gemini@gmail.com", "name": "Zhou Li", "plan_type": "plus"})

        home2 = Path(self.tmp) / "auth-access-fallback"
        home2.mkdir(parents=True, exist_ok=True)
        (home2 / "auth.json").write_text(json.dumps({
            "tokens": {
                "id_token": make_jwt({"email": "lizhou112358@gmail.com"}),
                "access_token": make_jwt({"https://api.openai.com/profile": {"name": "zhou li", "email": "lizhou112358@gmail.com"}}),
            },
        }), encoding="utf-8")
        ident2 = _read_auth_identity(str(home2))
        self.assertEqual(ident2["name"], "zhou li")
        self.assertEqual(ident2["email"], "lizhou112358@gmail.com")


if __name__ == "__main__":
    unittest.main()
