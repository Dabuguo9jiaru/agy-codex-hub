"""Check the MCP boundary against the registry and independently shipped clients."""

from collections import Counter
import json
from pathlib import Path
import re
import threading
import tomllib
from types import SimpleNamespace
import unittest
from unittest import mock

import run_server
from codex_mcp import __version__, agy_tools, tool_registry as registry
from examples.hooks.inject_session_key import SESSION_KEY_TOOLS


ROOT = Path(__file__).resolve().parents[1]


def call(name):
    return {"jsonrpc": "2.0", "id": name, "method": "tools/call", "params": {"name": name, "arguments": {}}}


class TestToolRegistry(unittest.TestCase):
    def test_project_version_matches_runtime(self):
        with (ROOT / "pyproject.toml").open("rb") as project:
            self.assertEqual(tomllib.load(project)["project"]["version"], __version__)

    def test_list_and_example_config_match_the_public_contract(self):
        tools = run_server.handle_message(mock.Mock(), {"method": "tools/list"})["tools"]
        names = [tool["name"] for tool in tools]
        self.assertEqual(len(names), 53)
        self.assertEqual(len(set(names)), 53)
        self.assertEqual(set(names), registry.PUBLIC_TO_INTERNAL.keys())
        namespaces = Counter()
        for name in names:
            match = re.fullmatch(r"(agy-codex|codex|agy)-[a-z0-9]+(?:-[a-z0-9]+)*", name)
            self.assertIsNotNone(match, name)
            namespaces[match[1]] += 1
            internal_id = registry.resolve_public_tool_name(name)
            self.assertEqual(registry.public_name_for(internal_id), name)
        self.assertEqual(namespaces, {"agy-codex": 18, "codex": 26, "agy": 9})
        app_only = {t["name"] for t in tools if t.get("_meta", {}).get("ui", {}).get("visibility") == ["app"]}
        self.assertEqual(app_only, {s.public_name for s in registry.TOOL_SPECS if s.app_only})
        config = json.loads((ROOT / "examples/mcp_config.json").read_text(encoding="utf-8"))
        self.assertEqual(set(config["mcpServers"]["agy-codex-hub"]["tools"]), set(names))

    def test_all_tool_input_schemas_use_valid_json_schema_types(self):
        valid_types = {"object", "array", "string", "number", "integer", "boolean", "null"}

        def assert_valid_schema(node, path):
            self.assertIsInstance(node, dict, path)
            schema_type = node.get("type")
            if schema_type is not None:
                if isinstance(schema_type, str):
                    self.assertIn(schema_type, valid_types, f"{path}: invalid type {schema_type!r}")
                elif isinstance(schema_type, list):
                    for item in schema_type:
                        self.assertIn(item, valid_types, f"{path}: invalid type {item!r}")
                else:
                    self.fail(f"{path}: invalid type declaration {schema_type!r}")
            if isinstance(node.get("properties"), dict):
                for key, sub in node["properties"].items():
                    assert_valid_schema(sub, f"{path}.properties.{key}")
            if isinstance(node.get("items"), dict):
                assert_valid_schema(node["items"], f"{path}.items")
            if isinstance(node.get("additionalProperties"), dict):
                assert_valid_schema(node["additionalProperties"], f"{path}.additionalProperties")
            for combiner in ("anyOf", "oneOf", "allOf"):
                if isinstance(node.get(combiner), list):
                    for idx, sub in enumerate(node[combiner]):
                        assert_valid_schema(sub, f"{path}.{combiner}[{idx}]")

        tools = run_server.handle_message(mock.Mock(), {"method": "tools/list"})["tools"]
        for tool in tools:
            assert_valid_schema(tool["inputSchema"], tool["name"])

    def test_ui_constants_and_internal_id_mapping(self):
        source = (ROOT / "ui/src/tool-names.ts").read_text(encoding="utf-8")
        constants = dict(re.findall(r'''^\s*(\w+):\s*["']([^"']+)["']''', source, re.M))
        self.assertCountEqual(constants.values(), registry.PUBLIC_TO_INTERNAL.keys())
        references = re.findall(r"^\s*(codex_\w+):\s*MCP_TOOLS\.(\w+)", source, re.M)
        self.assertEqual({key: constants[ref] for key, ref in references}, registry.INTERNAL_TO_PUBLIC)

    def test_hook_matches_session_tools(self):
        self.assertEqual(len(registry.SESSION_KEY_PUBLIC_TOOLS), 13)
        self.assertEqual(SESSION_KEY_TOOLS, registry.SESSION_KEY_PUBLIC_TOOLS)

    def test_legacy_names_only_return_migration_guidance(self):
        client, bridge = mock.Mock(), mock.Mock()
        for old, new in registry.INTERNAL_TO_PUBLIC.items():
            with self.subTest(old=old):
                self.assertIsNone(registry.resolve_public_tool_name(old))
                result = run_server.handle_message(client, call(old), agy_bridge=bridge)
                self.assertTrue(result["isError"])
                self.assertIn(f"Tool '{old}' was renamed to '{new}'", result["content"][0]["text"])
                with self.assertRaisesRegex(LookupError, new):
                    run_server._call_tool(client, old, {})
        for unknown in ("codex_unknown", "agy-unknown"):
            with self.assertRaisesRegex(LookupError, f"Unknown tool: {unknown}"):
                run_server.handle_message(client, call(unknown), agy_bridge=bridge)
        self.assertEqual(client.mock_calls, [])
        self.assertEqual(bridge.mock_calls, [])

    def test_hub_calls_never_dispatch_to_bridge(self):
        self.assertEqual(agy_tools.METHODS, {
            "agy-app-overview": "get_overview",
            "agy-app-refresh-quota": "refresh_quota",
            "agy-app-switch-account": "switch_account",
            "agy-app-set-auto-switch": "set_auto_switch",
            "agy-app-remove-account": "remove_account",
            "agy-app-oauth-login": "oauth_login",
            "agy-app-warmup": "warmup",
            "agy-remote-status": "remote_status",
            "agy-remote-switch": "remote_switch",
        })
        with (
            mock.patch.object(run_server, "call_agy_tool") as bridge_call,
            mock.patch.object(run_server, "_call_tool", return_value={}) as local_call,
        ):
            for name in registry.PUBLIC_TO_INTERNAL:
                if name.startswith("agy-codex-"):
                    client = mock.Mock()
                    run_server.handle_message(client, call(name), agy_bridge=mock.Mock())
                    local_call.assert_called_with(client, name, {}, request_received_at=None)
            bridge_call.assert_not_called()

    def test_stdio_selects_lanes_before_execution(self):
        expected = {
            "agy-codex-app-get-telemetry": "mcp-fast",
            "agy-codex-agents": "mcp-fast",
            "codex-app-global-rules": "mcp-fast",
            "agy-codex-open-monitor": "mcp-work",
            "agy-codex-app-health": "mcp-work",
            "codex-ask": "mcp-handoff",
            "agy-app-overview": "mcp-agy",
            "codex_app_agy_overview": threading.current_thread().name,
            "codex_ask": threading.current_thread().name,
        }
        lanes = {}

        def capture(client, message, received_at, agy_bridge=None):
            lanes[message["id"]] = threading.current_thread().name.split("_")[0]

        lines = [json.dumps(call(name)).encode() for name in expected]
        with (
            mock.patch.object(run_server.sys, "stdin", SimpleNamespace(buffer=lines)),
            mock.patch.object(run_server, "CodexAppServerClient"),
            mock.patch.object(run_server, "AgyBridge"),
            mock.patch.object(run_server, "_cached_agy_quota_provider"),
            mock.patch.object(run_server, "_dispatch_request", side_effect=capture),
        ):
            self.assertEqual(run_server.main([]), 0)
        self.assertEqual(lanes, expected)

    def test_job_header_uses_public_name_without_changing_stored_id(self):
        client = mock.Mock()
        client.task_status.return_value = {"job_id": "j", "status": "completed", "tool": "codex_start_task"}
        message = call("codex-task-status")
        message["params"]["arguments"]["job_id"] = "j"
        result = run_server.handle_message(client, message)
        self.assertIn("Tool: codex-start-task", result["content"][0]["text"].splitlines()[0])
        self.assertNotIn("codex_start_task", result["content"][0]["text"])
        self.assertEqual(result["structuredContent"]["tool"], "codex_start_task")
