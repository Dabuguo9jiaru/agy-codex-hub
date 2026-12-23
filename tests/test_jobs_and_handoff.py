import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue
from types import SimpleNamespace
from unittest import mock

import run_server
from codex_mcp.account_pool import AccountPoolStore
from codex_mcp import client as client_module
from codex_mcp.client import CodexAppServerClient
from codex_mcp.jobs import JobManager
from codex_mcp.telemetry import TelemetryStore
from codex_mcp.tool_registry import public_name_for


def tool_message(name, **args):
    return {"id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}


class TestJobManager(unittest.TestCase):
    def test_ttl_starts_at_completion_and_running_jobs_count_toward_capacity(self):
        manager = JobManager(max_jobs=2, completed_ttl_sec=20)
        with mock.patch("codex_mcp.jobs.time.monotonic") as clock:
            clock.return_value = 0
            running = manager.create_job("codex_start_task")
            finished = manager.create_job("codex_start_task")
            with self.assertRaisesRegex(RuntimeError, "capacity"):
                manager.create_job("codex_start_task")
            clock.return_value = 100
            manager.complete(finished.job_id, {"text": "done"})
            clock.return_value = 119
            self.assertEqual(manager.snapshot(finished.job_id)["elapsed_ms"], 100_000)
            clock.return_value = 120
            with self.assertRaisesRegex(ValueError, "Unknown job_id"):
                manager.snapshot(finished.job_id)
            replacement = manager.create_job("codex_start_task")
            self.assertEqual(set(manager.jobs), {running.job_id, replacement.job_id})
            self.assertEqual(manager.snapshot(running.job_id)["status"], "running")

    def test_claim_and_withdraw_have_one_winner(self):
        manager = JobManager()
        with ThreadPoolExecutor(max_workers=2) as pool:
            for _ in range(12):
                job = manager.create_job("codex_start_task")
                barrier = threading.Barrier(2)

                def claim():
                    barrier.wait(timeout=2)
                    return manager.claim(job.job_id, account_id="a")

                def withdraw():
                    barrier.wait(timeout=2)
                    return manager.withdraw_unclaimed(job.job_id, "5h quota low")

                claimed = pool.submit(claim)
                withdrawn = pool.submit(withdraw)
                self.assertNotEqual(claimed.result(timeout=2), withdrawn.result(timeout=2))
                snap = manager.snapshot(job.job_id)
                self.assertEqual(snap["handback_to_antigravity"], withdrawn.result())
                self.assertEqual(job.done_event.is_set(), withdrawn.result())

    def test_shutdown_wakes_waiter_without_transitioning_job(self):
        manager = JobManager()
        job = manager.create_job("codex_ask")
        waiting = threading.Event()
        wait = job.done_event.wait

        def observed_wait(timeout):
            waiting.set()
            return wait(timeout)

        with mock.patch.object(job.done_event, "wait", side_effect=observed_wait):
            with ThreadPoolExecutor(max_workers=1) as pool:
                polled = pool.submit(manager.wait, job.job_id, 5)
                try:
                    self.assertTrue(waiting.wait(2))
                finally:
                    manager.wake_all_waiters()
                self.assertEqual(polled.result(timeout=2)["status"], "running")
        self.assertTrue(job.done_event.is_set())

    def test_steps_are_bounded_and_terminal_state_is_stable(self):
        manager = JobManager()
        job = manager.create_job("codex_review")
        for index in range(28):
            manager.append_step(job.job_id, "reasoning", str(index))
        manager.complete(job.job_id, {"text": "done"})
        manager.fail(job.job_id, "late failure", handback=True)
        snap = manager.snapshot(job.job_id)
        self.assertEqual(snap["status"], "completed")
        self.assertEqual([step["label"] for step in snap["steps"]], [str(i) for i in range(8, 28)])
        self.assertEqual(snap["progress_revision"], 28)

    def test_structured_progress_is_detached_and_frozen_after_completion(self):
        manager = JobManager()
        job = manager.create_job("codex_ask", prompt="private", session_key="private")
        progress = {"steps": [{"label": "read"}], "plan": [{"step": "inspect"}],
                    "stages_seen": ["exploring"], "activity_stats": {"reads": 1},
                    "token_usage": {"total_tokens": 9}, "progress_revision": 3, "status": "failed"}
        manager.apply_progress_snapshot(job.job_id, progress)
        progress["steps"].clear()
        snap = manager.snapshot(job)
        self.assertEqual(snap["status"], "running")
        self.assertFalse({"prompt", "session_key", "done_event", "started_at"} & snap.keys())
        snap["plan"][0].clear()
        snap["activity_stats"].clear()
        snap["stages_seen"].clear()
        snap["token_usage"].clear()
        manager.complete(job, {"text": "done"})
        manager.apply_progress_snapshot(job, {"steps": [], "progress_revision": 4})
        terminal = manager.snapshot(job)
        self.assertEqual(terminal["steps"], [{"label": "read"}])
        self.assertEqual(terminal["plan"], [{"step": "inspect"}])
        self.assertEqual(terminal["progress_revision"], 3)
        self.assertEqual(terminal["activity_stats"]["reads"], 1)
        self.assertEqual(terminal["stages_seen"], ["exploring"])
        self.assertEqual(terminal["token_usage"]["total_tokens"], 9)


class TestClientHandoff(unittest.TestCase):
    def setUp(self):
        self.cwd = self.enterContext(tempfile.TemporaryDirectory())
        codex_home = Path(self.cwd) / ".codex-test-home"
        codex_home.mkdir()
        (codex_home / "auth.json").write_text('{"tokens":{"access_token":"dummy"}}', encoding="utf-8")
        self.enterContext(mock.patch.dict(os.environ, {
            "CODEX_HOME": str(codex_home),
            "CODEX_TELEMETRY_FILE": str(Path(self.cwd) / "telemetry.jsonl"),
            "CODEX_QUOTA_DECISIONS_DB": str(Path(self.cwd) / "decisions.db"),
        }))
        self.client = CodexAppServerClient(sys.executable)
        self.client.agy_quota_provider = lambda: {"status": "healthy"}
        self.client.telemetry = TelemetryStore(Path(self.cwd) / "telemetry.jsonl")
        self.client.account_pool = AccountPoolStore(Path(self.cwd) / "accounts.json")
        self.client._quota_cache_path = Path(self.cwd) / "quota-cache.json"
        self.client._quota_guard_path = Path(self.cwd) / "quota-guard.json"
        self.client._quota_cache = None
        self.client._quota_guard_state = None
        self.client.set_prefs({"codex_enabled": True})
        self.addCleanup(self.client.shutdown)

    def _configure_accounts(self):
        (Path(self.cwd) / "auth.json").write_text('{"tokens":{"access_token":"dummy"}}', encoding="utf-8")
        self.client.set_prefs({
            "codex_accounts": [
                {"id": account, "label": account.upper(), "codex_home": self.cwd, "enabled": True}
                for account in ("a", "b")
            ],
            "account_rotation_enabled": True,
        })
        self.client.switch_account("a")
        self.client.account_pool.update_runtime("b", {"primary_remaining_percent": 50, "secondary_remaining_percent": 60})

    @staticmethod
    def _low_quota():
        return {
            "available": True, "fetched_at": int(time.time()),
            "primary": {"used_percent": 96, "remaining_percent": 4, "resets_at": int(time.time()) + 3600},
        }

    def test_quota_choice_recommendation_boundary_and_weekly_override(self):
        for seconds, reason, expected in (
            (None, "5h_quota_low", "handback_local"),
            (7201, "usage_limit_exceeded", "handback_local"),
            (7200, "usage_limit_exceeded", "wait_for_reset"),
            (7200, "weekly_quota_exhausted", "handback_local"),
            (0, "5h_quota_low", "wait_for_reset"),
        ):
            with self.subTest(seconds=seconds, reason=reason):
                result = client_module._build_quota_disposition(
                    {"quota_exhausted_behavior": "ask_user"}, {
                        "seconds_until_reset": seconds, "resets_at": 1_700_000_000 if seconds is not None else None,
                    },
                    stage="review", reason=reason, rotation_state="none", withdrawn_jobs=[],
                )
                self.assertEqual(result["recommended_choice"], expected)
                self.assertEqual(result["resume_wait_sec"], seconds + 60 if seconds is not None else None)
                self.assertEqual(result["available_choices"], [
                    "handback_local", "wait_for_reset", "cancel_task",
                ] if seconds is not None else ["handback_local", "cancel_task"])
                self.assertEqual(result["owner"], "awaiting_user_choice")

    def test_rotation_actions_take_priority_over_local_fallback_policies(self):
        for rotation, action, owner, options in (
            ("waiting_drain", "wait_rotation", "codex_rotating", ["wait_rotation"]),
            ("ready_to_rotate", "wait_rotation", "codex_rotating", ["wait_rotation"]),
            ("waiting_cooldown", "wait_rotation", "codex_rotating", ["wait_rotation"]),
            ("rotated", "retry_on_rotated_account", "codex", ["retry_on_rotated_account"]),
        ):
            for policy in ("ask_user", "auto_handback"):
                with self.subTest(rotation=rotation, policy=policy):
                    result = client_module._build_quota_disposition(
                        {"quota_exhausted_behavior": policy}, {}, stage="execute", reason="5h_quota_low",
                        rotation_state=rotation, withdrawn_jobs=[],
                    )
                    self.assertEqual(result["action_required"], action)
                    self.assertEqual(result["recommended_choice"], action)
                    self.assertEqual(result["owner"], owner)
                    self.assertEqual(result["available_choices"], options)
                    self.assertFalse(result["solo_antigravity_mode"])

    def test_quota_guard_withdrawal_uses_each_queued_jobs_session_policy(self):
        ask_session = "chat:choice"
        self.client.set_prefs({"quota_exhausted_behavior": "ask_user"}, session_key=ask_session)
        other = self.client.job_manager.create_job(
            "codex_run_task", session_key="chat:default", cwd="private-cwd", prompt="private-request",
            allowed_paths=["private-file"],
        )
        choice = self.client.job_manager.create_job("codex_review", session_key=ask_session, prompt="private-choice")
        unscoped = self.client.job_manager.create_job("codex_ask")
        guard = self.client.evaluate_quota_guard(quota=self._low_quota(), session_key=ask_session)
        self.assertEqual(guard["disposition"]["rotation_state"], "none")
        summary = {
            "job_id": choice.job_id, "tool": "codex_review",
            "status": "failed", "handback_to_antigravity": False,
        }
        self.assertEqual(guard["disposition"]["withdrawn_jobs"], [summary])
        auto_status = self.client.task_status(other.job_id)
        self.assertTrue(auto_status["handback_to_antigravity"])
        self.assertEqual(auto_status["quota_disposition"]["stage"], "execute")
        self.assertEqual(auto_status["quota_disposition"]["action_required"], "handback_local")
        ask_status = self.client.task_status(choice.job_id)
        self.assertFalse(ask_status["handback_to_antigravity"])
        self.assertEqual(ask_status["quota_disposition"]["stage"], "review")
        self.assertEqual(ask_status["quota_disposition"]["action_required"], "ask_user_choice")
        self.assertEqual(ask_status["quota_disposition"]["withdrawn_jobs"], [summary])
        self.assertEqual(self.client.task_status(unscoped.job_id)["quota_disposition"]["withdrawn_jobs"], [])

    def test_quota_errors_report_only_matching_session_jobs(self):
        for source in ("admission", "mid_turn"):
            for session in ("chat:caller", None):
                with self.subTest(source=source, session=session):
                    same = self.client.job_manager.create_job("codex_ask", session_key=session, prompt="private prompt")
                    other = self.client.job_manager.create_job("codex_ask", session_key="chat:other")
                    if source == "admission":
                        with (
                            mock.patch.object(self.client, "get_cached_rate_limits", return_value=self._low_quota()),
                            self.assertRaises(client_module.QuotaBlockedError) as raised,
                        ):
                            self.client._ensure_codex_enabled(self.client.get_prefs(session), session)
                        error = raised.exception
                    else:
                        with mock.patch.object(self.client, "_fetch_rate_limits_live", return_value={"available": False}):
                            error = self.client._handle_usage_limit_error("usage limit exceeded", session_key=session)
                    reports = error.quota_disposition["withdrawn_jobs"]
                    self.assertEqual(reports, [{
                        "job_id": same.job_id, "tool": "codex_ask",
                        "status": "withdrawn_to_antigravity", "handback_to_antigravity": True,
                    }] if session else [])
                    self.assertTrue(self.client.task_status(other.job_id)["handback_to_antigravity"])
                    self.assertNotIn(other.job_id, str(error))

    def test_mid_turn_usage_exhaustion_keeps_structured_error_and_job_disposition(self):
        session = "chat:choice"
        self.client.set_prefs({"quota_exhausted_behavior": "ask_user"}, session_key=session)
        expires = int(time.time()) + 3600

        def rpc(method, params, **kwargs):
            if method == "thread/start":
                return {"thread": {"id": "test-thread", "cwd": self.cwd}}
            if method == "turn/start":
                self.client._thread_queues[params["threadId"]].put({
                    "method": "turn/completed",
                    "params": {"turn": {"id": "test-turn", "status": "failed", "error": {
                        "message": "You've hit your usage limit.", "codexErrorInfo": "usageLimitExceeded",
                    }}},
                })
                return {"turn": {"id": "test-turn"}}
            raise AssertionError(method)

        with (
            mock.patch.object(self.client, "ensure_started"),
            mock.patch.object(self.client, "_request", side_effect=rpc),
            mock.patch.object(self.client, "_fetch_rate_limits_live", return_value={
                "available": True, "primary": {"resets_at": expires},
                "secondary": {"remaining_percent": 0, "resets_at": expires + 300},
            }),
        ):
            task = self.client.start_task(prompt="Check", cwd=self.cwd, sandbox="read-only", session_key=session)
            # Polling may wake on progress before the quota decision is persisted.
            self.client.job_manager.wait(task["job_id"], 10, until_terminal=True)
            status = run_server.handle_message(
                self.client, tool_message("codex-task-status", job_id=task["job_id"]),
            )["structuredContent"]
            self.assertEqual(status["tool"], "codex_start_task")
            self.assertEqual(status["status"], "failed")
            self.assertTrue(status["error"].startswith("CODEX_QUOTA_EXCEEDED:"))
            disposition = status["quota_disposition"]
            self.assertEqual(disposition["policy"], "ask_user")
            self.assertEqual(disposition["reason"], "weekly_exhausted")
            self.assertEqual(disposition["stage"], "execute")
            self.assertEqual(disposition["resets_at"], expires + 300)
            self.assertEqual(disposition["recommended_choice"], "handback_local")
            self.assertFalse(status["handback_to_antigravity"])

    def test_fast_completion_preserves_payload_and_exception_identity(self):
        result = {"text": "done", "extra": {"message": "original payload"}}
        self.assertIs(self.client.run_with_handoff("codex_ask", lambda: result, handoff_sec=2), result)
        error = ValueError("original error")

        def raise_original():
            raise error

        with self.assertRaises(ValueError) as caught:
            self.client.run_with_handoff("codex_ask", raise_original, handoff_sec=2)
        self.assertIs(caught.exception, error)

    def test_handoff_counts_queue_time_and_poll_wakes_on_completion(self):
        release = threading.Event()
        started = threading.Event()
        waiting = threading.Event()

        def runner():
            started.set()
            release.wait(5)
            return {"text": "done"}

        self.addCleanup(release.set)
        response = self.client.run_with_handoff(
            "codex_ask", runner, handoff_sec=2, request_received_at=time.monotonic() - 3,
        )
        self.assertEqual(response["status"], "running")
        self.assertTrue(response["handed_off"])
        self.assertEqual(response["plan"], [])
        self.assertEqual(response["step_count"], 0)
        self.assertEqual(response["current_stage"], "preparing")
        self.assertIn("token_usage_scope", response)
        job_id = response["job_id"]
        self.assertIn(f"Call codex-task-status(job_id={job_id!r}", response["next_action"])
        self.assertTrue(started.wait(2))
        self.assertFalse(self.client.task_status(job_id)["handback_to_antigravity"])

        event = self.client._jobs[job_id]["done_event"]
        wait = event.wait

        def observed_wait(timeout):
            waiting.set()
            return wait(timeout)

        with mock.patch.object(event, "wait", side_effect=observed_wait):
            with ThreadPoolExecutor(max_workers=1) as pool:
                polled = pool.submit(self.client.task_status, job_id, 10)
                try:
                    self.assertTrue(waiting.wait(2))
                finally:
                    release.set()
                status = polled.result(timeout=2)
        self.assertTrue(status["handed_off"])
        self.assertEqual(status["tool"], "codex_ask")
        self.assertEqual(status["status"], "completed")
        self.assertEqual(status["result"], {"text": "done"})

    def test_wait_validation_clamping_and_queue_time(self):
        job = self.client.job_manager.create_job("codex_ask")
        for invalid in (float("nan"), float("inf"), -1, True, False, None, "1"):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "wait_sec"):
                self.client.task_status(job.job_id, invalid)
        with mock.patch.object(self.client.job_manager, "wait") as wait:
            self.client.task_status(job.job_id, 900)
            wait.assert_called_once_with(job.job_id, 140.0)
            wait.reset_mock()
            with mock.patch("codex_mcp.client.time.monotonic", return_value=1000):
                self.client.task_status(job.job_id, 900, request_received_at=990)
                wait.assert_called_once_with(job.job_id, 130.0)
            wait.reset_mock()
            self.client.task_status(job.job_id, 1, request_received_at=time.monotonic() - 2)
            wait.assert_not_called()

    def test_nonpositive_environment_budget_waits_to_completion(self):
        with mock.patch.dict(os.environ, {"CODEX_MCP_HANDOFF_SEC": "0"}):
            result = self.client.run_with_handoff(
                "codex_ask", lambda: {"text": "done"}, request_received_at=time.monotonic() - 1000,
            )
        self.assertEqual(result, {"text": "done"})

    def test_stale_handoff_request_does_not_start_work(self):
        runner = mock.Mock()
        with self.assertRaisesRegex(RuntimeError, "expired before dispatch"):
            self.client.run_with_handoff("codex_run_task", runner, request_received_at=time.monotonic() - 181)
        runner.assert_not_called()
        self.assertEqual(self.client._jobs, {})

    def test_quota_result_from_old_account_cannot_pause_or_withdraw_current_jobs(self):
        self._configure_accounts()
        entered = threading.Event()
        release = threading.Event()
        parse_reset = self.client._parse_reset_timestamp

        def pause_evaluation(value):
            entered.set()
            release.wait(5)
            return parse_reset(value)

        with (
            mock.patch.object(self.client, "_parse_reset_timestamp", side_effect=pause_evaluation),
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            report = pool.submit(self.client.evaluate_quota_guard, quota=self._low_quota())
            try:
                self.assertTrue(entered.wait(2))
                self.client.switch_account("b")
                jobs = [
                    self.client.job_manager.create_job("codex_run_task", account_id=account)
                    for account in ("b", None)
                ]
            finally:
                release.set()
            self.assertEqual(report.result(timeout=2)["reason"], "account_changed")
        self.assertIsNone(self.client._quota_guard_state)
        self.assertFalse(self.client._quota_guard_path.exists())
        self.assertTrue(all(self.client.task_status(job.job_id)["status"] == "running" for job in jobs))

    def test_quota_withdrawal_filters_other_accounts(self):
        self._configure_accounts()
        self.client.set_prefs({"account_rotation_enabled": False})
        jobs = {
            account: self.client.job_manager.create_job("codex_start_task", account_id=account)
            for account in ("a", "b", None)
        }
        self.assertTrue(self.client.evaluate_quota_guard(quota=self._low_quota())["paused"])
        for account in ("a", None):
            self.assertTrue(self.client.task_status(jobs[account].job_id)["handback_to_antigravity"])
        self.assertEqual(self.client.task_status(jobs["b"].job_id)["status"], "running")

    def test_live_quota_response_is_discarded_after_connection_generation_changes(self):
        self._configure_accounts()
        fetching = threading.Event()
        release = threading.Event()

        def old_rpc(*args, **kwargs):
            fetching.set()
            release.wait(5)
            return {"rateLimits": {"primary": {"usedPercent": 99, "resetsAt": time.time() + 3600}}}

        with (
            mock.patch.object(self.client, "ensure_started"),
            mock.patch.object(self.client, "_request", side_effect=old_rpc),
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            fetching_result = pool.submit(self.client.get_rate_limits, force=True)
            try:
                self.assertTrue(fetching.wait(2))
                self.client.switch_account("b")
                self.client.switch_account("a")
                job = self.client.job_manager.create_job("codex_start_task")
            finally:
                release.set()
            self.assertFalse(fetching_result.result(timeout=2)["available"])
        self.assertIsNone(self.client.get_cached_rate_limits())
        self.assertFalse(self.client._quota_cache_path.exists())
        self.assertIsNone(self.client._quota_guard_state)
        self.assertEqual(self.client.task_status(job.job_id)["status"], "running")

    def test_request_triggering_healthy_rotation_runs_on_new_account(self):
        self._configure_accounts()
        self.client._quota_cache = (time.monotonic(), self._low_quota())

        def execute(**_kwargs):
            job = self.client._current_job()
            self.assertTrue(job["claimed"])
            self.assertEqual(job["account_id"], "b")
            return {"text": "ran on B"}

        with mock.patch.object(self.client, "_execute_turn", side_effect=execute):
            result = self.client.run_with_handoff(
                "codex_ask", lambda: self.client.ask(cwd=self.cwd, prompt="Check"), handoff_sec=2,
            )
        self.assertEqual(result["text"], "ran on B")
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "b")
        event = self.client.get_accounts_status()["auto_switch"]["last_event"]
        self.assertEqual((event["trigger"], event["outcome"], event["target_account_id"]), ("quota_blocked", "switched", "b"))

    def _configure_proactive(self, *, reset_gap=12 * 3600):
        self._configure_accounts()
        self.client.set_prefs({"account_proactive_earliest_reset": True})
        self.client._account = {"type": "chatgpt"}
        self.client._proc = mock.Mock(poll=mock.Mock(return_value=None))
        candidate_reset = int(time.time()) + 3600
        self.client.account_pool.update_runtime("b", {
            "secondary_remaining_percent": 50, "secondary_resets_at": candidate_reset,
        })
        return {"rateLimits": {
            "primary": {"usedPercent": 25, "resetsAt": candidate_reset},
            "secondary": {"usedPercent": 30, "resetsAt": candidate_reset + reset_gap},
        }}

    def test_master_enables_rotation_for_one_second_lead_despite_legacy_flag(self):
        raw = self._configure_proactive(reset_gap=1)
        self.client.set_prefs({"account_proactive_earliest_reset": False})
        with mock.patch.object(self.client, "ensure_started"), mock.patch.object(self.client, "_request", return_value=raw):
            sample = self.client.get_rate_limits(force=True)
            self.assertEqual(sample["account_id"], "a")
            self.assertIsNone(self.client.get_cached_rate_limits())
            status = self.client.get_accounts_status()
            self.assertEqual(status["active_account_id"], "b")
            self.assertEqual(status["auto_switch"]["status"], "cooldown")
            event = status["auto_switch"]["last_event"]
            self.assertEqual(
                (event["trigger"], event["outcome"], event["target_account_id"], event["target_label"]),
                ("proactive_earliest_reset", "switched", "b", "B"),
            )
            self.assertEqual(self.client.get_rate_limits(force=True)["account_id"], "b")
            self.assertEqual(self.client.get_cached_rate_limits()["account_id"], "b")

    def test_proactive_vetoes_equal_reset_stale_identity_busy_cooldown_and_disabled(self):
        for veto in (
            "equal_reset", "stale", "generation", "in_flight", "running", "queued", "cooldown",
            "master_off", "unknown_weekly", "api_key", "paused",
        ):
            with self.subTest(veto=veto):
                raw = self._configure_proactive(reset_gap=0 if veto == "equal_reset" else 1)
                with mock.patch.object(self.client, "ensure_started"), mock.patch.object(self.client, "_request", return_value=raw):
                    self.client._fetch_rate_limits_live()
                job = None
                if veto == "stale":
                    self.client._quota_cache = (time.monotonic() - 61, self.client._quota_cache[1])
                elif veto == "generation":
                    self.client._connection_generation += 1
                elif veto == "in_flight":
                    self.client._in_flight_turns = 1
                elif veto in {"running", "queued"}:
                    job = self.client.job_manager.create_job("codex_start_task")
                    job["status"] = veto
                elif veto == "master_off":
                    self.client.set_prefs({"account_rotation_enabled": False})
                elif veto == "unknown_weekly":
                    self.client.account_pool.update_runtime("b", {"secondary_remaining_percent": None})
                elif veto == "api_key":
                    self.client._account = {"type": "apiKey"}
                elif veto == "paused":
                    self.client.account_pool.update_runtime("a", {"paused": True})
                elif veto == "cooldown":
                    self.client.account_pool.mark_auto_rotated()
                self.assertIsNone(self.client._maybe_proactive_rotate_earliest_reset())
                status = self.client.get_accounts_status()
                self.assertEqual(status["active_account_id"], "a")
                self.assertIsNone(status["auto_switch"]["last_event"])
                if veto in {"in_flight", "running", "queued"}:
                    self.assertEqual(status["auto_switch"]["status"], "waiting_idle")
                self.client._in_flight_turns = 0
                if job is not None:
                    self.client._jobs.pop(job.job_id)

    def test_last_worker_drains_before_proactive_switch(self):
        raw = self._configure_proactive()
        entered = threading.Event()
        finish = threading.Event()
        self.addCleanup(finish.set)
        switched = threading.Event()
        commit = self.client._commit_auto_switch_locked

        def runner():
            self.client._admit_job(self.client.get_prefs())
            entered.set()
            self.assertTrue(finish.wait(5))
            return {"text": "completed"}

        def observe_switch(*args):
            self.assertFalse(self.client.has_active_codex_work())
            result = commit(*args)
            switched.set()
            return result

        with (
            mock.patch.object(self.client, "ensure_started"),
            mock.patch.object(self.client, "_request", return_value=raw),
            mock.patch.object(self.client, "_commit_auto_switch_locked", side_effect=observe_switch),
            ThreadPoolExecutor(max_workers=1) as executor,
        ):
            job = executor.submit(self.client.run_with_handoff, "codex_ask", runner, handoff_sec=0)
            try:
                self.assertTrue(entered.wait(2))
                self.client.get_rate_limits(force=True)
                self.assertEqual(self.client.get_accounts_status()["auto_switch"]["status"], "waiting_idle")
                self.assertFalse(switched.is_set())
            finally:
                finish.set()
            self.assertEqual(job.result(timeout=2), {"text": "completed"})
            self.assertTrue(switched.wait(2))
            self.assertEqual(self.client.get_accounts_status()["active_account_id"], "b")

    def test_proactive_rejects_live_snapshot_after_process_exit_and_restart(self):
        raw = self._configure_proactive()
        with mock.patch.object(self.client, "_request", return_value=raw):
            self.client._fetch_rate_limits_live()
        cached = self.client._quota_cache
        generation = self.client._connection_generation
        self.assertEqual(self.client._live_quota_identity, ("a", generation))

        self.client._proc.poll.return_value = 0
        self.assertIsNone(self.client._maybe_proactive_rotate_earliest_reset())
        with self.client._state_lock:
            self.client._notify_disconnected_locked()
        self.assertGreater(self.client._connection_generation, generation)
        self.assertIsNone(self.client._live_quota_identity)

        exit_generation = self.client._connection_generation
        replacement = mock.Mock(poll=mock.Mock(return_value=None))
        with (
            mock.patch.object(client_module.subprocess, "Popen", return_value=replacement),
            mock.patch.object(client_module.threading, "Thread"),
            mock.patch.object(client_module, "find_codex_exe", return_value=sys.executable),
            mock.patch.object(self.client, "_send_json"),
            mock.patch.object(self.client, "_request", side_effect=[{}, {"account": {"type": "chatgpt"}}]),
        ):
            self.client.ensure_started()
        self.assertGreater(self.client._connection_generation, exit_generation)
        self.assertIs(self.client._quota_cache, cached)
        self.assertIsNone(self.client._maybe_proactive_rotate_earliest_reset())
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "a")

        with mock.patch.object(self.client, "_request", return_value=raw):
            self.client.get_rate_limits(force=True)
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "b")

    def test_agy_restart_reservation_serializes_job_admission_until_release_or_expiry(self):
        client = self.client
        self.assertTrue(client.reserve_agy_restart_window("restart"))
        self.assertFalse(client.reserve_agy_restart_window("other"))
        client.release_agy_restart_window("other")
        with self.assertRaisesRegex(RuntimeError, "AGY Desktop restart"):
            client.run_with_handoff("codex_ask", lambda: {}, handoff_sec=0)
        with self.assertRaisesRegex(RuntimeError, "AGY Desktop restart"):
            client._admit_job(client.get_prefs())
        client.release_agy_restart_window("restart")
        client._admit_job(client.get_prefs())

        def runner():
            self.assertFalse(client.reserve_agy_restart_window("during-job"))
            client._admit_job(client.get_prefs())
            self.assertFalse(client.reserve_agy_restart_window("during-turn"))
            return {"text": "completed"}

        with mock.patch.object(client_module.time, "monotonic", return_value=100):
            self.assertTrue(client.reserve_agy_restart_window("expiring", ttl_sec=2))
        with mock.patch.object(client_module.time, "monotonic", return_value=102):
            client._admit_job(client.get_prefs())
        self.assertEqual(client.run_with_handoff("codex_ask", runner, handoff_sec=0)["text"], "completed")

    def test_background_quota_refresh_can_switch_when_idle(self):
        raw = self._configure_proactive()
        self.client._quota_cache = (time.monotonic() - 61, {"available": False, "account_id": "a"})
        with (
            mock.patch.object(self.client, "ensure_started"),
            mock.patch.object(self.client, "_request", return_value=raw),
            mock.patch("codex_mcp.client.threading.Thread") as thread,
        ):
            self.assertEqual(self.client.get_rate_limits()["account_id"], "a")
            self.assertEqual(self.client.get_accounts_status()["active_account_id"], "a")
            thread.call_args.kwargs["target"]()
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "b")

    def test_deferred_rotation_is_discarded_after_account_switch(self):
        self._configure_accounts()
        self.client._in_flight_turns = 1
        self.client._pending_rotation_after_drain = self.client._connection_generation
        drained_generation = self.client._release_turn()
        self.client.switch_account("b")
        with mock.patch.object(self.client, "_try_rotate_to_next_healthy_account") as rotate:
            self.client._rotate_after_drain(drained_generation)
        rotate.assert_not_called()

    def test_usage_limit_failover_waits_for_all_turns_and_honors_cooldown(self):
        self._configure_accounts()
        ready = self.client.evaluate_quota_guard(quota=self._low_quota())["disposition"]
        self.assertEqual(ready["rotation_state"], "ready_to_rotate")
        self.assertEqual(ready["action_required"], "wait_rotation")
        self.client._in_flight_turns = 2
        usage_error = {"message": "You've hit your usage limit.", "codexErrorInfo": "usageLimitExceeded"}
        with mock.patch.object(self.client, "_fetch_rate_limits_live", return_value={"available": False}):
            handback = self.client._handle_usage_limit_error(usage_error, admitted=True)
        self.assertIn("once in-flight work clears", str(handback))
        self.assertEqual(handback.quota_disposition["rotation_state"], "waiting_drain")
        self.assertEqual(handback.quota_disposition["action_required"], "wait_rotation")
        with self.assertRaises(client_module.QuotaBlockedError) as admitted:
            self.client._ensure_codex_enabled(self.client.get_prefs(), stage="review")
        self.assertEqual(admitted.exception.quota_disposition["rotation_state"], "waiting_drain")
        self.assertEqual(admitted.exception.quota_disposition["withdrawn_jobs"], [])
        self.assertEqual(self.client.get_accounts_status()["auto_switch"]["status"], "waiting_idle")

        self.client._rotate_after_drain(self.client._release_turn())
        self.assertEqual(self.client.get_accounts_status()["active_account_id"], "a")
        self.client._rotate_after_drain(self.client._release_turn())
        status = self.client.get_accounts_status()
        self.assertEqual(status["active_account_id"], "b")
        self.assertEqual(status["auto_switch"]["status"], "cooldown")
        self.assertEqual(status["auto_switch"]["last_event"]["trigger"], "quota_blocked")

        self.client.account_pool.update_runtime("a", {"paused": False, "primary_remaining_percent": 80, "secondary_remaining_percent": 50})
        guard = self.client.evaluate_quota_guard(quota=self._low_quota())
        self.assertTrue(guard["can_rotate"])
        self.assertTrue(guard["cooldown_active"])
        self.assertEqual(guard["disposition"]["rotation_state"], "waiting_cooldown")
        status = self.client.get_accounts_status()
        self.assertEqual(status["active_account_id"], "b")
        event = status["auto_switch"]["last_event"]
        self.assertEqual((event["outcome"], event["reason_code"], event["target_account_id"]), ("blocked", "cooldown_active", "a"))

    def test_low_buffer_during_cooldown_preserves_confirmed_usage_limit_and_tail(self):
        self._configure_accounts()
        pool = self.client.account_pool
        pool.update_runtime("b", {"secondary_remaining_percent": 1})
        now = int(time.time())
        pool.mark_auto_rotated(now_ts=now)
        queued = self.client.job_manager.create_job("codex_start_task", account_id="a")
        with mock.patch.object(self.client, "_fetch_rate_limits_live", return_value={}):
            error = self.client._handle_usage_limit_error("usage limit exceeded")
        self.assertEqual(error.quota_disposition["rotation_state"], "waiting_cooldown")
        low = {
            "available": True, "fetched_at": now + 1, "ordinary_usage_allowed": True,
            "primary": {"remaining_percent": 3, "resets_at": now + 3600},
            "secondary": {"remaining_percent": 40, "resets_at": now + 86400},
        }
        guard = self.client.evaluate_quota_guard(quota=low)
        self.assertEqual(guard["reason"], "usage_limit_exceeded")
        self.assertEqual(guard["disposition"]["rotation_state"], "waiting_cooldown")
        self.assertEqual(guard["next_available_account"], "b")
        self.assertEqual(self.client._quota_guard_state["reason"], "usage_limit_exceeded")
        self.assertEqual(self.client.task_status(queued.job_id)["status"], "running")
        self.assertFalse(self.client.task_status(queued.job_id)["handback_to_antigravity"])
        healthy = {**low, "primary": {"remaining_percent": 85}}
        self.assertTrue(self.client.evaluate_quota_guard(quota={**healthy, "secondary": {}})["paused"])
        self.assertTrue(self.client.evaluate_quota_guard(quota={**healthy, "ordinary_usage_allowed": False})["paused"])
        self.assertFalse(self.client.evaluate_quota_guard(quota=healthy)["paused"])
        self.assertIsNone(self.client._quota_guard_state)

    def test_real_start_task_waits_for_cooldown_and_runs_once_on_standby(self):
        self._configure_accounts()
        now = int(time.time())
        self.client.account_pool.mark_auto_rotated(now_ts=now - 59)
        self.client._quota_cache = (time.monotonic(), self._low_quota())
        waiting = threading.Event()
        progress = self.client.job_manager.update_progress

        def observe(job, **fields):
            result = progress(job, **fields)
            if "waiting_cooldown" in fields.get("progress_note", ""):
                waiting.set()
            return result

        def execute(**kwargs):
            self.assertEqual(self.client._current_job()["account_id"], "b")
            return {"text": "ran on B"}

        with (
            mock.patch("codex_mcp.client.time.time", return_value=now) as clock,
            mock.patch.object(self.client.job_manager, "update_progress", side_effect=observe),
            mock.patch.object(self.client, "_execute_turn", side_effect=execute) as turn,
        ):
            task = self.client.start_task(prompt="Check", cwd=self.cwd, sandbox="read-only")
            self.assertTrue(waiting.wait(3))
            job_id = task["job_id"]
            snapshot = self.client.job_manager.snapshot(job_id)
            self.assertEqual(snapshot["status"], "running")
            self.assertFalse(snapshot["claimed"])
            self.assertFalse(snapshot["handback_to_antigravity"])
            turn.assert_not_called()
            clock.return_value = now + 1
            result = self.client.job_manager.wait(job_id, 5, until_terminal=True)
            self.assertEqual(result["status"], "completed", result.get("error"))
            self.assertEqual(result["result"]["text"], "ran on B")
            turn.assert_called_once()
            self.assertEqual(self.client.get_accounts_status()["active_account_id"], "b")

    def test_waiting_worker_can_cancel_or_resume_after_drain(self):
        self._configure_accounts()
        self.client._in_flight_turns = 1
        self.client._quota_cache = (time.monotonic(), self._low_quota())
        exited = threading.Event()
        release_worker = self.client.job_manager.release_worker

        def released(job):
            release_worker(job)
            exited.set()

        with (
            mock.patch.object(self.client.job_manager, "release_worker", side_effect=released),
            mock.patch.object(self.client, "_execute_turn", return_value={"text": "ok"}) as turn,
        ):
            first = self.client.start_task(prompt="Cancel", cwd=self.cwd, sandbox="read-only")
            self.client.cancel_task(first["job_id"])
            self.assertTrue(exited.wait(3))
            self.assertEqual(self.client.task_status(first["job_id"])["status"], "cancelled")
            turn.assert_not_called()
            second = self.client.start_task(prompt="Continue", cwd=self.cwd, sandbox="read-only")
            self.client._rotate_after_drain(self.client._release_turn())
            result = self.client.job_manager.wait(second["job_id"], 5, until_terminal=True)
            self.assertEqual(result["status"], "completed", result.get("error"))
            self.assertEqual(result["account_id"], "b")
            turn.assert_called_once()

    def test_cooldown_preserves_queued_work_and_retries_after_sixty_seconds(self):
        self._configure_accounts()
        now = int(time.time())
        self.client.account_pool.mark_auto_rotated(now_ts=now)
        job = self.client.job_manager.create_job("codex_start_task", account_id="a")
        quota = self._low_quota()
        with mock.patch.object(self.client, "withdraw_queued_jobs", wraps=self.client.withdraw_queued_jobs) as withdraw:
            with mock.patch("codex_mcp.client.time.time", return_value=now + 59):
                guard = self.client.evaluate_quota_guard(quota=quota)
                self.assertTrue(guard["can_rotate"])
                self.assertTrue(guard["cooldown_active"])
                self.assertEqual(guard["next_available_account"], "b")
                persisted = self.client.evaluate_quota_guard(quota={})
                with self.assertRaises(client_module.QuotaBlockedError) as blocked:
                    self.client._ensure_codex_enabled(self.client.get_prefs())
                # A hard block can also wait on a tail standby without bypassing cooldown.
                self.client.account_pool.update_runtime("b", {"secondary_remaining_percent": 1})
                with mock.patch.object(self.client, "_fetch_rate_limits_live", return_value={}):
                    error = self.client._handle_usage_limit_error("usage limit exceeded")
                self.assertIsNone(self.client._try_rotate_to_next_healthy_account())
                for disposition in (guard["disposition"], persisted["disposition"],
                                    blocked.exception.quota_disposition, error.quota_disposition):
                    self.assertEqual(disposition["rotation_state"], "waiting_cooldown")
                    self.assertEqual(disposition["action_required"], "wait_rotation")
                    self.assertEqual(disposition["available_choices"], ["wait_rotation"])
                    self.assertFalse(disposition["solo_antigravity_mode"])
                    self.assertEqual(disposition["withdrawn_jobs"], [])
                self.assertEqual(self.client.get_accounts_status()["active_account_id"], "a")
                self.assertEqual(self.client.task_status(job.job_id)["status"], "running")
                self.assertFalse(self.client.task_status(job.job_id)["handback_to_antigravity"])
                withdraw.assert_not_called()
            with mock.patch("codex_mcp.client.time.time", return_value=now + 60):
                self.assertEqual(self.client._try_rotate_to_next_healthy_account()["to_account_id"], "b")

    def test_cancelled_jobs_keep_capacity_until_their_workers_exit(self):
        self.client.job_manager = JobManager(max_jobs=2, completed_ttl_sec=0)
        self.client._jobs = self.client.job_manager.jobs
        with mock.patch("codex_mcp.client.threading.Thread") as thread:
            for _ in range(2):
                job = self.client.start_task(prompt="Queued", cwd=self.cwd, sandbox="read-only")
                self.client.cancel_task(job["job_id"])
            for _ in range(3):
                with self.assertRaisesRegex(RuntimeError, "capacity"):
                    self.client.start_task(prompt="Queued", cwd=self.cwd, sandbox="read-only")
            self.assertEqual(thread.call_count, 2)
            thread.call_args_list[0].kwargs["target"]()
            self.client.start_task(prompt="New", cwd=self.cwd, sandbox="read-only")
            self.assertEqual(thread.call_count, 3)

    def test_shutdown_wakes_saved_thread_preflight_and_worker_waiting_on_lock(self):
        waiting = threading.Event()
        exited = threading.Event()
        hold = self.client._hold_job_thread
        release_worker = self.client.job_manager.release_worker

        def hold_thread(thread_id):
            waiting.set()
            return hold(thread_id)

        def worker_exited(job):
            release_worker(job)
            exited.set()

        with (
            mock.patch.object(self.client, "_hold_job_thread", side_effect=hold_thread),
            mock.patch.object(self.client.job_manager, "release_worker", side_effect=worker_exited),
            ThreadPoolExecutor(max_workers=1) as pool,
            self.client._thread_turn_lock("saved"),
        ):
            pending = pool.submit(
                self.client.start_task, prompt="Check", cwd=self.cwd, sandbox="read-only", thread_id="saved",
            )
            try:
                self.assertTrue(waiting.wait(2))
            finally:
                self.client.shutdown()
            with self.assertRaisesRegex(RuntimeError, "shutting down"):
                pending.result(timeout=2)
            self.assertTrue(exited.wait(2))

    def test_quota_withdraw_and_cancel_during_thread_setup(self):
        thread_setup = threading.Event()
        release = threading.Event()

        def rpc(method, params, **kwargs):
            if method != "thread/start":
                raise AssertionError(f"Unexpected dispatch {method}")
            thread_setup.set()
            release.wait(5)
            return {"thread": {"id": "new-thread"}}

        with (
            mock.patch.object(self.client, "ensure_started"),
            mock.patch.object(self.client, "_ensure_codex_enabled"),
            mock.patch.object(self.client, "_request", side_effect=rpc) as request,
        ):
            job = self.client.start_task(prompt="Run", cwd=self.cwd, sandbox="read-only")
            job_id = job["job_id"]
            try:
                self.assertTrue(thread_setup.wait(2))
                self.assertTrue(self.client.task_status(job_id)["claimed"])
                self.assertEqual(self.client.withdraw_queued_jobs(), [])
                with self.assertRaisesRegex(RuntimeError, "turn.*still running"):
                    self.client.switch_account("default")
                cancelling = self.client.cancel_task(job_id)
                self.assertTrue(cancelling["cancel_requested"])
                self.assertIsNone(cancelling["turn_id"])
            finally:
                release.set()
            status = self.client.task_status(job_id, 2)
            self.assertEqual(status["status"], "cancelled")
            self.assertFalse(status["handback_to_antigravity"])
            self.assertEqual([call.args[0] for call in request.call_args_list], ["thread/start"])

    def test_cancel_or_quota_withdrawal_before_claim_prevents_dispatch(self):
        with (
            mock.patch("codex_mcp.client.threading.Thread") as thread,
            mock.patch.object(self.client, "_ensure_codex_enabled"),
            mock.patch.object(self.client, "ensure_started") as start,
        ):
            cancelled = self.client.start_task(prompt="Cancel", cwd=self.cwd, sandbox="read-only")
            cancel_worker = thread.call_args.kwargs["target"]
            withdrawn = self.client.start_task(prompt="Withdraw", cwd=self.cwd, sandbox="read-only")
            withdraw_worker = thread.call_args.kwargs["target"]
            self.client.cancel_task(cancelled["job_id"])
            self.assertEqual([job["job_id"] for job in self.client.withdraw_queued_jobs()], [withdrawn["job_id"]])
            cancel_worker()
            withdraw_worker()
            start.assert_not_called()
        cancelled_status = self.client.task_status(cancelled["job_id"])
        self.assertEqual(cancelled_status["status"], "cancelled")
        self.assertTrue(cancelled_status["cancel_requested"])
        withdrawn_status = self.client.task_status(withdrawn["job_id"])
        self.assertEqual(withdrawn_status["status"], "withdrawn_to_antigravity")
        self.assertTrue(withdrawn_status["handback_to_antigravity"])
        self.assertFalse(withdrawn_status["handed_off"])

    def test_cancel_interrupts_when_turn_id_arrives(self):
        starting = threading.Event()
        release = threading.Event()
        rpc_methods = []

        def rpc(method, params, **kwargs):
            rpc_methods.append(method)
            if method == "thread/start":
                return {"thread": {"id": "new-thread"}}
            if method == "turn/start":
                starting.set()
                release.wait(5)
                return {"turn": {"id": "late-turn"}}
            self.assertEqual(method, "turn/interrupt")
            self.assertEqual(params, {"threadId": "new-thread", "turnId": "late-turn"})
            self.client._thread_queues["new-thread"].put({
                "method": "turn/completed",
                "params": {"turn": {"id": "late-turn", "status": "interrupted"}},
            })
            return {}

        with (
            mock.patch.object(self.client, "ensure_started"),
            mock.patch.object(self.client, "_ensure_codex_enabled"),
            mock.patch.object(self.client, "_request", side_effect=rpc),
        ):
            job = self.client.start_task(prompt="Run", cwd=self.cwd, sandbox="read-only")
            job_id = job["job_id"]
            try:
                self.assertTrue(starting.wait(2))
                self.assertTrue(self.client.cancel_task(job_id)["cancel_requested"])
                self.assertEqual(self.client.withdraw_queued_jobs(), [])
            finally:
                release.set()
            self.assertEqual(self.client.task_status(job_id, 2)["status"], "cancelled")
            self.assertEqual(rpc_methods, ["thread/start", "turn/start", "turn/interrupt"])

    def test_late_rpc_reply_interrupts_cancelled_turn_before_releasing_workspace(self):
        stream = Queue()
        start_payload = Queue()
        timed_out = threading.Event()
        interrupted = threading.Event()
        proc = SimpleNamespace(stdout=iter(stream.get, None), stdin=None)
        self.client._proc = proc
        reader = threading.Thread(target=self.client._reader_loop, args=(proc, mock.Mock()), daemon=True)
        reader.start()
        request = self.client._request
        pending_type = client_module._PendingRequest

        def pending_request():
            pending = pending_type()
            original_wait = pending.event.wait

            def observe_wait(timeout):
                result = original_wait(timeout)
                if timeout == 0.02 and not result:
                    timed_out.set()
                return result

            pending.event.wait = observe_wait
            return pending

        def rpc(method, params, *, timeout_sec):
            timeout = 0.02 if method == "turn/start" else timeout_sec
            return request(method, params, timeout_sec=timeout)

        def send(payload):
            method = payload["method"]
            if method == "thread/start":
                result = {"thread": {"id": "late-thread"}}
            elif method == "turn/start":
                start_payload.put(payload["id"])
                return
            else:
                self.assertEqual(method, "turn/interrupt")
                self.assertEqual(payload["params"], {"threadId": "late-thread", "turnId": "late-turn"})
                interrupted.set()
                result = {}
            stream.put(json.dumps({"id": payload["id"], "result": result}))

        with (
            mock.patch.object(self.client, "ensure_started"),
            mock.patch.object(self.client, "_request", side_effect=rpc),
            mock.patch.object(self.client, "_send_json", side_effect=send),
            mock.patch.object(client_module, "_PendingRequest", side_effect=pending_request),
        ):
            job = self.client.start_task(prompt="Edit", cwd=self.cwd)
            job_id = job["job_id"]
            try:
                req_id = start_payload.get(timeout=2)
                self.assertTrue(timed_out.wait(2))
                self.assertTrue(self.client.cancel_task(job_id)["cancel_requested"])
                stream.put(json.dumps({"id": req_id, "result": {"turn": {"id": "late-turn"}}}))
                self.assertTrue(interrupted.wait(2))
                self.assertEqual(self.client.task_status(job_id)["status"], "running")
                with self.assertRaisesRegex(RuntimeError, "Workspace write conflict"):
                    self.client.start_task(prompt="Conflicting edit", cwd=self.cwd)
            finally:
                stream.put(json.dumps({
                    "method": "turn/completed",
                    "params": {"threadId": "late-thread", "turn": {"id": "late-turn", "status": "interrupted"}},
                }))
                status = self.client.task_status(job_id, 2)
                self.client._proc = None
                stream.put(None)
                reader.join(timeout=2)
        self.assertEqual(status["status"], "cancelled")
        self.assertEqual(status["turn_id"], "late-turn")

    def test_worker_retains_workspace_and_account_until_git_audit_finishes(self):
        auditing = threading.Event()
        release = threading.Event()

        def audit(*args, **kwargs):
            auditing.set()
            release.wait(5)
            return {"diff_stat": "audit complete"}

        with (
            mock.patch.object(self.client, "_ensure_codex_enabled"),
            mock.patch.object(self.client, "_execute_turn", return_value={"text": "done"}),
            mock.patch("codex_mcp.client.compute_git_delta", side_effect=audit),
        ):
            handed_off = self.client.run_with_handoff(
                "codex_run_task", lambda: self.client.run_task(prompt="Edit", cwd=self.cwd), handoff_sec=0.01,
            )
            job_id = handed_off["job_id"]
            try:
                self.assertTrue(auditing.wait(2))
                self.assertEqual(self.client.task_status(job_id)["status"], "running")
                with self.assertRaisesRegex(RuntimeError, "Workspace write conflict"):
                    self.client.start_task(prompt="Conflicting edit", cwd=self.cwd)
                with self.assertRaisesRegex(RuntimeError, "turn.*still running"):
                    self.client.switch_account("default")
            finally:
                release.set()
            status = self.client.task_status(job_id, 2)
            self.assertEqual(status["status"], "completed")
            self.assertEqual(status["result"]["diff_stat"], "audit complete")


