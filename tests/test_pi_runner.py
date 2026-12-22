"""Unit and integration tests for Pi Agent RPC runner, thread store, prefs, and client engine routing."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from codex_mcp import pi_runner
from codex_mcp.client import CodexAppServerClient
from codex_mcp.prefs import DEFAULT_PREFS, read_prefs, write_prefs


_MOCK_PI_RPC_SCRIPT = r'''
import json, sys, time

mode = sys.argv[1] if len(sys.argv) > 1 else "ok"
session_path = None
for i, arg in enumerate(sys.argv):
    if arg == "--session" and i + 1 < len(sys.argv):
        session_path = sys.argv[i + 1]

if session_path:
    with open(session_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"type": "session", "version": 3}) + "\n")

for raw in sys.stdin:
    cmd = json.loads(raw)
    ctype = cmd.get("type")
    if ctype == "abort":
        sys.stdout.write(json.dumps({"type": "agent_settled", "aborted": True}) + "\n")
        sys.stdout.flush()
        break
    if ctype != "prompt":
        continue
    req_id = cmd.get("id")
    if mode == "handled":
        sys.stdout.write(json.dumps({"id": req_id, "type": "response", "command": "prompt", "success": True, "data": {"disposition": "handled"}}) + "\n")
        sys.stdout.flush()
        break
    sys.stdout.write(json.dumps({"id": req_id, "type": "response", "command": "prompt", "success": True, "data": {"disposition": "started"}}) + "\n")
    sys.stdout.flush()
    if mode == "cancel_wait":
        time.sleep(5)
        break
    if mode == "exit_unsettled":
        sys.exit(1)
    if mode == "mid_text_then_error":
        sys.stdout.write(json.dumps({"type": "message_end", "message": {"role": "assistant", "content": [{"type": "text", "text": "partial"}], "stopReason": "toolUse"}}) + "\n")
        sys.stdout.write(json.dumps({"type": "message_end", "message": {"role": "assistant", "content": [], "stopReason": "error", "errorMessage": "provider crashed"}}) + "\n")
        sys.stdout.write(json.dumps({"type": "agent_settled", "aborted": False}) + "\n")
        sys.stdout.flush()
        break
    sys.stdout.write(json.dumps({"type": "tool_execution_start", "toolCallId": "tc1", "toolName": "read", "args": {"path": "README.md"}}) + "\n")
    sys.stdout.write(json.dumps({"type": "tool_execution_end", "toolCallId": "tc1", "toolName": "read", "args": {"path": "README.md"}, "isError": False, "durationMs": 12}) + "\n")
    # Two streaming updates (cumulative) + authoritative message_end should NOT double-count tokens.
    sys.stdout.write(json.dumps({"type": "message_update", "usage": {"input": 100, "output": 5, "cacheRead": 0, "totalTokens": 105}, "assistantMessageEvent": {"type": "thinking_delta", "contentIndex": 0, "delta": "Checking"}}) + "\n")
    sys.stdout.write(json.dumps({"type": "message_update", "usage": {"input": 100, "output": 10, "cacheRead": 0, "totalTokens": 110}, "assistantMessageEvent": {"type": "text_delta", "contentIndex": 0, "delta": "Hello "}}) + "\n")
    sys.stdout.write(json.dumps({"type": "message_end", "message": {"role": "assistant", "content": [{"type": "text", "text": "Hello Pi"}], "usage": {"input": 100, "output": 10, "cacheRead": 20, "totalTokens": 130}, "stopReason": "stop"}}) + "\n")
    sys.stdout.write(json.dumps({"type": "agent_end", "messages": [], "willRetry": False}) + "\n")
    sys.stdout.write(json.dumps({"type": "agent_settled", "aborted": False}) + "\n")
    sys.stdout.flush()
    break
'''


class TestPiRunner(unittest.TestCase):
    def test_thread_store_validation_and_crud(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = pi_runner.PiThreadStore(home_dir=Path(td))
            with self.assertRaises(ValueError):
                store.get("../escape")
            with self.assertRaises(ValueError):
                store.get("codex_thread_123")
            tid = "pi_0123456789abcdef0123"
            saved = store.upsert(tid, {"cwd": td, "sandbox": "read-only", "model": "gpt-6.3-astra"})
            self.assertEqual(saved["engine"], "pi")
            self.assertEqual(store.get(tid)["cwd"], td)
            self.assertTrue(store.remove(tid, delete_session=True))
            self.assertIsNone(store.get(tid))

    def test_build_pi_rpc_args_enforces_sandbox_and_lockdown_flags(self) -> None:
        runtime = {"node_exe": "node", "cli_js": "/opt/pi/cli.js", "git_bash": "/bin/bash"}
        ro = pi_runner.build_pi_rpc_args(
            runtime,
            provider="openai-codex",
            model="gpt-6.3-astra",
            thinking_level="high",
            sandbox="read-only",
            allow_tools=True,
            session_file=Path("/tmp/s.jsonl"),
            agent_dir=Path("/tmp/agent"),
        )
        for flag in ("--no-extensions", "--no-mcp", "--no-skills", "--no-prompt-templates", "--no-themes", "--no-approve", "--offline"):
            self.assertIn(flag, ro)
        self.assertIn("read,grep,find,ls", ro)
        self.assertNotIn("write", " ".join(ro))

        no_tools = pi_runner.build_pi_rpc_args(
            runtime,
            provider="openai-codex",
            model="gpt-6.3-astra",
            thinking_level="low",
            sandbox="read-only",
            allow_tools=False,
            session_file=Path("/tmp/s.jsonl"),
            agent_dir=Path("/tmp/agent"),
        )
        self.assertIn("--no-tools", no_tools)

    def test_run_pi_turn_streams_events_and_deduplicates_tokens(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            codex_home = home / ".codex"
            codex_home.mkdir()
            (codex_home / "auth.json").write_text(json.dumps({"OPENAI_API_KEY": "sk-test"}), encoding="utf-8")
            mock_script = home / "mock_pi.py"
            mock_script.write_text(_MOCK_PI_RPC_SCRIPT, encoding="utf-8")

            store = pi_runner.PiThreadStore(home_dir=home)
            snapshots: list[dict] = []
            fake_rt = {
                "installed": True, "source": "managed", "version": "1.10.0",
                "cli_js": str(mock_script), "exe_path": None,
                "node_exe": sys.executable, "node_version": "v24.0.0", "node_ok": True,
                "npm_exe": "npm", "git_bash": "/bin/bash",
            }
            with mock.patch.object(pi_runner, "find_pi_runtime", return_value=fake_rt), \
                 mock.patch.object(pi_runner, "build_pi_launch_cmd", return_value=[sys.executable, str(mock_script), "ok"]), \
                 mock.patch("codex_mcp.pi_runtime._restrict_owner_only", return_value=None):
                res = pi_runner.run_pi_turn(
                    prompt="Say hello",
                    cwd=td,
                    sandbox="read-only",
                    model="gpt-6.3-astra",
                    reasoning_effort="ultra",
                    codex_home=codex_home,
                    account_id="default",
                    thread_store=store,
                    progress_snapshot_cb=snapshots.append,
                    home_dir=home,
                )
            self.assertEqual(res["engine"], "pi")
            self.assertEqual(res["text"], "Hello Pi")
            self.assertEqual(res["reasoning_effort"], "max")
            # Authoritative message_end usage only (not summed with message_update deltas)
            self.assertEqual(res["token_usage"]["total_tokens"], 130)
            self.assertEqual(res["token_usage"]["cached_input_tokens"], 20)
            self.assertTrue(res["thread_id"].startswith("pi_"))
            self.assertTrue(len(snapshots) >= 2)
            # Persisted in thread store + session file exists
            self.assertIsNotNone(store.get(res["thread_id"]))
            self.assertTrue(store.session_file_for(res["thread_id"]).is_file())

    def test_cross_engine_thread_validation_and_prefs_thaw(self) -> None:
        with self.assertRaises(ValueError):
            CodexAppServerClient._validate_engine_thread_id("pi", "01a29865-7571-7ce3-aaea-939dfd7a67f8")
        with self.assertRaises(ValueError):
            CodexAppServerClient._validate_engine_thread_id("codex", "pi_0123456789abcdef0123")
        CodexAppServerClient._validate_engine_thread_id("pi", "pi_0123456789abcdef0123")

        with tempfile.TemporaryDirectory() as td:
            prefs_path = Path(td) / "prefs.json"
            # Write global default pi, verify session inherits it and can override back to codex.
            write_prefs(prefs_path, {"execution_engine": "pi"})
            self.assertEqual(read_prefs(prefs_path, session_key="sess-1")["execution_engine"], "pi")
            write_prefs(prefs_path, {"execution_engine": "codex"}, session_key="sess-1")
            self.assertEqual(read_prefs(prefs_path, session_key="sess-1")["execution_engine"], "codex")
            self.assertEqual(read_prefs(prefs_path, session_key="sess-2")["execution_engine"], "pi")

            # Legacy v4 snapshot without execution_engine still thaws cleanly.
            legacy_override = {k: DEFAULT_PREFS[k] for k in DEFAULT_PREFS if k in {
                "codex_enabled", "default_profile", "collaboration_intensity", "default_autonomy",
                "quota_elasticity", "mode", "manual_model", "manual_reasoning_effort",
                "auto_primary_model", "auto_review_model", "auto_effort_by_stage",
                "block_high_cost_models", "orchestration_note", "quota_exhausted_behavior",
                "handback_wrapup_owner", "codex_wrapup_reserve_percent",
            }}
            raw = json.loads(prefs_path.read_text(encoding="utf-8"))
            raw["session_overrides"]["legacy-sess"] = legacy_override
            prefs_path.write_text(json.dumps(raw), encoding="utf-8")
            write_prefs(prefs_path, {"default_autonomy": "autopilot"})
            eff = read_prefs(prefs_path, session_key="legacy-sess")
            self.assertEqual(eff["execution_engine"], "pi")
            self.assertEqual(eff["default_autonomy"], "autopilot")
            self.assertEqual(eff["session_override_keys"], ["codex_enabled"])

    def test_unsettled_exit_and_mid_text_error_fail_properly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            codex_home = home / ".codex"
            codex_home.mkdir()
            (codex_home / "auth.json").write_text(json.dumps({"OPENAI_API_KEY": "sk-test"}), encoding="utf-8")
            mock_script = home / "mock_pi.py"
            mock_script.write_text(_MOCK_PI_RPC_SCRIPT, encoding="utf-8")
            store = pi_runner.PiThreadStore(home_dir=home)
            fake_rt = {
                "installed": True, "source": "managed", "version": "1.10.0",
                "cli_js": str(mock_script), "exe_path": None,
                "node_exe": sys.executable, "node_version": "v24.0.0", "node_ok": True,
                "npm_exe": "npm", "git_bash": "/bin/bash",
            }
            for mode in ("exit_unsettled", "mid_text_then_error"):
                with mock.patch.object(pi_runner, "find_pi_runtime", return_value=fake_rt), \
                     mock.patch.object(pi_runner, "build_pi_launch_cmd", return_value=[sys.executable, str(mock_script), mode]), \
                     mock.patch("codex_mcp.pi_runtime._restrict_owner_only", return_value=None):
                    with self.assertRaises(RuntimeError):
                        pi_runner.run_pi_turn(
                            prompt="Test failure",
                            cwd=td,
                            sandbox="read-only",
                            model="gpt-6.3-astra",
                            reasoning_effort="low",
                            codex_home=codex_home,
                            account_id="default",
                            thread_store=store,
                            home_dir=home,
                        )

    def test_client_default_account_status_and_null_session_key_mcp(self) -> None:
        import run_server

        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            prefs_path = home / "prefs.json"
            with mock.patch.dict(os.environ, {"CODEX_PREFS_FILE": str(prefs_path)}):
                client = CodexAppServerClient()
            try:
                res = run_server.handle_message(
                    client,
                    {
                        "jsonrpc": "2.0",
                        "id": "pi-null-sk",
                        "method": "tools/call",
                        "params": {"name": "codex-app-pi-agent", "arguments": {"action": "status", "session_key": None}},
                    },
                )
                self.assertFalse(res.get("isError", False))
                self.assertTrue(res["structuredContent"]["ok"])

                # Also verify async start_task executes cleanly on Pi via JobManager.begin_turn(job)
                client.set_prefs({"codex_enabled": True, "execution_engine": "pi"})
                mock_script = home / "mock_pi.py"
                mock_script.write_text(_MOCK_PI_RPC_SCRIPT, encoding="utf-8")
                codex_home = home / ".codex"
                codex_home.mkdir()
                (codex_home / "auth.json").write_text(json.dumps({"OPENAI_API_KEY": "sk-test"}), encoding="utf-8")
                client.pi_thread_store = pi_runner.PiThreadStore(home_dir=home)
                fake_rt = {
                    "installed": True, "source": "managed", "version": "1.10.0",
                    "cli_js": str(mock_script), "exe_path": None,
                    "node_exe": sys.executable, "node_version": "v24.0.0", "node_ok": True,
                    "npm_exe": "npm", "git_bash": "/bin/bash",
                }
                with mock.patch.object(client, "_active_account_snapshot", return_value=("default", codex_home)), \
                     mock.patch.object(pi_runner, "find_pi_runtime", return_value=fake_rt), \
                     mock.patch.object(pi_runner, "build_pi_launch_cmd", return_value=[sys.executable, str(mock_script), "ok"]), \
                     mock.patch("codex_mcp.pi_runtime._restrict_owner_only", return_value=None):
                    started = client.start_task(prompt="Run pi job", cwd=td, sandbox="read-only")
                    self.assertEqual(started["engine"], "pi")
                    done = client.task_status(started["job_id"], wait_sec=15.0)
                    self.assertEqual(done["status"], "completed", done)
                    self.assertEqual(done["result"]["text"], "Hello Pi")
                    self.assertEqual(done["result"]["engine"], "pi")
            finally:
                client.shutdown()

    def test_pi_edit_and_write_events_compatible_with_progress_tracker(self) -> None:
        from codex_mcp.progress import TurnProgressTracker

        with tempfile.TemporaryDirectory() as td:
            tracker = TurnProgressTracker(td)
            edit_item = pi_runner._pi_tool_to_progress_item("tc-edit", "edit", {"path": "codex_mcp/foo.py"})
            write_item = pi_runner._pi_tool_to_progress_item("tc-write", "write", {"path": "codex_mcp/new.py"})
            self.assertEqual(edit_item["changes"][0]["kind"], {"type": "update"})
            self.assertEqual(write_item["changes"][0]["kind"], {"type": "add"})

            tracker.on_item_started(edit_item)
            tracker.on_item_completed(edit_item)
            tracker.on_item_started(write_item)
            tracker.on_item_completed(write_item)
            # Also verify TurnProgressTracker handles legacy string kind defensively
            tracker.on_item_completed({
                "id": "tc-legacy",
                "type": "fileChange",
                "status": "completed",
                "changes": [{"path": "codex_mcp/bar.py", "kind": "update"}],
            })
            snap = tracker.snapshot()
            actions = [s["action"] for s in snap["steps"]]
            self.assertIn("edit_file", actions)
            self.assertIn("create_file", actions)
            self.assertEqual(snap["activity_stats"]["edits"], 3)


if __name__ == "__main__":
    unittest.main()
