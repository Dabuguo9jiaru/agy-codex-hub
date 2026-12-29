"""Unit tests for CodexMCP discovery, config parsing, telemetry, git delta, and MCP App framing."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

MCP_DIR = Path(__file__).resolve().parents[1]
if str(MCP_DIR) not in sys.path:
    sys.path.insert(0, str(MCP_DIR))

import codex_client
import codex_mcp.client as codex_mcp_client
from codex_mcp import sidebar_state
from codex_mcp.prefs import REASONING_EFFORTS
import run_server


def _set_fixture_git_head(root: Path) -> None:
    def git_output(*args: str) -> str:
        result = subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True)
        return result.stdout.strip()

    tree = git_output("write-tree")
    revision = git_output("commit-tree", tree, "-m", "Initial fixture")
    git_output("update-ref", "HEAD", revision)


class TestSidebarState(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "codex-mcp-sidebar-state.json"

    def test_client_prefers_explicit_sidebar_state_over_telemetry_path(self):
        with mock.patch.dict(os.environ, {
            "CODEX_TELEMETRY_FILE": str(self.path.parent / "telemetry.jsonl"),
            "CODEX_SIDEBAR_STATE_FILE": str(self.path.parent / "custom-state.json"),
        }):
            client = codex_client.CodexAppServerClient()
            self.addCleanup(client.shutdown)
            self.assertEqual(client._sidebar_state_path, sidebar_state.resolve_sidebar_state_path())

    def test_normalize_invocation(self):
        raw = {"seq": 3, "session_key": " chat:a ", "started_at_ms": 101.5}
        self.assertEqual(sidebar_state.normalize_sidebar_invocation(raw), {
            "seq": 3, "session_key": "chat:a", "started_at_ms": 101,
        })
        for field, values in (
            ("seq", [True, 0, -1, 1.5, "1"]),
            ("session_key", ["conv-temp", "bad key", "ab", "x" * 65, None]),
            ("started_at_ms", [True, -1, 0, "1", float("inf"), float("nan")]),
        ):
            for value in values:
                with self.subTest(field=field, value=value):
                    self.assertIsNone(sidebar_state.normalize_sidebar_invocation({**raw, field: value}))

    def test_all_writers_protect_unreadable_and_unsupported_state(self):
        self.assertEqual(sidebar_state.read_sidebar_state(self.path), {})
        for raw in (b"{", b"[]", b"null", b'{"schema_version":true}', b'{"schema_version":2}',
                    b'{"schema_version":1,"unknown":NaN}', b"\xff"):
            with self.subTest(raw=raw):
                self.path.write_bytes(raw)
                self.assertIsNone(sidebar_state.read_sidebar_state(self.path))
                self.assertFalse(sidebar_state.record_last_bound_session(self.path, "chat:a"))
                self.assertIsNone(sidebar_state.record_sidebar_activation(self.path, "chat:a", False))
                self.assertIsNone(sidebar_state.record_sidebar_sync(self.path, "chat:a"))
                self.assertIsNone(sidebar_state.record_sidebar_invocation(self.path, "chat:a"))
                self.assertEqual(self.path.read_bytes(), raw)

    def test_concurrent_process_and_thread_updates_do_not_lose_events(self):
        program = """
from pathlib import Path
import sys
from codex_mcp.sidebar_state import record_sidebar_invocation
for i in range(10):
    print(record_sidebar_invocation(Path(sys.argv[1]), "chat:turn", timeout_sec=5)["seq"])
