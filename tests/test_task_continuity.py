"""Execution evidence, read-only reconciliation, Pi failure tracking and recovery fencing."""

from concurrent.futures import ThreadPoolExecutor
import io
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

from codex_mcp import pi_runner
from codex_mcp.client import CodexAppServerClient, QuotaBlockedError
from codex_mcp.git_audit import get_git_status_map
from codex_mcp.quota_decisions import QuotaDecisionStore
from codex_mcp.task_continuity import (
    EvidenceCollector, build_continuation_prompt, cleanup_expired_overflow_ledgers,
    find_codex_rollout_file, reconcile_workspace, redact_sensitive_text,
)


class TempCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))


class TestEvidence(TempCase):
    def test_redaction_of_headers_tokens_json_and_shell_secrets(self):
        for example in (
            "Authorization: Bearer secret123", "Authorization: Basic secret123", "bearer secret123",
            "Authorization: ApiKey secret123", "Authorization: AWS4-HMAC-SHA256 Credential=secret123",
            "Authorization: CustomScheme secret123",
            "X-API-Key: secret123", '"apiKey": "secret123"', "OPENAI_API_KEY=secret123",
            "Authorization: Token secret123", "OPENAI_API_KEY: secret123", "token: secret123",
            "sk-proj-secret123", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.secret123",
            "--access-token secret123", "oauth_token: secret123", '{"refresh_token":"secret123"}',
            "https://host/path?access_token=secret123&x=1", "ya29.secret123",
        ):
            with self.subTest(example=example):
                redacted = redact_sensitive_text(example + "\npublic result")
                self.assertNotIn("secret123", redacted)
                self.assertIn("public result", redacted)

    def test_parallel_read_only_investigation_and_overflow(self):
        collector = EvidenceCollector("lt_case", state_dir=self.root, sandbox="read-only",
                                      original_prompt="Diagnose OPENAI_API_KEY=secret123", baseline_status_map={})
        collector.on_tool_start("r1", "read", {"path": "a.py", "offset": 5, "limit": 9})
        collector.on_tool_start("r2", "read", {"path": "b.py"})
        collector.on_tool_start("s1", "grep", {"path": "src", "pattern": "old_api"})
        collector.on_tool_end("r2", "read", {}, "second", False, 1)
        collector.on_tool_end("s1", "grep", {}, "No matches found", False, 4)
        collector.on_tool_end("r1", "read", {}, "first\n" + "x" * 4000 + "\nBearer secret123\nconclusion", False, 9)
        collector.on_tool_end("r1", "read", {}, "duplicate", False, 7)
        collector.on_tool_end("c", "bash", {"command": "python -m unittest"},
                              "Exit code: 2\nFAILED (errors=1)", True, 25)
        collector.on_assistant_text("ruled out cache; api_key=secret123")
        cp = collector.build_checkpoint(attempt=2, account_id="a", failed_or_aborted_reason="Bearer secret123")
        self.assertEqual(cp["attempt"], 2)
        self.assertEqual(cp["files_modified"], [])
        self.assertEqual(cp["uncertain_commands"], [])
        first, second = cp["files_read"]
        self.assertEqual((first["path"], first["line_range"], first["duration_ms"]), ("a.py", "5-13", 9))
        self.assertIn("conclusion", first["summary"])
        self.assertEqual(second["summary"], "second")
        self.assertTrue(cp["searches_run"][0]["negative_finding"])
        self.assertEqual(cp["commands_run"][0]["exit_code"], 2)
        self.assertEqual(cp["commands_run"][0]["status"], "failed")
        self.assertNotIn("secret123", json.dumps(cp))
        ledger = Path(cp["overflow_ledger_path"])
        self.assertEqual(ledger, self.root / "continuity-evidence" / "lt_case.md")
        self.assertEqual(cp["overflow_index"], ["r1"])
        raw = ledger.read_text(encoding="utf-8")
        self.assertIn("x" * 4000, raw)
        self.assertNotIn("secret123", raw)
        self.assertEqual(cleanup_expired_overflow_ledgers(self.root), 0)
        old = time.time() - 90000
        os.utime(ledger, (old, old))
        self.assertEqual(cleanup_expired_overflow_ledgers(self.root), 1)
        self.assertFalse(ledger.exists())
        with self.assertRaises(ValueError):
            EvidenceCollector("../escape", state_dir=self.root)

    def test_checkpoint_is_a_snapshot_and_tracks_only_unfinished_risky_commands(self):
        collector = EvidenceCollector("lt_safe")
        collector.on_tool_start("list", "bash", {"command": "git status -s"})
        collector.on_tool_start("write", "bash", {"command": "git diff > diff.txt"})
        collector.on_tool_start("post", "bash", {"command": "curl -X POST https://example.org"})
        collector.on_tool_end("f", "edit", {"path": "old.py"}, "failed", True)
        collector.on_tool_end("w", "write", {"path": "new.py"}, "saved", False)
        snap = collector.build_checkpoint()
        self.assertEqual(snap["uncertain_commands"], ["git diff > diff.txt", "curl -X POST https://example.org"])
        self.assertEqual(snap["files_modified"], [{"path": "new.py", "kind": "add"}])
        collector.on_tool_end("write", "bash", {}, "done", False)
        self.assertEqual(snap["commands_run"][1]["status"], "running")
        self.assertEqual(collector.build_checkpoint()["uncertain_commands"], ["curl -X POST https://example.org"])

    def test_merge_pi_is_read_only_deduplicated_and_ignores_private_blocks(self):
        path = self.root / "session.jsonl"
        messages = [
            {"role": "user", "content": "private"},
            {"role": "assistant", "content": [{"type": "thinking", "thinking": "private"},
              {"type": "text", "text": "found cause", "signature": "private"},
              {"type": "toolCall", "name": "read", "id": "r", "arguments": {"path": "src.py"}}]},
            {"role": "toolResult", "toolCallId": "r", "toolName": "read", "isError": False,
             "content": [{"type": "text", "text": "useful code"}, {"type": "thinking", "text": "private"}]},
        ]
        path.write_text("".join(json.dumps({"type": "message", "message": m}) + "\n" for m in messages) + "{", encoding="utf-8")
        before = path.read_bytes()
        collector = EvidenceCollector("lt_pi")
        collector.on_tool_start("r", "read", {"path": "src.py"})
        collector.merge_pi_jsonl(path)
        collector.merge_pi_jsonl(path)
        cp = collector.build_checkpoint()
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(cp["assistant_findings"], ["found cause"])
        self.assertEqual([f["summary"] for f in cp["files_read"]], ["useful code"])
        self.assertNotIn("private", json.dumps(cp))

    def test_find_and_merge_codex_rollout(self):
        path = self.root / "sessions/2026/12/28/rollout-2026-12-28-thread-1.jsonl"
        path.parent.mkdir(parents=True)
        items = [
            {"type": "reasoning", "encrypted_content": "private", "summary": [{"text": "private"}]},
            {"type": "message", "role": "assistant", "content": [
                {"type": "output_text", "text": "inspect foo", "signature": "private"},
                {"type": "thinking", "text": "private"}]},
            {"type": "function_call", "call_id": "x", "name": "exec_command", "arguments": '{"cmd":"pytest"}'},
            {"type": "function_call_output", "call_id": "x", "output": "Process exited with code 1\nFAIL foo"},
            {"type": "custom_tool_call", "name": "apply_patch", "call_id": "y", "input": "*** Update File: foo.py\n"},
            {"type": "custom_tool_call_output", "call_id": "y", "output": "Success"},
            {"type": "function_call", "name": "shell", "call_id": "z", "arguments": {"command": ["ls", "src"]}},
            {"type": "function_call_output", "call_id": "z", "output": json.dumps({
                "output": "foo.py", "metadata": {"exit_code": 0}, "encrypted_content": "private"})},
        ]
        path.write_text("\n".join(json.dumps({"type": "response_item", "payload": x}) for x in items), encoding="utf-8")
        before = path.read_bytes()
        self.assertEqual(find_codex_rollout_file(self.root, "thread-1"), path)
        self.assertIsNone(find_codex_rollout_file(self.root, "*"))
        self.assertIsNone(find_codex_rollout_file(self.root, "absent"))
        collector = EvidenceCollector("lt_codex")
        collector.merge_codex_rollout(path)
        cp = collector.build_checkpoint()
        self.assertEqual(path.read_bytes(), before)
        self.assertNotIn("private", json.dumps(cp))
        self.assertEqual(cp["assistant_findings"], ["inspect foo"])
        self.assertEqual(cp["commands_run"][0]["command"], "pytest")
        self.assertEqual(cp["commands_run"][0]["exit_code"], 1)
        self.assertEqual(cp["files_modified"][0]["path"], "foo.py")
        self.assertIn("foo.py", cp["commands_run"][1]["excerpt"])

    def test_long_prompt_reserves_evidence_scope_ledger_and_verification(self):
        collector = EvidenceCollector("lt_prompt", state_dir=self.root, original_prompt="fix bug " + "x" * 20000,
                                      allowed_paths=["src"], forbidden_paths=["src/secrets"])
        collector.on_tool_end("call1", "read", {"path": "src/a"}, "first line " + "a" * 2000)
        collector.on_assistant_text("found the root cause")
        collector.on_file_change("other-user-file")
        cp = collector.build_checkpoint()
        self.assertEqual(len(cp["original_prompt"]), 12000)
        for limit in (2000, 12000, 20000):
            text = build_continuation_prompt(cp, {"task_changes": ["src/b"]}, from_account="a", to_account="b", max_chars=limit)
            self.assertLessEqual(len(text), min(limit, 12000))
            for token in ("fix bug", "src/a", "src/b", "src/secrets", "root cause", "lt_prompt.md", "call1", "acceptance"):
                self.assertIn(token, text)
            self.assertNotIn("other-user-file", text)


