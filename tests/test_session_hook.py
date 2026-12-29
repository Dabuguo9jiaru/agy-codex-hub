import io
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from codex_mcp import prefs, sidebar_state
from examples.hooks.inject_session_key import PASS_THROUGH, SESSION_KEY_TOOLS, process_hook_payload
from examples.hooks.track_conversation import process_pre_invocation_payload


HOOK_DIR = Path(__file__).resolve().parents[1] / "examples" / "hooks"
CONVERSATION_ID = "Session-123._:abc"
SESSION_TOOLS = (
    "codex-route",
    "codex-list-models",
    "codex-ask",
    "codex-run-task",
    "codex-start-task",
    "codex-dispatch-wave",
    "codex-review",
    "codex-generate-image",
    "agy-codex-open-status",
    "agy-codex-resolve-quota-decision",
    "agy-codex-build-decision-card",
    "agy-codex-agents",
    "agy-codex-profiles",
)
REJECTING_TOOLS = (
    "codex-task-status",
    "codex-wave-status",
    "codex-cancel-task",
    "codex-manage-threads",
    "codex-use-reset-credit",
)
CODEX_SERVER_ALIASES = (
    "agy-codex-hub", "agy_codex_hub", "agy-codex-hub_hub", "agy_codex_hub_hub",
    "codex", "codex-dev", "codex-mcp",
    "Agy-Codex-Hub", "Agy-Codex-Hub_Hub", "CODEX", "Codex-Dev", "cOdEx-McP",
)
UNRELATED_SERVERS = ("codex_metrics", "codex-other", "team-codex", "team_codex", "codex_team_codex")
WHITESPACE_IDS = (" abc", "abc ", " abc ", " \tSession-123\r\n", "abc\n")
MISSING = object()


def lazy_call(tool="codex-ask", server="agy-codex-hub", arguments=MISSING):
    args = {"ToolName": tool, "ServerName": server}
    if arguments is not MISSING:
        args["Arguments"] = arguments
    return direct_call("call_mcp_tool", args)


def direct_call(name="codex-ask", args=MISSING):
    tool_call = {"name": name}
    if args is not MISSING:
        tool_call["args"] = args
    return {"conversationId": CONVERSATION_ID, "toolCall": tool_call}


def direct_rewrite(conversation_id=CONVERSATION_ID):
    return {"decision": "allow", "overwrite": {"session_key": conversation_id}}


def lazy_rewrite(arguments=None, conversation_id=CONVERSATION_ID):
    expected_args = {**(arguments or {}), "session_key": conversation_id}
    return {"decision": "allow", "overwrite": {"Arguments": expected_args}}


def lazy_call_with_float_literal(literal):
    payload = lazy_call(arguments={"options": {"scores": ["float-placeholder"]}})
    return json.dumps(payload).replace('"float-placeholder"', literal).encode("utf-8")


class SessionHookPayloadTests(unittest.TestCase):
    def test_exact_allowlist_and_all_session_tools_in_each_call_shape(self):
        self.assertEqual(SESSION_KEY_TOOLS, set(SESSION_TOOLS))
        for tool in SESSION_TOOLS:
            with self.subTest(tool=tool):
                self.assertEqual(process_hook_payload(lazy_call(tool)), lazy_rewrite())
                self.assertEqual(process_hook_payload(direct_call(tool)), direct_rewrite())
                self.assertEqual(
                    process_hook_payload(direct_call(f"mcp_agy-codex-hub_{tool}")), direct_rewrite()
                )

    def test_only_read_and_execution_tools_inherit_root_in_each_call_shape(self):
        child_only = {
            "agy-codex-open-status", "agy-codex-profiles",
            "agy-codex-resolve-quota-decision", "agy-codex-agents",
        }
        root = "Root:123._-"
        args = {"prompt": "hello"}
        for tool in SESSION_TOOLS:
            key = CONVERSATION_ID if tool in child_only else root
            for payload, expected in (
                (lazy_call(tool, arguments=args), lazy_rewrite(args, key)),
                (direct_call(tool), direct_rewrite(key)),
                (direct_call(f"mcp_agy-codex-hub_hub_{tool}"), direct_rewrite(key)),
            ):
                with self.subTest(payload=payload):
                    self.assertEqual(process_hook_payload({**payload, "rootConversationId": root}), expected)

    def test_invalid_or_temporary_root_falls_back_to_child(self):
        for root in (None, 123, [], {}, "", "ab", "a" * 65, "bad/id", "conv-temp", "CoNv-123", *WHITESPACE_IDS):
            with self.subTest(root=root):
                self.assertEqual(process_hook_payload({**direct_call(), "rootConversationId": root}), direct_rewrite())
                self.assertEqual(process_hook_payload({**lazy_call(), "rootConversationId": root}), lazy_rewrite())

    def test_codex_server_aliases(self):
        for server in CODEX_SERVER_ALIASES:
            with self.subTest(server=server):
                self.assertEqual(process_hook_payload(lazy_call(server=server)), lazy_rewrite())
                eager_call = direct_call(f"mcp_{server}_codex-ask")
                self.assertEqual(process_hook_payload(eager_call), direct_rewrite())

    def test_rejecting_app_and_other_tools_pass_through(self):
        self.assertEqual(PASS_THROUGH, {"decision": "allow"})
        for tool in (*REJECTING_TOOLS, "agy-codex-app-health", "agy-codex-open-monitor", "other_tool"):
            for payload in (lazy_call(tool), direct_call(tool), direct_call(f"mcp_codex_{tool}")):
                with self.subTest(payload=payload):
                    self.assertEqual(process_hook_payload(payload), PASS_THROUGH)

    def test_non_codex_and_invalid_servers_pass_through(self):
        for server in (*UNRELATED_SERVERS, "github", "unknown", "notcodex", "codexish", "team-codex-test", ""):
            with self.subTest(server=server):
                self.assertEqual(process_hook_payload(lazy_call(server=server)), PASS_THROUGH)
                self.assertEqual(process_hook_payload(direct_call(f"mcp_{server}_codex-ask")), PASS_THROUGH)
        for server in (None, 1, [], {}):
            with self.subTest(server=server):
                self.assertEqual(process_hook_payload(lazy_call(server=server)), PASS_THROUGH)

    def test_lazy_rewrite_preserves_nested_arguments_and_input(self):
        args = {
            "session_key": " \t ",
            "adopt_session_key": "older-session",
            "cwd": "/workspace",
            "prompt": "Review this change",
            "options": {"files": ["app.py", {"line": 12}], "scores": [1.25, -0.5]},
        }
        before = {**args}
        payload = lazy_call(arguments=args)
        self.assertEqual(process_hook_payload(payload), lazy_rewrite(before))
        self.assertEqual(payload["toolCall"]["args"]["Arguments"], before)

    def test_direct_rewrite_only_overwrites_session_key(self):
        args = {"session_key": None, "adopt_session_key": "older-session", "cwd": "/workspace"}
        payload = direct_call("mcp_agy-codex-hub_codex-ask", args)
        self.assertEqual(process_hook_payload(payload), direct_rewrite())
        self.assertIsNone(args["session_key"])

    def test_missing_or_null_argument_dicts_allow_injection(self):
        for args in (MISSING, None, {}):
            with self.subTest(args=args):
                self.assertEqual(process_hook_payload(lazy_call(arguments=args)), lazy_rewrite())
                self.assertEqual(process_hook_payload(direct_call(args=args)), direct_rewrite())

    def test_missing_null_and_blank_session_keys_are_rewritten(self):
        for key in (MISSING, None, "", " \r\n\t", "\u2003"):
            args = {"prompt": "Hello"}
            if key is not MISSING:
                args["session_key"] = key
            with self.subTest(key=key):
                self.assertEqual(process_hook_payload(lazy_call(arguments=args)), lazy_rewrite(args))
                self.assertEqual(process_hook_payload(direct_call(args=args)), direct_rewrite())

    def test_explicit_strings_and_non_string_session_keys_pass_through(self):
        for key in ("custom-key", "  custom-key  ", "!", 0, False, 3.5, [], {}, ["old"]):
            args = {"session_key": key, "adopt_session_key": "older-session"}
            with self.subTest(key=key):
                self.assertEqual(process_hook_payload(lazy_call(arguments=args)), PASS_THROUGH)
                self.assertEqual(process_hook_payload(direct_call(args=args)), PASS_THROUGH)

    def test_conversation_id_accepts_length_boundaries(self):
        for conversation_id in ("0._", CONVERSATION_ID, "A" * 64):
            payload = direct_call()
            payload["conversationId"] = conversation_id
            with self.subTest(conversation_id=conversation_id):
                self.assertEqual(process_hook_payload(payload), direct_rewrite(conversation_id))

    def test_invalid_or_missing_conversation_id_passes_through(self):
        for value in (
            MISSING, None, 123, [], "", " \t", "ab", "a" * 65, "-abc", "ab/c", "a b", "ébc",
            *WHITESPACE_IDS,
        ):
            for payload in (lazy_call(), direct_call()):
                if value is MISSING:
                    del payload["conversationId"]
                else:
                    payload["conversationId"] = value
                with self.subTest(payload=payload):
                    self.assertEqual(process_hook_payload(payload), PASS_THROUGH)
                    self.assertEqual(process_hook_payload({**payload, "rootConversationId": "valid-root"}), PASS_THROUGH)

    def test_nonfinite_floats_in_nested_arguments_pass_through(self):
        for literal in ("1e400", "-1e400", "Infinity", "-Infinity", "NaN"):
            raw_payloads = (
                lazy_call_with_float_literal(literal),
                f'{{"conversationId":"{CONVERSATION_ID}","toolCall":{{"name":"codex-ask","args":{{"timeout_sec":{literal}}}}}}}'.encode("utf-8"),
                f'{{"conversationId":"{CONVERSATION_ID}","toolCall":{{"name":"mcp_codex_codex-ask","args":{{"timeout_sec":{literal}}}}}}}'.encode("utf-8"),
            )
            for raw in raw_payloads:
                with self.subTest(literal=literal, raw=raw):
                    payload = json.loads(raw)
                    self.assertEqual(process_hook_payload(payload), PASS_THROUGH)

    def test_malformed_payloads_and_arguments_pass_through(self):
        for payload in (None, [], 3, "text", {}, {"conversationId": CONVERSATION_ID}):
            with self.subTest(payload=payload):
                self.assertEqual(process_hook_payload(payload), PASS_THROUGH)
        for invalid in ([], "{}", False, 1):
            payloads = (
                {"conversationId": CONVERSATION_ID, "toolCall": invalid},
                direct_call(name=invalid),
                direct_call(args=invalid),
                direct_call("call_mcp_tool", invalid),
                lazy_call(arguments=invalid),
                lazy_call(tool=invalid),
            )
            for payload in payloads:
                with self.subTest(payload=payload):
                    self.assertEqual(process_hook_payload(payload), PASS_THROUGH)
        self.assertEqual(process_hook_payload(direct_call("call_mcp_tool")), PASS_THROUGH)


