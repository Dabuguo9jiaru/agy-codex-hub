import io
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import unittest
from unittest import mock

from examples.hooks.inject_session_key import PASS_THROUGH, SESSION_KEY_TOOLS, process_hook_payload


HOOK_DIR = Path(__file__).resolve().parents[1] / "examples" / "hooks"
CONVERSATION_ID = "Session-123._:abc"
SESSION_TOOLS = (
    "codex-list-models",
    "codex-ask",
    "codex-run-task",
    "codex-start-task",
    "codex-review",
    "codex-generate-image",
    "agy-codex-open-status",
    "agy-codex-resolve-quota-decision",
)
REJECTING_TOOLS = (
    "codex-task-status",
    "codex-cancel-task",
    "codex-manage-threads",
    "codex-use-reset-credit",
)
CODEX_SERVER_ALIASES = (
    "agy-codex-hub", "agy_codex_hub", "codex", "codex-dev", "codex-mcp",
    "Agy-Codex-Hub", "CODEX", "Codex-Dev", "cOdEx-McP",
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
    return {"decision": "ask", "overwrite": {"session_key": conversation_id}}


def lazy_rewrite(arguments=None):
    expected_args = {**(arguments or {}), "session_key": CONVERSATION_ID}
    return {"decision": "ask", "overwrite": {"Arguments": expected_args}}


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

    def test_codex_server_aliases(self):
        for server in CODEX_SERVER_ALIASES:
            with self.subTest(server=server):
                self.assertEqual(process_hook_payload(lazy_call(server=server)), lazy_rewrite())
                eager_call = direct_call(f"mcp_{server}_codex-ask")
                self.assertEqual(process_hook_payload(eager_call), direct_rewrite())

    def test_rejecting_app_and_other_tools_pass_through(self):
        self.assertEqual(PASS_THROUGH, {"decision": "ask"})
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


class SessionHookTemplateTests(unittest.TestCase):
    def test_configuration(self):
        config = json.loads((HOOK_DIR / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(set(config), {"codex-session-key"})
        group = config["codex-session-key"]
        self.assertIs(group["enabled"], True)
        entry, = group["PreToolUse"]
        matcher = re.compile(entry["matcher"])
        self.assertEqual(entry["hooks"], [{
            "type": "command",
            "command": 'python "/absolute/path/to/agy-codex-hub/examples/hooks/inject_session_key.py"',
            "timeout": 5,
        }])
        prefixed = (f"mcp_{server}_{tool}" for server in CODEX_SERVER_ALIASES for tool in SESSION_TOOLS)
        for name in ("call_mcp_tool", *SESSION_TOOLS, *prefixed):
            with self.subTest(name=name):
                self.assertIsNotNone(matcher.fullmatch(name))
        unrelated = (f"mcp_{server}_codex-ask" for server in UNRELATED_SERVERS)
        for name in ("codex_ask", "mcp_codex_codex_ask", "mcp_github_create_issue", *unrelated):
            with self.subTest(name=name):
                self.assertIsNone(matcher.fullmatch(name))