class TestWorkspace(TempCase):
    def test_three_way_fingerprints_after_json_roundtrip(self):
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        (self.root / "src").mkdir()
        user, shared = self.root / "src/user", self.root / "src/shared"
        user.write_text("existing")
        shared.write_text("before")
        baseline = get_git_status_map(str(self.root))
        shared.write_text("our change")
        (self.root / "other").write_text("unrelated")
        checkpoint = json.loads(json.dumps(get_git_status_map(str(self.root))))
        clean = reconcile_workspace(self.root, baseline, checkpoint, allowed_paths=["src/**"])
        self.assertEqual(clean["task_changes"], ["src/shared"])
        self.assertEqual(clean["external_conflicts"], [])
        user.write_text("user change")
        shared.write_text("external")
        result = reconcile_workspace(self.root, baseline, checkpoint, task_files_modified=[{"path": str(shared)}],
                                     uncertain_commands=["upload"])
        self.assertEqual(result["external_conflicts"], ["src/shared"])
        self.assertEqual(result["uncertain_commands"], ["upload"])
        self.assertEqual(shared.read_text(), "external")
        self.assertEqual(user.read_text(), "user change")
        shared.unlink()
        self.assertEqual(reconcile_workspace(self.root, baseline, checkpoint)["external_conflicts"], ["src/shared"])