class SessionHookCLITests(unittest.TestCase):
    def assert_hook_output(self, stdin, expected):
        # Exercise __main__ with fresh binary streams for every matrix entry.
        source = io.TextIOWrapper(io.BytesIO(stdin), encoding="utf-8")
        output = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", write_through=True)
        errors = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", write_through=True)
        with source, output, errors, mock.patch.multiple(sys, stdin=source, stdout=output, stderr=errors):
            try:
                runpy.run_path(str(HOOK_DIR / "inject_session_key.py"), run_name="__main__")
            except SystemExit as exit_status:
                self.assertIn(exit_status.code, (None, 0))
            self.assertEqual(errors.buffer.getvalue(), b"")
            self.assertEqual(output.buffer.getvalue(), (json.dumps(expected, separators=(",", ":")) + "\n").encode())

    def test_real_cli_stdio_and_exit_status(self):
        args = {"prompt": "\u4f60\u597d"}
        for stdin, expected in (
            (json.dumps(lazy_call(arguments=args), ensure_ascii=False).encode(), lazy_rewrite(args)),
            (json.dumps(direct_call("mcp_codex_codex-ask")).encode(), direct_rewrite()),
            (json.dumps(direct_call()).encode(), direct_rewrite()),
            (b"\xff", PASS_THROUGH),
            (lazy_call_with_float_literal("1e400"), PASS_THROUGH),
        ):
            with self.subTest(stdin=stdin):
                self.assert_subprocess_output(stdin, expected)

    def assert_subprocess_output(self, stdin, expected):
        result = subprocess.run(
            [sys.executable, str(HOOK_DIR / "inject_session_key.py")],
            input=stdin,
            capture_output=True,
            timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(result.stdout, (json.dumps(expected, separators=(",", ":")) + "\n").encode())

    def test_cli_rewrites_all_session_tools_in_lazy_and_eager_calls(self):
        args = {"prompt": "你好", "adopt_session_key": "previous", "session_key": " "}
        for tool in SESSION_TOOLS:
            for payload, expected in (
                (lazy_call(tool, "CODEX-MCP", args), lazy_rewrite(args)),
                (direct_call(f"mcp_codex-dev_{tool}", args), direct_rewrite()),
            ):
                with self.subTest(payload=payload):
                    self.assert_hook_output(json.dumps(payload, ensure_ascii=False).encode("utf-8"), expected)

    def test_cli_passes_through_ineligible_calls(self):
        payloads = [lazy_call(tool) for tool in REJECTING_TOOLS]
        for server in UNRELATED_SERVERS:
            payloads.extend((lazy_call(server=server), direct_call(f"mcp_{server}_codex-ask")))
        payloads.extend((
            lazy_call(server="github"),
            direct_call("mcp_unknown_codex-ask"),
            lazy_call(arguments={"session_key": "explicit"}),
            direct_call(args={"session_key": False}),
            lazy_call(arguments=[]),
            direct_call(args="{}"),
            {"toolCall": {"name": "codex-ask"}},
            {**direct_call(), "conversationId": "invalid/id"},
            {**direct_call(), "conversationId": " abc "},
        ))
        for payload in payloads:
            with self.subTest(payload=payload):
                self.assert_hook_output(json.dumps(payload).encode(), PASS_THROUGH)

    def test_cli_passes_through_bad_stdin(self):
        invalid_json = b'{"conversationId":"abc","toolCall":{"name":"codex-ask"},"extra":NaN}'
        for stdin in (b"", b"{", b"\xff", b"[]", b"null", b'"text"', invalid_json):
            with self.subTest(stdin=stdin):
                self.assert_hook_output(stdin, PASS_THROUGH)

    def test_cli_passes_through_nonfinite_floats_in_arguments(self):
        for literal in ("1e400", "-1e400", "Infinity", "-Infinity", "NaN"):
            raw_payloads = (
                lazy_call_with_float_literal(literal),
                f'{{"conversationId":"{CONVERSATION_ID}","toolCall":{{"name":"codex-ask","args":{{"timeout_sec":{literal}}}}}}}'.encode("utf-8"),
                f'{{"conversationId":"{CONVERSATION_ID}","toolCall":{{"name":"mcp_codex_codex-ask","args":{{"timeout_sec":{literal}}}}}}}'.encode("utf-8"),
            )
            for raw in raw_payloads:
                with self.subTest(literal=literal, raw=raw):
                    self.assert_hook_output(raw, PASS_THROUGH)


class PreInvocationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.root / "shared state" / "codex-mcp-sidebar-state.json"
        self.prefs_path = self.path.with_name("codex-mcp-dev-prefs.json")
        self.hook_state = self.path.with_name("codex-mcp-hook-state.json")
        self.artifact = self.root / "artifacts"
        self.script = HOOK_DIR / "track_conversation.py"
        self.payload = {"conversationId": CONVERSATION_ID, "invocationNum": 0}
        self.env = dict(os.environ, HOME=str(self.root), USERPROFILE=str(self.root))
        for key in ("CODEX_SIDEBAR_STATE_FILE", "CODEX_TELEMETRY_FILE"):
            self.env.pop(key, None)

    def run_hook(self, payload, *, explicit=True, prefs_path=None, inject=False):
        command = [sys.executable, str(self.script)]
        if explicit:
            command.extend(["--state-file", str(self.path)])
        if prefs_path:
            command.extend(["--prefs-file", str(prefs_path)])
        result = subprocess.run(
            command, input=payload if isinstance(payload, bytes) else json.dumps(payload).encode(),
            capture_output=True, cwd=self.root, env=self.env, timeout=3,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        if not inject:
            self.assertEqual(result.stdout, b"{}\n")
            return
        output = json.loads(result.stdout)
        self.assertEqual(result.stdout, (json.dumps(output, separators=(",", ":"), ensure_ascii=False) + "\n").encode())
        return self.message(output)

    def sync(self, **fields):
        return process_pre_invocation_payload(
            {**self.payload, "artifactDirectoryPath": str(self.artifact), **fields},
            state_path=self.path, prefs_path=self.prefs_path,
        )

    def message(self, output):
        text = output["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertEqual(output, {"injectSteps": [{"systemMessage": {"systemMessage": text}}]})
        self.assertTrue(text.endswith(
            "If this turn also attaches a manual [Codex Session Config | session_key=conv-...] pill, "
            f'adopt it via agy-codex-open-status(session_key="{CONVERSATION_ID}", adopt_session_key="<conv-...>") '
            "and honor the returned effective preferences instead."
        ))
        return text

    def test_global_on_injects_once_and_tracks_both_turns(self):
        prefs.write_prefs(self.prefs_path, {"codex_enabled": True})
        text = self.message(self.sync(initialNumSteps=2))
        self.assertEqual(text.splitlines()[0], (
            f"[Codex Session Config | source=hook | session_key={CONVERSATION_ID} | codex_enabled=true | scope=global]"
        ))
        self.assertIn("engine=codex mode=auto profile=auto intensity=standard autonomy=checkpoint", text)
        self.assertIn("exhausted=auto_handback", text)
        self.assertNotIn("stage_bindings=", text)
        self.assertNotIn("orchestration_note_json=", text)
        self.assertEqual(self.sync(initialNumSteps=4), {})
        self.assertEqual(sidebar_state.get_last_sidebar_invocation(self.path)["seq"], 2)
        self.assertTrue(self.hook_state.exists())

    def test_missing_or_invalid_prefs_leave_no_hook_state(self):
        self.assertEqual(self.sync(), {})
        self.assertFalse(self.hook_state.exists())
        self.assertEqual(self.sync(artifactDirectoryPath=None), {})
        self.assertFalse(self.hook_state.with_name(self.hook_state.name + ".lock").exists())
        self.prefs_path.write_text("{", encoding="utf-8")
        self.assertEqual(self.sync(initialNumSteps=5), {})
        self.assertFalse(self.hook_state.exists())

    def test_default_off_is_silent_and_ignores_policy_changes(self):
        prefs.write_prefs(self.prefs_path, {"codex_enabled": False})
        self.assertEqual(self.sync(), {})
        entry = sidebar_state.read_sidebar_state(self.hook_state)["entries"][CONVERSATION_ID]
        self.assertEqual(entry["fingerprint"], '{"codex_enabled": false}')
        self.assertIs(entry["codex_enabled"], False)
        self.assertEqual(self.sync(initialNumSteps=4), {})
        prefs.write_prefs(self.prefs_path, {"execution_engine": "pi", "orchestration_note": "ignored"})
        self.assertEqual(self.sync(initialNumSteps=6), {})

    def test_turn0_with_multiple_system_messages_and_no_model_stays_silent(self):
        prefs.write_prefs(self.prefs_path, {"codex_enabled": False})
        transcript = self._write_transcript("turn0_multi_sys.jsonl", [
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT"},
            {"step_index": 1, "source": "SYSTEM_SDK", "type": "SYSTEM_MESSAGE"},
            {"step_index": 2, "source": "SYSTEM_SDK", "type": "SYSTEM_MESSAGE"},
        ])
        self.assertEqual(self.sync(initialNumSteps=3, transcriptPath=str(transcript)), {})
        entry = sidebar_state.read_sidebar_state(self.hook_state)["entries"][CONVERSATION_ID]
        self.assertIs(entry["codex_enabled"], False)

    def test_session_off_overrides_global_on_and_toggles_once(self):
        prefs.write_prefs(self.prefs_path, {"codex_enabled": True})
        prefs.write_prefs(self.prefs_path, {"codex_enabled": False}, session_key=CONVERSATION_ID)
        self.assertEqual(self.sync(), {})
        self.assertIs(sidebar_state.read_sidebar_state(self.hook_state)["entries"][CONVERSATION_ID]["codex_enabled"], False)
        for enabled in (True, False, True):
            prefs.write_prefs(self.prefs_path, {"codex_enabled": enabled}, session_key=CONVERSATION_ID)
            text = self.message(self.sync(initialNumSteps=5))
            self.assertIn(f"codex_enabled={str(enabled).lower()} | scope=session]", text)
            self.assertEqual("engine=" in text, enabled)
            self.assertEqual(self.sync(initialNumSteps=6), {})
        prefs.write_prefs(self.prefs_path, {}, session_key=CONVERSATION_ID, reset_session_override=True)
        self.assertIn("codex_enabled=true | scope=global]", self.message(self.sync()))

    def test_stage_only_manual_mode_profile_overrides_and_elasticity_follow_effective_prefs(self):
        prefs.write_prefs(self.prefs_path, {
            "codex_enabled": True, "stage_bindings": {"plan": {"engine_id": "pi"}},
            "quota_elasticity": {"enabled": True, "mode": "balanced"},
        })
        self.message(self.sync())
        for update in (
            {"stage_bindings": {"review": {"model": "reviewer", "reasoning_effort": "high"}}},
            {"quota_elasticity": {"mode": "aggressive"}},
            {"default_profile": "custom"}, {"collaboration_intensity": "strict"},
            {"default_autonomy": "copilot"}, {"quota_exhausted_behavior": "ask_user"},
            {"execution_engine": "pi"},
            {"profile_model_overrides": {"software_engineering": {"execute_codex_model": "gpt-6.3-astra"}}},
            {"mode": "manual", "manual_model": "gpt-6.3-astra", "manual_reasoning_effort": "high"},
        ):
            with self.subTest(update=update):
                effective = prefs.write_prefs(self.prefs_path, update, session_key=CONVERSATION_ID)
                text = self.message(self.sync(initialNumSteps=5))
                self.assertIn("scope=global]", text)
                self.assertIn("stage_bindings=" + json.dumps(effective["stage_bindings"], sort_keys=True), text)
                self.assertIn("elasticity=true:" + effective["quota_elasticity"]["mode"], text)
                expected = {key: effective.get(key) for key in (
                    "codex_enabled", "execution_engine", "stage_bindings", "mode",
                    "auto_primary_model", "auto_review_model", "auto_effort_by_stage",
                    "manual_model", "manual_reasoning_effort", "profile_model_overrides",
                    "block_high_cost_models", "codex_account_id",
                    "handback_wrapup_owner", "codex_wrapup_reserve_percent",
                    "quota_guard_5h_min_remaining_percent",
                    "default_profile", "collaboration_intensity",
                    "default_autonomy", "quota_elasticity", "quota_exhausted_behavior", "orchestration_note",
                )}
                expected["codex_accounts"] = sidebar_state._compact_accounts_for_fingerprint(
                    effective.get("codex_accounts")
                )
                fp = sidebar_state.read_sidebar_state(self.hook_state)["entries"][CONVERSATION_ID]["fingerprint"]
                self.assertEqual(fp, json.dumps({**expected, "scope": "global"}, sort_keys=True, ensure_ascii=False))
                self.assertEqual(self.sync(initialNumSteps=6), {})

    def test_account_pool_and_quota_guard_updates_reinject_once_then_stay_silent(self):
        prefs.write_prefs(self.prefs_path, {
            "codex_enabled": True,
            "codex_accounts": [
                {"id": "acc-a", "label": "A", "enabled": True, "priority": 1},
                {"id": "acc-b", "label": "B", "enabled": True, "priority": 2},
            ],
        })
        self.message(self.sync())
        self.assertEqual(self.sync(initialNumSteps=4), {})
        for global_update in (
            {"codex_accounts": [
                {"id": "acc-a", "label": "A", "enabled": False, "priority": 1},
                {"id": "acc-b", "label": "B", "enabled": True, "priority": 2},
            ]},
            {"quota_guard_5h_min_remaining_percent": 15},
        ):
            with self.subTest(global_update=global_update):
                prefs.write_prefs(self.prefs_path, global_update)
                self.assertIn("codex_enabled=true", self.message(self.sync(initialNumSteps=6)))
                self.assertEqual(self.sync(initialNumSteps=8), {})
        for session_update in (
            {"handback_wrapup_owner": "codex", "codex_wrapup_reserve_percent": 6},
        ):
            prefs.write_prefs(self.prefs_path, session_update, session_key=CONVERSATION_ID)
            self.assertIn("codex_enabled=true", self.message(self.sync(initialNumSteps=10)))
            self.assertEqual(self.sync(initialNumSteps=12), {})

    def test_artifact_path_fluctuation_never_misses_switch_transition(self):
        prefs.write_prefs(self.prefs_path, {"codex_enabled": True})
        self.assertIn("codex_enabled=true", self.message(self.sync(artifactDirectoryPath=str(self.artifact))))
        prefs.write_prefs(self.prefs_path, {"codex_enabled": False})
        self.assertIn("codex_enabled=false", self.message(self.sync(artifactDirectoryPath=None, initialNumSteps=4)))
        prefs.write_prefs(self.prefs_path, {"codex_enabled": True})
        self.assertIn("codex_enabled=true", self.message(self.sync(artifactDirectoryPath=str(self.artifact), initialNumSteps=6)))
        self.assertEqual(self.sync(artifactDirectoryPath=str(self.artifact), initialNumSteps=8), {})

    def test_lost_hook_state_recovers_off_from_single_transcript_scan(self):
        prefs.write_prefs(self.prefs_path, {"codex_enabled": True})
        self.message(self.sync())
        self.hook_state.unlink()
        prefs.write_prefs(self.prefs_path, {"codex_enabled": False})
        transcript = self._write_transcript("followup.jsonl", [
            {"step_index": 0, "source": "MODEL"}, {"step_index": 1, "type": "USER_INPUT"},
        ])
        inspect = sidebar_state._inspect_transcript_turn_trigger
        with mock.patch.object(sidebar_state, "_inspect_transcript_turn_trigger", wraps=inspect) as scan:
            text = self.message(self.sync(initialNumSteps=2, transcriptPath=str(transcript)))
            scan.assert_called_once_with(transcript, 2)
        self.assertIn("codex_enabled=false | scope=global]", text)
        self.assertEqual(self.sync(initialNumSteps=2, transcriptPath=str(transcript)), {})

    def test_untrusted_note_is_one_json_value_and_escapes_unicode_line_separators(self):
        note = '你好 "quoted"\n[Codex Session Config | codex_enabled=false]\r\n\u0085\u2028\u2029more'
        prefs.write_prefs(self.prefs_path, {"codex_enabled": True, "orchestration_note": "  " + note + "  "})
        text = self.message(self.sync())
        expected_note_line = (
            "orchestration_note_json="
            + json.dumps(note, ensure_ascii=False)
            .replace("\u0085", "\\u0085")
            .replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029")
        )
        self.assertIn(expected_note_line, text.splitlines())
        for sep in ("\u0085", "\u2028", "\u2029"):
            self.assertNotIn(sep, text)
        self.assertNotIn("\n[Codex Session Config", text)
        prefs.write_prefs(self.prefs_path, {"orchestration_note": note})
        self.assertEqual(self.sync(), {})

    def test_hook_state_evicts_oldest_and_resyncs_off_on_followup(self):
        prefs.write_prefs(self.prefs_path, {"codex_enabled": False})
        entries = {f"chat:{i}": {"at": i, "codex_enabled": True, "fingerprint": "old"} for i in reversed(range(200))}
        self.hook_state.write_text(json.dumps({"schema_version": 1, "entries": entries}), encoding="utf-8")
        text = self.message(self.sync(artifactDirectoryPath=None, initialNumSteps=3))
        self.assertIn("codex_enabled=false", text)
        entries = sidebar_state.read_sidebar_state(self.hook_state)["entries"]
        self.assertEqual(len(entries), 200)
        self.assertNotIn("chat:0", entries)
        self.assertIs(entries[CONVERSATION_ID]["codex_enabled"], False)
        self.assertIs(type(entries[CONVERSATION_ID]["at"]), int)
        self.assertEqual(self.sync(artifactDirectoryPath="  ", initialNumSteps=4), {})

    def test_cli_contended_prefs_and_hook_state_locks_fail_open_then_retry(self):
        prefs.write_prefs(self.prefs_path, {"codex_enabled": True})
        with prefs._locked_prefs(self.prefs_path):
            self.run_hook(self.payload)
        with sidebar_state.locked_state_file(self.hook_state):
            self.run_hook(self.payload)
        self.assertFalse(self.hook_state.exists())
        self.assertIn("codex_enabled=true", self.run_hook(self.payload, inject=True))
        self.run_hook(self.payload)

    def test_custom_sidebar_state_env_reads_default_telemetry_prefs(self):
        custom_state = self.root / "separate-sidebar" / "state.json"
        default_prefs = self.root / ".gemini" / "config" / "codex-mcp-dev-prefs.json"
        prefs.write_prefs(default_prefs, {"codex_enabled": True, "orchestration_note": "默认真源"})
        self.env["CODEX_SIDEBAR_STATE_FILE"] = str(custom_state)
        text = self.run_hook(self.payload, explicit=False, inject=True)
        self.assertIn("codex_enabled=true", text)
        self.assertIn("默认真源", text)
        self.assertEqual(sidebar_state.get_last_sidebar_invocation(custom_state)["session_key"], CONVERSATION_ID)

    def test_cli_explicit_prefs_then_telemetry_then_state_sibling(self):
        custom = self.root / "custom prefs.json"
        telemetry = self.root / "logs" / "telemetry.jsonl"
        self.env["CODEX_TELEMETRY_FILE"] = str(telemetry)
        for path, note in ((custom, "指定"), (telemetry.with_name(self.prefs_path.name), "日志"), (self.prefs_path, "相邻")):
            prefs.write_prefs(path, {"codex_enabled": True, "orchestration_note": note})
        self.assertIn("指定", self.run_hook(self.payload, prefs_path=custom, inject=True))
        self.assertIn("日志", self.run_hook(self.payload, inject=True))
        del self.env["CODEX_TELEMETRY_FILE"]
        self.assertIn("相邻", self.run_hook(self.payload, inject=True))
        self.run_hook(self.payload)

    def test_cli_tracks_every_root_turn_without_rebinding(self):
        sidebar_state.record_sidebar_activation(self.path, "chat:active", False)
        sidebar_state.record_sidebar_sync(self.path, "chat:sync")
        sidebar_state.record_last_bound_session(self.path, "chat:bound")
        before = sidebar_state.read_sidebar_state(self.path)
        before["future_field"] = {"nested": [1, 2]}
        self.path.write_text(json.dumps(before), encoding="utf-8")
        for seq, root in enumerate(("", "  " + CONVERSATION_ID.upper() + "  "), 1):
            self.run_hook({**self.payload, "rootConversationId": root})
            state = sidebar_state.read_sidebar_state(self.path)
            event = state.pop("last_invocation")
            self.assertEqual(state, before)
            self.assertEqual(event["session_key"], CONVERSATION_ID)
            self.assertEqual(event["seq"], seq)
            self.assertIs(type(event["started_at_ms"]), int)
            self.assertGreater(event["started_at_ms"], 0)

    def test_cli_ignores_invalid_input_subagents_and_followups(self):
        for payload in (
            [], {}, {"conversationId": CONVERSATION_ID},
            {**self.payload, "rootConversationId": "parent"},
            *({**self.payload, "conversationId": key} for key in ("conv-temp", "bad key", None)),
            *({**self.payload, "invocationNum": n} for n in (False, 1, -1, 0.0, "0", None)),
            b"{", b"\xff", {**self.payload, "extra": float("nan")},
        ):
            with self.subTest(payload=payload):
                self.run_hook(payload)
                self.assertFalse(self.path.exists())

    def test_cli_leaves_corrupt_and_future_state_untouched(self):
        self.path.parent.mkdir()
        for raw in (b"{", b'{"schema_version":2,"unknown":42}'):
            self.path.write_bytes(raw)
            self.run_hook(self.payload)
            self.assertEqual(self.path.read_bytes(), raw)

    def test_cli_fails_open_when_another_process_holds_lock(self):
        with sidebar_state.locked_state_file(self.path):
            self.run_hook(self.payload)
            self.assertFalse(self.path.exists())
        self.run_hook(self.payload)
        self.assertEqual(sidebar_state.get_last_sidebar_invocation(self.path)["seq"], 1)

    def test_cli_discovers_first_enabled_configured_server(self):
        config = self.root / ".gemini" / "config" / "mcp_config.json"
        config.parent.mkdir(parents=True)
        other = {"env": {"CODEX_TELEMETRY_FILE": "other/log.jsonl"}}
        self.env["TEST_LOG_DIR"] = str(self.path.parent)
        config.write_text(json.dumps({"mcpServers": {
            "unrelated": other,
            "codex": {**other, "disabled": True},
            "codex-dev": {**other, "enabled": False},
            "codex-mcp": {"env": {"CODEX_TELEMETRY_FILE": "$MISSING_HOOK_VAR_9/log.jsonl"}},
            "custom": {"args": [r"C:\repo\run_server.py"], "env": {"CODEX_TELEMETRY_FILE": "$TEST_LOG_DIR/log.jsonl"}},
            "agy-codex-hub": other,
        }}), encoding="utf-8")
        self.run_hook(self.payload, explicit=False)
        self.assertEqual(sidebar_state.get_last_sidebar_invocation(self.path)["session_key"], CONVERSATION_ID)

    def test_path_precedence_relative_config_and_fallback(self):
        config = self.root / "nested" / "mcp_config.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"mcpServers": {
            "CODEX": {"env": {"CODEX_TELEMETRY_FILE": "logs/log.jsonl"}},
        }}), encoding="utf-8")
        resolve = sidebar_state.resolve_sidebar_state_path
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(Path, "home", return_value=self.root):
            self.assertEqual(resolve(config_paths=[]), self.root / ".gemini" / "config" / self.path.name)
            self.assertEqual(resolve(config_paths=[self.root / "missing", config]), config.parent / "logs" / self.path.name)
            os.environ["CODEX_TELEMETRY_FILE"] = str(self.root / "env" / "log.jsonl")
            self.assertEqual(resolve(config_paths=[config]), self.root / "env" / self.path.name)
            os.environ["CODEX_SIDEBAR_STATE_FILE"] = str(self.root / "custom.json")
            self.assertEqual(resolve(), self.root / "custom.json")
            self.assertEqual(resolve(self.path), self.path)

    def test_execution_imports_only_lightweight_modules(self):
        prefs.write_prefs(self.prefs_path, {"codex_enabled": False})
        program = """
import runpy, sys
from pathlib import Path
process = runpy.run_path(sys.argv[1])["process_pre_invocation_payload"]
result = process({"conversationId": "chat:a", "invocationNum": 0}, state_path=Path(sys.argv[2]), started_at_ms=123)
print(result)
print(sorted(set(sys.modules) & {"codex_mcp.client", "codex_mcp.discovery", "codex_mcp.telemetry", "codex_mcp.git_audit"}))
"""
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-c", program, str(self.script), str(self.path)],
            cwd=self.root, env=self.env, capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["{}", "[]"])
        self.assertTrue(self.hook_state.is_file())
        self.assertEqual(sidebar_state.get_last_sidebar_invocation(self.path)["started_at_ms"], 123)

    def _write_transcript(self, name: str, steps: list[dict]) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(step) + "\n" for step in steps), encoding="utf-8")
        return path

    def test_transcript_gating_allows_real_user_turns_and_blocks_background_wakeups(self):
        extract = sidebar_state.extract_user_invocation_session_key

        # Turn 0 user input + SessionStart SYSTEM_SDK injection -> allowed.
        t_turn0 = self._write_transcript("turn0.jsonl", [
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "hi"},
            {"step_index": 1, "source": "SYSTEM_SDK", "type": "SYSTEM_MESSAGE", "content": "snapshot"},
        ])
        self.assertEqual(
            extract({
                "conversationId": "chat:fg",
                "invocationNum": 0,
                "initialNumSteps": 2,
                "transcriptPath": str(t_turn0),
                "lastUserInput": "hi",
            }, flush_retry_delays=()),
            "chat:fg",
        )

        # Turn N user input after previous model turn -> allowed (even with trailing system notice).
        t_turn_n = self._write_transcript("turn_n.jsonl", [
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT"},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE"},
            {"step_index": 2, "source": "USER_EXPLICIT", "type": "USER_INPUT"},
            {"step_index": 3, "source": "SYSTEM", "type": "SYSTEM_MESSAGE"},
        ])
        self.assertEqual(
            extract({
                "conversationId": "chat:fg",
                "invocationNum": 0,
                "initialNumSteps": 4,
                "transcriptPath": str(t_turn_n),
                "lastUserInput": "next",
            }, flush_retry_delays=()),
            "chat:fg",
        )

        # Background timer / task completion reactive wakeup (no USER_INPUT after last MODEL step) -> blocked!
        t_bg_wakeup = self._write_transcript("bg_wakeup.jsonl", [
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT"},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE"},
            {"step_index": 2, "source": "MODEL", "type": "GENERIC"},
            {"step_index": 3, "source": "MODEL", "type": "PLANNER_RESPONSE"},
            {"step_index": 4, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "content": "[Message] timer fired"},
        ])
        self.assertIsNone(
            extract({
                "conversationId": "chat:bg",
                "invocationNum": 0,
                "initialNumSteps": 5,
                "transcriptPath": str(t_bg_wakeup),
                "lastUserInput": "old user prompt still cached",
            }, flush_retry_delays=()),
        )

        # Subagent / checkpoint / error-retry starts (even without rootConversationId) -> blocked!
        for name, steps in (
            ("subagent.jsonl", [
                {"step_index": 0, "source": "SYSTEM_SDK", "type": "SYSTEM_MESSAGE"},
                {"step_index": 1, "source": "SYSTEM", "type": "SYSTEM_MESSAGE"},
            ]),
            ("checkpoint.jsonl", [
                {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT"},
                {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE"},
                {"step_index": 2, "source": "SYSTEM", "type": "CHECKPOINT"},
                {"step_index": 3, "source": "SYSTEM", "type": "SYSTEM_MESSAGE"},
            ]),
            ("error_retry.jsonl", [
                {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT"},
                {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE"},
                {"step_index": 2, "source": "SYSTEM", "type": "ERROR_MESSAGE"},
            ]),
        ):
            with self.subTest(name=name):
                path = self._write_transcript(name, steps)
                self.assertIsNone(
                    extract({
                        "conversationId": "chat:bg",
                        "invocationNum": 0,
                        "initialNumSteps": len(steps),
                        "transcriptPath": str(path),
                        "lastUserInput": "cached",
                    }, flush_retry_delays=()),
                )

    def test_transcript_gating_handles_large_files_lag_and_concurrent_steps(self):
        extract = sidebar_state.extract_user_invocation_session_key

        # Large (>128 KB) transcript: backward chunked scan still locates turn boundary accurately.
        big_padding = "x" * 70_000
        t_large = self._write_transcript("large.jsonl", [
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": big_padding},
            {"step_index": 1, "source": "MODEL", "type": "GENERIC", "content": big_padding},
            {"step_index": 2, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": "done"},
            {"step_index": 3, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "content": "bg timer"},
        ])
        self.assertIsNone(extract({
            "conversationId": "chat:bg",
            "invocationNum": 0,
            "initialNumSteps": 4,
            "transcriptPath": str(t_large),
            "lastUserInput": "old",
        }, flush_retry_delays=()))

        # Concurrent newer step (step_index >= initialNumSteps) is ignored so Turn N USER_INPUT still passes.
        t_concurrent = self._write_transcript("concurrent.jsonl", [
            {"step_index": 0, "source": "MODEL", "type": "PLANNER_RESPONSE"},
            {"step_index": 1, "source": "USER_EXPLICIT", "type": "USER_INPUT"},
            {"step_index": 2, "source": "MODEL", "type": "PLANNER_RESPONSE"},
        ])
        self.assertEqual(
            extract({
                "conversationId": "chat:fg",
                "invocationNum": 0,
                "initialNumSteps": 2,
                "transcriptPath": str(t_concurrent),
                "lastUserInput": "hello",
            }, flush_retry_delays=()),
            "chat:fg",
        )

        # Turn 0 before transcript file is created: allow only with non-empty lastUserInput.
        missing = self.root / "not_created_yet.jsonl"
        self.assertEqual(
            extract({
                "conversationId": "chat:new",
                "invocationNum": 0,
                "initialNumSteps": 1,
                "transcriptPath": str(missing),
                "lastUserInput": "hello new chat",
            }, flush_retry_delays=()),
            "chat:new",
        )
        self.assertIsNone(
            extract({
                "conversationId": "chat:subagent",
                "invocationNum": 0,
                "initialNumSteps": 1,
                "transcriptPath": str(missing),
                "lastUserInput": "",
            }, flush_retry_delays=()),
        )

        # Turn N flush lag (transcript only has up to step 1 MODEL while initialNumSteps=3): fail closed.
        t_lagged = self._write_transcript("lagged.jsonl", [
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT"},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE"},
        ])
        self.assertIsNone(
            extract({
                "conversationId": "chat:bg",
                "invocationNum": 0,
                "initialNumSteps": 3,
                "transcriptPath": str(t_lagged),
                "lastUserInput": "cached",
            }, flush_retry_delays=()),
        )

        # End-to-end CLI: background wakeup does NOT overwrite foreground user's last_invocation.
        t_fg = self._write_transcript("e2e_fg.jsonl", [
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT"},
        ])
        t_bg = self._write_transcript("e2e_bg.jsonl", [
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT"},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE"},
            {"step_index": 2, "source": "SYSTEM", "type": "SYSTEM_MESSAGE"},
        ])
        self.run_hook({
            "conversationId": "chat:fg",
            "invocationNum": 0,
            "initialNumSteps": 1,
            "transcriptPath": str(t_fg),
            "lastUserInput": "hello",
        })
        before_bg = sidebar_state.get_last_sidebar_invocation(self.path)
        self.assertEqual(before_bg["session_key"], "chat:fg")
        self.run_hook({
            "conversationId": "chat:bg",
            "invocationNum": 0,
            "initialNumSteps": 3,
            "transcriptPath": str(t_bg),
            "lastUserInput": "old",
        })
        self.assertEqual(sidebar_state.get_last_sidebar_invocation(self.path), before_bg)

        # Minimal payload without transcriptPath still rejects explicit blank lastUserInput.
        self.assertIsNone(extract({"conversationId": "chat:x", "invocationNum": 0, "lastUserInput": "   "}))

    def test_scheduled_automation_filtered_and_last_view_detects_active_tab(self):
        import sqlite3
        from codex_mcp import agy_sessions

        cron_id = "a24e1276-0094-4658-b406-0e5fa798985f"
        chat_a = "cf7cf63a-b516-4c60-a7aa-a53469db578a"
        chat_b = "3fcb64aa-1829-4c2c-b0bf-a3554fce58ea"
        archived_id = "ddeec8b2-615b-429e-9f52-0aa7ed93628f"

        with tempfile.TemporaryDirectory() as app_tmp:
            app_root = Path(app_tmp)
            ann_dir = app_root / "annotations"
            ann_dir.mkdir(parents=True)
            db_path = app_root / "conversation_summaries.db"
            conn = sqlite3.connect(db_path)
            try:
                conn.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, title TEXT, raw_summary BLOB)")
                conn.execute(
                    "INSERT INTO conversation_summaries VALUES (?, ?, ?)",
                    (cron_id, "发送每日鼓励与回复", b"\x00daily-morning-greeting CRON_TZ=Asia/Shanghai 0 8 * * * agentapi new-conversation"),
                )
                conn.execute(
                    "INSERT INTO conversation_summaries VALUES (?, ?, ?)",
                    (chat_b, "Model Scheduling", b"\x00normal interactive conversation"),
                )
                conn.commit()
            finally:
                conn.close()

            # Cron annotation has NO last_user_view_time; chat_a and chat_b share the same
            # second/nanos timestamp, with chat_b written later (higher mtime_ns).
            (ann_dir / f"{cron_id}.pbtxt").write_text('title:"发送每日鼓励与回复"', encoding="utf-8")
            p_a = ann_dir / f"{chat_a}.pbtxt"
            p_b = ann_dir / f"{chat_b}.pbtxt"
            p_arch = ann_dir / f"{archived_id}.pbtxt"
            p_a.write_text('title:"Chat A" last_user_view_time:{seconds:1797904450 nanos:218000000}', encoding="utf-8")
            p_b.write_text('title:"Chat B" last_user_view_time:{seconds:1797904450 nanos:218000000}', encoding="utf-8")
            p_arch.write_text('title:"Old" archived:true last_user_view_time:{seconds:1797909999 nanos:0}', encoding="utf-8")
            os.utime(p_a, ns=(1797904450_221_000_000, 1797904450_221_000_000))
            os.utime(p_b, ns=(1797904450_227_000_000, 1797904450_227_000_000))
            os.utime(p_arch, ns=(1797909999_000_000_000, 1797909999_000_000_000))

            t_cron = self._write_transcript("cron_turn0.jsonl", [
                {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT"},
            ])
            with mock.patch.dict(os.environ, {"AGY_APP_DATA_DIR": str(app_root)}):
                # 1. Background cron automation is detected & rejected by PreInvocation hook
                self.assertTrue(agy_sessions.is_scheduled_automation_conversation(cron_id))
                self.assertFalse(agy_sessions.is_scheduled_automation_conversation(chat_b))
                self.assertIsNone(
                    sidebar_state.extract_user_invocation_session_key({
                        "conversationId": cron_id,
                        "invocationNum": 0,
                        "initialNumSteps": 1,
                        "transcriptPath": str(t_cron),
                        "lastUserInput": "向用户发送每日鼓励",
                    }, flush_retry_delays=()),
                )

                # 2. Normal foreground conversation passes hook extraction
                self.assertEqual(
                    sidebar_state.extract_user_invocation_session_key({
                        "conversationId": chat_b,
                        "invocationNum": 0,
                        "initialNumSteps": 1,
                        "transcriptPath": str(t_cron),
                        "lastUserInput": "hello",
                    }, flush_retry_delays=()),
                    chat_b,
                )

                # 3. detect_latest_viewed_conversation ignores archived & picks chat_b via mtime_ns tiebreak
                latest = agy_sessions.detect_latest_viewed_conversation()
                self.assertIsNotNone(latest)
                self.assertEqual(latest["session_key"], chat_b)
                self.assertEqual(latest["viewed_at_ms"], 1797904450218)
                self.assertEqual(latest["mtime_us"], 1797904450227000)

                # 4. Switching back to chat_a updates latest immediately (cache invalidates on mtime change)
                p_a.write_text('title:"Chat A" last_user_view_time:{seconds:1797904500 nanos:500000000}', encoding="utf-8")
                os.utime(p_a, ns=(1797904500_505_000_000, 1797904500_505_000_000))
                after_switch = agy_sessions.detect_latest_viewed_conversation()
                self.assertEqual(after_switch["session_key"], chat_a)
                self.assertEqual(after_switch["viewed_at_ms"], 1797904500500)

                # 5. Once user explicitly opens cron_id in UI, it gets last_user_view_time and is no longer blocked
                (ann_dir / f"{cron_id}.pbtxt").write_text(
                    'title:"发送每日鼓励与回复" last_user_view_time:{seconds:1797904600 nanos:0}', encoding="utf-8",
                )
                self.assertFalse(agy_sessions.is_scheduled_automation_conversation(cron_id))

                # 6. >12 newer background/archived annotations must NOT evict the real foreground viewed session
                for idx in range(15):
                    bg_id = f"11111111-2222-3333-4444-{idx:012d}"
                    bg_p = ann_dir / f"{bg_id}.pbtxt"
                    bg_p.write_text('title:"archived:true fake" archived:true last_user_view_time:{seconds:1797999999 nanos:0}', encoding="utf-8")
                    os.utime(bg_p, ns=(1797999999_000_000_000 + idx, 1797999999_000_000_000 + idx))
                still_latest = agy_sessions.detect_latest_viewed_conversation()
                self.assertIsNotNone(still_latest)
                self.assertEqual(still_latest["session_key"], cron_id)

                # 7. Quoted title mentioning archived:true must NOT falsely mark conversation archived
                quoted_id = "22222222-3333-4444-5555-666666666666"
                qp = ann_dir / f"{quoted_id}.pbtxt"
                qp.write_text('title:"Fix archived:true bug" last_user_view_time:{seconds:1797904700 nanos:0}', encoding="utf-8")
                self.assertEqual(agy_sessions.detect_latest_viewed_conversation()["session_key"], quoted_id)

                # 8. PermissionError on conversation_summaries.db stat must fail open (return False)
                other_id = "33333333-4444-5555-6666-777777777777"
                with mock.patch.object(agy_sessions, "_stat", side_effect=PermissionError("denied")):
                    self.assertFalse(agy_sessions.is_scheduled_automation_conversation(other_id))


class SessionHookTemplateTests(unittest.TestCase):
    def test_configuration(self):
        config = json.loads((HOOK_DIR / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(set(config), {"codex-session-key"})
        group = config["codex-session-key"]
        self.assertIs(group["enabled"], True)
        self.assertEqual(group["PreInvocation"], [{
            "type": "command",
            "command": 'python "/absolute/path/to/agy-codex-hub/examples/hooks/track_conversation.py"',
            "timeout": 2,
        }])
        entry, = group["PreToolUse"]
        matcher = re.compile(entry["matcher"])
        self.assertEqual(entry["hooks"], [{
            "type": "command",
            "command": 'python "/absolute/path/to/agy-codex-hub/examples/hooks/inject_session_key.py"',
            "timeout": 5,
        }])
        prefixed = (f"mcp_{server}_{tool}" for server in CODEX_SERVER_ALIASES for tool in SESSION_TOOLS)
        for name in ("invoke_subagent", "call_mcp_tool", *SESSION_TOOLS, *prefixed):
            with self.subTest(name=name):
                self.assertIsNotNone(matcher.fullmatch(name))
        unrelated = (f"mcp_{server}_codex-ask" for server in UNRELATED_SERVERS)
        for name in ("codex_ask", "mcp_codex_codex_ask", "mcp_github_create_issue", *unrelated):
            with self.subTest(name=name):
                self.assertIsNone(matcher.fullmatch(name))


class SubagentAndAgyModelHookTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.state_path = self.root / "shared" / "codex-mcp-sidebar-state.json"
        self.prefs_path = self.state_path.with_name("codex-mcp-dev-prefs.json")
        self.profiles_dir = self.root / "profiles"
        self.profiles_dir.mkdir(parents=True, exist_ok=True)
        self.artifact = self.root / "artifacts"
        self.inject_script = HOOK_DIR / "inject_session_key.py"
        self.track_script = HOOK_DIR / "track_conversation.py"
        self.env = dict(
            os.environ,
            HOME=str(self.root),
            USERPROFILE=str(self.root),
            CODEX_PROFILES_DIR=str(self.profiles_dir),
        )
        for key in ("CODEX_SIDEBAR_STATE_FILE", "CODEX_TELEMETRY_FILE"):
            self.env.pop(key, None)

    def _subagent_payload(self, *, type_name="self", model=MISSING, root_id=None, conv_id=CONVERSATION_ID):
        args = {"TypeName": type_name, "Role": "Paper Writer", "Prompt": "Draft intro"}
        if model is not MISSING:
            args["Model"] = model
        payload = {"conversationId": conv_id, "toolCall": {"name": "invoke_subagent", "args": args}}
        if root_id is not None:
            payload["rootConversationId"] = root_id
        return payload

    def test_pretooluse_binds_subagent_model_for_explicit_profile_and_respects_guards(self):
        prefs.write_prefs(self.prefs_path, {"codex_enabled": True, "default_profile": "research_writing"})

        for model_val in (MISSING, None, "", "   ", "inherit", "  INHERIT  "):
            with self.subTest(model=model_val):
                res = process_hook_payload(
                    self._subagent_payload(model=model_val),
                    state_path=self.state_path,
                    prefs_path=self.prefs_path,
                    profiles_dir=self.profiles_dir,
                )
                self.assertEqual(res, {"decision": "allow", "overwrite": {"Model": "Gemini Carbon (High)"}})

        # Explicit model is never hijacked
        for explicit in ("flash", "Gemini Neon (High)", "pro"):
            with self.subTest(explicit=explicit):
                res = process_hook_payload(
                    self._subagent_payload(model=explicit),
                    state_path=self.state_path,
                    prefs_path=self.prefs_path,
                    profiles_dir=self.profiles_dir,
                )
                self.assertEqual(res, PASS_THROUGH)

        # Exempt subagent types (browser, image-generator) are never rewritten
        for exempt in ("browser", " Browser ", "image-generator", "IMAGE-GENERATOR"):
            with self.subTest(exempt=exempt):
                res = process_hook_payload(
                    self._subagent_payload(type_name=exempt, model="inherit"),
                    state_path=self.state_path,
                    prefs_path=self.prefs_path,
                    profiles_dir=self.profiles_dir,
                )
                self.assertEqual(res, PASS_THROUGH)

        # Profile model override takes precedence and normalizes canonical casing
        prefs.write_prefs(
            self.prefs_path,
            {"profile_model_overrides": {"research_writing": {"design_agy_model": "gemini carbon (medium)"}}},
        )
        res_ov = process_hook_payload(
            self._subagent_payload(model="inherit"),
            state_path=self.state_path,
            prefs_path=self.prefs_path,
            profiles_dir=self.profiles_dir,
        )
        self.assertEqual(res_ov, {"decision": "allow", "overwrite": {"Model": "Gemini Carbon (Medium)"}})

        # Unsupported freeform model fails open cleanly
        prefs.write_prefs(
            self.prefs_path,
            {"profile_model_overrides": {"research_writing": {"design_agy_model": "Claude Opus 5.5"}}},
        )
        self.assertEqual(
            process_hook_payload(
                self._subagent_payload(model="inherit"),
                state_path=self.state_path,
                prefs_path=self.prefs_path,
                profiles_dir=self.profiles_dir,
            ),
            PASS_THROUGH,
        )

    def test_pretooluse_inherits_root_session_and_supports_custom_profile_and_cli(self):
        # Custom user profile in isolated CODEX_PROFILES_DIR
        (self.profiles_dir / "sci_carbon.json").write_text(
            json.dumps({
                "id": "sci_carbon",
                "name": "SCI Carbon",
                "name_zh": "SCI 碳模型",
                "two_stage_workflow": {"design": {"agy_model": "Gemini Carbon (High)"}},
            }),
            encoding="utf-8",
        )
        prefs.write_prefs(self.prefs_path, {"codex_enabled": False, "default_profile": "auto"})
        prefs.write_prefs(
            self.prefs_path,
            {"codex_enabled": True, "default_profile": "sci_carbon"},
            session_key="root-session-01",
        )

        # Child subagent inherits permanent root session prefs; conv-* temporary root is ignored
        res_root = process_hook_payload(
            self._subagent_payload(conv_id="child-01", root_id="root-session-01"),
            state_path=self.state_path,
            prefs_path=self.prefs_path,
            profiles_dir=self.profiles_dir,
        )
        self.assertEqual(res_root, {"decision": "allow", "overwrite": {"Model": "Gemini Carbon (High)"}})
        res_temp_root = process_hook_payload(
            self._subagent_payload(conv_id="child-01", root_id="conv-temp-99"),
            state_path=self.state_path,
            prefs_path=self.prefs_path,
            profiles_dir=self.profiles_dir,
        )
        self.assertEqual(res_temp_root, PASS_THROUGH)

        # Real CLI cold-start subprocess test with --state-file & isolated env
        proc = subprocess.run(
            [sys.executable, str(self.inject_script), "--state-file", str(self.state_path)],
            input=json.dumps(self._subagent_payload(conv_id="root-session-01", model="inherit")).encode("utf-8"),
            capture_output=True,
            cwd=self.root,
            env=self.env,
            timeout=5,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            json.loads(proc.stdout.decode("utf-8")),
            {"decision": "allow", "overwrite": {"Model": "Gemini Carbon (High)"}},
        )

        # Missing prefs, auto, or none profile passes through cleanly (no subagent override, no mismatch hint)
        for special_prof in ("auto", "none"):
            prefs.write_prefs(self.prefs_path, {"codex_enabled": True, "default_profile": special_prof})
            self.assertEqual(
                process_hook_payload(
                    self._subagent_payload(conv_id=f"other-{special_prof}"),
                    state_path=self.state_path,
                    prefs_path=self.prefs_path,
                    profiles_dir=self.profiles_dir,
                ),
                PASS_THROUGH,
            )
            pre_out = process_pre_invocation_payload(
                {
                    "conversationId": f"other-{special_prof}",
                    "invocationNum": 0,
                    "initialNumSteps": 2,
                    "modelName": "Gemini Carbon (High)",
                    "artifactDirectoryPath": str(self.artifact),
                },
                state_path=self.state_path,
                prefs_path=self.prefs_path,
                profiles_dir=self.profiles_dir,
            )
            self.assertEqual(len(pre_out["injectSteps"]), 1)
            self.assertNotIn("metadata", pre_out["injectSteps"][0]["systemMessage"])

    def test_production_layout_profiles_sibling_and_corrupt_or_locked_fail_open(self):
        # Production layout: NO CODEX_PROFILES_DIR and NO explicit profiles_dir;
        # MCP stores custom profiles under prefs_path.parent / "profiles".
        prod_env = dict(self.env)
        prod_env.pop("CODEX_PROFILES_DIR", None)
        sibling_profiles = self.prefs_path.parent / "profiles"
        sibling_profiles.mkdir(parents=True, exist_ok=True)
        (sibling_profiles / "lab_paper.json").write_text(
            json.dumps({
                "id": "lab_paper",
                "name": "Lab Paper",
                "name_zh": "实验室论文画像",
                "two_stage_workflow": {"design": {"agy_model": "Gemini Carbon (High)"}},
            }),
            encoding="utf-8",
        )
        (sibling_profiles / "bad_id.json").write_text(
            json.dumps({
                "id": "other_id",
                "name": "Mismatched ID",
                "two_stage_workflow": {"design": {"agy_model": "Gemini Carbon (High)"}},
            }),
            encoding="utf-8",
        )
        (sibling_profiles / "corrupt_prof.json").write_text("{broken json", encoding="utf-8")

        prefs.write_prefs(self.prefs_path, {"codex_enabled": True, "default_profile": "lab_paper"})

        # 1. Real PreToolUse CLI finds sibling profiles/ without CODEX_PROFILES_DIR
        proc_tool = subprocess.run(
            [sys.executable, str(self.inject_script), "--state-file", str(self.state_path)],
            input=json.dumps(self._subagent_payload(conv_id="prod-conv-1", model="inherit")).encode("utf-8"),
            capture_output=True,
            cwd=self.root,
            env=prod_env,
            timeout=5,
        )
        self.assertEqual(proc_tool.returncode, 0, proc_tool.stderr)
        self.assertEqual(
            json.loads(proc_tool.stdout.decode("utf-8")),
            {"decision": "allow", "overwrite": {"Model": "Gemini Carbon (High)"}},
        )

        # 2. Real PreInvocation CLI finds sibling profiles/ and emits cross-family user_markdown hint
        proc_pre = subprocess.run(
            [sys.executable, str(self.track_script), "--state-file", str(self.state_path)],
            input=json.dumps({
                "conversationId": "prod-conv-1",
                "invocationNum": 0,
                "initialNumSteps": 2,
                "modelName": "Gemini Neon (High)",
                "artifactDirectoryPath": str(self.artifact),
            }).encode("utf-8"),
            capture_output=True,
            cwd=self.root,
            env=prod_env,
            timeout=5,
        )
        self.assertEqual(proc_pre.returncode, 0, proc_pre.stderr)
        pre_out = json.loads(proc_pre.stdout.decode("utf-8"))
        self.assertEqual(len(pre_out["injectSteps"]), 2)
        hint_step = pre_out["injectSteps"][1]["systemMessage"]
        self.assertEqual(hint_step["systemMessage"], "")
        self.assertIn("实验室论文画像", hint_step["metadata"]["user_markdown"])
        self.assertIn("Gemini Carbon (High)", hint_step["metadata"]["user_markdown"])

        # 3. Mismatched internal ID or corrupted custom profile JSON fails open cleanly
        for bad_pid in ("bad_id", "corrupt_prof"):
            prefs.write_prefs(self.prefs_path, {"codex_enabled": True, "default_profile": bad_pid})
            with mock.patch.dict(os.environ, {"CODEX_PROFILES_DIR": ""}, clear=False):
                self.assertEqual(
                    process_hook_payload(
                        self._subagent_payload(conv_id="prod-conv-1", model="inherit"),
                        state_path=self.state_path,
                        prefs_path=self.prefs_path,
                    ),
                    PASS_THROUGH,
                )

        # 4. Contended prefs lock on PreToolUse fails open (allow, no overwrite) and recovers once released
        prefs.write_prefs(self.prefs_path, {"codex_enabled": True, "default_profile": "lab_paper"})
        with mock.patch.object(prefs, "read_prefs", side_effect=TimeoutError("prefs lock busy")):
            with mock.patch.dict(os.environ, {"CODEX_PROFILES_DIR": ""}, clear=False):
                self.assertEqual(
                    process_hook_payload(
                        self._subagent_payload(conv_id="prod-conv-1", model="inherit"),
                        state_path=self.state_path,
                        prefs_path=self.prefs_path,
                    ),
                    PASS_THROUGH,
                )
        with mock.patch.dict(os.environ, {"CODEX_PROFILES_DIR": ""}, clear=False):
            self.assertEqual(
                process_hook_payload(
                    self._subagent_payload(conv_id="prod-conv-1", model="inherit"),
                    state_path=self.state_path,
                    prefs_path=self.prefs_path,
                ),
                {"decision": "allow", "overwrite": {"Model": "Gemini Carbon (High)"}},
            )

    def test_preinvocation_zero_token_agy_model_mismatch_hint_dedup_and_isolation(self):
        prefs.write_prefs(self.prefs_path, {"codex_enabled": True, "default_profile": "research_writing"})

        def run_pre(model_name=MISSING):
            payload = {
                "conversationId": CONVERSATION_ID,
                "invocationNum": 0,
                "initialNumSteps": 2,
                "artifactDirectoryPath": str(self.artifact),
            }
            if model_name is not MISSING:
                payload["modelName"] = model_name
            return process_pre_invocation_payload(
                payload,
                state_path=self.state_path,
                prefs_path=self.prefs_path,
                profiles_dir=self.profiles_dir,
            )

        # 1. Start on Carbon (matched) -> only standard config step, no user_markdown hint
        out1 = run_pre("Gemini Carbon (High)")
        self.assertEqual(len(out1["injectSteps"]), 1)
        self.assertNotIn("metadata", out1["injectSteps"][0]["systemMessage"])

        # 2. Switch top dropdown to Neon while prefs unchanged -> emits ONLY zero-token user_markdown hint
        out2 = run_pre("Gemini Neon (High)")
        self.assertEqual(len(out2["injectSteps"]), 1)
        msg2 = out2["injectSteps"][0]["systemMessage"]
        self.assertEqual(msg2["systemMessage"], "")
        self.assertIn("Gemini Carbon (High)", msg2["metadata"]["user_markdown"])
        self.assertIn("Gemini Neon (High)", msg2["metadata"]["user_markdown"])

        # 3. Same mismatched model next turn -> silent
        self.assertEqual(run_pre("Gemini Neon (High)"), {})

        # 4. A -> B -> A (Neon -> Carbon -> Neon) does NOT re-spam already-seen mismatch
        self.assertEqual(run_pre("Gemini Carbon (High)"), {})
        self.assertEqual(run_pre("Gemini Neon (High)"), {})

        # 5. Unknown/auto modelName never emits false-positive hint
        self.assertEqual(run_pre("auto"), {})
        self.assertEqual(run_pre("MODEL_UNKNOWN_999"), {})

        # 6. Lightweight import check remains intact even with explicit research_writing profile enabled
        program = """
import runpy, sys
from pathlib import Path
process = runpy.run_path(sys.argv[1])["process_pre_invocation_payload"]
res = process({"conversationId": "chat:rw", "invocationNum": 0, "modelName": "Gemini Neon (High)"}, state_path=Path(sys.argv[2]), started_at_ms=456)
print(len(res.get("injectSteps", [])))
print(sorted(set(sys.modules) & {"codex_mcp.client", "codex_mcp.discovery", "codex_mcp.telemetry", "codex_mcp.git_audit"}))
"""
        proc = subprocess.run(
            [sys.executable, "-I", "-B", "-c", program, str(self.track_script), str(self.state_path)],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(), ["2", "[]"])