"""
        def write_invocations():
            child = subprocess.run(
                [sys.executable, "-c", program, str(self.path)], cwd=MCP_DIR,
                capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(child.returncode, 0, child.stderr)
            return list(map(int, child.stdout.splitlines()))

        with ThreadPoolExecutor(max_workers=5) as pool:
            processes = [pool.submit(write_invocations) for _ in range(3)]
            syncs = list(pool.map(lambda i: sidebar_state.record_sidebar_sync(self.path, f"chat:{i}"), range(10)))
        self.assertEqual(sorted(seq for proc in processes for seq in proc.result()), list(range(1, 31)))
        self.assertEqual(sorted(event["seq"] for event in syncs), list(range(1, 11)))
        self.assertEqual(sidebar_state.get_last_sidebar_invocation(self.path)["seq"], 30)
        self.assertEqual(sidebar_state.get_last_sidebar_sync(self.path)["seq"], 10)

    def test_thread_lock_timeout_is_bounded_and_recoverable(self):
        def contend():
            with self.assertRaises(TimeoutError):
                with sidebar_state.locked_state_file(self.path, timeout_sec=0.05):
                    self.fail("lock acquired while held by another thread")
            return sidebar_state.record_sidebar_invocation(self.path, "chat:a", timeout_sec=0.05)

        with ThreadPoolExecutor(max_workers=1) as pool:
            with sidebar_state.locked_state_file(self.path):
                self.assertIsNone(pool.submit(contend).result(timeout=2))
                self.assertFalse(self.path.exists())
        self.assertEqual(sidebar_state.record_sidebar_invocation(self.path, "chat:a")["seq"], 1)


class TestCodexDiscoveryAndConfig(unittest.TestCase):
    def test_find_codex_exe_prefers_explicit_and_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            explicit = Path(tmp) / "explicit.exe"
            env_exe = Path(tmp) / "env.exe"
            explicit.write_text("", encoding="utf-8")
            env_exe.write_text("", encoding="utf-8")

            self.assertEqual(
                codex_client.find_codex_exe(str(explicit), appx_location_fn=lambda: None),
                os.path.normpath(str(explicit)),
            )
            with mock.patch.dict(os.environ, {"CODEX_BIN": str(env_exe)}):
                self.assertEqual(
                    codex_client.find_codex_exe(None, appx_location_fn=lambda: None),
                    os.path.normpath(str(env_exe)),
                )

    def test_find_codex_exe_prefers_config_windowsapps_over_glob(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = r"C:\Program Files\WindowsApps\OpenAI.Codex_26.1120.6357.0_x64__abc"
            expected_exe = os.path.normpath(os.path.join(fake_root, "app", "resources", "codex.exe"))

            cfg_file = Path(tmp) / "config.toml"
            cfg_file.write_text(
                f'notify = ["{fake_root.replace(chr(92), chr(92) * 2)}\\\\app\\\\tool.exe"]',
                encoding="utf-8",
            )

            with (
                mock.patch.dict(os.environ, {"CODEX_BIN": ""}),
                mock.patch("codex_mcp.discovery.sys.platform", "win32"),
                mock.patch("codex_mcp.discovery.shutil.which", return_value=None),
                mock.patch("codex_mcp.discovery.os.path.isfile", side_effect=lambda p: os.path.normpath(p) == expected_exe),
            ):
                resolved = codex_client.find_codex_exe(
                    None,
                    config_path=cfg_file,
                    appx_location_fn=lambda: None,
                )
            self.assertEqual(os.path.normpath(resolved), expected_exe)

    def test_find_codex_exe_uses_platform_fallbacks(self) -> None:
        cases = (
            ("darwin", "/Applications/Codex.app/Contents/Resources/codex"),
            ("darwin", "/opt/homebrew/bin/codex"),
            ("linux", str(Path.home() / ".local" / "bin" / "codex")),
            ("linux", "/usr/local/bin/codex"),
        )
        for platform, expected in cases:
            with (
                self.subTest(platform=platform, expected=expected),
                mock.patch("codex_mcp.discovery.sys.platform", platform),
                mock.patch.dict(os.environ, {"CODEX_BIN": ""}),
                mock.patch("codex_mcp.discovery.shutil.which", return_value=None),
                mock.patch("codex_mcp.discovery.os.path.isfile", side_effect=lambda path: path == expected),
            ):
                appx_location_fn = mock.Mock()
                actual = codex_client.find_codex_exe(appx_location_fn=appx_location_fn)
                self.assertEqual(actual, os.path.normpath(expected))
                appx_location_fn.assert_not_called()

    def test_discovery_prefers_explicit_then_environment_home(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        other = base / "profile"
        other.mkdir()
        for path in (base, other):
            (path / "config.toml").write_text(f'model = "{path.name}"\n', encoding="utf-8")
        with (
            mock.patch.dict(os.environ, {"CODEX_HOME": str(base), "CODEX_BIN": ""}),
            mock.patch("codex_mcp.discovery.sys.platform", "win32"),
            mock.patch("codex_mcp.discovery.glob.glob", return_value=[]),
            mock.patch("codex_mcp.discovery.shutil.which", return_value=None),
        ):
            self.assertEqual(codex_client.read_codex_defaults()["default_model"], base.name)
            self.assertEqual(codex_client.read_codex_defaults(other)["default_model"], other.name)
            for path, config in ((base, None), (other, other / "config.toml")):
                exe = path / ".sandbox-bin" / "codex.exe"
                exe.parent.mkdir()
                exe.touch()
                self.assertEqual(codex_client.find_codex_exe(config_path=config, appx_location_fn=lambda: None), str(exe))

    def test_read_codex_defaults_parses_toml_and_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "config.toml").write_text(
                'model = "gpt-6.2-sol"\nmodel_reasoning_effort = "medium"\nservice_tier = "default"\n',
                encoding="utf-8",
            )
            (base / "models_cache.json").write_text(
                json.dumps(
                    {
                        "models": [
                            {
                                "slug": "gpt-6.2-sol",
                                "display_name": "GPT-6.2-Sol",
                                "default_reasoning_level": "low",
                                "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}],
                                "visibility": "list",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            defaults = codex_client.read_codex_defaults(base)
            self.assertEqual(defaults["default_model"], "gpt-6.2-sol")
            self.assertEqual(defaults["default_reasoning_effort"], "medium")
            self.assertIn("gpt-6.2-sol", defaults["cached_models"])
            self.assertEqual(
                defaults["cached_models"]["gpt-6.2-sol"]["supported_reasoning_levels"],
                ["low", "high"],
            )

    def test_git_delta_reports_non_git_gracefully(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(codex_client.get_git_status_map(tmp))
            delta = codex_client.compute_git_delta(tmp, None)
            self.assertEqual(delta, {"is_git_repo": False, "changed_files": [], "diff_stat": ""})

    def test_git_delta_detects_edits_to_already_dirty_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def git(*args: str) -> None:
                subprocess.run(["git", "-C", tmp, *args], check=True, capture_output=True)

            git("init")
            git("config", "core.autocrlf", "false")
            git("config", "commit.gpgsign", "false")
            git("config", "user.email", "test@example.com")
            git("config", "user.name", "CodexMCP Test")
            subdir = root / "workspace"
            subdir.mkdir()
            touched = subdir / "dirty file.txt"
            untouched = root / "previously-dirty.txt"
            for path in (touched, untouched):
                path.write_bytes(b"clean\n")
            git("add", ".")
            _set_fixture_git_head(root)

            touched.write_bytes(b"dirty\n")
            untouched.write_bytes(b"user edits\n")
            untracked = root / "untracked.txt"
            untracked.write_bytes(b"first\n")
            before = codex_client.get_git_status_map(str(subdir))
            self.assertEqual(codex_client.compute_git_delta(str(subdir), before)["diff_stat"], "")

            old_stat = touched.stat()
            touched.write_bytes(b"codex\n")
            os.utime(touched, ns=(old_stat.st_atime_ns, old_stat.st_mtime_ns))
            untracked.write_bytes(b"second\n")
            (root / "new.txt").write_bytes(b"new\n")
            delta = codex_client.compute_git_delta(str(subdir), before)
            self.assertEqual(delta["changed_files"], [
                {"path": "new.txt", "status": "??"},
                {"path": "untracked.txt", "status": "??"},
                {"path": "workspace/dirty file.txt", "status": "M"},
            ])
            self.assertIn("workspace/dirty file.txt", delta["diff_stat"])
            self.assertNotIn("previously-dirty.txt", delta["diff_stat"])


class TestTelemetryStore(unittest.TestCase):
    def test_active_calls_sort_by_latest_activity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = codex_client.TelemetryStore(path=Path(tmp) / "telemetry.jsonl")
            call_fields = {
                "tool": "codex_ask",
                "model": "gpt-6.1-sol",
                "reasoning_effort": "low",
                "sandbox": "read-only",
                "cwd": tmp,
            }

            def assert_order(*call_ids: str) -> None:
                active_calls = store.get_snapshot()["active_calls"]
                self.assertEqual([call["call_id"] for call in active_calls], list(call_ids))
                for call in active_calls:
                    self.assertNotIn("last_activity_mono", call)
                    self.assertNotIn("started_mono", call)

            with mock.patch("codex_mcp.telemetry.time.monotonic", return_value=10.0) as clock:
                call_a = store.start_call(**call_fields, prompt="Call A")
                clock.return_value = 11.0
                call_b = store.start_call(**call_fields, prompt="Call B")
                assert_order(call_b, call_a)

                clock.return_value = 12.0
                store.record_step(call_a, "thinking", "Thinking")
                assert_order(call_a, call_b)

                clock.return_value = 13.0
                store.update_call(call_b, progress_note="Working")
                assert_order(call_b, call_a)

                clock.return_value = 14.0
                store.record_step(call_a, "thinking", "Reviewing")
                assert_order(call_a, call_b)

                clock.return_value = 15.0
                store.record_step(call_a, "thinking", "Tie step A")
                store.record_step(call_b, "thinking", "Tie step B")
                assert_order(call_b, call_a)

    def test_daily_trend_and_p95_use_all_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "telemetry.jsonl"
            store = codex_client.TelemetryStore(path=path)
            today = datetime.now().astimezone().date()
            days = [(today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
            self.assertEqual(store.get_snapshot()["stats"]["p95_duration_ms"], 0)
            records = [
                {"date": days[-1], "duration_ms": i, "status": "completed", "token_usage": {"total_tokens": 2}}
                for i in range(1, 19)
            ]
            records.extend([
                {"date": days[-1], "duration_ms": 19, "status": "failed"},
                {"date": (today - timedelta(days=7)).isoformat(), "duration_ms": 200, "status": "completed"},
            ])
            path.write_text("\n".join(map(json.dumps, records)), encoding="utf-8")

            snapshot = store.get_snapshot(limit=1)
            stats = snapshot["stats"]
            self.assertEqual(len(snapshot["history"]), 1)
            self.assertEqual(stats["p95_duration_ms"], 19)
            self.assertEqual([day["date"] for day in stats["daily_7d"]], days)
            self.assertEqual(stats["daily_7d"][0], {
                "date": days[0], "label": days[0][5:], "calls": 0, "tokens": 0, "failed": 0,
            })
            self.assertEqual(stats["daily_7d"][-1], {
                "date": days[-1], "label": days[-1][5:], "calls": 19, "tokens": 36, "failed": 1,
            })

    def test_append_counts_existing_rows_once_and_trims_at_threshold(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "history.jsonl"
        path.write_text('{"n": 0}\n', encoding="utf-8")
        store = codex_client.TelemetryStore(path)
        store.TRIM_THRESHOLD = 3
        store.MAX_RECORDS = 2
        original_open = Path.open
        with mock.patch.object(Path, "open", autospec=True, side_effect=original_open) as opened:
            for n in (1, 2):
                store._append_record_locked({"n": n})
            self.assertEqual([c.args[1:] for c in opened.call_args_list], [("rb",), ("a",), ("a",)])
        store._append_record_locked({"n": 3})
        self.assertEqual([json.loads(line)["n"] for line in path.read_text().splitlines()], [2, 3])
        store.clear()
        self.assertEqual(store._line_count, 0)

    def test_record_active_complete_aggregate_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = codex_client.TelemetryStore(path=Path(tmp) / "telemetry.jsonl")
            cid = store.start_call(
                tool="codex_ask",
                model="gpt-6.1-sol",
                reasoning_effort="low",
                sandbox="read-only",
                cwd=tmp,
                prompt="Explain X",
            )
            snap_live = store.get_snapshot(limit=10)
            self.assertEqual(len(snap_live["active_calls"]), 1)
            self.assertEqual(snap_live["active_calls"][0]["model"], "gpt-6.1-sol")

            store.finish_call(
                cid,
                status="completed",
                model="gpt-6.1-sol",
                reasoning_effort="low",
                sandbox="readOnly",
                cwd=tmp,
                thread_id="th-1",
                duration_ms=1200,
                token_usage={
                    "input_tokens": 1000,
                    "cached_input_tokens": 400,
                    "output_tokens": 150,
                    "reasoning_output_tokens": 20,
                    "total_tokens": 1150,
                },
                summary_preview="Done",
            )

            snap = store.get_snapshot(limit=10)
            self.assertEqual(len(snap["active_calls"]), 0)
            self.assertEqual(snap["stats"]["total_calls"], 1)
            self.assertEqual(snap["stats"]["success_count"], 1)
            self.assertEqual(snap["stats"]["total_tokens"], 1150)
            self.assertEqual(snap["stats"]["cache_hit_rate"], 40.0)
            self.assertEqual(snap["stats"]["by_model"][0]["model"], "gpt-6.1-sol")
            self.assertEqual(snap["history"][0]["thread_id"], "th-1")

            store.clear()
            snap_cleared = store.get_snapshot(limit=10)
            self.assertEqual(snap_cleared["stats"]["total_calls"], 0)
            self.assertEqual(snap_cleared["history"], [])


class TestAppServerClient(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        codex_home = Path(self.tmp) / "codex-home"
        codex_home.mkdir()
        (codex_home / "auth.json").write_text('{"tokens":{"access_token":"dummy"}}', encoding="utf-8")
        self.enterContext(mock.patch.dict(os.environ, {
            "CODEX_HOME": str(codex_home),
            "CODEX_TELEMETRY_FILE": str(Path(self.tmp) / "telemetry.jsonl"),
            "CODEX_QUOTA_DECISIONS_DB": str(Path(self.tmp) / "decisions.db"),
        }))
        self.client = codex_client.CodexAppServerClient(sys.executable)
        self.client.set_prefs({"codex_enabled": True})
        self.addCleanup(self.client.shutdown)

    def test_blind_plan_tool_enforces_fresh_read_only_turn_and_validates_before_execution(self):
        def ask(**arguments):
            return run_server.handle_message(self.client, {
                "method": "tools/call", "params": {"name": "codex-ask", "arguments": arguments},
            })

        with mock.patch.object(self.client, "_execute_turn", return_value={"text": "Independent plan"}) as execute:
            for arguments, error in (
                ({"blind_plan": True, "thread_id": "saved"}, "BLIND_PLAN_VIOLATION:"),
                ({"blind_plan": True, "prompt": "free form"}, "BLIND_PLAN_VIOLATION:"),
                ({"blind_plan": True, "prompt": None}, "BLIND_PLAN_VIOLATION:"),
                ({"blind_plan": True, "user_request": "I propose a cache."}, "BLIND_PLAN_ANCHORING_REJECTED:"),
                ({"blind_plan": True, "user_request": "Design a cache.", "context_paths": ["README.md\n"]}, "BLIND_PLAN_VIOLATION:"),
                ({"blind_plan": "true", "prompt": "plain"}, "Parameter 'blind_plan' must be a boolean."),
                ({"blind_plan": False}, "Parameter 'prompt' must be a non-empty string."),
            ):
                with self.subTest(arguments=arguments):
                    result = ask(**arguments)
                    self.assertTrue(result["isError"])
                    self.assertTrue(result["content"][0]["text"].startswith(error))
            execute.assert_not_called()
            result = ask(blind_plan=True, user_request="Design a cache.", context_paths=["README.md"], cwd=self.tmp)
            self.assertEqual(result["structuredContent"]["blind_plan"], {
                "enforced": True, "source": "verbatim_input", "fresh_thread": True,
                "context_paths_count": 1, "has_context_pack": False,
            })
            turn = execute.call_args.kwargs
            self.assertIsNone(turn["thread_id"])
            self.assertEqual(turn["sandbox"], "read-only")
            self.assertIn("at least one rejected alternative", turn["prompt"])
            self.assertIn("top edge-case risks", turn["prompt"])
            execute.return_value = {"text": "Plain response"}
            result = ask(prompt="Plain request", cwd=self.tmp)
            self.assertNotIn("blind_plan", result["structuredContent"])
            self.assertEqual(execute.call_args.kwargs["prompt"], "Plain request")

    def test_quota_error_response_preserves_legacy_prefix_and_structured_disposition(self):
        self.client.agy_quota_provider = lambda: {"status": "healthy"}
        self.client._quota_guard_path = Path(self.tmp) / "quota-guard.json"
        self.client.set_prefs({"quota_exhausted_behavior": "ask_user"}, session_key="chat:choice")
        self.client.set_prefs({"quota_exhausted_behavior": "wait_for_reset"}, session_key="chat:wait")
        reset = int(time.time()) + 600
        low_quota = {
            "available": True, "primary": {"remaining_percent": 5, "used_percent": 95, "resets_at": reset},
        }
        with mock.patch.object(self.client, "get_cached_rate_limits", return_value=low_quota):
            for session, policy, action in (
                ("chat:choice", "ask_user", "ask_user_choice"),
                ("chat:wait", "wait_for_reset", "wait_for_reset"),
                ("chat:default", "auto_handback", "handback_local"),
            ):
                result = run_server.handle_message(self.client, {
                    "method": "tools/call", "params": {"name": "codex-ask", "arguments": {
                        "prompt": "Check", "session_key": session,
                    }},
                })
                self.assertTrue(result["isError"])
                error = result["content"][0]["text"]
                self.assertTrue(error.startswith("CODEX_QUOTA_PAUSED:"))
                original, quota_section = error.split("\n\n", 1)
                header, payload, *directive = quota_section.splitlines()
                self.assertEqual(result["structuredContent"]["error"], original)
                dispo = result["structuredContent"]["quota_disposition"]
                self.assertIn(f"[Quota Disposition | Source: codex | Action: {action}", header)
                self.assertEqual(json.loads(payload), dispo)
                if action == "ask_user_choice":
                    self.assertEqual(len(directive), 1)
                    self.assertIn("Call ask_question", directive[0])
                    self.assertIn('"handback_local","wait_for_reset","manual_resume","cancel_task"', directive[0])
                elif action == "wait_for_reset":
                    self.assertEqual(len(directive), 1)
                    self.assertIn("Auto-wait policy active", directive[0])
                    self.assertIn(f"schedule(DurationSeconds={dispo['resume_wait_sec']}", directive[0])
                    dec = self.client._decision_store().get(dispo["decision_id"])
                    self.assertEqual(dec["state"], "waiting_reset")
                    self.assertEqual(dec["resolved_by"], "policy")
                else:
                    self.assertEqual(directive, [])
                self.assertEqual((dispo["policy"], dispo["action_required"], dispo["stage"]), (policy, action, "plan"))
                self.assertEqual(dispo["resets_at"], reset)
                self.assertEqual(dispo["resume_wait_sec"], dispo["seconds_until_reset"] + 60)
                with mock.patch.object(self.client, "ensure_started"), mock.patch.object(self.client, "_request", return_value={}):
                    model_reply = run_server.handle_message(self.client, {
                        "method": "tools/call", "params": {"name": "codex-list-models", "arguments": {"session_key": session}},
                    })["structuredContent"]
                guard = model_reply["quota_guard"]
                self.assertEqual(guard["exhausted_behavior"], policy)
                self.assertEqual(guard["disposition"]["policy"], policy)
                self.assertEqual(model_reply["quota_disposition"], guard["disposition"])

    def test_model_list_and_thread_start_rpc_quota_errors_have_structured_dispositions(self):
        session = "chat:choice"
        self.client._quota_guard_path = Path(self.tmp) / "quota-guard.json"
        self.client.set_prefs({"quota_exhausted_behavior": "ask_user"}, session_key=session)
        for tool, rpc_method, stage, args in (
            ("codex-list-models", "model/list", "other", {}),
            ("codex-ask", "thread/start", "plan", {"prompt": "Check", "cwd": self.tmp}),
        ):
            with self.subTest(tool=tool):
                self.client._quota_guard_state = None
                with (
                    mock.patch.object(self.client, "get_cached_rate_limits", return_value=None),
                    mock.patch.object(self.client, "ensure_started"),
                    mock.patch.object(self.client, "_fetch_rate_limits_live", return_value={"available": False}),
                    mock.patch.object(self.client, "_request", side_effect=RuntimeError("Quota is exhausted")) as request,
                ):
                    result = run_server.handle_message(self.client, {
                        "method": "tools/call", "params": {"name": tool, "arguments": {"session_key": session, **args}},
                    })
                request.assert_called_once()
                self.assertEqual(request.call_args.args[0], rpc_method)
                self.assertTrue(result["isError"])
                self.assertTrue(result["content"][0]["text"].startswith("CODEX_QUOTA_EXCEEDED:"))
                self.assertEqual(result["structuredContent"]["error"], result["content"][0]["text"].split("\n\n", 1)[0])
                disposition = result["structuredContent"]["quota_disposition"]
                self.assertEqual(disposition["policy"], "ask_user")
                self.assertEqual(disposition["stage"], stage)
                self.assertEqual(disposition["reason"], "usage_limit_exceeded")
                self.assertIsNone(disposition["resets_at"])
                self.assertIsNone(disposition["resume_wait_sec"])
                self.assertEqual(disposition["available_choices"], ["handback_local", "manual_resume", "cancel_task"])

    def test_both_quota_pools_exhausted_prevents_preflight_and_queued_handback(self):
        self.client._quota_guard_path = Path(self.tmp) / "quota-guard.json"
        self.client.agy_quota_provider = lambda: {"status": "exhausted_no_standby", "secondaryPoolUsable": True}
        queued = self.client.job_manager.create_job("codex_ask", session_key="chat:both")
        quota = {
            "available": True,
            "primary": {"remaining_percent": 0, "used_percent": 100, "resets_at": int(time.time()) + 60},
        }
        with mock.patch.object(self.client, "get_cached_rate_limits", return_value=quota):
            blocked = run_server.handle_message(self.client, {
                "method": "tools/call", "params": {"name": "codex-ask", "arguments": {
                    "prompt": "Check", "session_key": "chat:both",
                }},
            })
        self.assertTrue(blocked["isError"])
        disposition = blocked["structuredContent"]["quota_disposition"]
        self.assertEqual(disposition["policy"], "auto_handback")
        self.assertEqual(disposition["action_required"], "ask_user_choice")
        self.assertEqual(disposition["owner"], "awaiting_user_choice")
        self.assertEqual(disposition["available_choices"], ["wait_for_reset", "manual_resume", "cancel_task"])
        self.assertEqual(disposition["recommended_choice"], "wait_for_reset")
        report = run_server.handle_message(self.client, {
            "method": "tools/call", "params": {"name": "codex-task-status", "arguments": {"job_id": queued.job_id}},
        })
        self.assertFalse(report["structuredContent"]["handback_to_antigravity"])
        header, payload, directive = report["content"][0]["text"].splitlines()
        self.assertIn("QuotaAction: ask_user_choice | Policy: auto_handback", header)
        self.assertEqual(json.loads(payload)["quota_disposition"]["available_choices"], disposition["available_choices"])
        self.assertIn("Call ask_question", directive)

        def fail_before_claim():
            raise codex_mcp_client.QuotaBlockedError(blocked["structuredContent"]["error"], disposition)

        worker_job = self.client.job_manager.create_job("codex_ask", for_worker=True)
        self.client._start_job_worker(worker_job, fail_before_claim)
        worker_status = self.client.task_status(worker_job.job_id, wait_sec=2)
        self.assertEqual(worker_status["status"], "failed")
        self.assertFalse(worker_status["handback_to_antigravity"])
        self.assertEqual(worker_status["quota_disposition"]["action_required"], "ask_user_choice")

    def test_agy_quota_disposition_in_model_status_and_execution_tool_text(self):
        self.client.agy_quota_provider = lambda: {
            "status": "low_no_standby", "thresholdPct": 10, "limitingPool": "gemini", "limitingWindow": "5h",
            "geminiFiveHourPct": 10, "geminiWeeklyPct": 40, "secondaryFiveHourPct": 50, "secondaryWeeklyPct": 70,
            "secondaryPoolUsable": True, "resetsAtMs": 1_900_000_000_000, "resetsAtIso": "2030-03-17T17:46:40.000Z",
            "secondsUntilReset": 50, "resumeWaitSec": 80,
        }
        for behavior in ("auto_handback", "ask_user"):
            self.client.set_prefs({"quota_exhausted_behavior": behavior}, session_key="chat:agy")
            with (
                mock.patch.object(self.client, "evaluate_quota_guard", return_value={"paused": False}),
                mock.patch.object(self.client, "ensure_started"),
                mock.patch.object(self.client, "_request", return_value={}),
            ):
                for tool, summary in (
                    ("codex-list-models", "AGY Quota: low_no_standby (action=switch_secondary_pool)"),
                    ("agy-codex-open-status", "AGYQuota: low_no_standby(action=switch_secondary_pool, resets_at=2030-03-17T17:46:40.000Z)"),
                ):
                    with self.subTest(behavior=behavior, tool=tool):
                        reply = run_server.handle_message(self.client, {
                            "method": "tools/call", "params": {"name": tool, "arguments": {"session_key": "chat:agy"}},
                        })
                        header, *body = reply["content"][0]["text"].splitlines()
                        self.assertIn(summary, header)
                        disposition = reply["structuredContent"]["agy_quota_disposition"]
                        self.assertEqual(disposition["source"], "agy")
                        self.assertEqual(disposition["policy"], "default")
                        self.assertEqual(disposition["action_required"], "switch_secondary_pool")
                        self.assertEqual(disposition["resets_at"], 1_900_000_000)
                        self.assertEqual(disposition["secondary_5h_remaining_percent"], 50)
                        self.assertEqual(disposition["available_choices"], [
                            "switch_secondary_pool", "wait_for_reset", "manual_resume", "cancel_task",
                        ])
                with mock.patch.object(run_server, "_call_tool", return_value={"model": "test"}):
                    for tool in ("codex-ask", "codex-run-task", "codex-start-task", "codex-review", "codex-generate-image"):
                        with self.subTest(behavior=behavior, tool=tool):
                            reply = run_server.handle_message(self.client, {
                                "method": "tools/call", "params": {"name": tool, "arguments": {}},
                            })
                            self.assertIn("AGY Quota Alert: low_no_standby (action=switch_secondary_pool)",
                                          reply["content"][0]["text"].splitlines()[0])
                            self.assertEqual(reply["structuredContent"]["agy_quota_disposition"]["source"], "agy")

    def test_solo_handback_only_when_rotation_is_unavailable_and_agy_can_work(self):
        for rotation in ("none", "waiting_drain", "ready_to_rotate", "waiting_cooldown", "rotated"):
            for exhausted in (True, False):
                disposition = codex_mcp_client._build_quota_disposition(
                    {}, {}, stage="execute", reason="5h_quota_low", rotation_state=rotation,
                    withdrawn_jobs=[], agy_unavailable=exhausted,
                )
                self.assertEqual(disposition["agy_availability"], "exhausted" if exhausted else "usable")
                self.assertIs(disposition["solo_antigravity_mode"], rotation == "none" and not exhausted)
                if exhausted:
                    self.assertNotIn("handback_local", disposition["available_choices"])

    def test_explicit_agy_availability_overrides_legacy_flag_and_controls_solo_mode(self):
        for status in ("healthy", "standby_available", "low_no_standby", "exhausted_no_standby", "unknown"):
            self.client.agy_quota_provider = lambda: {"status": status}
            expected = {"exhausted_no_standby": "exhausted", "unknown": "unknown"}.get(status, "usable")
            self.assertEqual(self.client._agy_availability(), expected)
            for policy in ("auto_handback", "ask_user"):
                disposition = codex_mcp_client._build_quota_disposition(
                    {"quota_exhausted_behavior": policy}, {}, stage="plan", reason="5h_quota_low",
                    rotation_state="none", withdrawn_jobs=[], agy_unavailable=expected != "exhausted",
                    agy_availability=expected,
                )
                self.assertIs(disposition["solo_antigravity_mode"], expected == "usable")
                auto = policy == "auto_handback" and expected == "usable"
                self.assertEqual(disposition["action_required"], "handback_local" if auto else "ask_user_choice")
                if expected == "unknown":
                    self.assertEqual(disposition["available_choices"], ["handback_local", "manual_resume", "cancel_task"])
                elif expected == "exhausted":
                    self.assertEqual(disposition["available_choices"], ["manual_resume", "cancel_task"])

    def test_agy_quota_disposition_secondary_and_cancel_choices(self):
        for secondary_usable, action, choices in (
            (True, "switch_secondary_pool", ["switch_secondary_pool", "manual_resume", "cancel_task"]),
            (False, "ask_user_choice", ["manual_resume", "cancel_task"]),
        ):
            with self.subTest(secondary_usable=secondary_usable):
                self.client.agy_quota_provider = lambda: {
                    "status": "exhausted_no_standby", "secondaryPoolUsable": secondary_usable,
                }
                disposition = self.client.agy_quota_disposition(
                    prefs=self.client.get_prefs(), guard={"paused": True},
                )
                self.assertEqual(disposition["reason"], "agy_quota_exhausted")
                self.assertEqual(disposition["action_required"], action)
                self.assertEqual(disposition["available_choices"], choices)
                self.assertEqual(disposition["recommended_choice"], choices[0])

    def test_execution_error_retains_agy_disposition_and_list_models_keeps_both_directives(self):
        self.client._quota_guard_path = Path(self.tmp) / "quota-guard.json"
        self.client.set_prefs({"quota_exhausted_behavior": "ask_user"}, session_key="chat:dual")
        self.client.agy_quota_provider = lambda: {
            "status": "exhausted_no_standby", "secondaryPoolUsable": True,
            "resetsAtMs": int((time.time() + 1800) * 1000),
            "resetsAtIso": "2026-12-13T04:00:00.000Z",
            "secondsUntilReset": 1800, "resumeWaitSec": 1830,
        }
        quota = {
            "available": True,
            "primary": {"remaining_percent": 0, "used_percent": 100, "resets_at": int(time.time()) + 60},
        }
        with mock.patch.object(self.client, "get_cached_rate_limits", return_value=quota):
            blocked = run_server.handle_message(self.client, {
                "method": "tools/call", "params": {"name": "codex-ask", "arguments": {
                    "prompt": "Check", "session_key": "chat:dual",
                }},
            })
        self.assertTrue(blocked["isError"])
        self.assertEqual(blocked["structuredContent"]["quota_disposition"]["source"], "codex")
        self.assertEqual(blocked["structuredContent"]["agy_quota_disposition"]["source"], "agy")
        text = blocked["content"][0]["text"]
        self.assertIn("[Quota Disposition | Source: codex", text)
        self.assertIn("[Quota Disposition | Source: agy", text)
        self.assertIn("switch_secondary_pool", text)

        formatted = run_server._format_tool_output("codex_list_models", {
            "configured_default_model": "gpt-6.2-sol",
            "configured_default_reasoning_effort": "medium",
            "codex_exe": "codex.exe",
            "quota_disposition": {"source": "codex", "action_required": "wait_rotation", "available_choices": ["wait_rotation"]},
            "agy_quota_disposition": {
                "source": "agy", "status": "low_no_standby", "action_required": "ask_user_choice",
                "available_choices": ["switch_secondary_pool", "cancel_task"],
            },
        })
        self.assertIn("Call ask_question (source=AGY) with the listed available_choices", formatted)
        self.assertIn('"switch_secondary_pool","cancel_task"', formatted)

        job = self.client.job_manager.create_job("codex_start_task", session_key="chat:dual")
        self.client.job_manager.fail(
            job,
            "CODEX_QUOTA_EXCEEDED: limit hit",
            quota_disposition={
                "source": "codex", "policy": "ask_user", "action_required": "wait_rotation",
                "available_choices": ["wait_rotation"],
            },
        )
        status_reply = run_server.handle_message(self.client, {
            "method": "tools/call", "params": {"name": "codex-task-status", "arguments": {"job_id": job.job_id}},
        })
        self.assertEqual(status_reply["structuredContent"]["agy_quota_disposition"]["source"], "agy")
        self.assertEqual(status_reply["structuredContent"]["agy_quota_disposition"]["action_required"], "switch_secondary_pool")
        self.assertIn("AGY Quota Alert: exhausted_no_standby", status_reply["content"][0]["text"].splitlines()[0])
        self.assertIn("switch_secondary_pool", status_reply["content"][0]["text"])

        # When secondary AGY pool is unusable, AGY still requests ask_user_choice regardless of Codex exhausted behavior.
        self.client.agy_quota_provider = lambda: {
            "status": "exhausted_no_standby", "secondaryPoolUsable": False,
            "resetsAtMs": int((time.time() + 1800) * 1000),
            "resetsAtIso": "2026-12-13T04:00:00.000Z",
            "secondsUntilReset": 1800, "resumeWaitSec": 1830,
        }
        status_reply_no_secondary = run_server.handle_message(self.client, {
            "method": "tools/call", "params": {"name": "codex-task-status", "arguments": {"job_id": job.job_id}},
        })
        self.assertEqual(status_reply_no_secondary["structuredContent"]["agy_quota_disposition"]["action_required"], "ask_user_choice")
        self.assertIn("Call ask_question (source=AGY) with the listed available_choices", status_reply_no_secondary["content"][0]["text"])

    def test_policy_only_returns_session_policy_without_starting_or_querying_codex(self) -> None:
        key = "chat:policy"
        prefs = self.client.set_prefs({"codex_enabled": True, "collaboration_intensity": "strict"}, session_key=key)
        with (
            mock.patch.object(self.client, "ensure_started") as start,
            mock.patch.object(self.client, "_request") as rpc,
            mock.patch.object(self.client, "_fetch_rate_limits_live") as refresh,
            mock.patch.object(self.client, "evaluate_quota_guard") as guard,
            mock.patch("codex_mcp.client.read_codex_defaults", return_value={
                "default_model": "local-sol", "default_reasoning_effort": "high",
            }),
        ):
            reply = run_server.handle_message(self.client, {
                "method": "tools/call",
                "params": {"name": "codex-list-models", "arguments": {"session_key": key, "policy_only": True}},
            }, agy_bridge=mock.Mock())
        self.assertIsNone(self.client.agy_quota_provider)
        guard.assert_not_called()
        start.assert_not_called()
        rpc.assert_not_called()
        refresh.assert_not_called()
        result = reply["structuredContent"]
        self.assertIs(result["policy_only"], True)
        self.assertIs(result["codex_enabled"], True)
        self.assertEqual(result["user_prefs"], prefs)
        self.assertEqual(result["routing_policy"], run_server.get_routing_policy())
        self.assertIn("quota_guard", result)
        self.assertIsNone(result["codex_exe"])
        self.assertIsNone(result["user_agent"])
        self.assertEqual(result["account"], {"type": None, "plan_type": None})
        self.assertEqual(result["models"], [])
        header, payload, *_ = reply["content"][0]["text"].splitlines()
        self.assertIn("Codex Default Model: local-sol | Default Reasoning: high", header)
        self.assertEqual(json.loads(payload), result)

    def test_policy_only_low_quota_never_refreshes_persists_or_withdraws_jobs(self) -> None:
        client = self.client
        client.agy_quota_provider = mock.Mock(return_value={"status": "exhausted_no_standby"})
        queued = client.job_manager.create_job("codex_ask", session_key="chat:other")
        reset = int(time.time()) + 600
        client._quota_cache = (time.monotonic(), {
            "available": True, "account_id": "default",
            "primary": {"remaining_percent": 2, "used_percent": 98, "resets_at": reset},
        })
        client._pending_rotation_after_drain = client._connection_generation
        calls = [
            self.enterContext(mock.patch.object(client, name))
            for name in (
                "ensure_started", "_request", "_fetch_rate_limits_live", "_agy_availability",
                "agy_quota_disposition", "_set_quota_guard_state_locked", "_save_quota_guard_disk_state",
                "_persist_codex_decision", "_persist_agy_decision", "withdraw_queued_jobs",
                "record_last_bound_session",
            )
        ]
        for name in ("record_account_quota", "_save_locked"):
            calls.append(self.enterContext(mock.patch.object(client.account_pool, name)))
        for tool in ("codex-list-models", "codex-app-models"):
            with self.subTest(tool=tool):
                result = run_server._call_tool(client, tool, {"session_key": "chat:policy", "policy_only": True})
                guard = result["quota_guard"]
                self.assertIs(guard["paused"], True)
                self.assertEqual(guard["reason"], "5h_quota_low")
                self.assertEqual(guard["primary_remaining_percent"], 2)
                self.assertEqual(guard["resets_at"], reset)
                self.assertNotIn("agy_quota_disposition", result)
        client.agy_quota_provider.assert_not_called()
        for call in calls:
            call.assert_not_called()
        self.assertIsNone(client._quota_guard_state)
        self.assertEqual(client._pending_rotation_after_drain, client._connection_generation)
        self.assertEqual(queued["status"], "running")
        self.assertFalse(queued["claimed"])
        self.assertFalse(queued["done_event"].is_set())

    def test_policy_only_reads_persisted_pause_without_repairing_account_or_clearing_pause(self) -> None:
        client = self.client
        client.account_pool._state["active_account_id"] = "removed"
        pause = {
            "paused": True, "account_id": "default", "reason": "usage_limit_exceeded",
            "resets_at": int(time.time()) - 60, "primary_remaining_percent": 0,
        }
        client._quota_guard_state = dict(pause)
        client._quota_cache = (time.monotonic(), {
            "available": True, "account_id": "removed", "primary": {"remaining_percent": 90},
        })
        with (
            mock.patch.object(client.account_pool, "_save_locked") as save,
            mock.patch.object(client, "_fetch_rate_limits_live") as refresh,
            mock.patch.object(client, "_set_quota_guard_state_locked") as update,
        ):
            guard = client.list_models(policy_only=True)["quota_guard"]
            self.assertEqual(guard["active_account_id"], "default")
            self.assertTrue(guard["paused"])
            self.assertEqual(guard["reason"], "usage_limit_exceeded")
            self.assertEqual(client._quota_guard_state, pause)
            client._quota_guard_state = {**pause, "account_id": "removed"}
            guard = client.list_models(policy_only=True)["quota_guard"]
            self.assertEqual(guard["strategy_tier"], "unknown")
            self.assertIsNone(guard["primary_remaining_percent"])
        self.assertEqual(client.account_pool._state["active_account_id"], "removed")
        save.assert_not_called()
        refresh.assert_not_called()
        update.assert_not_called()

    def test_default_model_listing_still_fetches_models_without_policy_only_key(self) -> None:
        with (
            mock.patch.object(self.client, "ensure_started") as start,
            mock.patch.object(self.client, "_request", return_value={"data": [{"id": "live-model"}]}) as rpc,
            mock.patch.object(self.client, "evaluate_quota_guard", return_value={"paused": False}) as guard,
        ):
            result = run_server._call_tool(self.client, "codex-list-models", {})
        guard.assert_called_once_with(prefs=self.client.get_prefs(), session_key=None, allow_live_refresh=True)
        start.assert_called_once_with()
        rpc.assert_called_once_with("model/list", {}, timeout_sec=15.0)
        self.assertNotIn("policy_only", result)
        self.assertEqual(set(result), {
            "configured_default_model", "configured_default_reasoning_effort", "user_prefs", "routing_policy",
            "codex_enabled", "quota_guard", "codex_exe", "user_agent", "account", "models",
        })
        self.assertEqual(result["models"][0]["id"], "live-model")

    def test_telemetry_clear_failure_reaches_tool(self):
        self.client.telemetry.path.write_text("{}\n", encoding="utf-8")
        with mock.patch.object(Path, "write_text", side_effect=PermissionError("denied")):
            with self.assertRaisesRegex(RuntimeError, "denied"):
                self.client.telemetry.clear()
            result = run_server.handle_message(self.client, {
                "method": "tools/call", "params": {"name": "agy-codex-app-clear-telemetry", "arguments": {}},
            })
        self.assertTrue(result["isError"])
        self.assertIn("denied", result["content"][0]["text"])
        self.assertNotIn("structuredContent", result)

    def test_persistent_effort_is_shared_by_all_tools_and_preferences(self):
        self.assertEqual(REASONING_EFFORTS, ("low", "medium", "high", "xhigh", "max", "ultra", "persistent"))
        schemas = [t["inputSchema"]["properties"]["reasoning_effort"] for t in run_server.TOOLS
                   if "reasoning_effort" in t["inputSchema"].get("properties", {})]
        self.assertEqual(len(schemas), 5)
        for schema in schemas:
            self.assertEqual(schema["enum"], list(REASONING_EFFORTS))
        self.client.set_prefs({"manual_reasoning_effort": "persistent", "auto_effort_by_stage": {"plan": "persistent"}})
        prefs = self.client.get_prefs()
        self.assertEqual(prefs["manual_reasoning_effort"], "persistent")
        self.assertEqual(prefs["auto_effort_by_stage"]["plan"], "persistent")

    def test_disabled_cache_uses_active_profile_and_doctor_probes_live(self):
        profile = Path(self.tmp) / "profile"
        profile.mkdir()
        (profile / "config.toml").write_text('model = "first"\n', encoding="utf-8")
        (profile / "models_cache.json").write_text(json.dumps({"models": [
            {"slug": "second", "priority": 2},
            {"slug": "hidden", "visibility": "hide", "priority": 0},
            {"slug": "first", "priority": 1, "display_name": "First", "description": "cached",
             "default_reasoning_level": "high", "supported_reasoning_levels": [{"effort": "persistent"}]},
        ]}), encoding="utf-8")
        self.client.set_prefs({"codex_enabled": False, "codex_accounts": [
            {"id": "active", "label": "Active", "codex_home": str(profile), "enabled": True},
        ]})
        with (
            mock.patch.dict(os.environ, {"CODEX_HOME": self.tmp}),
            mock.patch.object(self.client, "ensure_started") as start,
            mock.patch.object(self.client, "_request", return_value={"data": [{"id": "online"}]}) as rpc,
            mock.patch("codex_mcp.client.find_codex_exe", return_value=sys.executable) as find,
            mock.patch("codex_mcp.client._PROJECT_ROOT", Path(self.tmp)),
            mock.patch("codex_mcp.client.collect_config_warnings", return_value=[]),
        ):
            self.assertEqual(self.client.list_models(policy_only=True)["models"], [])
            models = self.client.list_models()["models"]
            self.assertEqual([m["id"] for m in models], ["first", "second"])
            self.assertEqual(models[0], {
                "id": "first", "display_name": "First", "description": "cached",
                "default_reasoning_effort": "high", "supported_reasoning_efforts": ["persistent"],
                "is_cli_default": True, "is_configured_default": True,
            })
            self.assertFalse(models[1]["is_cli_default"])
            self.assertEqual(self.client.get_telemetry()["defaults"]["default_model"], "first")
            start.assert_not_called()
            rpc.assert_not_called()
            find.assert_not_called()
            report = self.client.run_doctor()
            start.assert_called()
            rpc.assert_called_once_with("model/list", {}, timeout_sec=15.0)
            self.assertEqual(report["model_count"], 1)
            self.assertFalse(self.client.get_prefs()["codex_enabled"])

    def test_disabled_execution_tools_and_model_listing_do_not_start_codex(self) -> None:
        cwd = self.tmp
        key = "chat:disabled"
        self.client.set_prefs({"codex_enabled": False}, session_key=key)
        cases = (
            ("codex-ask", {"prompt": "Check"}),
            ("codex-ask", {"prompt": "Check", "thread_id": "saved"}),
            ("codex-run-task", {"prompt": "Check", "cwd": cwd, "thread_id": "saved"}),
            ("codex-start-task", {"prompt": "Check", "cwd": cwd, "thread_id": "saved"}),
            ("codex-review", {"acceptance_criteria": "Check", "cwd": cwd}),
            ("codex-generate-image", {"prompt": "Check", "cwd": cwd, "output_dir": "blocked-images"}),
        )
        with (
            mock.patch.object(self.client, "ensure_started") as start,
            mock.patch.object(self.client, "_request") as rpc,
            mock.patch("codex_mcp.client.subprocess.Popen") as spawn,
            mock.patch("codex_mcp.client.find_codex_exe") as find,
            mock.patch("codex_mcp.client.read_codex_defaults", return_value={
                "default_model": "local-sol", "default_reasoning_effort": "high",
            }),
        ):
            for scope in ({"session_key": key}, {}):
                if not scope:
                    self.client.set_prefs({"codex_enabled": False})
                for name, args in cases:
                    with self.subTest(name=name, scope=scope, args=args):
                        result = run_server.handle_message(self.client, {
                            "method": "tools/call",
                            "params": {"name": name, "arguments": {**args, **scope}},
                        })
                        self.assertTrue(result["isError"])
                        self.assertEqual(result["content"][0]["text"],
                                         "CODEX_DISABLED: Codex is disabled for this session/global configuration.")
                for name in ("codex-list-models", "codex-app-models"):
                    with self.subTest(name=name, scope=scope):
                        result = run_server.handle_message(self.client, {
                            "method": "tools/call", "params": {"name": name, "arguments": scope},
                        })["structuredContent"]
                        self.assertIs(result["codex_enabled"], False)
                        self.assertNotIn("policy_only", result)
                        self.assertEqual(result["user_prefs"], self.client.get_prefs(**scope))
                        self.assertEqual(result["configured_default_model"], "local-sol")
                        self.assertEqual(result["configured_default_reasoning_effort"], "high")
                        self.assertEqual(result["models"], [])
            start.assert_not_called()
            rpc.assert_not_called()
            spawn.assert_not_called()
            find.assert_not_called()
        self.assertIsNone(self.client._ask_cwd)
        self.assertEqual(self.client._jobs, {})
        self.assertFalse((Path(cwd) / "blocked-images").exists())
        self.assertFalse(self.client.telemetry.path.exists())

    def test_background_task_rechecks_when_disabled_before_worker_starts(self) -> None:
        key = "chat:queued"
        with (
            mock.patch("codex_mcp.client.threading.Thread") as thread,
            mock.patch.object(self.client, "ensure_started") as start,
            mock.patch.object(self.client, "_request") as rpc,
        ):
            job = self.client.start_task(prompt="Run", cwd=self.tmp, session_key=key, sandbox="read-only")
            self.client.set_prefs({"codex_enabled": False}, session_key=key)
            thread.call_args.kwargs["target"]()
        status = self.client.task_status(job["job_id"])
        self.assertEqual(status["status"], "failed")
        self.assertTrue(status["error"].startswith("CODEX_DISABLED:"))
        start.assert_not_called()
        rpc.assert_not_called()

    def test_background_task_rechecks_when_disabled_during_thread_setup(self) -> None:
        key = "chat:starting"

        def request(method, params, *, timeout_sec):
            self.assertEqual(method, "thread/start")
            self.client.set_prefs({"codex_enabled": False}, session_key=key)
            return {"thread": {"id": "new-thread"}}

        with (
            mock.patch("codex_mcp.client.threading.Thread") as thread,
            mock.patch.object(self.client, "ensure_started"),
            mock.patch.object(self.client, "_request", side_effect=request) as rpc,
        ):
            job = self.client.start_task(prompt="Run", cwd=self.tmp, session_key=key, sandbox="read-only")
            thread.call_args.kwargs["target"]()
        status = self.client.task_status(job["job_id"])
        self.assertEqual(status["status"], "failed")
        self.assertTrue(status["error"].startswith("CODEX_DISABLED:"))
        rpc.assert_called_once()
        self.assertEqual(rpc.call_args.args[0], "thread/start")

    def _sidebar_call(self, key: str, *, active: bool = False) -> str:
        call_id = self.client.telemetry.start_call(
            tool="codex_ask", model=None, reasoning_effort=None, sandbox="read-only",
            cwd=self.tmp, prompt=f"Private prompt for {key}", session_key=key,
        )
        if not active:
            self.client.telemetry.finish_call(call_id, status="completed")
        return call_id

    def test_large_telemetry_preserves_dashboard_shape_and_newest_history(self):
        store = self.client.telemetry
        ids = []
        for index in range(120):
            call_id = store.start_call(
                tool="codex_run_task", model="test", reasoning_effort="high",
                sandbox="workspace-write", cwd=self.tmp, prompt=f"{index} " + "任务" * 200,
                session_key="chat:dashboard",
            )
            ids.append(call_id)
            store.finish_call(
                call_id, status="completed", summary_preview="修改摘要" * 200,
                diff_stat="文件变更" * 400,
            )
        self._sidebar_call("chat:dashboard", active=True)
        with (
            mock.patch.object(codex_mcp_client, "resolve_session_titles", return_value={}),
            mock.patch.object(codex_mcp_client, "inspect_conversation_states", return_value={}),
        ):
            snapshot = run_server._call_tool(self.client, "agy-codex-app-get-telemetry", {"limit": 120})

        # Exercise both the real stats object and additional dashboard projections.
        stats = snapshot["stats"]
        snapshot.update(totals={"calls": stats["total_calls"]}, today={"calls": stats["today_calls"]},
                        by_day=stats["daily_7d"])

        def size(value):
            return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))

        self.assertGreater(size(snapshot), 530 * 1024)
        result = run_server._bound_structured_content(snapshot)
        self.assertLessEqual(size(result), run_server.MAX_STRUCTURED_BYTES)
        self.assertIs(result["structured_content_truncated"], True)
        for key, kind in (("active_calls", list), ("totals", dict), ("today", dict),
                          ("by_day", list), ("recent_sessions", list), ("stats", dict)):
            self.assertIsInstance(result[key], kind)
            self.assertEqual(result[key], snapshot[key])
        history = result["history"]
        self.assertIsInstance(history, list)
        self.assertGreater(len(history), 0)
        self.assertLess(len(history), 120)
        self.assertEqual([item["call_id"] for item in history], ids[::-1][:len(history)])
        self.assertEqual(len(snapshot["history"]), 120)
        self.assertGreater(size({**result, "history": snapshot["history"][:len(history) + 1]}),
                           run_server.MAX_STRUCTURED_BYTES)

    def test_sidebar_restores_persisted_selection_after_restart_without_a_turn(self) -> None:
        self.client.set_prefs({"sidebar_default_view": "session"})
        self.client.set_prefs({"codex_enabled": False}, session_key="chat:one")
        first = self._sidebar_call("chat:one")
        self._sidebar_call("chat:two")
        path = Path(self.tmp) / "codex-mcp-sidebar-state.json"
        run_server._call_tool(self.client, "agy-codex-open-status", {"session_key": "conv-temp"})
        self.assertFalse(path.exists())
        run_server._call_tool(self.client, "agy-codex-open-status", {"session_key": " chat:one "})
        state = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(state["schema_version"], 1)
        self.assertEqual(state["last_bound_session_key"], "chat:one")
        self.assertIsInstance(state["last_bound_at"], int)
        for invalid in ("conv-temp", " ", "bad/key", "x"):
            self.client.record_last_bound_session(invalid)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), state)

        restarted = codex_client.CodexAppServerClient(sys.executable)
        self.addCleanup(restarted.shutdown)
        with (
            mock.patch.object(restarted, "ensure_started") as start,
            mock.patch.object(codex_mcp_client, "resolve_session_titles", return_value={"chat:one": "First"}),
            mock.patch.object(codex_mcp_client, "inspect_conversation_states", return_value={
                "chat:one": {"state": "active", "title": "First"},
            }),
        ):
            opened = run_server._call_tool(restarted, "agy-codex-open-status", {})
            self.assertIsNone(opened["session_key"])
            self.assertEqual(opened["binding_mode"], "unbound")
            self.assertIsNone(opened["resolved_session_key"])
            self.assertEqual(opened["history"], [])
            self.assertTrue(opened["prefs"]["codex_enabled"])
            polled = run_server._call_tool(restarted, "agy-codex-app-get-telemetry", {
                "session_only": True, "auto_resolve_session": True,
            })
            start.assert_not_called()
        self.assertEqual(polled["binding_mode"], "auto_restored")
        self.assertEqual(polled["resolved_session_key"], "chat:one")
        self.assertEqual(polled["session_title"], "First")
        self.assertEqual([row["call_id"] for row in polled["history"]], [first])
        self.assertEqual(polled["stats"]["total_calls"], 1)
        self.assertNotIn("Private prompt for chat:two", json.dumps(polled))
        self.assertEqual([row["session_key"] for row in polled["recent_sessions"]], ["chat:one", "chat:two"])
        self.assertEqual(polled["recent_sessions"][0]["title"], "First")
        self.assertEqual(polled["recent_sessions"][0]["last_call_at"], polled["history"][0]["timestamp"])

    def test_sidebar_skips_deleted_and_archived_and_stays_scoped_when_unbound(self) -> None:
        self.client.set_prefs({"sidebar_default_view": "session"})
        self.client.set_prefs({"codex_enabled": False}, session_key="chat:override")
        for key in ("chat:older", "chat:recent", "chat:deleted", "chat:archived", "conv-temp"):
            self._sidebar_call(key)
        states = {"chat:deleted": {"state": "deleted"}, "chat:archived": {"state": "archived"}}
        with mock.patch.object(codex_mcp_client, "inspect_conversation_states", return_value=states):
            for key in states:
                self.client.record_last_bound_session(key)
                self.assertEqual(self.client.resolve_sidebar_session(), ("chat:recent", "recent_telemetry"))
            self.assertEqual([row["session_key"] for row in self.client.list_recent_sidebar_sessions()],
                             ["chat:recent", "chat:older", "chat:override"])
            states.update({"chat:older": {"state": "deleted"}, "chat:recent": {"state": "archived"}})
            snap = run_server._call_tool(self.client, "agy-codex-open-status", {})
            self.assertEqual(snap["binding_mode"], "unbound")
            self.assertIsNone(snap["resolved_session_key"])
            self.assertEqual(snap["history"], [])
            self.assertEqual(snap["stats"]["total_calls"], 0)

    def test_sidebar_active_precedence_and_recent_order(self) -> None:
        self.client.record_last_bound_session("chat:last")
        self._sidebar_call("chat:history")
        self._sidebar_call("chat:history")
        self._sidebar_call("chat:live", active=True)
        self._sidebar_call("conv-temp", active=True)
        self.assertEqual(self.client.resolve_sidebar_session(), ("chat:live", "active_call"))
        with mock.patch.object(codex_mcp_client, "inspect_conversation_states", return_value={
            "chat:live": {"state": "archived", "title": "Still running"},
        }) as inspect:
            recent = self.client.list_recent_sidebar_sessions(include_key="chat:explicit")
            inspect.assert_called_once()
        self.assertEqual([row["session_key"] for row in recent],
                         ["chat:live", "chat:explicit", "chat:last", "chat:history"])
        self.assertTrue(recent[0]["has_active"])
        self.assertEqual(recent[0]["title"], "Still running")
        self.assertIsNone(recent[1]["last_call_at"])
        self.assertEqual(len(self.client.list_recent_sidebar_sessions(limit=2)), 2)

    def test_sidebar_selection_is_explicit_and_shared_across_clients(self) -> None:
        other = codex_client.CodexAppServerClient(sys.executable)
        self.addCleanup(other.shutdown)
        tool = "agy-codex-app-get-telemetry"
        self.client.record_last_bound_session("chat:first")
        for args in ({"session_key": "chat:poll"}, {"session_key": "conv-temp", "select_session": True}):
            run_server._call_tool(other, tool, args)
            self.assertEqual(self.client.resolve_sidebar_session(), ("chat:first", "last_bound"))
        with mock.patch.object(run_server, "resolve_session_titles", return_value={"chat:second": "Second"}):
            snap = run_server._call_tool(other, tool, {
                "session_key": "chat:second", "select_session": True, "session_only": True,
            })
        self.assertEqual(snap["binding_mode"], "explicit")
        self.assertEqual(snap["session_title"], "Second")
        self.assertEqual(self.client.resolve_sidebar_session(), ("chat:second", "last_bound"))
        for flag in ("auto_resolve_session", "select_session"):
            with self.assertRaisesRegex(ValueError, "must be a boolean"):
                run_server._call_tool(other, tool, {flag: "false"})

    def test_sidebar_records_tool_bindings_without_executing_turns(self) -> None:
        for tool, method, args in (
            ("codex-list-models", "list_models", {}),
            ("codex-ask", "ask", {"prompt": "Plan"}),
            ("codex-run-task", "run_task", {"prompt": "Run", "cwd": self.tmp}),
            ("codex-start-task", "start_task", {"prompt": "Start", "cwd": self.tmp}),
            ("codex-review", "review", {"acceptance_criteria": "Review", "cwd": self.tmp}),
            ("codex-generate-image", "generate_image", {"prompt": "Draw", "cwd": self.tmp}),
            ("agy-codex-resolve-quota-decision", "resolve_quota_decision",
             {"decision_id": "decision", "action": "dismiss"}),
            ("agy-codex-app-adopt-session", "adopt_session_override", {"adopt_session_key": "conv-source"}),
        ):
            with self.subTest(tool=tool), mock.patch.object(self.client, method, return_value={}):
                key = f"chat:{method}"
                run_server._call_tool(self.client, tool, {**args, "session_key": key})
                self.assertEqual(self.client.resolve_sidebar_session(), (key, "last_bound"))

    def test_sidebar_atomic_write_merges_disk_state_and_tolerates_replace_failure(self) -> None:
        path = Path(self.tmp) / "codex-mcp-sidebar-state.json"
        path.write_text(json.dumps({"schema_version": 1, "extra": "preserve"}), encoding="utf-8")
        self.client.record_last_bound_session("chat:original")
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["extra"], "preserve")
        with (
            mock.patch.object(os, "replace", side_effect=OSError("read only")) as replace,
            mock.patch.object(self.client, "ask", return_value={"text": "done"}),
        ):
            result = run_server._call_tool(self.client, "codex-ask", {"prompt": "Plan", "session_key": "chat:next"})
            replace.assert_called_once()
        self.assertEqual(result, {"text": "done"})
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), saved)
        # The stable lock must survive replacement and be the only sibling, even on failure.
        self.assertEqual(list(path.parent.glob(path.name + ".*")), [path.with_name(path.name + ".lock")])

    def test_sidebar_all_view_opens_global_live_and_latest_records(self) -> None:
        self.client.set_prefs({"sidebar_default_view": "all"})
        self.client.record_last_bound_session("chat:last")
        self._sidebar_call("chat:last")
        latest = self._sidebar_call("chat:latest")
        live = self._sidebar_call("chat:live", active=True)
        snap = run_server._call_tool(self.client, "agy-codex-open-status", {})
        self.assertEqual(snap["binding_mode"], "unbound")
        self.assertIsNone(snap["resolved_session_key"])
        self.assertEqual(snap["active_calls"][0]["call_id"], live)
        self.assertEqual(snap["history"][0]["call_id"], latest)
        self.assertEqual(snap["stats"]["total_calls"], 2)

    def test_open_status_returns_effective_session_binding_and_telemetry(self) -> None:
        self.client.set_prefs({"sidebar_default_view": "session"})
        self.client.set_prefs({"codex_enabled": False}, session_key="chat:one")
        self.client.set_prefs({"orchestration_note": "Second chat"}, session_key="chat:two")
        telemetry = {"stats": {"today_calls": 1}, "active_calls": []}
        with mock.patch.object(self.client, "get_telemetry", return_value=telemetry) as get_telemetry:
            for key, scope, enabled in (
                (None, "global", True),
                ("chat:one", "session", False), ("chat:two", "session", True),
                ("chat:new", "global", True),
            ):
                with self.subTest(key=key):
                    result = run_server.handle_message(self.client, {
                        "method": "tools/call", "params": {
                            "name": "agy-codex-open-status", "arguments": {"session_key": f" {key} "} if key else {},
                        },
                    })["structuredContent"]
                    self.assertEqual(result, {
                        **telemetry,
                        "session_key": key,
                        "resolved_session_key": key,
                        "binding_mode": "explicit" if key else "unbound",
                        "session_title": None,
                        "recent_sessions": self.client.list_recent_sidebar_sessions(include_key=key),
                        "prefs": {**self.client.get_prefs(key), "routing_policy": run_server.get_routing_policy()},
                        "account_pool": self.client.get_accounts_status(),
                    })
                    self.assertEqual(result["prefs"]["prefs_scope"], scope)
                    self.assertIs(result["prefs"]["codex_enabled"], enabled)
                    get_telemetry.assert_called_with(limit=60, session_key=key, session_only=True)

    def test_open_status_enable_codex_opts_in_only_current_session(self) -> None:
        self.client.set_prefs({"codex_enabled": False, "sidebar_default_view": "all"})
        with self.assertRaisesRegex(ValueError, "enable_codex requires session_key"):
            run_server._call_tool(self.client, "agy-codex-open-status", {"enable_codex": True})
        activated = run_server._call_tool(self.client, "agy-codex-open-status", {
            "session_key": "chat:codex", "enable_codex": True,
        })
        self.assertIs(activated["codex_activated"], True)
        self.assertEqual(activated["binding_mode"], "explicit")
        self.assertIs(activated["prefs"]["codex_enabled"], True)
        self.assertTrue(activated["prefs"]["has_session_override"])
        self.assertIs(self.client.get_prefs()["codex_enabled"], False)
        self.assertIs(self.client.get_prefs("chat:other")["codex_enabled"], False)
        disabled = run_server._call_tool(self.client, "agy-codex-open-status", {
            "session_key": "chat:codex", "enable_codex": False,
        })
        self.assertNotIn("codex_activated", disabled)
        self.assertIs(disabled["prefs"]["codex_enabled"], False)

    def test_open_status_persists_and_returns_each_explicit_activation(self) -> None:
        path = Path(self.tmp) / "codex-mcp-sidebar-state.json"
        for seq, enabled in enumerate((True, False), start=1):
            result = run_server._call_tool(self.client, "agy-codex-open-status", {
                "session_key": "chat:a", "enable_codex": enabled,
            })
            state = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(state["schema_version"], 1)
            self.assertEqual(state["last_bound_session_key"], "chat:a")
            self.assertIsInstance(state["last_bound_at"], int)
            self.assertGreater(state["last_bound_at"], 0)
            expected = {"seq": seq, "session_key": "chat:a", "codex_enabled": enabled, "at": state["last_bound_at"]}
            self.assertEqual(state["last_activation"], expected)
            self.assertNotIn("last_activation", result)
            self.assertNotIn("last_sync", result)
            self.assertNotIn("last_invocation", result)
            snapshot = run_server._call_tool(self.client, "agy-codex-app-get-telemetry", {})
            self.assertEqual(snapshot["last_activation"], expected)
            self.assertIs(snapshot["last_activation"]["codex_enabled"], enabled)

    def test_sidebar_binding_and_telemetry_preserve_activation_across_sessions(self) -> None:
        self.client.set_prefs({"codex_enabled": False})
        opened = run_server._call_tool(self.client, "agy-codex-open-status", {
            "session_key": "chat:a", "enable_codex": True,
        })
        self.assertNotIn("last_activation", opened)
        activation = self.client.get_last_sidebar_activation()
        self.assertIsNotNone(activation)
        self.client.record_last_bound_session("chat:b")
        self.assertEqual(self.client.get_last_sidebar_activation(), activation)
        for session_only in (False, True):
            snapshot = run_server._call_tool(self.client, "agy-codex-app-get-telemetry", {
                "session_only": session_only, "session_key": "chat:b",
            })
            self.assertEqual(snapshot["last_activation"], activation)
            self.assertEqual(snapshot["resolved_session_key"], "chat:b")
        self.assertTrue(self.client.get_prefs("chat:a")["codex_enabled"])
        self.assertFalse(self.client.get_prefs("chat:b")["codex_enabled"])
        self.assertFalse(self.client.get_prefs()["codex_enabled"])

    def test_sidebar_activation_rejects_invalid_events_and_temporary_keys(self) -> None:
        raw = {"seq": 4, "session_key": " chat:a ", "codex_enabled": True, "at": 123.5}
        normalize = codex_mcp_client._normalize_sidebar_activation
        self.assertEqual(normalize(raw), {**raw, "session_key": "chat:a", "at": 123})
        for field, invalid in (
            ("seq", True), ("seq", 0), ("seq", 1.5), ("session_key", "conv-temp"),
            ("codex_enabled", 1), ("at", True), ("at", 0), ("at", float("inf")), ("at", float("nan")),
        ):
            with self.subTest(field=field, invalid=invalid):
                self.assertIsNone(normalize({**raw, field: invalid}))
        self.assertIsNone(self.client.record_sidebar_activation("conv-temp", True))
        self.assertIsNone(self.client.get_last_sidebar_activation())

    def test_plain_open_status_records_sync_only_and_exposes_it_in_app_telemetry(self) -> None:
        self.client.set_prefs({"codex_enabled": False}, session_key="chat:sync")
        prefs_before = self.client._prefs_path.read_bytes()
        activation = self.client.record_sidebar_activation("chat:other", True)
        self.assertIsNotNone(activation)
        with mock.patch.object(self.client, "set_prefs", wraps=self.client.set_prefs) as set_prefs:
            for seq in (1, 2):
                opened = run_server._call_tool(self.client, "agy-codex-open-status", {"session_key": "chat:sync"})
                self.assertNotIn("last_sync", opened)
                self.assertNotIn("codex_activated", opened)
                self.assertNotIn("last_activation", opened)
                state = json.loads(self.client._sidebar_state_path.read_text(encoding="utf-8"))
                self.assertEqual(state["schema_version"], 1)
                self.assertEqual(state["last_bound_session_key"], "chat:sync")
                self.assertGreater(state["last_bound_at"], 0)
                self.assertEqual(state["last_activation"], activation)
                expected = {"seq": seq, "session_key": "chat:sync", "at": state["last_bound_at"]}
                self.assertEqual(state["last_sync"], expected)
            set_prefs.assert_not_called()
        self.assertEqual(self.client._prefs_path.read_bytes(), prefs_before)
        for session_only in (False, True):
            snapshot = run_server._call_tool(self.client, "agy-codex-app-get-telemetry", {
                "session_only": session_only, "session_key": "chat:other",
            })
            self.assertEqual(snapshot["last_sync"], expected)
            self.assertEqual(snapshot["last_activation"], activation)

    def test_invocation_is_app_only_and_independent_of_selected_session(self) -> None:
        expected = {"seq": 1, "session_key": "chat:turn", "started_at_ms": 123456}
        self.assertEqual(self.client.record_sidebar_invocation("chat:turn", started_at_ms=123456), expected)
        for args in ({"session_key": "chat:a"}, {"session_key": "chat:b", "enable_codex": True}):
            opened = run_server._call_tool(self.client, "agy-codex-open-status", args)
            self.assertNotIn("last_invocation", opened)
            self.assertNotIn("last_sync", opened)
        for session_only in (False, True):
            snapshot = run_server._call_tool(self.client, "agy-codex-app-get-telemetry", {
                "session_only": session_only, "session_key": "chat:other",
            })
            self.assertEqual(snapshot["last_invocation"], expected)
            self.assertEqual(snapshot["last_activation"]["session_key"], "chat:b")
            self.assertEqual(snapshot["last_sync"]["session_key"], "chat:a")
            self.assertEqual(snapshot["resolved_session_key"], "chat:other")

    def test_sidebar_sync_rejects_invalid_events_and_temporary_keys(self) -> None:
        raw = {"seq": 4, "session_key": " chat:sync ", "at": 123.5}
        normalize = codex_mcp_client._normalize_sidebar_sync
        self.assertEqual(normalize(raw), {"seq": 4, "session_key": "chat:sync", "at": 123})
        self.assertIsNone(normalize([]))
        self.assertIsNone(normalize({}))
        for field, invalid in (
            ("seq", True), ("seq", 0), ("seq", -1), ("seq", 1.5),
            ("at", True), ("at", 0), ("at", -1), ("at", "123"), ("at", float("inf")), ("at", float("nan")),
        ):
            with self.subTest(field=field, invalid=invalid):
                self.assertIsNone(normalize({**raw, field: invalid}))
        for key in (None, 123, "", "   ", "bad key", "conv-temp", " conv-temp "):
            with self.subTest(key=key):
                self.assertIsNone(normalize({**raw, "session_key": key}))
                self.assertIsNone(self.client.record_sidebar_sync(key))
        self.assertIsNone(self.client.get_last_sidebar_sync())
        self.assertFalse(self.client._sidebar_state_path.exists())

    def test_sidebar_sync_activation_and_binding_preserve_each_other(self) -> None:
        path = self.client._sidebar_state_path
        path.write_text(json.dumps({"schema_version": 1, "extra": "preserve"}), encoding="utf-8")
        sync = self.client.record_sidebar_sync("chat:first")
        activation = self.client.record_sidebar_activation("chat:active", True)
        self.assertEqual(sync["seq"], 1)
        self.assertEqual(activation["seq"], 1)
        self.assertEqual(self.client.get_last_sidebar_sync(), sync)
        sync = self.client.record_sidebar_sync("chat:second")
        self.assertEqual(sync["seq"], 2)
        self.client.record_last_bound_session("chat:bound")
        state = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(state["last_bound_session_key"], "chat:bound")
        self.assertEqual(state["last_activation"], activation)
        self.assertEqual(state["last_sync"], sync)
        self.assertEqual(state["extra"], "preserve")

    def test_open_status_records_each_activation_when_quota_unavailable(self) -> None:
        self.client.set_prefs({"codex_enabled": False})
        with mock.patch.object(self.client, "is_codex_quota_known_unavailable", return_value=True):
            for seq, enabled in enumerate((True, True, False), start=1):
                with self.subTest(seq=seq, enabled=enabled):
                    opened = run_server._call_tool(self.client, "agy-codex-open-status", {
                        "session_key": "chat:a", "enable_codex": enabled,
                    })
                    self.assertIs(opened["codex_quota_unavailable"], True)
                    self.assertIs(opened["prefs"]["codex_enabled"], enabled)
                    self.assertIs(opened.get("codex_activated"), True if enabled else None)
                    self.assertFalse(self.client.get_prefs()["codex_enabled"])
                    self.assertIsNone(self.client.get_last_sidebar_sync())
                    activation = self.client.get_last_sidebar_activation()
                    self.assertEqual(activation["seq"], seq)
                    self.assertEqual(activation["session_key"], "chat:a")
                    self.assertIs(activation["codex_enabled"], enabled)

    def test_open_status_formats_quota_unavailable_unless_guard_paused(self) -> None:
        for paused in (False, True):
            text = run_server._format_tool_output("codex_open_status", {
                "codex_quota_unavailable": True,
                "quota": {"quota_guard": {"paused": paused}},
            })
            self.assertEqual(" | CodexQuota: UNAVAILABLE" in text, not paused)
            self.assertEqual(" | QuotaGuard: PAUSED(" in text, paused)

    def test_concurrent_sidebar_codex_activation_preserves_prefs_and_event_order(self) -> None:
        errors: list[Exception] = []
        values = [True, False, True, False, True, False]

        def worker(val: bool) -> None:
            try:
                self.client.apply_sidebar_codex_activation("chat:race", val)
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(v,)) for v in values]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        final_prefs = self.client.get_prefs(session_key="chat:race")
        last_act = self.client.get_last_sidebar_activation()
        self.assertIsNotNone(last_act)
        self.assertEqual(last_act["session_key"], "chat:race")
        self.assertEqual(last_act["seq"], len(values))
        self.assertIs(last_act["codex_enabled"], final_prefs["codex_enabled"])

    def test_models_and_status_expose_only_current_session_prefs_and_status_telemetry(self) -> None:
        self.client.set_prefs({"codex_enabled": False, "orchestration_note": "Visible guidance"}, session_key="chat:one")
        self.client.set_prefs({"orchestration_note": "Other private guidance"}, session_key="chat:two")
        path = Path(self.tmp) / "codex-mcp-dev-prefs.json"
        saved = json.loads(path.read_text(encoding="utf-8"))
        saved["project_overrides"] = {"former-project": {"orchestration_note": "Legacy private guidance"}}
        path.write_text(json.dumps(saved), encoding="utf-8")

        for key in ("chat:one", "chat:two", None):
            args = {"tool": "codex_ask", "model": None, "reasoning_effort": None,
                    "sandbox": "read-only", "cwd": self.tmp, "prompt": "Inspect", "session_key": key}
            self.client.telemetry.start_call(**args)
            call_id = self.client.telemetry.start_call(**args)
            self.client.telemetry.finish_call(call_id, status="completed")

        for tool in ("codex-list-models", "agy-codex-open-status"):
            with self.subTest(tool=tool):
                result = run_server.handle_message(self.client, {
                    "method": "tools/call", "params": {"name": tool, "arguments": {"session_key": " chat:one "}},
                })
                # Only the switcher's four public metadata fields may identify other conversations.
                if tool == "agy-codex-open-status":
                    recent = result["structuredContent"].pop("recent_sessions")
                    self.assertCountEqual([item["session_key"] for item in recent], ["chat:one", "chat:two"])
                    for item in recent:
                        self.assertEqual(set(item), {"session_key", "title", "has_active", "last_call_at"})
                        self.assertIsNone(item["title"])
                        self.assertTrue(item["has_active"])
                encoded = json.dumps(result)
                self.assertIn("Visible guidance", encoded)
                for private_value in ("chat:two", "Other private guidance", "former-project", "Legacy private guidance"):
                    self.assertNotIn(private_value, encoded)
                if tool == "agy-codex-open-status":
                    snapshot = result["structuredContent"]
                    for field in ("active_calls", "history"):
                        self.assertEqual([call["session_key"] for call in snapshot[field]], ["chat:one"])

        for field in ("active_calls", "history"):
            self.assertCountEqual(
                [call["session_key"] for call in self.client.get_telemetry()[field]], ["chat:one", "chat:two", None]
            )

    def test_session_telemetry_filters_global_prefs_followers_by_key(self) -> None:
        for key in ("chat:one", "chat:two", None):
            if key is not None:
                self.assertEqual(self.client.get_prefs(key)["prefs_scope"], "global")
            args = {"tool": "codex_ask", "model": None, "reasoning_effort": None,
                    "sandbox": "read-only", "cwd": self.tmp, "prompt": "Inspect", "session_key": key}
            self.client.telemetry.start_call(**args)
            call_id = self.client.telemetry.start_call(**args)
            self.client.telemetry.finish_call(call_id, status="completed")

        empty_snapshots = (
            self.client.telemetry.get_snapshot(session_key=None, session_only=True),
            run_server._call_tool(self.client, "agy-codex-app-get-telemetry", {"session_only": True}),
        )
        for snapshot in empty_snapshots:
            self.assertEqual(snapshot["active_calls"], [])
            self.assertEqual(snapshot["history"], [])

        for args, expected in (
            ({"session_key": " chat:one ", "session_only": True}, ["chat:one"]),
            ({"session_key": "chat:two", "session_only": True}, ["chat:two"]),
            ({}, ["chat:one", "chat:two", None]),
        ):
            with self.subTest(args=args):
                snapshot = run_server._call_tool(self.client, "agy-codex-app-get-telemetry", args)
                for field in ("active_calls", "history"):
                    self.assertCountEqual([call["session_key"] for call in snapshot[field]], expected)

    def test_status_adopts_sidebar_override_and_list_models_stays_read_only(self) -> None:
        tools_by_name = {tool["name"]: tool for tool in run_server.TOOLS}
        self.assertIs(tools_by_name["codex-list-models"]["annotations"]["readOnlyHint"], True)
        self.assertNotIn("adopt_session_key", tools_by_name["codex-list-models"]["inputSchema"]["properties"])
        self.assertIs(tools_by_name["agy-codex-open-status"]["annotations"]["readOnlyHint"], False)
        self.assertEqual(
            tools_by_name["agy-codex-open-status"]["inputSchema"].get("dependentRequired"),
            {"adopt_session_key": ["session_key"], "enable_codex": ["session_key"]},
        )

        with mock.patch.object(self.client, "ensure_started") as start:
            self.client.set_prefs(
                {"codex_enabled": False, "mode": "manual", "manual_model": "gpt-5.4"},
                session_key="conv-temp",
            )
            with self.assertRaisesRegex(ValueError, r"adopt_session_key requires session_key\."):
                run_server._call_tool(self.client, "agy-codex-open-status", {"adopt_session_key": "conv-temp"})
            result = run_server._call_tool(self.client, "agy-codex-open-status", {
                "session_key": " chat:permanent ", "adopt_session_key": " conv-temp ",
            })
            prefs = result["prefs"]
            self.assertEqual(prefs["session_key"], "chat:permanent")
            self.assertEqual(prefs["primary_model"], "gpt-5.4")
            self.assertIs(prefs["codex_enabled"], False)
            self.assertEqual(self.client.get_prefs("conv-temp")["prefs_scope"], "global")
            self.assertEqual(prefs["routing_policy"], run_server.get_routing_policy())
            start.assert_not_called()

    def test_turn_notifications_update_live_steps_and_keep_final_message(self) -> None:
        snapshots = []
        def request(method, params, *, timeout_sec):
            if method == "thread/start":
                return {"thread": {"id": "th-1"}}
            self.assertEqual(method, "turn/start")
            events = self.client._thread_queues["th-1"]
            for kind in ("commandExecution", "fileChange", "reasoning", "mcpToolCall", "plan", "agentMessage"):
                item = {"type": kind, "id": "id-" + kind, "phase": "final_answer", "text": "Final answer",
                        "summary": ["**Inspecting**"]}
                if kind == "plan":
                    events.put({"method": "turn/plan/updated", "params": {"plan": [
                        {"step": "inspect", "status": "completed"}, {"step": "verify", "status": "inProgress"},
                    ]}})
                for state in ("started", "completed"):
                    events.put({"method": f"item/{state}", "params": {"turnId": "turn-1", "item": item}})
            events.put({"method": "turn/completed", "params": {"turn": {"id": "turn-1", "status": "completed"}}})
            return {"turn": {"id": "turn-1"}}

        telemetry = self.client.telemetry
        apply_snapshot = telemetry.apply_progress_snapshot

        def on_step(call_id, snap):
            apply_snapshot(call_id, snap)
            snapshots.append(telemetry.get_snapshot()["active_calls"][0])

        with (
            mock.patch.object(self.client, "ensure_started"),
            mock.patch.object(self.client, "_request", side_effect=request),
            mock.patch.object(telemetry, "apply_progress_snapshot", side_effect=on_step),
        ):
            result = self.client.ask(prompt="Test", cwd=self.tmp)

        self.assertEqual(result["text"], "Final answer")
        self.assertEqual(snapshots[0]["progress_note"], "Started command execution")
        self.assertEqual(len(snapshots[0]["steps"]), 1)
        self.assertEqual(len(snapshots[-1]["steps"]), 6)
        self.assertEqual(snapshots[-1]["step_count"], 6)
        self.assertEqual(snapshots[-1]["steps"][0]["item_id"], "id-commandExecution")
        self.assertEqual(snapshots[-1]["steps"][0]["status"], "completed")
        self.assertEqual(snapshots[-1]["plan"][1]["status"], "in_progress")
        self.assertEqual((snapshots[-1]["plan_done"], snapshots[-1]["plan_total"]), (1, 2))
        self.assertEqual(telemetry.get_snapshot()["history"][0]["plan_done"], 1)
        self.assertEqual(snapshots[-1]["steps"][-1]["label"], "Final answer")
        self.assertEqual(snapshots[-1]["steps"][-1]["kind"], "agentMessage")
        self.assertIn("ts", snapshots[-1]["steps"][-1])

    def test_step_history_is_bounded(self) -> None:
        store = self.client.telemetry
        call_id = store.start_call(tool="codex_ask", model=None, reasoning_effort=None,
                                   sandbox="read-only", cwd=self.tmp, prompt="Test")
        for i in range(22):
            store.record_step(call_id, "reasoning", str(i))
        active = store.get_snapshot()["active_calls"][0]
        self.assertEqual([step["label"] for step in active["steps"]], list(map(str, range(2, 22))))
        self.assertEqual(active["progress_note"], "21")
        self.assertEqual(active["progress_revision"], 22)

    def test_followup_turns_serialize_and_close_and_reset_release_idle_locks(self) -> None:
        entered = threading.Event()
        release = threading.Event()
        waiting = threading.Event()
        second_entered = threading.Event()

        def execute(*, prompt, thread_id, **kwargs):
            if prompt == "first":
                entered.set()
                if not release.wait(5):
                    raise RuntimeError("Test did not release the first turn")
            else:
                second_entered.set()
            return {"thread_id": thread_id}

        start_call = self.client.telemetry.start_call

        def track_call(**kwargs):
            call_id = start_call(**kwargs)
            if kwargs["prompt"] == "second":
                waiting.set()
            return call_id

        with (
            mock.patch.object(self.client, "_execute_turn", side_effect=execute),
            mock.patch.object(self.client.telemetry, "start_call", side_effect=track_call),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            self.client._threads["th-1"] = {"thread_id": "th-1", "cwd": self.tmp, "sandbox": "read-only"}
            first = pool.submit(self.client.ask, prompt="first", cwd=self.tmp, thread_id="th-1")
            try:
                self.assertTrue(entered.wait(5))
                second = pool.submit(self.client.ask, prompt="second", cwd=self.tmp, thread_id="th-1")
                self.assertTrue(waiting.wait(5))
                self.assertFalse(second_entered.wait(0.1))
            finally:
                release.set()
            first.result(timeout=5)
            second.result(timeout=5)
        self.assertTrue(second_entered.is_set())
        self.assertTrue(self.client.manage_threads("close", "th-1")["closed"])
        self.assertEqual(self.client._thread_locks, {})
        self.client._threads["th-2"] = {"thread_id": "th-2"}
        with self.client._thread_turn_lock("th-2"):
            pass
        self.assertEqual(self.client.manage_threads("reset")["cleared_threads"], 1)
        self.assertEqual(self.client._thread_locks, {})

    def test_read_only_turn_rechecks_sandbox_after_reconnecting(self) -> None:
        self.client._threads["saved"] = {"cwd": self.tmp, "sandbox": "readOnly"}
        def reconnect():
            self.client._threads.clear()

        with (
            mock.patch.object(self.client, "ensure_started", side_effect=reconnect),
            mock.patch.object(self.client, "_request", return_value={
                "cwd": self.tmp, "sandbox": {"type": "workspaceWrite"},
            }) as rpc,
        ):
            with self.assertRaisesRegex(ValueError, "read-only sandbox"):
                self.client.ask(prompt="Resume after reconnect", thread_id="saved")
        rpc.assert_called_once_with("thread/resume", {"threadId": "saved"}, timeout_sec=15.0)

    def test_failed_start_reports_last_60_stderr_lines_and_clears_stale_threads(self) -> None:
        popen = subprocess.Popen
        script = "import sys\nfor i in range(80): print(f'diagnostic {i:02}', file=sys.stderr)"
        self.client._threads["stale"] = {"thread_id": "stale"}
        with mock.patch.object(codex_mcp_client.subprocess, "Popen",
                               side_effect=lambda args, **kwargs: popen([sys.executable, "-c", script], **kwargs)):
            with self.assertRaises(RuntimeError) as error:
                self.client.ensure_started()
        self.assertEqual(self.client.manage_threads("list")["count"], 0)
        lines = str(error.exception).splitlines()
        self.assertEqual(lines[-60:], [f"diagnostic {i:02}" for i in range(20, 80)])
        self.assertNotIn("diagnostic 19", lines)

    def test_doctor_reports_bundle_health_and_model_metadata(self) -> None:
        dist = Path(self.tmp) / "ui" / "dist"
        dist.mkdir(parents=True)
        (dist / "sidebar.html").write_bytes(b"side")
        models = {
            "user_agent": "codex/test", "account": {"type": "chatgpt"},
            "configured_default_model": "test-model", "configured_default_reasoning_effort": "high",
            "models": [{"id": "test-model"}],
        }
        with (
            mock.patch.object(codex_mcp_client, "_PROJECT_ROOT", Path(self.tmp)),
            mock.patch.object(self.client, "ensure_started") as ensure_started,
            mock.patch.object(self.client, "list_models", return_value=models) as list_models,
        ):
            missing = self.client.run_doctor()
            self.assertFalse(missing["ok"])
            self.assertFalse(missing["ui_bundles"]["dashboard"]["exists"])
            (dist / "dashboard.html").write_bytes(b"dashboard")
            report = self.client.run_doctor()

        self.assertEqual(ensure_started.call_count, 2)
        self.assertEqual(list_models.call_count, 2)
        self.assertTrue(report["ok"])
        self.assertEqual(report["python_version"], sys.version.split()[0])
        self.assertEqual(report["codex_exe"], os.path.normpath(sys.executable))
        self.assertEqual(report["account"], {"type": "chatgpt"})
        self.assertEqual(report["user_agent"], "codex/test")
        self.assertEqual(report["configured_default_model"], "test-model")
        self.assertEqual(report["configured_default_reasoning_effort"], "high")
        self.assertEqual(report["model_count"], 1)
        self.assertEqual(report["ui_bundles"]["sidebar"]["size_bytes"], 4)
        self.assertEqual(report["ui_bundles"]["dashboard"]["size_bytes"], 9)
        self.assertEqual(report["protocol"], "codex app-server --stdio")
        self.assertTrue(report["official_binary"])
        self.assertFalse(report["external_proxy"])
        self.assertEqual(report["auth_mode"], "chatgpt_official")

    def test_idle_timeout_extends_on_activity_and_reports_thread_id(self) -> None:
        from codex_mcp.client import _resolve_timeout

        with mock.patch.dict(os.environ, {"CODEX_DEFAULT_TIMEOUT_SEC": "1200"}):
            self.assertEqual(_resolve_timeout(None, 600.0), 1200.0)
            self.assertEqual(_resolve_timeout(45.0, 600.0), 45.0)
        with mock.patch.dict(os.environ, {"CODEX_DEFAULT_TIMEOUT_SEC": ""}):
            self.assertEqual(_resolve_timeout(None, 600.0), 600.0)

        # Simulate active progress events keeping a short idle timeout alive, then completing cleanly.
        orig_max = max

        def _request(method: str, params: dict, timeout_sec: float = 30.0) -> dict:
            if method == "turn/start":
                tid = params["threadId"]
                q = self.client._thread_queues[tid]

                def _emit() -> None:
                    time.sleep(0.08)
                    q.put({"method": "item/started", "params": {"turnId": "t1", "item": {"type": "reasoning"}}})
                    time.sleep(0.08)
                    q.put({"method": "item/completed", "params": {"turnId": "t1", "item": {"type": "agentMessage", "phase": "final_answer", "text": "done"}}})
                    q.put({"method": "turn/completed", "params": {"turnId": "t1", "turn": {"id": "t1", "status": "completed"}}})

                threading.Thread(target=_emit, daemon=True).start()
                return {"turn": {"id": "t1"}}
            return {}

        with (
            mock.patch.object(self.client, "_request", side_effect=_request),
            mock.patch.object(codex_mcp_client, "max", create=True, side_effect=lambda a, b: b if a == 10.0 and b < 1.0 else orig_max(a, b)),
        ):
            res = self.client._run_turn(
                "th-idle",
                {"model": "gpt-6.2-astra", "reasoning_effort": "high", "sandbox": "readOnly"},
                "prompt",
                self.tmp,
                "read-only",
                "gpt-6.2-astra",
                "high",
                0.12,
                time.monotonic(),
                None,
                None,
            )
            self.assertEqual(res["text"], "done")

            # Now simulate no events at all -> idle timeout error must include thread_id & last_step.
            with mock.patch.object(self.client, "_request", return_value={"turn": {"id": "t2"}}):
                with self.assertRaises(RuntimeError) as ctx:
                    self.client._run_turn(
                        "th-stuck",
                        {"model": "gpt-6.2-astra", "reasoning_effort": "high", "sandbox": "readOnly"},
                        "prompt",
                        self.tmp,
                        "read-only",
                        "gpt-6.2-astra",
                        "high",
                        0.08,
                        time.monotonic(),
                        None,
                        None,
                    )
            self.assertIn("th-stuck", str(ctx.exception))
            self.assertIn("without progress", str(ctx.exception))

    def test_quota_disk_cache_and_swr_instant_return(self) -> None:
        cache_path = Path(self.tmp) / "codex-mcp-quota-cache.json"
        legacy_cached = {
            "available": True,
            "mode": "chatgpt_official",
            "plan_type": "plus",
            "primary": {"used_percent": 10, "remaining_percent": 90, "window_minutes": 300, "resets_at": 1800000000},
            "secondary": {"used_percent": 40, "remaining_percent": 60, "window_minutes": 10080, "resets_at": 1800500000},
            "reset_credits_available": 1,
            "fetched_at": int(time.time()) - 10,
        }
        cache_path.write_text(json.dumps(legacy_cached), encoding="utf-8")
        self.client._quota_cache_path = cache_path
        self.client._quota_cache = None
        self.client._load_quota_disk_cache()
        self.assertIsNone(self.client._quota_cache)

        cached = {**legacy_cached, "account_id": "default"}
        cache_path.write_text(json.dumps(cached), encoding="utf-8")
        self.client._quota_cache = None
        self.client._load_quota_disk_cache()

        # Fresh disk cache returns immediately without calling live RPC.
        with mock.patch.object(self.client, "_fetch_rate_limits_live") as live_fetch:
            q = self.client.get_rate_limits(force=False)
            self.assertEqual(q["primary"]["remaining_percent"], 90)
            self.assertEqual(q["secondary"]["remaining_percent"], 60)
            live_fetch.assert_not_called()

        # Telemetry snapshot includes cached quota for zero-CLS instant rendering.
        snap = self.client.get_telemetry(limit=5)
        self.assertEqual(snap["quota"]["primary"]["remaining_percent"], 90)

    def test_quota_refreshes_live_when_disabled_expired_or_stale_and_updates_account_pool(self) -> None:
        now = int(time.time())
        self.client.set_prefs({"codex_enabled": False})
        stale_resets = now - 3600
        self.client._quota_cache = (
            time.monotonic() - 10,
            {
                "available": True,
                "account_id": "default",
                "mode": "chatgpt_official",
                "plan_type": "plus",
                "primary": {"used_percent": 22, "remaining_percent": 78, "window_minutes": 300, "resets_at": stale_resets},
                "secondary": {"used_percent": 81, "remaining_percent": 19, "window_minutes": 10080, "resets_at": now + 3 * 86400},
                "reset_credits_available": 1,
                "fetched_at": stale_resets - 60,
            },
        )
        fresh_rpc = {
            "rateLimits": {
                "planType": "plus",
                "primary": {"usedPercent": 5, "windowDurationMins": 300, "resetsAt": now + 5 * 3600},
                "secondary": {"usedPercent": 81, "windowDurationMins": 10080, "resetsAt": now + 3 * 86400},
            },
            "rateLimitResetCredits": {"availableCount": 1},
            "ordinaryUsageAllowed": True,
        }
        with (
            mock.patch.object(self.client, "ensure_started"),
            mock.patch.object(self.client, "_request", return_value=fresh_rpc) as rpc,
        ):
            # Even with global codex_enabled=False and force=False, an expired 5h window refreshes live synchronously.
            live = self.client.get_rate_limits(force=False)
            self.assertEqual(rpc.call_count, 1)
            self.assertEqual(live["primary"]["remaining_percent"], 95)
            self.assertEqual(live["primary"]["resets_at"], now + 5 * 3600)
            self.assertEqual(live["quota_guard"]["reason"], "codex_disabled")

            # Active account runtime in account_pool is updated immediately with the fresh reading.
            pool = self.client.get_accounts_status()
            active = next(a for a in pool["accounts"] if a["is_active"])
            self.assertEqual(active["primary_remaining_percent"], 95)
            self.assertEqual(active["resets_at"], now + 5 * 3600)
            self.assertGreaterEqual(active["last_checked_at"], now - 2)

            # Severely stale cache (>= 120s old, e.g. 12h) also refreshes live synchronously.
            self.client._quota_cache = (
                time.monotonic() - 12 * 3600,
                {**live, "fetched_at": now - 12 * 3600},
            )
            refreshed = self.client.get_rate_limits(force=False)
            self.assertEqual(rpc.call_count, 2)
            self.assertGreaterEqual(refreshed["fetched_at"], now)


class TestMcpFramingAndApps(unittest.TestCase):
    def test_all_tools_declare_open_world_hint(self) -> None:
        execution_tools = {
            "codex-ask", "codex-run-task", "codex-start-task",
            "codex-review", "codex-generate-image",
        }
        env = os.environ.copy()
        env.pop("CODEX_OPEN_WORLD_HINT", None)
        for enabled in (False, True):
            if enabled:
                env["CODEX_OPEN_WORLD_HINT"] = "1"
            with self.subTest(enabled=enabled):
                output = subprocess.check_output(
                    [
                        sys.executable, "-c",
                        "import json, run_server; print(json.dumps(run_server.TOOLS))",
                    ],
                    cwd=MCP_DIR, env=env, text=True,
                )
                tools = json.loads(output)
                self.assertEqual(
                    {tool["name"] for tool in tools}, {tool["name"] for tool in run_server.TOOLS},
                )
                for tool in tools:
                    with self.subTest(tool=tool["name"]):
                        self.assertIs(
                            tool["annotations"]["openWorldHint"],
                            enabled and tool["name"] in execution_tools,
                        )

    def test_example_config_approves_all_server_tools(self) -> None:
        config = json.loads((MCP_DIR / "examples" / "mcp_config.json").read_text(encoding="utf-8"))
        self.assertEqual(set(config["mcpServers"]), {run_server.SERVER_INFO["name"]})
        self.assertEqual(
            config["mcpServers"][run_server.SERVER_INFO["name"]]["tools"],
            {tool["name"]: {"approval_mode": "approve"} for tool in run_server.TOOLS},
        )

    def test_initialize_tools_and_resources(self) -> None:
        dummy_client = mock.MagicMock()
        init_res = run_server.handle_message(
            dummy_client,
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
        )
        self.assertEqual(init_res["protocolVersion"], "2025-03-26")
        self.assertEqual(init_res["serverInfo"]["name"], "agy-codex-hub")
        self.assertEqual(init_res["serverInfo"]["version"], codex_client.__version__)
        self.assertEqual(init_res["capabilities"], {"tools": {}, "resources": {}})

        tools_res = run_server.handle_message(
            dummy_client,
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        )
        by_name = {tool["name"]: tool for tool in tools_res["tools"]}
        self.assertEqual(
            list(by_name),
            [
                "codex-route",
                "codex-list-models",
                "codex-ask",
                "codex-run-task",
                "codex-start-task",
                "codex-dispatch-wave",
                "codex-wave-status",
                "codex-review",
                "codex-generate-image",
                "codex-task-status",
                "codex-cancel-task",
                "codex-manage-threads",
                "agy-codex-open-monitor",
                "agy-codex-open-status",
                "agy-codex-app-get-telemetry",
                "agy-codex-app-clear-telemetry",
                "agy-codex-app-health",
                "codex-app-quota",
                "codex-use-reset-credit",
                "codex-app-consume-reset-credit",
                "agy-codex-app-get-prefs",
                "agy-codex-app-set-prefs",
                "agy-codex-app-check-update",
                "agy-codex-app-apply-update",
                "codex-app-tibo-status",
                "codex-app-tibo-dismiss",
                "agy-codex-app-adopt-session",
                "codex-app-accounts-status",
                "codex-app-accounts-import",
                "codex-app-accounts-switch",
                "codex-app-accounts-remove",
                "codex-app-global-rules",
                "codex-app-pi-agent",
                "codex-app-warmup",
                "agy-codex-app-quota-decisions",
                "agy-codex-app-resolve-quota-decision",
                "agy-codex-resolve-quota-decision",
                "agy-codex-build-decision-card",
                "agy-codex-agents",
                "agy-codex-profiles",
                "agy-codex-app-launch-skill",
                "agy-codex-app-playbook",
                "codex-app-models",
                "codex-app-threads",
                "agy-app-overview",
                "agy-app-refresh-quota",
                "agy-app-switch-account",
                "agy-app-set-auto-switch",
                "agy-app-remove-account",
                "agy-app-oauth-login",
                "agy-app-warmup",
                "agy-remote-status",
                "agy-remote-switch",
            ],
        )
        self.assertNotIn("_meta", by_name["codex-ask"])
        self.assertNotIn("_meta", by_name["codex-run-task"])
        self.assertNotIn("_meta", by_name["codex-start-task"])
        self.assertNotIn("_meta", by_name["codex-task-status"])
        self.assertEqual(by_name["agy-codex-open-monitor"]["_meta"]["ui"]["resourceUri"], run_server.DASHBOARD_URI)
        self.assertEqual(
            by_name["agy-codex-open-monitor"]["_meta"]["com.google.antigravity/ui"]["entrypoints"],
            [{"type": "global", "title": "AGY-Codex Hub"}],
        )
        self.assertEqual(by_name["agy-codex-open-status"]["_meta"]["ui"]["resourceUri"], run_server.SIDEBAR_URI)
        self.assertEqual(
            by_name["agy-codex-open-status"]["_meta"]["com.google.antigravity/ui"]["entrypoints"],
            [{"type": "aux_pane", "title": "AGY-Codex Status"}],
        )
        self.assertEqual(by_name["agy-codex-app-get-telemetry"]["_meta"]["ui"]["visibility"], ["app"])
        self.assertEqual(by_name["agy-codex-app-clear-telemetry"]["_meta"]["ui"]["visibility"], ["app"])
        self.assertEqual(by_name["codex-app-quota"]["_meta"]["ui"]["visibility"], ["app"])
        self.assertNotIn("_meta", by_name["codex-use-reset-credit"])
        for name in (
            "codex-app-consume-reset-credit",
            "agy-codex-app-get-prefs",
            "agy-codex-app-set-prefs",
            "agy-codex-app-launch-skill",
            "agy-codex-app-playbook",
            "agy-codex-app-check-update",
            "agy-codex-app-apply-update",
            "codex-app-tibo-status",
            "codex-app-tibo-dismiss",
            "agy-codex-app-adopt-session",
            "codex-app-accounts-status",
            "codex-app-accounts-import",
            "codex-app-accounts-switch",
            "codex-app-accounts-remove",
            "agy-codex-app-quota-decisions",
            "agy-codex-app-resolve-quota-decision",
            "agy-app-overview",
            "agy-app-refresh-quota",
            "agy-app-switch-account",
            "agy-app-set-auto-switch",
            "agy-app-remove-account",
            "agy-app-oauth-login",
            "codex-app-pi-agent",
            "codex-app-warmup",
        ):
            self.assertEqual(by_name[name]["_meta"]["ui"]["visibility"], ["app"])
            self.assertFalse(by_name[name]["inputSchema"]["additionalProperties"])
        self.assertEqual(
            set(by_name["agy-codex-app-set-prefs"]["inputSchema"]["properties"]),
            {
                "execution_engine", "stage_bindings", "sidebar_engine_visibility",
                "default_profile", "collaboration_intensity", "default_autonomy", "quota_elasticity",
                "profile_model_overrides",
                "mode", "manual_model", "manual_reasoning_effort", "auto_primary_model",
                "auto_review_model", "auto_effort_by_stage", "block_high_cost_models",
                "auto_check_update", "dismissed_update_version", "sidebar_default_view", "quota_guard_5h_min_remaining_percent",
                "tibo_monitor_enabled", "slim_codex_runtime", "account_rotation_enabled", "account_auto_resume_after_switch", "account_proactive_earliest_reset", "codex_accounts",
                "daily_warmup",
                "orchestration_note", "reset_credit_policy", "quota_exhausted_behavior",
                "handback_wrapup_owner", "codex_wrapup_reserve_percent",
                "codex_enabled", "codex_account_id", "session_key", "reset_session_override",
            },
        )
        set_prefs_schema = by_name["agy-codex-app-set-prefs"]["inputSchema"]["properties"]
        self.assertEqual(set(set_prefs_schema["auto_effort_by_stage"]["properties"]), {"plan", "execute", "review"})
        self.assertEqual(set_prefs_schema["codex_enabled"], {"type": "boolean"})
        self.assertEqual(set_prefs_schema["account_auto_resume_after_switch"], {"type": "boolean"})
        self.assertEqual(set_prefs_schema["account_proactive_earliest_reset"], {"type": "boolean"})
        self.assertEqual(set_prefs_schema["session_key"], {"type": "string"})
        self.assertEqual(set_prefs_schema["reset_session_override"], {"type": "boolean"})
        self.assertEqual(set_prefs_schema["quota_exhausted_behavior"], {
            "type": "string", "enum": ["auto_handback", "wait_for_reset", "ask_user"],
        })
        ask_schema = by_name["codex-ask"]["inputSchema"]
        self.assertFalse(ask_schema["additionalProperties"])
        self.assertNotIn("prompt", ask_schema.get("required", []))
        self.assertEqual(ask_schema["properties"]["prompt"], {"type": "string", "minLength": 1})
        self.assertEqual(ask_schema["properties"]["blind_plan"]["default"], False)
        self.assertEqual(ask_schema["properties"]["user_request"]["minLength"], 1)
        self.assertEqual(ask_schema["properties"]["context_paths"]["maxItems"], 32)
        self.assertEqual(ask_schema["properties"]["constraints"]["maxItems"], 20)
        consume_schema = by_name["codex-app-consume-reset-credit"]["inputSchema"]
        self.assertEqual(consume_schema["properties"]["expected_account_id"], {"type": "string"})
        self.assertFalse(consume_schema["additionalProperties"])
        session_key_schema = {"type": "string"}
        self.assertEqual(by_name["agy-codex-app-get-prefs"]["inputSchema"]["properties"], {
            "session_key": session_key_schema,
        })
        for name in ("codex-list-models", "codex-app-models"):
            schema = by_name[name]["inputSchema"]
            self.assertEqual(schema["properties"], {
                "session_key": session_key_schema,
                "policy_only": {
                    "type": "boolean", "default": False,
                    "description": "Return preferences and routing policy without starting Codex or fetching live quota or models.",
                },
            })
            self.assertNotIn("policy_only", schema.get("required", []))
        self.assertEqual(by_name["agy-codex-open-status"]["inputSchema"]["properties"], {
            "session_key": session_key_schema,
            "adopt_session_key": session_key_schema,
            "enable_codex": {"type": "boolean"},
        })
        self.assertEqual(by_name["codex-app-quota"]["inputSchema"]["properties"], {
            "force": {"type": "boolean", "default": False},
            "session_key": session_key_schema,
        })
        telemetry_schema = by_name["agy-codex-app-get-telemetry"]["inputSchema"]["properties"]
        self.assertEqual(telemetry_schema["session_key"], session_key_schema)
        self.assertEqual(telemetry_schema["session_only"], {"type": "boolean", "default": False})
        for flag in ("auto_resolve_session", "select_session"):
            self.assertEqual(telemetry_schema[flag], {"type": "boolean", "default": False})
        for name in ("codex-ask", "codex-run-task", "codex-start-task", "codex-review", "codex-generate-image"):
            schema = by_name[name]["inputSchema"]
            self.assertEqual(schema["properties"]["session_key"], {"type": "string"})
            self.assertNotIn("session_key", schema.get("required", []))
        for app_name, public_name in (("codex-app-models", "codex-list-models"), ("codex-app-threads", "codex-manage-threads")):
            self.assertEqual(by_name[app_name]["_meta"]["ui"]["visibility"], ["app"])
            self.assertEqual(by_name[app_name]["inputSchema"], by_name[public_name]["inputSchema"])

        res_list = run_server.handle_message(
            dummy_client,
            {"jsonrpc": "2.0", "id": 3, "method": "resources/list", "params": {}},
        )
        uris = [r["uri"] for r in res_list["resources"]]
        self.assertEqual(uris, [run_server.SIDEBAR_URI, run_server.DASHBOARD_URI])
        self.assertEqual([r["name"] for r in res_list["resources"]], ["AGY-Codex Status", "AGY-Codex Hub"])

    def test_app_tools_dispatch_and_format_output(self) -> None:
        client = mock.Mock()
        client.list_models.return_value = {"models": [], "configured_default_model": "test-model"}
        client.manage_threads.return_value = {"action": "close", "closed": True}
        client.run_doctor.return_value = {"ok": True, "protocol": "codex app-server --stdio", "auth_mode": "chatgpt_official"}
        client.get_rate_limits.return_value = {
            "available": True,
            "primary": {"remaining_percent": 95, "used_percent": 5, "window_minutes": 300},
            "secondary": {"remaining_percent": 66, "used_percent": 34, "window_minutes": 10080},
        }
        for name, arguments, data, header in (
            ("codex-app-models", {}, client.list_models.return_value, "[Codex Default Model: test-model"),
            ("codex-app-threads", {"action": "close", "thread_id": "th-1"}, client.manage_threads.return_value,
             "[Codex Threads Action: close]"),
            ("agy-codex-app-health", {}, client.run_doctor.return_value, "[Codex Health: OK | Protocol: codex app-server --stdio"),
            ("codex-app-quota", {"force": True}, client.get_rate_limits.return_value, "[Codex Quota | 5h Remaining: 95% | Weekly Remaining: 66%]"),
        ):
            with self.subTest(name=name):
                result = run_server.handle_message(client, {
                    "method": "tools/call", "params": {"name": name, "arguments": arguments},
                })
                self.assertEqual(result["structuredContent"], data)
                self.assertTrue(result["content"][0]["text"].startswith(header))
        client.list_models.assert_called_once_with(session_key=None, policy_only=False)
        client.manage_threads.assert_called_once_with(action="close", thread_id="th-1")
        client.run_doctor.assert_called_once_with()
        client.get_rate_limits.assert_called_once_with(force=True, session_key=None)

    def test_model_tools_validate_policy_only_before_sidebar_binding_or_dispatch(self) -> None:
        client = mock.Mock()
        with mock.patch.object(run_server, "_record_sidebar_binding") as bind:
            for tool in ("codex-list-models", "codex-app-models"):
                for value in ("false", 0, 1, None, [], {}):
                    with self.subTest(tool=tool, value=value):
                        args = {"session_key": "chat:policy", "policy_only": value}
                        with self.assertRaisesRegex(ValueError, "Parameter 'policy_only' must be a boolean"):
                            run_server._call_tool(client, tool, args)
                        bind.assert_not_called()
                        client.record_last_bound_session.assert_not_called()
                        client.list_models.assert_not_called()

    def test_preference_and_reset_credit_tools_dispatch(self) -> None:
        client = mock.Mock()
        key = "chat:one"
        patch = {"auto_effort_by_stage": {"plan": "high"}, "codex_enabled": False}
        for name, args, call in (
            ("codex-list-models", {"session_key": key}, mock.call.list_models(session_key=key, policy_only=False)),
            ("codex-app-models", {"session_key": key}, mock.call.list_models(session_key=key, policy_only=False)),
            ("agy-codex-app-get-prefs", {}, mock.call.get_prefs(session_key=None)),
            ("agy-codex-app-get-prefs", {"session_key": f" {key} "}, mock.call.get_prefs(session_key=key)),
            (
                "agy-codex-app-set-prefs", {"mode": "manual"},
                mock.call.set_prefs({"mode": "manual"}, session_key=None, reset_session_override=False),
            ),
            (
                "agy-codex-app-set-prefs", {**patch, "session_key": key, "reset_session_override": False},
                mock.call.set_prefs(patch, session_key=key, reset_session_override=False),
            ),
            (
                "agy-codex-app-set-prefs", {"session_key": key, "reset_session_override": True},
                mock.call.set_prefs({}, session_key=key, reset_session_override=True),
            ),
            (
                "codex-use-reset-credit",
                {"dry_run": True, "reason": "Check first"},
                mock.call.use_reset_credit(dry_run=True, reason="Check first"),
            ),
            (
                "codex-app-consume-reset-credit",
                {"credit_id": "credit-1", "idempotency_key": "request-1", "expected_account_id": "account-a"},
                mock.call.consume_reset_credit(
                    credit_id="credit-1", idempotency_key="request-1", expected_account_id="account-a",
                ),
            ),
        ):
            with self.subTest(name=name):
                client.reset_mock()
                payload = {"ok": True, "mode": "manual", "outcome": "reset"}
                getattr(client, call[0]).return_value = payload
                result = run_server.handle_message(client, {
                    "method": "tools/call", "params": {"name": name, "arguments": args},
                })
                if name in {"agy-codex-app-get-prefs", "agy-codex-app-set-prefs"}:
                    payload = {**payload, "routing_policy": run_server.get_routing_policy()}
                self.assertEqual(result["structuredContent"], payload)
                calls = [mock.call.record_last_bound_session(key), call] if name == "codex-list-models" else [call]
                self.assertEqual(client.mock_calls, calls)

    def test_preference_tools_reject_invalid_scope_and_reset_arguments(self) -> None:
        client = mock.Mock()
        key = "chat:one"
        cases = [
            (tool, {"session_key": value}, "session_key")
            for tool in ("codex-list-models", "codex-app-models", "agy-codex-app-get-prefs", "agy-codex-open-status", "agy-codex-app-set-prefs")
            for value in (None, False, 1, [], "", "bad/key")
        ] + [
            ("agy-codex-app-set-prefs", {field: value, "session_key": key}, "must be a boolean")
            for field in ("codex_enabled", "reset_session_override")
            for value in (None, 0, 1, "true", [])
        ] + [
            ("agy-codex-app-set-prefs", {"scope_cwd": "."}, "Unknown preference: scope_cwd"),
            ("agy-codex-app-set-prefs", {"reset_session_override": True}, "requires session_key"),
            (
                "agy-codex-app-set-prefs", {"session_key": key, "reset_session_override": True, "codex_enabled": False},
                "no preference updates",
            ),
        ]
        for name, arguments, error in cases:
            with self.subTest(name=name, arguments=arguments):
                result = run_server.handle_message(client, {
                    "method": "tools/call", "params": {"name": name, "arguments": arguments},
                })
                self.assertTrue(result["isError"])
                self.assertIn(error, result["content"][0]["text"])
        self.assertEqual(client.mock_calls, [])

    def test_tool_boolean_options_reject_non_booleans_before_dispatch(self) -> None:
        cases = (
            ("codex-ask", "ask", "allow_high_cost_model", {"prompt": "Check", "model": "gpt-6.2-astra"}),
            ("codex-run-task", "run_task", "allow_high_cost_model", {"prompt": "Check", "cwd": "."}),
            ("codex-start-task", "start_task", "allow_high_cost_model", {"prompt": "Check", "cwd": "."}),
            ("codex-review", "review", "allow_high_cost_model", {"cwd": ".", "acceptance_criteria": "Check"}),
            ("codex-generate-image", "generate_image", "allow_high_cost_model", {"prompt": "Check", "cwd": "."}),
            ("codex-use-reset-credit", "use_reset_credit", "dry_run", {}),
            ("codex-app-quota", "get_rate_limits", "force", {}),
        )
        for tool, method, key, arguments in cases:
            for value in ("false", 0, None, False, True):
                with self.subTest(tool=tool, value=value):
                    client = mock.Mock()
                    client.run_with_handoff = lambda _tool, runner, **_kwargs: runner()
                    operation = getattr(client, method)
                    operation.return_value = {}
                    result = run_server.handle_message(client, {
                        "method": "tools/call",
                        "params": {"name": tool, "arguments": {**arguments, key: value}},
                    })
                    if isinstance(value, bool):
                        self.assertNotIn("isError", result)
                        operation.assert_called_once()
                        self.assertIs(operation.call_args.kwargs[key], value)
                    else:
                        self.assertTrue(result["isError"])
                        self.assertIn(f"Parameter '{key}' must be a boolean", result["content"][0]["text"])
                        self.assertEqual(client.mock_calls, [])

    def test_doctor_cli_prints_json_and_returns_health_status(self) -> None:
        for ok in (True, False):
            with (
                self.subTest(ok=ok),
                mock.patch.object(sys, "argv", ["run_server.py", "--doctor"]),
                mock.patch.object(run_server, "CodexAppServerClient") as client_class,
                redirect_stdout(StringIO()) as output,
            ):
                report = {"ok": ok, "model_count": int(ok)}
                client_class.return_value.run_doctor.return_value = report
                self.assertEqual(run_server.main(), 0 if ok else 1)
                self.assertEqual(json.loads(output.getvalue()), report)
                client_class.return_value.run_doctor.assert_called_once_with()

    def test_resources_read_and_structured_content(self) -> None:
        dummy_client = mock.MagicMock()
        dummy_client.run_with_handoff = lambda _tool, runner, **_kwargs: runner()
        dummy_client.ask.return_value = {
            "status": "completed",
            "thread_id": "th-9",
            "model": "gpt-6.1-sol",
            "reasoning_effort": "low",
            "sandbox": "readOnly",
            "text": "OK",
        }

        call_res = run_server.handle_message(
            dummy_client,
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "codex-ask", "arguments": {"prompt": "hi"}}},
        )
        self.assertIn("structuredContent", call_res)
        self.assertEqual(call_res["structuredContent"]["model"], "gpt-6.1-sol")
        self.assertIn("gpt-6.1-sol", call_res["content"][0]["text"].splitlines()[0])

        card_read = run_server.handle_message(
            dummy_client,
            {"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": run_server.CARD_URI}},
        )
        self.assertEqual(card_read["contents"][0]["mimeType"], run_server.MIME_MCP_APP)
        self.assertIn("<!doctype html>", card_read["contents"][0]["text"].lower())


class TestGovernanceExtensions(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {
            "CODEX_TELEMETRY_FILE": str(Path(self.tmp) / "telemetry.jsonl"),
            "CODEX_QUOTA_DECISIONS_DB": str(Path(self.tmp) / "decisions.db"),
        }))
        self.client = codex_client.CodexAppServerClient(sys.executable)
        self.client.set_prefs({"codex_enabled": True})
        self.addCleanup(self.client.shutdown)

    def _init_git_repo(self, root: Path) -> None:
        def git(*args: str) -> None:
            subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)

        git("init")
        git("config", "core.autocrlf", "false")
        git("config", "commit.gpgsign", "false")
        git("config", "user.email", "test@example.com")
        git("config", "user.name", "CodexMCP Test")
        (root / "backend").mkdir()
        (root / "frontend").mkdir()
        (root / "backend" / "api.py").write_text("v = 1\n", encoding="utf-8")
        (root / "frontend" / "app.ts").write_text("export const x = 1;\n", encoding="utf-8")
        git("add", ".")
        _set_fixture_git_head(root)

    def test_scoped_git_delta_filters_parallel_edits_and_flags_forbidden(self) -> None:
        from codex_mcp.git_audit import collect_review_context, compute_git_delta, get_git_status_map, paths_overlap

        root = Path(self.tmp) / "repo"
        root.mkdir()
        self._init_git_repo(root)

        self.assertFalse(paths_overlap(["backend/"], ["frontend/"]))
        self.assertTrue(paths_overlap(["backend/"], ["backend/api.py"]))
        self.assertTrue(paths_overlap(None, ["frontend/"]))

        before = get_git_status_map(str(root))
        (root / "backend" / "api.py").write_text("v = 2\n", encoding="utf-8")
        (root / "frontend" / "app.ts").write_text("export const x = 2;\n", encoding="utf-8")
        (root / "backend" / "new_helper.py").write_text("def ok(): return True\n", encoding="utf-8")

        delta = compute_git_delta(
            str(root),
            before,
            allowed_paths=["backend/"],
            forbidden_paths=["frontend/"],
        )
        changed_paths = [c["path"] for c in delta["changed_files"]]
        self.assertIn("backend/api.py", changed_paths)
        self.assertIn("backend/new_helper.py", changed_paths)
        self.assertEqual([v["path"] for v in delta["scope_violations"]], ["frontend/app.ts"])

        # Parallel case: frontend edited outside allowed_paths without being in forbidden_paths
        delta_parallel = compute_git_delta(str(root), before, allowed_paths=["backend/"])
        self.assertEqual([c["path"] for c in delta_parallel["changed_files"]], ["backend/api.py", "backend/new_helper.py"])
        self.assertEqual([c["path"] for c in delta_parallel["out_of_scope_changes"]], ["frontend/app.ts"])
        self.assertEqual(delta_parallel["scope_violations"], [])

        # collect_review_context includes untracked file preview
        ctx = collect_review_context(str(root), paths=["backend/"])
        self.assertTrue(ctx["is_git_repo"])
        self.assertIn("backend/api.py", ctx["diff_text"])
        self.assertEqual([u["path"] for u in ctx["untracked_files"]], ["backend/new_helper.py"])
        self.assertIn("def ok()", ctx["untracked_files"][0]["preview"])

    def test_review_context_collects_staged_and_unstaged_diff_with_or_without_head(self) -> None:
        from codex_mcp.git_audit import collect_review_context

        for has_head in (True, False):
            with self.subTest(has_head=has_head):
                root = Path(self.tmp) / ("with-head" if has_head else "unborn")
                root.mkdir()

                def git(*args: str) -> None:
                    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)

                if has_head:
                    self._init_git_repo(root)
                else:
                    git("init")
                    (root / "backend").mkdir()
                    (root / "frontend").mkdir()
                    (root / "backend" / "api.py").write_text("v = 1\n", encoding="utf-8")
                    (root / "frontend" / "app.ts").write_text("export const x = 1;\n", encoding="utf-8")
                    git("add", ".")
                (root / "backend" / "api.py").write_text("v = 2\n", encoding="utf-8")
                git("add", "backend/api.py")
                (root / "frontend" / "app.ts").write_text("export const x = 3;\n", encoding="utf-8")

                context = collect_review_context(str(root))
                self.assertIn("+v = 2", context["diff_text"])
                self.assertIn("+export const x = 3;", context["diff_text"])
                self.assertIn("# Staged Diff", context["diff_text"])
                self.assertIn("# Unstaged Diff", context["diff_text"])
                self.assertIn("backend/api.py", context["diff_stat"])
                self.assertIn("frontend/app.ts", context["diff_stat"])
                scoped = collect_review_context(str(root / "backend"), paths=["backend/"])
                self.assertIn("+v = 2", scoped["diff_text"])
                self.assertNotIn("frontend/app.ts", scoped["diff_text"])
                if has_head:
                    (root / "backend" / "api.py").write_text("v = 1\n", encoding="utf-8")
                    combined = collect_review_context(str(root), paths=["backend/"])
                    self.assertIn("MM backend/api.py", combined["status_lines"])
                    staged, unstaged = combined["diff_text"].split("# Unstaged Diff\n")
                    self.assertIn("# Staged Diff\n", staged)
                    self.assertIn("-v = 1\n+v = 2", staged)
                    self.assertIn("-v = 2\n+v = 1", unstaged)
                    explicit = collect_review_context(str(root), base_ref="HEAD", paths=["backend/"])
                    self.assertEqual(explicit["diff_text"], "")

    def test_review_context_rejects_invalid_explicit_base_ref(self) -> None:
        from codex_mcp.git_audit import collect_review_context

        root = Path(self.tmp) / "repo"
        root.mkdir()
        self._init_git_repo(root)
        invalid_ref = "missing-review-base"
        with self.assertRaisesRegex(ValueError, f"base_ref '{invalid_ref}'"):
            collect_review_context(str(root), base_ref=invalid_ref)

    def test_scope_comparisons_fold_case_on_windows(self) -> None:
        from codex_mcp import git_audit

        for system, expected in (("nt", True), ("posix", False)):
            with self.subTest(system=system), mock.patch.object(git_audit, "os") as platform:
                platform.name = system
                self.assertEqual(git_audit.paths_overlap(["backend/"], ["BACKEND/"]), expected)
                self.assertEqual(git_audit.paths_overlap(["backend/*.py"], ["BACKEND\\api.py"]), expected)
                self.assertEqual(git_audit.match_path_rule("BACKEND/api.py", "backend/"), expected)
                self.assertEqual(git_audit.match_path_rule("BACKEND/API.PY", "backend/*.py"), expected)
                self.assertFalse(git_audit.paths_overlap(["backend/"], ["frontend/"]))

    def test_review_context_does_not_open_symlinks_or_paths_resolved_outside_repo(self) -> None:
        from codex_mcp.git_audit import collect_review_context

        root = Path(self.tmp).resolve() / "repo"
        root.mkdir()
        self._init_git_repo(root)
        outside = root.with_name("outside.txt")
        direct_link = root / "direct-link.txt"
        escaped_child = root / "backend" / "escaped.txt"
        ordinary = root / "ordinary.txt"
        for path in (outside, direct_link, escaped_child, ordinary):
            path.write_text("fixture contents", encoding="utf-8")
        path_open = Path.open
        path_resolve = Path.resolve
        path_is_symlink = Path.is_symlink

        def open_checked(path, *args, **kwargs):
            if path in (direct_link, escaped_child, outside):
                self.fail(f"Review attempted to open a skipped path: {path}")
            return path_open(path, *args, **kwargs)

        def resolve_fixture(path, *args, **kwargs):
            return outside if path == escaped_child else path_resolve(path, *args, **kwargs)

        def is_symlink_fixture(path):
            return path == direct_link or path_is_symlink(path)

        with (
            mock.patch.object(Path, "open", open_checked),
            mock.patch.object(Path, "resolve", resolve_fixture),
            mock.patch.object(Path, "is_symlink", is_symlink_fixture),
        ):
            context = collect_review_context(str(root))

        previews = {item["path"]: item["preview"] for item in context["untracked_files"]}
        self.assertEqual(previews, {
            "backend/escaped.txt": "[symlink skipped]",
            "direct-link.txt": "[symlink skipped]",
            "ordinary.txt": "fixture contents",
        })

    def test_model_guard_locks_primary_and_warns_quota_without_downgrading_effort(self) -> None:
        self.client._quota_cache = (
            time.monotonic(),
            {
                "available": True,
                "mode": "chatgpt_official",
                "primary": {"used_percent": 85, "remaining_percent": 15, "resets_at": "2026-12-03T15:00:00Z"},
                "secondary": {"used_percent": 40, "remaining_percent": 60},
            },
        )
        captured: dict[str, object] = {}

        def fake_turn(**kwargs):
            captured.update(kwargs)
            return {
                "status": "completed",
                "thread_id": "th-sol",
                "model": kwargs["model"],
                "reasoning_effort": kwargs["reasoning_effort"],
                "sandbox": kwargs["sandbox"],
                "cwd": kwargs["cwd"],
                "text": "ok",
                "duration_ms": 50,
            }

        with mock.patch.object(self.client, "_execute_turn", side_effect=fake_turn):
            # Astra is usable by default (no high-cost guard block)
            res_astra = self.client.ask(prompt="Check", model="gpt-6.3-astra", cwd=self.tmp)
            self.assertEqual(res_astra["model"], "gpt-6.3-astra")

            res = self.client.ask(prompt="Hard check", reasoning_effort="high", cwd=self.tmp)
            self.assertEqual(captured["model"], "gpt-6.2-sol")
            self.assertEqual(captured["reasoning_effort"], "high")
            self.assertEqual(res["quota_warning"]["used_percent"], 85)

            # Optional env-configured high-cost guard still enforces when explicitly enabled
            self.client.set_prefs({"block_high_cost_models": True})
            with mock.patch.dict(os.environ, {"CODEX_HIGH_COST_MODELS": "legacy-expensive"}):
                with self.assertRaisesRegex(ValueError, "Plus 5h quota guard"):
                    self.client.ask(prompt="Blocked", model="legacy-expensive", cwd=self.tmp)
                res_override = self.client.ask(
                    prompt="Explicit override",
                    model="legacy-expensive",
                    reasoning_effort="xhigh",
                    allow_high_cost_model=True,
                    cwd=self.tmp,
                )
                self.assertEqual(res_override["model"], "legacy-expensive")
                self.assertEqual(res_override["reasoning_effort"], "xhigh")

    def test_disjoint_allowed_paths_parallel_writes_and_overlap_rejection(self) -> None:
        started = threading.Event()
        release = threading.Event()

        def slow_turn(**kwargs):
            started.set()
            release.wait(timeout=5.0)
            return {
                "status": "completed",
                "thread_id": "th-bg",
                "model": kwargs["model"],
                "reasoning_effort": "medium",
                "sandbox": "workspace-write",
                "cwd": kwargs["cwd"],
                "text": "done",
                "duration_ms": 10,
            }

        with mock.patch.object(self.client, "_execute_turn", side_effect=slow_turn):
            t1 = threading.Thread(
                target=lambda: self.client.run_task(
                    prompt="Backend task",
                    cwd=self.tmp,
                    allowed_paths=["backend/"],
                )
            )
            t1.start()
            self.assertTrue(started.wait(timeout=3.0))

            # Overlapping scope must fail fast
            with self.assertRaisesRegex(RuntimeError, "Workspace write conflict"):
                self.client.run_task(
                    prompt="Conflicting backend task",
                    cwd=self.tmp,
                    allowed_paths=["backend/api.py"],
                )

            # Disjoint scope succeeds concurrently
            with mock.patch.object(
                self.client,
                "_execute_turn",
                return_value={
                    "status": "completed",
                    "thread_id": "th-fe",
                    "model": "gpt-6.2-sol",
                    "reasoning_effort": "low",
                    "sandbox": "workspace-write",
                    "cwd": self.tmp,
                    "text": "fe done",
                    "duration_ms": 5,
                },
            ):
                res_fe = self.client.run_task(
                    prompt="Frontend task",
                    cwd=self.tmp,
                    allowed_paths=["frontend/"],
                )
                self.assertEqual(res_fe["text"], "fe done")

            release.set()
            t1.join(timeout=3.0)

    def test_write_lock_is_shared_by_git_root_and_subdirectory(self) -> None:
        root = Path(self.tmp) / "shared-repo"
        root.mkdir()
        self._init_git_repo(root)
        started = threading.Event()
        release = threading.Event()

        def fake_turn(**kwargs):
            if kwargs["prompt"].startswith("Root write"):
                started.set()
                release.wait(timeout=10)
            return {"text": "done"}

        with mock.patch.object(self.client, "_execute_turn", side_effect=fake_turn) as turn:
            with ThreadPoolExecutor(max_workers=1) as pool:
                active = pool.submit(
                    self.client.run_task, prompt="Root write", cwd=str(root), allowed_paths=["backend/"],
                )
                try:
                    self.assertTrue(started.wait(timeout=5))
                    for invoke in (self.client.run_task, self.client.start_task):
                        with self.subTest(tool=invoke.__name__):
                            with self.assertRaisesRegex(RuntimeError, "Workspace write conflict"):
                                invoke(
                                    prompt="Conflicting subdirectory write",
                                    cwd=str(root / "backend"),
                                    allowed_paths=["backend/api.py"],
                                )
                    turn.assert_called_once()
                    disjoint = self.client.run_task(
                        prompt="Disjoint write", cwd=str(root / "frontend"), allowed_paths=["frontend/"],
                    )
                    self.assertEqual(disjoint["text"], "done")
                finally:
                    release.set()
                self.assertEqual(active.result(timeout=5)["text"], "done")
            after_release = self.client.run_task(
                prompt="Write after release", cwd=str(root / "backend"), allowed_paths=["backend/api.py"],
            )
            self.assertEqual(after_release["text"], "done")

    def test_review_parser_fails_closed_without_all_required_fields(self) -> None:
        valid = {"verdict": "pass", "blockers": [], "suggestions": [], "summary": "Checks passed"}
        for text in (
            "",
            "Everything looks good.",
            '{"verdict":"pass","blockers":[',
            json.dumps(valid) + ",",
            "```json\n" + json.dumps(valid) + ",\n```",
            json.dumps({**valid, "summary": float("nan")}),
            json.dumps([valid]),
            *(json.dumps({key: value for key, value in valid.items() if key != missing}) for missing in valid),
            *(json.dumps({**valid, key: value}) for key, value in (
                ("verdict", "maybe"), ("verdict", "PASS"), ("verdict", []),
                ("blockers", None), ("blockers", "none"), ("blockers", {}),
                ("suggestions", None), ("suggestions", "none"), ("suggestions", {}),
                ("summary", None), ("summary", 42), ("summary", ""), ("summary", "  "),
            )),
        ):
            with self.subTest(text=text):
                parsed = self.client._parse_review_response(text)
                self.assertEqual(parsed["verdict"], "fail")
                self.assertFalse(parsed["structured"])

        for text, expected in (
            ("```json\n" + json.dumps(valid) + "\n```", "pass"),
            (json.dumps({**valid, "verdict": "fail"}), "fail"),
            (json.dumps({**valid, "blockers": [{"title": "Regression"}]}), "fail"),
        ):
            with self.subTest(text=text):
                parsed = self.client._parse_review_response(text)
                self.assertEqual(parsed["verdict"], expected)
                self.assertTrue(parsed["structured"])

    def test_codex_review_forces_isolated_thread_and_parses_blockers(self) -> None:
        root = Path(self.tmp) / "rev_repo"
        root.mkdir()
        self._init_git_repo(root)
        (root / "backend" / "api.py").write_text("v = 999\n", encoding="utf-8")

        review_json = (
            '```json\n'
            '{"verdict": "fail", "summary": "发现 1 个挡上线问题", '
            '"blockers": [{"title": "价格计算溢出", "file": "backend/api.py", "trigger": "v=999", "detail": "未校验上限"}], '
            '"suggestions": [{"title": "补充注释", "file": "backend/api.py", "detail": "可读性优化"}]}\n'
            '```'
        )
        captured: dict[str, object] = {}

        def fake_turn(**kwargs):
            captured.update(kwargs)
            return {
                "status": "completed",
                "thread_id": "th-review-fresh",
                "model": kwargs["model"],
                "reasoning_effort": kwargs["reasoning_effort"] or "medium",
                "sandbox": kwargs["sandbox"],
                "cwd": kwargs["cwd"],
                "text": review_json,
                "duration_ms": 80,
            }

        with mock.patch.object(self.client, "_execute_turn", side_effect=fake_turn):
            res = self.client.review(
                cwd=str(root),
                acceptance_criteria="v 必须小于 100",
                reasoning_effort="medium",
                review_round=1,
            )

        self.assertIsNone(captured["thread_id"])
        self.assertEqual(captured["sandbox"], "read-only")
        self.assertEqual(res["verdict"], "fail")
        self.assertEqual(len(res["blockers"]), 1)
        self.assertEqual(len(res["suggestions"]), 1)
        self.assertEqual(res["review_round"], 1)

        with self.assertRaisesRegex(ValueError, "review_round must be 1 or 2"):
            self.client.review(cwd=str(root), acceptance_criteria="check", review_round=3)

        header = run_server._format_tool_output("codex_review", res).splitlines()[0]
        self.assertIn("[Codex Review: FAIL | Round: 1/2 | Blockers: 1 | Suggestions: 1", header)

    def test_codex_generate_image_detects_outputs_and_fallback_hint(self) -> None:
        root = Path(self.tmp) / "img_repo"
        root.mkdir()

        def fake_turn_no_file(**kwargs):
            return {
                "status": "completed",
                "thread_id": "th-img-1",
                "model": kwargs["model"],
                "reasoning_effort": "low",
                "sandbox": "workspace-write",
                "cwd": kwargs["cwd"],
                "text": "当前环境不支持出图",
                "duration_ms": 20,
            }

        with mock.patch.object(self.client, "_execute_turn", side_effect=fake_turn_no_file):
            res = self.client.generate_image(prompt="Minimalist banner", cwd=str(root), purpose="reference")
        self.assertEqual(res["generated_files"], [])
        self.assertIn("image-generator", res["fallback_hint"])

        def fake_turn_with_file(**kwargs):
            (root / "images" / "hero_v1.png").write_bytes(b"\x89PNG\r\n")
            return {
                "status": "completed",
                "thread_id": "th-img-2",
                "model": kwargs["model"],
                "reasoning_effort": "low",
                "sandbox": "workspace-write",
                "cwd": kwargs["cwd"],
                "text": "已生成 images/hero_v1.png",
                "duration_ms": 30,
            }

        with mock.patch.object(self.client, "_execute_turn", side_effect=fake_turn_with_file):
            res2 = self.client.generate_image(prompt="Hero banner", cwd=str(root), purpose="illustration")
        self.assertEqual(res2["generated_files"], ["images/hero_v1.png"])
        self.assertNotIn("fallback_hint", res2)

    def test_mcp_tools_list_exposes_review_and_image_tools(self) -> None:
        tools_res = run_server.handle_message(self.client, {"method": "tools/list"})
        names = {t["name"] for t in tools_res["tools"]}
        self.assertIn("codex-review", names)
        self.assertIn("codex-generate-image", names)

    def test_open_status_and_monitor_return_compact_text_with_full_structured_content(self) -> None:
        call_id = self.client.telemetry.start_call(
            tool="codex_ask",
            model="gpt-6.2-sol",
            reasoning_effort="high",
            sandbox="read-only",
            cwd=self.tmp,
            prompt="Inspect huge payload",
            session_key="chat:compact",
        )
        self.client.telemetry.finish_call(call_id, status="completed", token_usage={"total_tokens": 1234})

        status_res = run_server.handle_message(
            self.client,
            {"method": "tools/call", "params": {"name": "agy-codex-open-status", "arguments": {"session_key": "chat:compact"}}},
        )
        status_text = status_res["content"][0]["text"]
        self.assertEqual(
            status_text,
            "[AGY-Codex Status | Session: chat:compact | Enabled: true | Mode: auto | Active: 0 | Today: 1 | Total: 1 | Tokens: 1234]",
        )
        self.assertNotIn("Inspect huge payload", status_text)
        self.assertEqual(len(status_res["structuredContent"]["history"]), 1)
        self.assertEqual(status_res["structuredContent"]["session_key"], "chat:compact")
        self.assertIn("prefs", status_res["structuredContent"])

        monitor_res = run_server.handle_message(
            self.client,
            {"method": "tools/call", "params": {"name": "agy-codex-open-monitor", "arguments": {}}},
        )
        monitor_text = monitor_res["content"][0]["text"]
        hub_header = "[AGY-Codex Hub | Active: 0 | Today: 1 | Total: 1 | Tokens: 1234]"
        self.assertEqual(monitor_text, hub_header)
        self.assertNotIn("Inspect huge payload", monitor_text)
        self.assertEqual(len(monitor_res["structuredContent"]["history"]), 1)

        telemetry_res = run_server.handle_message(
            self.client,
            {"method": "tools/call", "params": {"name": "agy-codex-app-get-telemetry", "arguments": {}}},
        )
        telemetry_text = telemetry_res["content"][0]["text"]
        self.assertTrue(telemetry_text.startswith(hub_header), telemetry_text)

    def test_bound_structured_content_preserves_history_with_huge_single_record_changed_files(self) -> None:
        huge_files = [{"path": f"packages/workspace_alpha/src/module_{i}/component_{i}.ts", "status": "M"} for i in range(10000)]
        for idx in range(20):
            cid = self.client.telemetry.start_call(
                tool="codex_run_task",
                model="gpt-6.3-astra",
                reasoning_effort="high",
                sandbox="workspace-write",
                cwd=self.tmp,
                prompt=f"大型重构任务 {idx}: " + ("中文描述详情" * 120),
                session_key="chat:huge-files",
            )
            self.client.telemetry.finish_call(
                cid,
                status="completed",
                summary_preview=f"完成模块 {idx}: " + ("验证通过" * 120),
                changed_files=huge_files if idx == 19 else [{"path": "a.py", "status": "M"}],
            )
        raw_snap = self.client.telemetry.get_snapshot(limit=120)
        self.assertEqual(len(raw_snap["history"][0]["changed_files"]), 30)
        self.assertEqual(raw_snap["history"][0]["changed_files_total"], len(huge_files))
        # Also verify _bound_structured_content directly on an uncompacted >512KB payload.
        oversized_payload = {
            **raw_snap,
            "history": [{**raw_snap["history"][0], "changed_files": huge_files}, *raw_snap["history"][1:]],
        }
        raw_bytes = len(json.dumps(oversized_payload, ensure_ascii=False).encode("utf-8"))
        self.assertGreater(raw_bytes, run_server.MAX_STRUCTURED_BYTES)
        bounded = run_server._bound_structured_content(oversized_payload)
        bounded_bytes = len(json.dumps(bounded, ensure_ascii=False).encode("utf-8"))
        self.assertLessEqual(bounded_bytes, run_server.MAX_STRUCTURED_BYTES)
        self.assertTrue(bounded.get("structured_content_truncated"))
        self.assertIsInstance(bounded.get("history"), list)
        self.assertEqual(len(bounded["history"]), 20)
        self.assertLessEqual(len(bounded["history"][0]["changed_files"]), 40)

    def test_codex_open_status_reports_exhaustion_without_blocking_session_activation(self) -> None:
        future_reset = int(time.time()) + 7200
        self.client.account_pool.record_account_quota(
            "default",
            primary_remaining=100,
            primary_used=0,
            secondary_remaining=0,
            resets_at=future_reset,
            secondary_resets_at=future_reset,
            plan_type="plus",
            paused=True,
            reason="weekly_quota_exhausted",
        )
        self.client.set_prefs({"codex_enabled": False})
        self.assertTrue(self.client.is_codex_quota_known_unavailable())

        opened = run_server.handle_message(
            self.client,
            {
                "method": "tools/call",
                "params": {
                    "name": "agy-codex-open-status",
                    "arguments": {"session_key": "chat:no-quota", "enable_codex": True},
                },
            },
        )
        sc = opened["structuredContent"]
        self.assertIs(sc["codex_quota_unavailable"], True)
        self.assertIs(sc["prefs"]["codex_enabled"], True)
        self.assertIs(sc["codex_activated"], True)
        self.assertNotIn("last_activation", sc)
        self.assertIs(self.client.get_last_sidebar_activation()["codex_enabled"], True)
        self.assertIs(self.client.get_prefs()["codex_enabled"], False)

        # Adding a second enabled account clears the informational quota flag.
        second_home = Path(self.tmp) / "codex-acc2"
        second_home.mkdir()
        (second_home / "auth.json").write_text('{"tokens": {"access_token": "tok"}}', encoding="utf-8")
        self.client.set_prefs(
            {
                "codex_accounts": [
                    {"id": "default", "label": "Default", "codex_home": "", "enabled": True, "priority": 1},
                    {"id": "acc-2", "label": "Backup", "codex_home": str(second_home), "enabled": True, "priority": 2},
                ]
            }
        )
        self.assertFalse(self.client.is_codex_quota_known_unavailable())

        enabled = run_server.handle_message(
            self.client,
            {
                "method": "tools/call",
                "params": {
                    "name": "agy-codex-open-status",
                    "arguments": {"session_key": "chat:no-quota", "enable_codex": True},
                },
            },
        )
        sc2 = enabled["structuredContent"]
        self.assertNotIn("codex_quota_unavailable", sc2)
        self.assertTrue(sc2["prefs"]["codex_enabled"])
        self.assertTrue(sc2["codex_activated"])

    def test_open_status_pinned_exhausted_account_and_independent_engine_isolation(self) -> None:
        future_reset = int(time.time()) + 3600
        second_home = Path(self.tmp) / "codex-pinned-b"
        second_home.mkdir()
        (second_home / "auth.json").write_text('{"tokens": {"access_token": "tok-b"}}', encoding="utf-8")
        self.client.set_prefs(
            {
                "codex_accounts": [
                    {"id": "default", "label": "Default Healthy", "codex_home": "", "enabled": True, "priority": 1},
                    {"id": "acc-b", "label": "Pinned B", "codex_home": str(second_home), "enabled": True, "priority": 2},
                ]
            }
        )
        # Global active account ("default") is healthy; pinned account ("acc-b") is weekly exhausted.
        self.client.account_pool.record_account_quota(
            "default",
            primary_remaining=95,
            primary_used=5,
            secondary_remaining=90,
            resets_at=future_reset,
            secondary_resets_at=future_reset,
            plan_type="plus",
            paused=False,
            reason="",
        )
        self.client.account_pool.record_account_quota(
            "acc-b",
            primary_remaining=80,
            primary_used=20,
            secondary_remaining=0,
            resets_at=future_reset,
            secondary_resets_at=future_reset,
            plan_type="plus",
            paused=False,
            reason="",
        )
        self.client.set_prefs({"codex_account_id": "acc-b"}, session_key="chat:pinned-exhausted")
        self.assertFalse(self.client.is_codex_quota_known_unavailable())
        self.assertTrue(self.client.is_codex_quota_known_unavailable(session_key="chat:pinned-exhausted"))

        pinned_res = run_server.handle_message(
            self.client,
            {
                "method": "tools/call",
                "params": {
                    "name": "agy-codex-open-status",
                    "arguments": {"session_key": "chat:pinned-exhausted", "enable_codex": True},
                },
            },
        )
        pinned_sc = pinned_res["structuredContent"]
        pinned_text = pinned_res["content"][0]["text"]
        self.assertIs(pinned_sc["codex_quota_unavailable"], True)
        self.assertIs(pinned_sc["prefs"]["codex_enabled"], True)
        self.assertIs(pinned_sc["codex_activated"], True)
        self.assertIn("CodexQuota: UNAVAILABLE", pinned_text)

        # Even with CODEX_ALLOW_API_KEY=1, a pinned subscription account still reports unavailability,
        # while the unpinned global pool skips subscription exhaustion checks.
        with mock.patch.dict(os.environ, {"CODEX_ALLOW_API_KEY": "1"}):
            self.assertFalse(self.client.is_codex_quota_known_unavailable())
            self.assertTrue(self.client.is_codex_quota_known_unavailable(session_key="chat:pinned-exhausted"))
            pinned_api_res = run_server.handle_message(
                self.client,
                {
                    "method": "tools/call",
                    "params": {
                        "name": "agy-codex-open-status",
                        "arguments": {"session_key": "chat:pinned-exhausted"},
                    },
                },
            )
            self.assertIs(pinned_api_res["structuredContent"]["codex_quota_unavailable"], True)
            self.assertIn("CodexQuota: UNAVAILABLE", pinned_api_res["content"][0]["text"])

        # Independent engine (claude-code on all stages) must not emit Codex QuotaGuard PAUSED or wait_for_reset disposition.
        self.client.account_pool.record_account_quota(
            "default",
            primary_remaining=0,
            primary_used=100,
            secondary_remaining=0,
            resets_at=future_reset,
            secondary_resets_at=future_reset,
            plan_type="plus",
            paused=True,
            reason="5h_quota_low",
        )
        rt = self.client._runtime_for("default")
        with rt.state_lock:
            rt.quota_guard_state = {
                "paused": True,
                "account_id": "default",
                "reason": "5h_quota_low",
                "primary_remaining_percent": 0,
                "resets_at": future_reset,
                "triggered_at": time.time(),
            }
            rt.quota_cache = (
                time.monotonic(),
                {
                    "available": True,
                    "account_id": "default",
                    "fetched_at": time.time(),
                    "primary": {"remaining_percent": 0, "used_percent": 100, "resets_at": future_reset},
                    "secondary": {"remaining_percent": 0, "used_percent": 100, "resets_at": future_reset},
                },
            )
        self.client.set_prefs(
            {
                "codex_enabled": True,
                "execution_engine": "claude-code",
                "quota_exhausted_behavior": "wait_for_reset",
            },
            session_key="chat:indep-engine",
        )
        indep_res = run_server.handle_message(
            self.client,
            {
                "method": "tools/call",
                "params": {
                    "name": "agy-codex-open-status",
                    "arguments": {"session_key": "chat:indep-engine"},
                },
            },
        )
        indep_text = indep_res["content"][0]["text"]
        self.assertNotIn("QuotaGuard: PAUSED", indep_text)
        self.assertNotIn("CodexQuota: UNAVAILABLE", indep_text)
        self.assertNotIn("wait_for_reset", indep_text)


if __name__ == "__main__":
    unittest.main()