class TestServerDispatch(unittest.TestCase):
    def test_arbitrary_structured_responses_obey_utf8_budget(self):
        big = "\u6587" * 200000
        controls = {
            "job_id": "j", "status": "running", "tool": "codex_ask",
            "quota_disposition": {"action_required": "wait_for_reset"},
            "agy_quota_disposition": {"decision_id": "agy"},
            "decision": {"decision_id": "d", "revision": 2},
        }
        self.assertIs(run_server._bound_structured_content(controls), controls)
        for extra in ({"history": [big]}, {"text": big}, {"result": [big]},
                      {"result": {"decision": {"decision_id": "d", "history": [big]}}},
                      {big: "long key"}, {"logs": ["x" * 1024] * 600}):
            result = run_server._bound_structured_content({**controls, **extra})
            self.assertLessEqual(len(json.dumps(result, ensure_ascii=False).encode()), run_server.MAX_STRUCTURED_BYTES)
            self.assertIs(result["structured_content_truncated"], True)
            for key, value in controls.items():
                self.assertEqual(result[key], value)
            if "result" in extra:
                self.assertIn("result", result)

    def test_recursive_truncation_preserves_nested_lists_and_control_fields(self):
        long_text = "中文" * 100000
        payload = {"result": {"items": [{"diff_stat": long_text, "messages": [long_text]}]}}
        result = run_server._bound_structured_content(payload)
        item = result["result"]["items"][0]
        self.assertEqual(len(item["diff_stat"]), 2000)
        self.assertEqual(len(item["messages"][0]), 4000)
        self.assertTrue(item["messages"][0].endswith("...[truncated for UI]"))
        self.assertTrue(result["structured_content_truncated"])
        self.assertEqual(payload["result"]["items"][0]["messages"], [long_text])

        fields = {f"field{i}": "文" * 5000 for i in range(400)}
        control = {"decision_id": "d", "revision": 3, "state": "resolved", "resumed_job_id": "job"}
        data = {"result": {"decision": control, "fields": fields, "messages": [long_text]}, "history": [1]}
        bounded = run_server._bound_structured_content(data)
        self.assertLessEqual(len(json.dumps(bounded, ensure_ascii=False).encode()), run_server.MAX_STRUCTURED_BYTES)
        self.assertEqual(bounded["result"]["decision"], control)
        self.assertEqual(bounded["result"]["fields"], dict.fromkeys(fields, ""))
        self.assertEqual(bounded["result"]["messages"], [])
        self.assertEqual(bounded["history"], [])

    def test_nested_structured_content_is_bounded_and_input_is_preserved(self):
        text = "文" * run_server.MAX_STRUCTURED_BYTES
        data = {"status": "completed", "result": {"text": text, "diff_stat": text, "model": "model"}}
        bounded = run_server._bound_structured_content(data)
        self.assertLessEqual(len(json.dumps(bounded, ensure_ascii=False).encode("utf-8")), run_server.MAX_STRUCTURED_BYTES)
        self.assertIn("truncated", bounded["result"]["text"])
        self.assertIn("truncated", bounded["result"]["diff_stat"])
        self.assertEqual(bounded["result"]["model"], "model")
        self.assertEqual(data["result"]["text"], text)
        self.assertEqual(data["result"]["diff_stat"], text)

    def test_job_status_remains_bounded_when_other_fields_are_large(self):
        prompt = "p" * run_server.MAX_STRUCTURED_BYTES
        data = {"job_id": "id", "status": "completed", "prompt": prompt, "result": {"text": "done"}}
        bounded = run_server._bound_structured_content(data)
        self.assertLessEqual(len(json.dumps(bounded).encode("utf-8")), run_server.MAX_STRUCTURED_BYTES)
        self.assertTrue(bounded["structured_content_truncated"])
        self.assertEqual(bounded["result"], {"text": "done"})
        self.assertEqual(bounded["job_id"], "id")

    def test_boundary_passes_request_receipt_time_for_every_handoff_tool(self):
        client = mock.Mock()
        client.run_with_handoff.return_value = {
            "status": "running", "job_id": "test", "handed_off": True, "next_action": "Poll codex-task-status.",
        }
        for internal_id in run_server.HANDOFF_TOOLS:
            tool = public_name_for(internal_id)
            with self.subTest(tool=tool):
                response = run_server.handle_message(
                    client, tool_message(tool, cwd=".", prompt="Check"), request_received_at=42.0,
                )
                invocation = client.run_with_handoff.call_args
                self.assertEqual(invocation.args[0], internal_id)
                self.assertEqual(invocation.kwargs["metadata"]["resume_spec"]["tool"], internal_id)
                self.assertEqual(invocation.kwargs["request_received_at"], 42.0)
                self.assertTrue(response["content"][0]["text"].startswith(f"[Codex Handoff | Tool: {tool}"))
        schema = next(tool["inputSchema"] for tool in run_server.TOOLS if tool["name"] == "codex-task-status")
        self.assertEqual(schema["properties"]["wait_sec"],
                         {"type": "number", "minimum": 0, "maximum": 140, "default": 0})

    def test_fast_lane_classification(self):
        for tool in (
            "agy-codex-open-status", "agy-codex-app-get-telemetry", "agy-codex-app-get-prefs",
            "agy-codex-app-set-prefs", "codex-cancel-task",
            "agy-codex-app-clear-telemetry", "codex-task-status",
        ):
            with self.subTest(tool=tool):
                self.assertTrue(run_server._uses_fast_lane(tool_message(tool)))
        for tool in (
            "codex-ask", "codex-run-task", "codex-review", "codex-generate-image", "codex-start-task",
            "agy-codex-app-health", "codex-app-quota", "agy-codex-app-check-update", "agy-codex-app-apply-update",
            "codex-list-models", "codex-app-models", "agy-codex-open-monitor", "codex-app-tibo-dismiss",
        ):
            with self.subTest(tool=tool):
                self.assertFalse(run_server._uses_fast_lane(tool_message(tool)))
        self.assertTrue(run_server._uses_fast_lane(tool_message("codex-task-status", wait_sec=0)))
        self.assertFalse(run_server._uses_fast_lane(tool_message("codex-task-status", wait_sec=1)))
        self.assertTrue(run_server._uses_fast_lane(tool_message("agy-codex-app-health", ui_bundle="sidebar")))

    def test_main_dispatches_fast_requests_while_work_pool_is_full_and_wakes_at_eof(self):
        manager = JobManager()
        job = manager.create_job("codex_ask")
        work_ready = threading.Barrier(9)
        fast_ready = threading.Event()
        handoff_ready = threading.Event()
        original_request = run_server._dispatch_request

        def dispatch(client, message, received_at):
            self.assertLessEqual(received_at, time.monotonic())
            if message["id"] == "fast":
                original_request(client, message, received_at)
                fast_ready.set()
            elif message["id"] == "handoff":
                original_request(client, message, received_at)
                handoff_ready.set()
            else:
                work_ready.wait(timeout=5)
                original_request(client, message, received_at)

        def lines():
            for index in range(8):
                message = tool_message("codex-task-status", job_id=job.job_id, wait_sec=140)
                yield json.dumps({**message, "id": index}).encode("utf-8") + b"\n"
            work_ready.wait(timeout=5)
            message = tool_message("codex-ask", prompt="Check")
            yield json.dumps({**message, "id": "handoff"}).encode("utf-8") + b"\n"
            self.assertTrue(handoff_ready.wait(5))
            message = tool_message("codex-task-status", job_id=job.job_id)
            yield json.dumps({**message, "id": "fast"}).encode("utf-8") + b"\n"
            self.assertTrue(fast_ready.wait(5))

        client = mock.Mock(
            spec=CodexAppServerClient,
            job_manager=manager,
            task_status=lambda job_id, wait_sec, request_received_at: manager.wait(job_id, wait_sec),
            run_with_handoff=lambda *args, **kwargs: {"text": "executed"},
            shutdown=manager.wake_all_waiters,
        )
        with (
            mock.patch.object(run_server, "CodexAppServerClient", return_value=client),
            mock.patch.object(run_server, "_dispatch_request", side_effect=dispatch),
            mock.patch.object(run_server.sys, "stdin", SimpleNamespace(buffer=lines())),
            mock.patch.object(run_server.sys, "stdout", SimpleNamespace(buffer=io.BytesIO())) as output,
        ):
            self.assertEqual(run_server.main([]), 0)
            replies = [json.loads(line) for line in output.buffer.getvalue().splitlines()]
        self.assertEqual({reply["id"] for reply in replies}, {*range(8), "fast", "handoff"})
        self.assertTrue(job.done_event.is_set())

    def test_saturated_handoff_lane_rejects_requests_without_queueing(self):
        occupied = threading.Barrier(9)
        release = threading.Event()
        rejected = threading.Event()
        errors = []

        def dispatch(client, message, received_at):
            occupied.wait(timeout=5)
            release.wait(5)

        def write(reply):
            errors.append(reply)
            rejected.set()

        def lines():
            message = tool_message("codex-run-task", prompt="Edit", cwd=".")
            for index in range(8):
                yield json.dumps({**message, "id": index}).encode("utf-8")
            occupied.wait(timeout=5)
            yield json.dumps({**message, "id": "excess"}).encode("utf-8")
            self.assertTrue(rejected.wait(2))

        with (
            mock.patch.object(
                run_server, "CodexAppServerClient", return_value=mock.Mock(spec=CodexAppServerClient, shutdown=release.set),
            ),
            mock.patch.object(run_server, "_dispatch_request", side_effect=dispatch),
            mock.patch.object(run_server, "_write_stdout", side_effect=write),
            mock.patch.object(run_server.sys, "stdin", SimpleNamespace(buffer=lines())),
        ):
            self.assertEqual(run_server.main([]), 0)
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["id"], "excess")
        self.assertTrue(errors[0]["result"]["isError"])