class TestPiTracking(TempCase):
    def setUp(self):
        super().setUp()
        self.store = pi_runner.PiThreadStore(home_dir=self.root)
        self.ready, self.events = [], []
        self.kwargs = dict(prompt="go", cwd=str(self.root), sandbox="read-only", model="m", reasoning_effort=None,
                           account_id="a", codex_home=self.root, thread_store=self.store,
                           on_thread_ready=lambda tid, path: self.ready.append((tid, path)), evidence_cb=self.events.append)
        for name, result in [("find_pi_runtime", {"installed": True}), ("build_pi_launch_cmd", ["mock"]),
                             ("sync_codex_auth_to_pi", {"ok": True, "agent_dir": str(self.root)})]:
            self.enterContext(mock.patch.object(pi_runner, name, return_value=result))
        self.enterContext(mock.patch.object(pi_runner, "_WinJobObject"))

    def spawn(self, events):
        def popen(*args, **kwargs):
            tid, path = self.ready[-1]
            self.assertEqual(self.store.get(tid)["status"], "running")
            self.assertEqual(self.store.session_file_for(tid), path)
            if isinstance(events, Exception):
                raise events
            data = b"".join(json.dumps(e).encode() + b"\n" for e in events)
            return mock.Mock(stdin=io.BytesIO(), stdout=io.BytesIO(data), stderr=io.BytesIO())
        return mock.patch.object(pi_runner.subprocess, "Popen", side_effect=popen)

    def test_eager_registration_and_error_preserve_visible_evidence(self):
        events = [
            {"type": "tool_execution_start", "toolCallId": "r", "toolName": "read", "args": {"path": "a"}},
            {"type": "tool_execution_end", "toolCallId": "r", "toolName": "read", "durationMs": 3,
             "result": {"content": [{"type": "text", "text": "actual file"}, {"type": "thinking", "text": "private"}]}},
            {"type": "message_end", "message": {"role": "assistant", "content": [
                {"type": "text", "text": "partial"}, {"type": "thinking", "text": "private"}]}},
            {"type": "message_end", "message": {"role": "assistant", "stopReason": "error", "errorMessage": "quota"}},
            {"type": "agent_settled"},
        ]
        with self.spawn(events), self.assertRaisesRegex(RuntimeError, "quota") as err:
            pi_runner.run_pi_turn(**self.kwargs)
        tid, path = self.ready[0]
        self.assertEqual(err.exception.pi_thread_id, tid)
        self.assertEqual(Path(err.exception.pi_session_file), path)
        self.assertEqual(err.exception.partial_output, "partial")
        self.assertEqual(self.store.get(tid)["status"], "interrupted")
        self.assertEqual([x["type"] for x in self.events], ["tool_execution_start", "tool_execution_end", "message_end"])
        self.assertEqual(self.events[1]["result_text"], "actual file")
        self.assertEqual(self.events[2]["text"], "partial")
        self.assertNotIn("private", json.dumps(self.events))

    def test_spawn_failure_and_cancel_keep_exception_contract(self):
        with self.spawn(OSError("spawn failed")), self.assertRaisesRegex(OSError, "spawn failed") as err:
            pi_runner.run_pi_turn(**self.kwargs)
        self.assertEqual(err.exception.partial_output, "")
        self.assertEqual(self.store.get(err.exception.pi_thread_id)["status"], "interrupted")
        with self.spawn([]), self.assertRaisesRegex(RuntimeError, "PI_TURN_CANCELLED") as cancel:
            pi_runner.run_pi_turn(**self.kwargs, check_cancelled=lambda: True)
        self.assertEqual(self.store.get(cancel.exception.pi_thread_id)["status"], "interrupted")

    def test_abort_keeps_streamed_text_when_no_message_end_arrived(self):
        events = [
            {"type": "message_update", "assistantMessageEvent": {"type": "thinking_delta", "delta": "private"}},
            {"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "delta": "visible"}},
            {"type": "agent_settled", "aborted": True},
        ]
        with self.spawn(events), self.assertRaisesRegex(RuntimeError, "aborted") as err:
            pi_runner.run_pi_turn(**self.kwargs)
        self.assertEqual(err.exception.partial_output, "visible")
        self.assertEqual(self.store.get(err.exception.pi_thread_id)["status"], "interrupted")

    def test_mismatch_does_not_reassign_thread(self):
        tid = "pi_0123456789abcdef"
        self.store.upsert(tid, {"account_id": "b", "status": "completed"})
        with self.spawn([]) as launch, self.assertRaisesRegex(ValueError, "THREAD_ACCOUNT_MISMATCH"):
            pi_runner.run_pi_turn(**self.kwargs, thread_id=tid)
        launch.assert_not_called()
        self.assertFalse(self.ready)
        self.assertEqual(self.store.get(tid)["status"], "completed")


class TestClientContinuity(TempCase):
    def setUp(self):
        super().setUp()
        self.cwd = str(self.root / "workspace")
        Path(self.cwd).mkdir()
        self.enterContext(mock.patch.dict(os.environ, {
            "CODEX_TELEMETRY_FILE": str(self.root / "telemetry.jsonl"),
            "CODEX_QUOTA_DECISIONS_DB": str(self.root / "decisions.db"), "CODEX_ALLOW_API_KEY": "0",
        }))
        accounts = []
        for aid in ("acc_a", "acc_b", "acc_c"):
            home = self.root / aid
            home.mkdir()
            (home / "auth.json").write_text('{"tokens":{"access_token":"dummy"}}', encoding="utf-8")
            accounts.append({"id": aid, "label": aid, "codex_home": str(home)})
        self.client = CodexAppServerClient(sys.executable)
        self.addCleanup(self.client.shutdown)
        self.client.set_prefs({"codex_enabled": True, "codex_accounts": accounts, "execution_engine": "pi",
                               "account_rotation_enabled": True, "quota_exhausted_behavior": "wait_for_reset"})
        self.client.switch_account("acc_a")
        self.client.account_pool.update_runtime("acc_b", {"primary_remaining_percent": 72, "secondary_remaining_percent": 40})
        self.store = self.client._decision_store()
        self.enterContext(mock.patch.object(self.client, "_fetch_rate_limits_live", return_value={
            "available": True, "primary": {"remaining_percent": 0, "resets_at": int(time.time()) + 3600},
        }))

    def start(self, **options):
        response = self.client.start_task(cwd=self.cwd, prompt="finish the edit", **options)
        return self.client.job_manager.wait(response["job_id"], 8, until_terminal=True)

    def test_pi_partial_edits_resume_on_clean_thread_in_same_job(self):
        seen = []

        def run(**kw):
            aid = kw["account_id"]
            job = self.client._current_job()
            seen.append((job.job_id, aid, kw["thread_id"]))
            tid = "pi_" + aid[-1] * 16
            kw["on_thread_ready"](tid, self.client.pi_thread_store.session_file_for(tid))
            active = mock.Mock()
            kw["on_register_active"](f"turn-{aid}", active)
            try:
                active.request_abort.assert_not_called()
                if aid == "acc_a":
                    Path(self.cwd, "a.txt").write_text("partial", encoding="utf-8")
                    kw["evidence_cb"]({"type": "tool_execution_end", "toolCallId": "r", "toolName": "read",
                                       "args": {"path": "a.txt"}, "result_text": "verified content"})
                    kw["evidence_cb"]({"type": "message_end", "text": "first edit done"})
                    raise RuntimeError("quota exhausted")
                self.assertIn("verified content", kw["prompt"])
                self.assertIn("first edit done", kw["prompt"])
                self.assertEqual(job["continuity"]["attempt"], 2)
                self.assertEqual(self.client._runtime_for("acc_a").in_flight_turns, 0)
                self.assertEqual(self.client._runtime_for("acc_b").in_flight_turns, 1)
                snap = self.client.get_telemetry()
                self.assertEqual(snap["active_continuities"][0]["attempt"], 2)
                self.assertEqual(snap["active_calls"][0]["continuity"]["state"], "resuming")
                return {"text": "done", "thread_id": tid}
            finally:
                kw["on_unregister_active"](f"turn-{aid}")

        with mock.patch("codex_mcp.client.run_pi_turn", side_effect=run):
            result = self.start()
        self.assertEqual(result["status"], "completed", result.get("error"))
        self.assertEqual(seen, [(result["job_id"], aid, None) for aid in ("acc_a", "acc_b")])
        info = result["continuity"]
        self.assertEqual(info["state"], "completed")
        self.assertEqual(self.store.get_continuity_task(info["logical_task_id"])["checkpoint"]["thread_id"], "pi_" + "a" * 16)
        self.assertEqual(self.client.get_telemetry()["history"][0]["continuity"], info)
        self.assertEqual(self.store.list_decisions(), [])

    def test_codex_command_evidence_and_three_attempt_bound(self):
        self.client.set_prefs({"execution_engine": "codex"})
        self.client.account_pool.update_runtime("acc_c", {"primary_remaining_percent": 66, "secondary_remaining_percent": 21})
        turns = []

        def rpc(method, params, *, runtime, **kwargs):
            aid = runtime.account_id
            if method == "thread/start":
                return {"thread": {"id": aid}, "cwd": self.cwd}
            self.assertEqual(method, "turn/start")
            turns.append((aid, params["input"][0]["text"]))
            q = runtime.thread_queues[aid]
            q.put({"method": "item/completed", "params": {"item": {
                "type": "commandExecution", "command": "rg needle", "id": aid, "exitCode": 0,
                "aggregatedOutput": "found in " + aid,
            }}})
            q.put({"method": "turn/completed", "params": {"turn": {"status": "failed", "error": "quota exhausted"}}})
            return {"turn": {"id": "turn"}}

        with mock.patch.object(self.client, "_ensure_runtime_started"), mock.patch.object(self.client, "_call_request", side_effect=rpc):
            result = self.start(sandbox="read-only")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(len(turns), 3, result.get("error"))
        self.assertEqual(set(a for a, _ in turns), {"acc_a", "acc_b", "acc_c"})
        self.assertIn("found in acc_a", turns[-1][1])
        self.assertIn("found in " + turns[1][0], turns[-1][1])
        self.assertEqual(result["continuity"]["attempt"], 3)
        self.assertFalse(self.store.list_recoverable_continuity_tasks())

    def test_manual_switch_does_not_abort_running_turn_or_redirect_late_error(self):
        running, release = threading.Event(), threading.Event()
        old_rt = self.client._global_runtime()
        generation = old_rt.connection_generation
        revision = self.client._routing_revision()

        def run(**kw):
            if kw["account_id"] == "acc_a":
                running.set()
                self.assertTrue(release.wait(5))
                self.assertFalse(kw["check_cancelled"]())
            return {"text": kw["account_id"]}

        with mock.patch("codex_mcp.client.run_pi_turn", side_effect=run):
            job = self.client.start_task(cwd=self.cwd, prompt="first", sandbox="read-only")
            try:
                self.assertTrue(running.wait(3))
                self.client.switch_account("acc_b")
                self.assertEqual((old_rt.in_flight_turns, old_rt.connection_generation), (1, generation))
                self.assertEqual(self.client.ask(prompt="second", cwd=self.cwd)["text"], "acc_b")
                self.client.switch_account("acc_a")
                self.client._handle_usage_limit_error("quota exhausted", runtime=old_rt, routing_revision=revision)
                self.assertEqual(self.client._global_account_id(), "acc_a")
                self.assertIsNone(old_rt.quota_guard_state)
            finally:
                release.set()
            done = self.client.job_manager.wait(job["job_id"], 5, until_terminal=True)
        self.assertEqual(done["status"], "completed", done.get("error"))
        self.assertEqual(old_rt.in_flight_turns, 0)

    def test_manual_handoff_and_strict_pinned_or_disabled_mismatch(self):
        tid = "pi_" + "a" * 16
        self.client.pi_thread_store.upsert(tid, {"account_id": "acc_a", "cwd": self.cwd, "sandbox": "read-only"})
        path = self.client.pi_thread_store.session_file_for(tid)
        path.write_text(json.dumps({"message": {"role": "assistant", "content": "old evidence"}}), encoding="utf-8")
        self.client.switch_account("acc_b")
        with mock.patch("codex_mcp.client.run_pi_turn", return_value={"text": "ok"}) as run:
            result = self.client.ask(prompt="continue", thread_id=tid)
            self.assertIsNone(run.call_args.kwargs["thread_id"])
            self.assertIn("old evidence", run.call_args.kwargs["prompt"])
            self.assertEqual(result["continuity"]["continued_from_thread_id"], tid)
            self.assertEqual(result["continuity"]["mode"], "cross_account_handoff")
            self.client.set_prefs({"codex_account_id": "acc_b"}, session_key="chat:pinned")
            with self.assertRaisesRegex(ValueError, "THREAD_ACCOUNT_MISMATCH"):
                self.client.ask(prompt="continue", thread_id=tid, session_key="chat:pinned")
            self.client.set_prefs({"account_auto_resume_after_switch": False})
            with self.assertRaisesRegex(ValueError, "THREAD_ACCOUNT_MISMATCH"):
                self.client.run_task(prompt="continue", thread_id=tid, cwd=self.cwd)
            run.assert_called_once()

    def test_pinned_never_fails_over(self):
        self.client.set_prefs({"codex_account_id": "acc_a"}, session_key="chat:pinned")
        with mock.patch("codex_mcp.client.run_pi_turn", side_effect=RuntimeError("quota exhausted")) as run:
            with self.assertRaises(QuotaBlockedError):
                self.client.ask(prompt="read", cwd=self.cwd, session_key="chat:pinned")
        run.assert_called_once()
        self.assertEqual(self.client._global_account_id(), "acc_a")
        self.assertEqual(self.store.list_continuity_tasks(include_completed=True), [])

    def test_external_conflict_preserves_workspace_and_pauses(self):
        subprocess.run(["git", "init", "-q"], cwd=self.cwd, check=True)
        path = Path(self.cwd, "a.txt")
        save = self.store.save_continuity_checkpoint

        def edit(**kw):
            path.write_text("agent edit", encoding="utf-8")
            kw["evidence_cb"]({"type": "tool_execution_end", "toolCallId": "w", "toolName": "write", "args": {"path": "a.txt"}})
            raise RuntimeError("quota exhausted")

        def concurrent_change(*args, **kwargs):
            saved = save(*args, **kwargs)
            path.write_text("external edit", encoding="utf-8")
            return saved

        with mock.patch("codex_mcp.client.run_pi_turn", side_effect=edit) as run, \
             mock.patch.object(self.store, "save_continuity_checkpoint", side_effect=concurrent_change):
            result = self.start()
        run.assert_called_once()
        self.assertEqual(result["continuity"]["state"], "needs_confirmation", result.get("error"))
        self.assertEqual(result["continuity"]["external_conflicts"], ["a.txt"])
        self.assertEqual(path.read_text(encoding="utf-8"), "external edit")
        self.assertFalse(self.store.list_recoverable_continuity_tasks())

    def test_cancel_between_checkpoint_and_claim_fences_inline_and_watcher(self):
        save = self.store.save_continuity_checkpoint

        def cancel(*args, **kwargs):
            saved = save(*args, **kwargs)
            self.client.cancel_task(saved["job_id"])
            return saved

        with mock.patch("codex_mcp.client.run_pi_turn", side_effect=RuntimeError("quota exhausted")) as run, \
             mock.patch.object(self.store, "save_continuity_checkpoint", side_effect=cancel):
            result = self.start()
            self.assertEqual(self.client.check_waiting_decisions(), [])
            run.assert_called_once()
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(self.store.get_continuity_task(result["continuity"]["logical_task_id"])["state"], "cancelled")

    def test_waiting_switch_reuses_saved_evidence_before_reset(self):
        self.client.set_prefs({"account_rotation_enabled": False})
        self.enterContext(mock.patch.object(self.client, "_ensure_recovery_watcher"))

        def run(**kw):
            if kw["account_id"] == "acc_a":
                kw["evidence_cb"]({"type": "message_end", "text": "previous finding"})
                raise RuntimeError("quota exhausted")
            self.assertIsNone(kw["thread_id"])
            self.assertIn("previous finding", kw["prompt"])
            return {"text": "recovered"}

        with mock.patch("codex_mcp.client.run_pi_turn", side_effect=run) as runner:
            result = self.start()
            self.assertEqual(result["continuity"]["state"], "waiting_reset", result.get("error"))
            self.assertGreater(self.store.list_decisions()[0]["resets_at"], time.time())
            self.assertEqual(self.client.check_waiting_decisions(), [])
            self.client._recovery_wake.clear()
            self.client.switch_account("acc_b")
            self.assertTrue(self.client._recovery_wake.is_set())
            self.client._global_runtime().quota_cache = (time.monotonic(), {
                "available": True, "account_id": "acc_b", "primary": {"remaining_percent": 75},
                "secondary": {"remaining_percent": 42}, "fetched_at": int(time.time()),
            })
            progressed = self.client.check_waiting_decisions()
            self.assertEqual(len(progressed), 1)
            resumed = self.client.job_manager.wait(progressed[0]["resumed_job_id"], 5, until_terminal=True)
            self.assertEqual(resumed["status"], "completed", resumed.get("error"))
            self.assertEqual(resumed["continuity"]["logical_task_id"], result["continuity"]["logical_task_id"])
            self.assertEqual(resumed["continuity"]["attempt"], 2)
            self.assertEqual(runner.call_count, 2)

    def test_preflight_retry_uses_new_thread_and_preserves_job(self):
        def rotate(*args, **kwargs):
            self.client.switch_account("acc_b")
            raise QuotaBlockedError("rotated", {"action_required": "retry_on_rotated_account", "active_account_id": "acc_a"})

        with mock.patch.object(self.client, "_ensure_codex_enabled", side_effect=rotate), \
             mock.patch("codex_mcp.client.run_pi_turn", return_value={"text": "ok"}) as run:
            result = self.start()
        self.assertEqual(result["status"], "completed", result.get("error"))
        self.assertEqual(result["continuity"]["tried_accounts"], ["acc_a", "acc_b"])
        self.assertIn("finish the edit", run.call_args.kwargs["prompt"])
        self.assertIsNone(run.call_args.kwargs["thread_id"])
        self.assertEqual(self.client._runtime_for("acc_b").in_flight_turns, 0)

    def test_cancelling_waiting_job_revokes_watcher_decision(self):
        self.client.set_prefs({"account_rotation_enabled": False})
        with mock.patch.object(self.client, "_ensure_recovery_watcher"), \
             mock.patch("codex_mcp.client.run_pi_turn", side_effect=RuntimeError("quota exhausted")) as run:
            result = self.start()
            self.client.cancel_task(result["job_id"])
            self.client.switch_account("acc_b")
            self.assertEqual(self.client.check_waiting_decisions(), [])
            self.assertFalse(self.store.has_waiting_decisions())
            self.assertFalse(self.store.list_recoverable_continuity_tasks())
            run.assert_called_once()

    def test_legacy_waiting_thread_handoff_does_not_require_owner_index(self):
        spec = {"tool": "codex_ask", "args": {"prompt": "continue", "cwd": self.cwd, "execution_engine": "codex",
                                                "thread_id": "old-thread"}}
        path = self.root / "acc_a" / "sessions" / "rollout-2026-old-thread.jsonl"
        path.parent.mkdir()
        path.write_text(json.dumps({"payload": {"type": "agent_message", "message": "rollout evidence"}}), encoding="utf-8")
        row = self.store.record_pending(dedupe_key="legacy", source="codex", tool="codex_ask", resume_spec=spec,
                                        account_id="acc_a", binding_mode="follow_global", resets_at=int(time.time()) + 3600,
                                        available_choices=["wait_for_reset"])
        self.store.resolve(row["decision_id"], "wait_for_reset")
        self.client.switch_account("acc_b")
        with mock.patch.object(self.client, "_ensure_recovery_watcher"), \
             mock.patch.object(self.client, "evaluate_quota_guard", return_value={"primary_remaining_percent": 50}), \
             mock.patch.object(self.client, "_execute_turn", return_value={"text": "ok"}) as run:
            decision, = self.client.check_waiting_decisions()
            result = self.client.job_manager.wait(decision["resumed_job_id"], 5, until_terminal=True)
        self.assertEqual(result["status"], "completed", result.get("error"))
        self.assertIsNone(run.call_args.kwargs["thread_id"])
        self.assertIn("rollout evidence", run.call_args.kwargs["prompt"])
        self.assertEqual(result["continuity"]["continued_from_thread_id"], "old-thread")

    def test_unknown_command_outcome_requires_confirmation(self):
        def interrupted(**kw):
            kw["evidence_cb"]({"type": "tool_execution_start", "toolCallId": "c", "toolName": "bash",
                               "args": {"command": "python migrate.py"}})
            raise RuntimeError("quota exhausted")

        with mock.patch("codex_mcp.client.run_pi_turn", side_effect=interrupted) as run:
            result = self.start()
        run.assert_called_once()
        self.assertEqual(result["continuity"]["uncertain_commands"], ["python migrate.py"])
        self.assertEqual(result["quota_disposition"]["action_required"], "needs_confirmation")

    def test_targeted_credit_never_changes_route(self):
        revision = self.client._routing_revision()
        with mock.patch.object(self.client, "_ensure_runtime_started"), \
             mock.patch.object(self.client, "_call_request", return_value={"outcome": "reset"}) as rpc, \
             mock.patch.object(self.client, "get_rate_limits", return_value={"available": True, "reset_credits_available": 0}) as refresh:
            response = self.client.consume_reset_credit(account_id="acc_b", credit_id="card")
        self.assertEqual(rpc.call_args.kwargs["runtime"].account_id, "acc_b")
        refresh.assert_called_once_with(force=True, session_key=None, account_id="acc_b")
        self.assertEqual(response["account_id"], "acc_b")
        self.assertEqual(response["pool"]["active_account_id"], "acc_a")
        self.assertEqual(response["pool"]["routing_revision"], revision)
        self.assertEqual(response["pool"]["reset_credit_history"][0]["account_id"], "acc_b")
        self.assertIn("auto_resume_after_switch", response["pool"])
        self.assertTrue(response["pool"]["auto_resume_after_switch"])

    def test_redaction_covers_nonstandard_authorization_schemes_across_all_outputs(self):
        aws_header = (
            "Authorization: AWS4-HMAC-SHA256 "
            "Credential=EXAMPLE_CRED_123/20261228/us-east-1/s3/aws4_request, "
            "SignedHeaders=host;x-amz-date, Signature=SECRET_AWS_SIG_999"
        )
        collector = EvidenceCollector(
            "lt_auth_custom", state_dir=self.root, cwd=self.cwd,
            original_prompt=f"Call API with Authorization: ApiKey TOP_SECRET_999\n{aws_header}",
            baseline_status_map={},
        )
        collector.on_tool_end(
            "cmd1", "bash", {"command": f"curl -H '{aws_header}' https://api.test"},
            "x" * 2000 + f"\nAuthorization: CustomAuth TOP_SECRET_999\n{aws_header}\npublic_ok_marker", False, 10,
        )
        cp = collector.build_checkpoint(account_id="acc_a")
        prompt = build_continuation_prompt(cp, {"task_changes": []}, from_account="acc_a", to_account="acc_b")
        ledger_raw = Path(cp["overflow_ledger_path"]).read_text(encoding="utf-8")
        for blob in (json.dumps(cp), ledger_raw, prompt):
            self.assertNotIn("TOP_SECRET_999", blob)
            self.assertNotIn("SECRET_AWS_SIG_999", blob)
            self.assertNotIn("EXAMPLE_CRED_123", blob)
            self.assertIn("public_ok_marker", ledger_raw)

    def test_mixed_tool_write_and_shell_write_detects_external_conflict(self):
        subprocess.run(["git", "init", "-q"], cwd=self.cwd, check=True)
        a_path = Path(self.cwd, "a.py")
        b_path = Path(self.cwd, "b.py")
        a_path.write_text("a0\n", encoding="utf-8")
        b_path.write_text("b0\n", encoding="utf-8")
        save = self.store.save_continuity_checkpoint

        def mixed_edit(**kw):
            a_path.write_text("a1\n", encoding="utf-8")
            kw["evidence_cb"]({"type": "tool_execution_end", "toolCallId": "w1", "toolName": "write", "args": {"path": "a.py"}})
            b_path.write_text("b1_from_shell\n", encoding="utf-8")
            kw["evidence_cb"]({"type": "tool_execution_end", "toolCallId": "c1", "toolName": "bash",
                               "args": {"command": "python gen_b.py"}, "result_text": "Exit code: 0\nok"})
            raise RuntimeError("quota exhausted")

        def external_edit_on_b(*args, **kwargs):
            saved = save(*args, **kwargs)
            b_path.write_text("b2_external_user\n", encoding="utf-8")
            return saved

        with mock.patch("codex_mcp.client.run_pi_turn", side_effect=mixed_edit) as run, \
             mock.patch.object(self.store, "save_continuity_checkpoint", side_effect=external_edit_on_b):
            result = self.start()
        run.assert_called_once()
        self.assertEqual(result["continuity"]["state"], "needs_confirmation", result.get("error"))
        self.assertIn("b.py", result["continuity"]["external_conflicts"])
        self.assertEqual(b_path.read_text(encoding="utf-8"), "b2_external_user\n")

    def test_manual_handoff_validates_workspace_and_blocks_uncertain_commands(self):
        other_dir = str(self.root / "other_workspace")
        Path(other_dir).mkdir()
        # 1) Mismatched cwd must be rejected before clearing thread_id
        tid = "pi_" + "d" * 16
        self.client.pi_thread_store.upsert(tid, {"account_id": "acc_a", "cwd": self.cwd, "sandbox": "read-only"})
        path = self.client.pi_thread_store.session_file_for(tid)
        path.write_text(json.dumps({
            "message": {"role": "assistant", "content": [
                {"type": "toolCall", "id": "u1", "name": "bash", "arguments": {"command": "python deploy.py"}},
            ]}
        }) + "\n", encoding="utf-8")
        self.client.switch_account("acc_b")
        with mock.patch("codex_mcp.client.run_pi_turn", return_value={"text": "ok"}) as run:
            with self.assertRaisesRegex(ValueError, "working directory"):
                self.client.ask(prompt="continue", cwd=other_dir, thread_id=tid)
            with self.assertRaisesRegex(QuotaBlockedError, "CONTINUITY_NEEDS_CONFIRMATION"):
                self.client.ask(prompt="continue", thread_id=tid)
            run.assert_not_called()

        # 2) Codex ask without cwd inherits rollout cwd instead of falling back to temp dir
        self.client.set_prefs({"execution_engine": "codex"})
        rollout = self.root / "acc_a" / "sessions" / "rollout-2026-codex-cwd.jsonl"
        rollout.parent.mkdir(parents=True, exist_ok=True)
        rollout.write_text(
            json.dumps({"type": "session_meta", "payload": {"id": "codex-cwd", "cwd": self.cwd}}) + "\n"
            + json.dumps({"type": "response_item", "payload": {"type": "agent_message", "message": "codex clue"}}) + "\n",
            encoding="utf-8",
        )
        self.client._thread_account_index["codex-cwd"] = {"account_id": "acc_a", "session_key": None}
        with mock.patch.object(self.client, "_execute_turn", return_value={"text": "ok", "cwd": self.cwd}) as exec_turn:
            self.client.ask(prompt="follow up", thread_id="codex-cwd")
        self.assertEqual(os.path.normcase(os.path.realpath(exec_turn.call_args.kwargs["cwd"])),
                         os.path.normcase(os.path.realpath(self.cwd)))

    def test_same_account_reset_credit_wakes_and_resumes_waiting_task_before_resets_at(self):
        self.client.set_prefs({"account_rotation_enabled": False})
        self.enterContext(mock.patch.object(self.client, "_ensure_recovery_watcher"))

        def run(**kw):
            if kw["account_id"] == "acc_a" and "saved clue" not in kw["prompt"]:
                kw["evidence_cb"]({"type": "message_end", "text": "saved clue"})
                raise RuntimeError("quota exhausted")
            self.assertIn("saved clue", kw["prompt"])
            return {"text": "resumed_after_credit"}

        with mock.patch("codex_mcp.client.run_pi_turn", side_effect=run) as runner:
            result = self.start()
            self.assertEqual(result["continuity"]["state"], "waiting_reset", result.get("error"))
            self.assertGreater(self.store.list_decisions()[0]["resets_at"], time.time() + 1000)
            self.assertEqual(self.client.check_waiting_decisions(), [])
            # Redeem reset credit on acc_a (staying on acc_a) while original resets_at is still far in the future.
            healthy_quota = {
                "available": True, "account_id": "acc_a",
                "primary": {"remaining_percent": 100, "resets_at": int(time.time()) + 18000},
                "secondary": {"remaining_percent": 90}, "reset_credits_available": 0, "reset_credits": [],
                "fetched_at": int(time.time()),
            }
            with mock.patch.object(self.client, "_ensure_runtime_started"), \
                 mock.patch.object(self.client, "_call_request", return_value={"outcome": "reset"}), \
                 mock.patch.object(self.client, "get_rate_limits", return_value=healthy_quota), \
                 mock.patch.object(self.client, "evaluate_quota_guard", return_value={
                     "paused": False, "primary_remaining_percent": 100, "strategy_tier": "green",
                 }):
                redeem_res = self.client.consume_reset_credit(account_id="acc_a")
                self.assertTrue(redeem_res["ok"])
                progressed = self.client.check_waiting_decisions()
                self.assertEqual(len(progressed), 1)
                resumed = self.client.job_manager.wait(progressed[0]["resumed_job_id"], 5, until_terminal=True)
            self.assertEqual(resumed["status"], "completed", resumed.get("error"))
            self.assertEqual(runner.call_count, 2)

    def test_consume_reset_credit_rejects_identity_fingerprint_change(self):
        pool = self.client.get_accounts_status()
        acc_b = next(a for a in pool["accounts"] if a["id"] == "acc_b")
        old_fp = acc_b["account_fingerprint"]
        self.assertTrue(old_fp)
        # Swap underlying login identity in acc_b's auth.json without changing account_id.
        (self.root / "acc_b" / "auth.json").write_text(
            json.dumps({"account_id": "different_user_id", "tokens": {"access_token": "dummy"}}),
            encoding="utf-8",
        )
        with mock.patch.object(self.client, "_ensure_runtime_started"), \
             mock.patch.object(self.client, "_call_request", return_value={"outcome": "reset"}) as rpc:
            with self.assertRaisesRegex(ValueError, "RESET_CREDIT_IDENTITY_MISMATCH"):
                self.client.consume_reset_credit(
                    account_id="acc_b", expected_account_id="acc_b", expected_account_fingerprint=old_fp,
                )
            rpc.assert_not_called()

    def test_implicit_active_account_fallback_increments_routing_revision(self):
        rev_before = self.client._routing_revision()
        accounts = self.client.get_prefs()["codex_accounts"]
        disabled = [{**a, "enabled": (a["id"] != "acc_a")} for a in accounts]
        self.client.set_prefs({"codex_accounts": disabled})
        rev_after = self.client._routing_revision()
        self.assertEqual(self.client._global_account_id(), "acc_b")
        self.assertGreater(rev_after, rev_before)
        # Late error carrying stale rev_before must not corrupt new route
        self.client._handle_usage_limit_error("quota exhausted", runtime=self.client._runtime_for("acc_a"), routing_revision=rev_before)
        self.assertEqual(self.client._global_account_id(), "acc_b")

    def test_crash_recovery_reconciles_orphaned_continuity_tasks_and_prunes_terminal(self):
        # 1) Orphaned resuming task with valid checkpoint recovers to interrupted -> picked up by check_waiting_decisions
        self.store.upsert_continuity_task(
            "lt_crash_ok", job_id="dead_job_1", tool="codex_start_task", engine="pi",
            current_account_id="acc_a", state="resuming",
            resume_spec={"tool": "codex_start_task", "args": {"prompt": "resume me", "cwd": self.cwd, "execution_engine": "pi"}},
            checkpoint={"cwd": self.cwd, "baseline_status_map": {}, "checkpoint_status_map": {},
                        "allowed_paths": [], "files_modified": [], "uncertain_commands": [], "account_id": "acc_a",
                        "original_prompt": "resume me"},
        )
        # 2) Orphaned resuming task with risky uncertain command transitions safely to needs_confirmation
        self.store.upsert_continuity_task(
            "lt_crash_risk", job_id="dead_job_2", tool="codex_start_task", engine="pi",
            current_account_id="acc_a", state="resuming",
            checkpoint={"cwd": self.cwd, "baseline_status_map": {}, "checkpoint_status_map": {},
                        "allowed_paths": [], "files_modified": [], "uncertain_commands": ["rm -rf build"],
                        "account_id": "acc_a"},
        )
        count = self.store.reconcile_orphaned_continuity_tasks(stale_after_sec=0.0, active_job_ids=set())
        self.assertEqual(count, 2)
        self.assertEqual(self.store.get_continuity_task("lt_crash_ok")["state"], "interrupted")
        self.assertEqual(self.store.get_continuity_task("lt_crash_risk")["state"], "needs_confirmation")
        self.assertEqual([t["logical_task_id"] for t in self.store.list_recoverable_continuity_tasks()], ["lt_crash_ok"])
        with mock.patch.object(self.client, "_ensure_recovery_watcher"), \
             mock.patch("codex_mcp.client.run_pi_turn", return_value={"text": "recovered_ok"}), \
             mock.patch.object(self.client, "evaluate_quota_guard", return_value={"paused": False, "primary_remaining_percent": 75, "strategy_tier": "green"}):
            progressed = self.client.check_waiting_decisions(allow_live_refresh=True)
            self.assertTrue(any("lt_crash_ok" in str(d.get("dedupe_key")) for d in progressed))
            for d in progressed:
                if d.get("resumed_job_id"):
                    self.client.job_manager.wait(d["resumed_job_id"], 5, until_terminal=True)

        # 3) Expired terminal continuity rows are pruned cleanly
        self.store.upsert_continuity_task("lt_old_done", current_account_id="acc_a", state="running")
        self.store.transition_continuity_task("lt_old_done", "completed")
        conn = sqlite3.connect(self.root / "decisions.db")
        self.addCleanup(conn.close)
        conn.execute("UPDATE continuity_tasks SET updated_at = 1, completed_at = 1 WHERE logical_task_id = 'lt_old_done'")
        conn.commit()
        self.store.reconcile_orphaned_continuity_tasks(stale_after_sec=0.0)
        self.assertIsNone(self.store.get_continuity_task("lt_old_done"))

    def test_concurrent_reset_credit_redemption_does_not_reclaim_active_sync_continuity_task(self):
        started, release = threading.Event(), threading.Event()
        result_holder: dict[str, object] = {}

        def slow_sync_ask(**kw):
            started.set()
            self.assertTrue(release.wait(5))
            return {"text": "sync_ask_succeeded"}

        def run_ask():
            try:
                result_holder["res"] = self.client.ask(prompt="analyze auth flow", cwd=self.cwd)
            except BaseException as exc:  # pragma: no cover - surfaced by assertion below
                result_holder["err"] = exc

        with mock.patch("codex_mcp.client.run_pi_turn", side_effect=slow_sync_ask):
            worker = threading.Thread(target=run_ask, daemon=True)
            worker.start()
            self.assertTrue(started.wait(5))
            active_tasks = self.store.list_continuity_tasks()
            self.assertEqual(len(active_tasks), 1)
            lid = active_tasks[0]["logical_task_id"]
            rev_before = active_tasks[0]["revision"]
            # Concurrently redeem a reset credit on another account AND explicitly exercise startup orphan check.
            with mock.patch.object(self.client, "_ensure_runtime_started"), \
                 mock.patch.object(self.client, "_call_request", return_value={"outcome": "reset"}), \
                 mock.patch.object(self.client, "get_rate_limits", return_value={
                     "available": True, "account_id": "acc_b", "primary": {"remaining_percent": 100},
                     "reset_credits_available": 0, "reset_credits": [], "fetched_at": int(time.time()),
                 }):
                redeem = self.client.consume_reset_credit(account_id="acc_b")
                self.assertTrue(redeem["ok"])
            self.client.start_recovery_watcher_if_needed()
            mid = self.store.get_continuity_task(lid)
            self.assertEqual(mid["state"], "running")
            self.assertEqual(mid["revision"], rev_before)
            release.set()
            worker.join(timeout=5)
        self.assertNotIn("err", result_holder, repr(result_holder.get("err")))
        self.assertEqual(result_holder["res"]["text"], "sync_ask_succeeded")
        self.assertEqual(self.store.get_continuity_task(lid)["state"], "completed")


class TestContinuityStore(TempCase):
    def setUp(self):
        super().setUp()
        self.db = self.root / "quota.db"
        self.store = QuotaDecisionStore(self.db)
        self.store.upsert_continuity_task("lt", session_key="s", job_id="job", current_account_id="a", engine="pi")
        attempt = self.store.record_continuity_attempt("lt", account_id="a")
        self.store.finish_continuity_attempt(attempt["attempt_id"], status="interrupted", error="quota")
        self.saved = self.store.save_continuity_checkpoint("lt", {"finding": "done"}, state="waiting_reset")

    def test_competing_watcher_and_inline_only_one_attempt_then_fenced_completion(self):
        other = QuotaDecisionStore(self.db)
        self.assertEqual(other.list_recoverable_continuity_tasks("s"), [self.saved])
        self.assertEqual(other.list_continuity_tasks("else"), [])
        gate = threading.Barrier(2)

        def claim(store, owner):
            gate.wait(timeout=5)
            return store.claim_next_continuity_attempt("lt", expected_revision=self.saved["revision"],
                                                       owner_token=owner, next_account_id="b")
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(claim, (self.store, other), ("inline", "watcher")))
        self.assertEqual(results.count(None), 1)
        winner = next(r for r in results if r)
        self.assertEqual(winner["attempt_no"], 2)
        self.assertEqual(winner["tried_accounts"], ["a", "b"])
        self.assertEqual(winner["checkpoint"], {"finding": "done"})
        self.assertEqual(winner["job_id"], "job")
        self.assertIsNone(other.transition_continuity_task("lt", "completed", owner_token="wrong"))
        self.assertIsNone(other.save_continuity_checkpoint("lt", {}))
        self.assertIsNone(other.claim_next_continuity_attempt("lt", expected_revision=winner["revision"],
                                                              owner_token="wrong", next_account_id="c"))
        owner = winner["owner_token"]
        attempt = other.record_continuity_attempt("lt", account_id="b", attempt_id=winner["attempt_id"],
                                                  attempt_no=2, thread_id="new", owner_token=owner)
        self.assertEqual(attempt["thread_id"], "new")
        self.assertIsNone(other.finish_continuity_attempt(winner["attempt_id"], status="failed", owner_token="wrong"))
        self.assertTrue(other.finish_continuity_attempt(winner["attempt_id"], status="completed", owner_token=owner))
        result = other.transition_continuity_task("lt", "completed", owner_token=owner, expected_revision=winner["revision"])
        self.assertIsNotNone(result["completed_at"])
        self.assertEqual(other.list_continuity_tasks(), [])
        self.assertEqual(other.list_continuity_tasks(include_completed=True), [result])

    def test_cancel_wins_over_late_writes_and_reopen(self):
        claim = self.store.claim_next_continuity_attempt("lt", expected_revision=self.saved["revision"],
                                                          owner_token="owner", next_account_id="b")
        cancelled = self.store.cancel_continuity_task("lt", reason="user")
        self.assertEqual(cancelled["state"], "cancelled")
        self.assertIsNone(self.store.transition_continuity_task("lt", "completed", owner_token="owner"))
        self.assertIsNone(self.store.save_continuity_checkpoint("lt", {}, state="pending"))
        self.assertIsNone(self.store.finish_continuity_attempt(claim["attempt_id"], status="completed"))
        self.store.upsert_continuity_task("lt", current_account_id="c")
        reopened = QuotaDecisionStore(self.db)
        self.assertEqual(reopened.get_continuity_task("lt"), cancelled)
        self.assertEqual(reopened.list_recoverable_continuity_tasks(), [])
        self.assertIsNone(reopened.claim_next_continuity_attempt("lt", expected_revision=cancelled["revision"],
                                                               owner_token="next", next_account_id="c"))
        conn = sqlite3.connect(self.db)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("SELECT attempt_no, status FROM continuity_attempts ORDER BY attempt_no").fetchall(),
                         [(1, "interrupted"), (2, "cancelled")])

    def test_stale_revision_repeated_account_and_attempt_limit(self):
        for revision, account in [(1, "b"), (self.saved["revision"], "a")]:
            self.assertIsNone(self.store.claim_next_continuity_attempt("lt", expected_revision=revision,
                                                                        owner_token="x", next_account_id=account))
        for account in ("b", "c"):
            task = self.store.get_continuity_task("lt")
            claim = self.store.claim_next_continuity_attempt("lt", expected_revision=task["revision"],
                                                              owner_token="x", next_account_id=account)
            self.store.finish_continuity_attempt(claim["attempt_id"], status="interrupted", owner_token="x")
            saved = self.store.save_continuity_checkpoint("lt", {"last": account}, owner_token="x")
        self.assertEqual(saved["attempt_count"], 3)
        self.assertIsNone(self.store.claim_next_continuity_attempt("lt", expected_revision=saved["revision"],
                                                                    owner_token="x", next_account_id="d"))
        self.assertEqual(self.store.list_recoverable_continuity_tasks(), [])

    def test_pinned_and_needs_confirmation_not_auto_claimed(self):
        for name, options in [("pinned", {"binding_mode": "pinned", "state": "pending"}),
                              ("conflict", {"state": "needs_confirmation"})]:
            task = self.store.upsert_continuity_task(name, current_account_id="a", **options)
            self.assertIsNone(self.store.claim_next_continuity_attempt(name, expected_revision=task["revision"],
                                                                        owner_token="x", next_account_id="b"))
        self.assertEqual(self.store.list_recoverable_continuity_tasks(), [self.saved])
