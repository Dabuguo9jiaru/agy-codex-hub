"""Tests for read-only Antigravity configuration diagnostics."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from codex_mcp import CodexAppServerClient
from codex_mcp.doctor import collect_config_warnings


CORE_TOOLS = [
    "codex-route", "codex-list-models", "codex-ask", "codex-run-task", "codex-start-task",
    "codex-dispatch-wave", "codex-wave-status", "codex-review", "codex-task-status", "agy-codex-open-status",
]
SECRET = "private-test-token"


class TestDoctorConfig(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = self.root / ".gemini" / "config" / "mcp_config.json"
        self.project_config = self.root / ".agents" / "mcp_config.json"
        self.hooks = self.config.with_name("hooks.json")
        self.enterContext(mock.patch.object(Path, "home", return_value=self.root))
        self.enterContext(mock.patch.object(Path, "cwd", return_value=self.root))

    def write_json(self, path: Path, data: object) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def write_hook(self, command: str, *, enabled: bool = True) -> None:
        self.write_json(self.hooks, {
            "session-key": {
                "enabled": enabled,
                "PreToolUse": [{"hooks": [{"type": "command", "command": command}]}],
            },
        })

    def test_default_configs_warn_for_matching_servers_and_core_tools(self) -> None:
        self.write_json(self.config, {"mcpServers": {
            "codex": {"disabled": True, "env": {"TOKEN": SECRET}},
            "codex-dev": {"enabled": False},
            "codex-mcp": {"disabledTools": ["codex-ask", "unrelated_tool"]},
            "unrelated": {"disabled": True, "args": ["other.py", "not_run_server.py"]},
        }})
        self.write_json(self.project_config, {"mcpServers": {
            "codex_local": {"enabledTools": CORE_TOOLS[:-1]},
            "custom-bridge": {"args": [r"C:\project dir\run_server.py"], "disabled": True},
        }})
        warnings = collect_config_warnings(cwd=self.root)
        self.assertEqual(len(warnings), 5)
        for fragments in [
            ("'codex'", "disabled"),
            ("'codex-dev'", "disabled"),
            ("'codex-mcp'", "disabledTools", "codex-ask"),
            ("'codex_local'", "enabledTools", "agy-codex-open-status"),
            ("'custom-bridge'", "disabled"),
        ]:
            self.assertTrue(any(all(part in warning for part in fragments) for warning in warnings), warnings)
        self.assertNotIn(SECRET, " ".join(warnings))
        self.assertNotIn("unrelated", " ".join(warnings))

    def test_legacy_filters_identify_custom_servers_and_do_not_satisfy_core_allowlist(self) -> None:
        self.write_json(self.config, {"mcpServers": {
            "old-allow": {"enabledTools": [*CORE_TOOLS[:-1], "codex_open_status"]},
            "old-block": {"disabledTools": ["codex_ask"]},
            "legacy-only": {"enabledTools": ["codex_review"]},
        }})
        warnings = collect_config_warnings()
        for server, key, old, new in (
            ("old-allow", "enabledTools", "codex_open_status", "agy-codex-open-status"),
            ("old-block", "disabledTools", "codex_ask", "codex-ask"),
            ("legacy-only", "enabledTools", "codex_review", "codex-review"),
        ):
            self.assertTrue(any(all(part in w for part in (server, key, old, new)) for w in warnings), warnings)
        self.assertTrue(any("old-allow" in w and "omits core" in w and "agy-codex-open-status" in w for w in warnings))

    def test_hub_server_names_are_recognized_without_script_args(self) -> None:
        for name in ("agy-codex-hub", "Agy-Codex-Hub", "agy_codex_hub", "agy-codex-hub_hub", "agy_codex_hub_hub"):
            with self.subTest(name=name):
                self.write_json(self.config, {"mcpServers": {
                    name: {"disabled": True},
                    "agy-codex-hubspot": {"disabled": True},
                    "agy-codex-hub-metrics": {"disabled": True, "args": ["metrics.js"]},
                    "codex-other": {"disabled": True, "args": ["metrics.js"]},
                    "codex_metrics": {"disabled": True, "args": ["metrics.js"]},
                }})
                warnings = collect_config_warnings()
                self.assertEqual(len(warnings), 1)
                self.assertIn(f"MCP server {name!r} is disabled", warnings[0])

    def test_explicit_config_paths_are_deduplicated(self) -> None:
        self.write_json(self.config, {"mcpServers": {"agy-codex-hub": {"disabled": True}}})
        self.assertEqual(len(collect_config_warnings(config_paths=[self.config, str(self.config)])), 1)

    def test_hook_path_with_spaces_is_checked_without_exposing_command(self) -> None:
        script = self.root / "hook scripts" / "inject_session_key.py"
        for quote in ('"', "'"):
            with self.subTest(quote=quote):
                self.write_hook(f"python {quote}{script}{quote} --token {SECRET}")
                warnings = collect_config_warnings(hooks_path=self.hooks)
                self.assertEqual(len(warnings), 1)
                self.assertIn("inject_session_key.py", warnings[0])
                self.assertNotIn(SECRET, warnings[0])
        script.parent.mkdir()
        script.touch()
        self.assertEqual(collect_config_warnings(), [])

    def test_hook_matcher_warns_once_for_enabled_injectors_without_hub_coverage(self) -> None:
        (self.root / "inject_session_key.py").touch()
        hook = {"command": f"python inject_session_key.py --token {SECRET}"}
        self.write_json(self.hooks, {
            "legacy": {"PreToolUse": [
                {"matcher": "call_mcp_tool|mcp_agy-codex-hub_codex-.*", "hooks": [hook]},
                {"hooks": [{"command": "python unrelated.py"}]},
                {"enabled": False, "hooks": [hook]},
                {"hooks": [{**hook, "enabled": False}]},
            ]},
            "invalid": {"PreToolUse": [{"matcher": "[", "hooks": [hook]}]},
            "disabled": {"enabled": False, "PreToolUse": [{"hooks": [hook]}]},
        })
        warning, = collect_config_warnings()
        self.assertIn("PreToolUse", warning)
        self.assertIn("matcher", warning)
        self.assertIn("agy-codex-hub_hub", warning)
        self.assertNotIn(SECRET, warning)

    def test_any_covering_or_unrestricted_injector_suppresses_matcher_warning(self) -> None:
        (self.root / "inject_session_key.py").touch()
        hooks = [{"command": "python inject_session_key.py"}]
        for matcher in (None, "", "*", r"mcp_(?:agy-codex-hub|agy-codex-hub_hub)_codex-.*", r"mcp_.*_codex-ask"):
            entry = {"hooks": hooks}
            if matcher is not None:
                entry["matcher"] = matcher
            with self.subTest(matcher=matcher):
                self.write_json(self.hooks, {
                    "legacy": {"PreToolUse": [{"matcher": "call_mcp_tool", "hooks": hooks}]},
                    "other": {"PreToolUse": [entry]},
                })
                self.assertEqual(collect_config_warnings(), [])

    def test_flat_pre_invocation_checks_script_even_without_pre_tool_use(self) -> None:
        script = self.root / "hook scripts" / "track_conversation.py"
        group = {"PreInvocation": [
            None, {"command": "python unrelated.py"},
            {"type": "command", "command": f'python "{script}" --token {SECRET}'},
        ]}
        self.write_json(self.hooks, {"tracker": group, "disabled": {**group, "enabled": False}})
        warning, = collect_config_warnings()
        self.assertIn("PreInvocation", warning)
        self.assertIn("track_conversation.py", warning)
        self.assertNotIn(SECRET, warning)
        script.parent.mkdir()
        script.touch()
        self.assertEqual(collect_config_warnings(), [])

    def test_unquoted_relative_hook_path_and_disabled_hook_group(self) -> None:
        script = self.root / "hooks" / "inject_session_key.py"
        command = "python hooks/inject_session_key.py"
        self.write_hook(command, enabled=False)
        self.assertEqual(collect_config_warnings(), [])
        self.write_hook(command)
        self.assertEqual(len(collect_config_warnings()), 1)
        script.parent.mkdir()
        script.touch()
        self.assertEqual(collect_config_warnings(), [])

    def test_missing_unreadable_and_clean_config_files(self) -> None:
        self.assertEqual(collect_config_warnings(), [])
        self.hooks.mkdir(parents=True)
        self.config.write_bytes(b"invalid JSON")
        self.assertEqual(collect_config_warnings(), [])
        self.write_json(self.config, {"mcpServers": {
            "codex": {"enabled": True, "enabledTools": CORE_TOOLS, "disabledTools": ["other_tool"]},
        }})
        self.assertEqual(collect_config_warnings(), [])

    def test_client_doctor_attaches_warnings_without_changing_health(self) -> None:
        dist = self.root / "ui" / "dist"
        dist.mkdir(parents=True)
        for name in ("dashboard.html", "sidebar.html"):
            (dist / name).write_text("test bundle", encoding="utf-8")
        client = CodexAppServerClient(sys.executable)
        self.addCleanup(client.shutdown)
        models = {
            "user_agent": "codex/test", "account": {"type": "chatgpt"},
            "configured_default_model": "test-model", "configured_default_reasoning_effort": "high",
            "models": [],
        }
        with (
            mock.patch("codex_mcp.client._PROJECT_ROOT", self.root),
            mock.patch("codex_mcp.client.read_codex_defaults", return_value={}),
            mock.patch.object(client, "ensure_started"),
            mock.patch.object(client, "list_models", return_value=models),
        ):
            clean = client.run_doctor()
            self.write_json(self.config, {"mcpServers": {
                "codex": {"disabled": True, "env": {"TOKEN": SECRET}},
            }})
            self.write_hook("python inject_session_key.py")
            report = client.run_doctor()
        self.assertTrue(clean["ok"])
        self.assertNotIn("warnings", clean)
        self.assertTrue(report["ok"])
        self.assertNotIn("errors", report)
        self.assertEqual(report["warnings"], collect_config_warnings())
        self.assertEqual(len(report["warnings"]), 2)

    def test_hook_path_expands_env_vars_and_skips_unexpanded_vars(self) -> None:
        script = self.root / "env_hooks" / "inject_session_key.py"
        script.parent.mkdir(parents=True)
        script.touch()
        with mock.patch.dict("os.environ", {"TEST_HOOK_DIR": str(script.parent)}):
            self.write_hook('python "$TEST_HOOK_DIR/inject_session_key.py"')
            self.assertEqual(collect_config_warnings(), [])
        self.write_hook('python "$UNDEFINED_HOOK_DIR_XYZ/inject_session_key.py"')
        self.assertEqual(collect_config_warnings(), [])

    def test_doctor_preserves_warnings_alongside_errors(self) -> None:
        client = CodexAppServerClient(sys.executable)
        self.addCleanup(client.shutdown)
        self.write_json(self.config, {"mcpServers": {"codex": {"disabled": True}}})
        with (
            mock.patch("codex_mcp.client._PROJECT_ROOT", self.root),
            mock.patch("codex_mcp.client.read_codex_defaults", return_value={}),
            mock.patch.object(client, "ensure_started", side_effect=RuntimeError("boom")),
        ):
            report = client.run_doctor()
        self.assertFalse(report["ok"])
        self.assertTrue(report.get("errors"))
        self.assertEqual(len(report.get("warnings") or []), 1)
        self.assertNotIn(SECRET, json.dumps(report))
