"""Contract-freeze, import-compatibility, telemetry-equivalence, and UI bundle security tests."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import Mock

import codex_mcp
from codex_mcp.telemetry import TelemetryStore
from codex_mcp.tool_registry import TOOL_SPECS
import run_server


REPO_ROOT = Path(__file__).resolve().parent.parent


class TestPublicContractFreeze(unittest.TestCase):
    def test_exact_53_tools_and_resources_preserved(self) -> None:
        self.assertEqual(len(TOOL_SPECS), 53)
        self.assertEqual(len(run_server.TOOLS), 53)
        public_names = [tool["name"] for tool in run_server.TOOLS]
        self.assertEqual(len(set(public_names)), 53)
        self.assertEqual(set(public_names), {spec.public_name for spec in TOOL_SPECS})

        app_only_specs = {spec.public_name for spec in TOOL_SPECS if spec.app_only}
        for tool in run_server.TOOLS:
            self.assertIn("annotations", tool)
            self.assertIn("openWorldHint", tool["annotations"])
            if tool["name"] in app_only_specs:
                vis = ((tool.get("_meta") or {}).get("ui") or {}).get("visibility")
                self.assertEqual(vis, ["app"], f"App-only tool {tool['name']} must declare visibility=['app']")

        uris = [res["uri"] for res in run_server.RESOURCES]
        self.assertEqual(uris, [run_server.SIDEBAR_URI, run_server.DASHBOARD_URI])
        for res in run_server.RESOURCES:
            self.assertEqual(res["mimeType"], run_server.MIME_MCP_APP)

    def test_agents_public_schema(self):
        tools = {t["name"]: t for t in run_server.TOOLS}
        agents = tools["agy-codex-agents"]
        self.assertNotIn("_meta", agents)
        props = agents["inputSchema"]["properties"]
        self.assertEqual(props["action"]["enum"], ["list", "discover_models", "save_agent", "set_models", "set_sidebar_visibility"])
        self.assertNotIn("run_smoke_prompt", props)
        self.assertEqual(props["sidebar_engine_visibility"], run_server.PREFS_UPDATE_SCHEMA["properties"]["sidebar_engine_visibility"])
        for schema in (props, tools["codex-app-pi-agent"]["inputSchema"]["properties"]):
            self.assertEqual(schema["model_selection_mode"]["enum"], ["auto", "selected"])
            for key in ("models", "selected_models"):
                self.assertEqual(schema[key]["maxItems"], 120)
        for command in ("/codex-profile", "/codex-agent"):
            self.assertIn(command, tools["agy-codex-app-launch-skill"]["description"])

    def test_agent_creator_prompt_and_profile_default(self):
        from codex_mcp.client_orchestration import launch_profile_skill

        create = Mock(return_value={"launched": True})
        launch_profile_skill(None, skill_command="/codex-agent", name=" Local ", source_text=" notes ",
                             template_mode="template_edit", base_profile_id="ignored", create_conv_fn=create)
        create.assert_called_once_with(
            "/codex-agent\n请帮我接入或配置执行智能体，并自动识别已接入的模型：\n目标智能体：Local\n\n补充描述与需求：\nnotes",
            title="接入智能体：Local", tags=["codex-agent"],
        )
        launch_profile_skill(None, skill_command="codex-agent", create_conv_fn=create)
        create.assert_called_with("/codex-agent", title="接入执行智能体 (/codex-agent)", tags=["codex-agent"])
        launch_profile_skill(None, create_conv_fn=create)
        create.assert_called_with("/codex-profile", title="创建自定义领域画像 (/codex-profile)", tags=["codex-profile"])

    def test_run_server_and_package_exports_preserved(self) -> None:
        required_run_server = (
            "CARD_URI",
            "COLLABORATION_PATTERNS",
            "DASHBOARD_URI",
            "DEFAULT_IMAGE_VARIANTS",
            "EXECUTION_TRACKS",
            "FAST_TOOLS",
            "HANDOFF_TOOLS",
            "MAX_STRUCTURED_BYTES",
            "MAX_WAVE_SUBTASKS",
            "MIME_MCP_APP",
            "PREFS_UPDATE_SCHEMA",
            "REASONING_EFFORTS",
            "REPO_ROOT",
            "RESOURCES",
            "REVIEWER_ROLES",
            "RISK_LEVELS",
            "SERVER_INFO",
            "SIDEBAR_URI",
            "TOOLS",
            "TOOL_SPECS",
            "UI_DIST_DIR",
            "__version__",
            "_bound_structured_content",
            "_cached_agy_quota_provider",
            "_call_tool",
            "_dispatch_request",
            "_format_tool_output",
            "_read_ui_bundle_chunk",
            "_read_ui_resource",
            "_sidebar_telemetry",
            "_uses_fast_lane",
            "get_routing_policy",
            "handle_message",
            "main",
        )
        for attr in required_run_server:
            self.assertTrue(hasattr(run_server, attr), f"run_server missing export {attr!r}")

        for attr in ("__version__", "CodexAppServerClient", "TelemetryStore", "find_codex_exe", "_normalize_token_usage"):
            self.assertTrue(hasattr(codex_mcp, attr), f"codex_mcp missing export {attr!r}")

    def test_five_way_version_consistency(self) -> None:
        version = codex_mcp.__version__
        plugin_json = json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))
        pkg_json = json.loads((REPO_ROOT / "ui" / "package.json").read_text(encoding="utf-8"))
        pyproject_txt = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        shared_txt = (REPO_ROOT / "ui" / "src" / "shared.ts").read_text(encoding="utf-8")

        toml_match = re.search(r'^version\s*=\s*"([^"]+)"', pyproject_txt, re.M)
        ts_match = re.search(r'export\s+const\s+APP_VERSION\s*=\s*"([^"]+)"', shared_txt)
        self.assertIsNotNone(toml_match)
        self.assertIsNotNone(ts_match)
        self.assertEqual(plugin_json["version"], version)
        self.assertEqual(pkg_json["version"], version)
        self.assertEqual(toml_match.group(1), version)
        self.assertEqual(ts_match.group(1), version)

    def test_ui_bundle_chunk_reconstruction_and_hash(self) -> None:
        for bundle_name, uri in (("sidebar", run_server.SIDEBAR_URI), ("dashboard", run_server.DASHBOARD_URI)):
            first = run_server._read_ui_bundle_chunk(bundle_name, 0)
            self.assertTrue(first["ok"])
            total = first["total_chunks"]
            self.assertGreaterEqual(total, 1)
            parts = [first["chunk"]]
            for idx in range(1, total):
                nxt = run_server._read_ui_bundle_chunk(bundle_name, idx)
                self.assertEqual(nxt["build_hash"], first["build_hash"])
                self.assertEqual(nxt["total_chunks"], total)
                parts.append(nxt["chunk"])
            joined = "".join(parts)
            expected_hash = hashlib.sha256(joined.encode("utf-8")).hexdigest()[:12]
            self.assertEqual(expected_hash, first["build_hash"])
            html = run_server._read_ui_resource(uri)
            self.assertIn(joined[:128], html)


class TestTelemetryEquivalenceAndIsolation(unittest.TestCase):
    def test_snapshot_mutation_safety_and_cache_invalidation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "telemetry.jsonl"
            store = TelemetryStore(path=path)
            for idx in range(25):
                cid = store.start_call(
                    tool="codex_ask" if idx % 2 == 0 else "codex_review",
                    model="gpt-6.3-astra",
                    reasoning_effort="high",
                    sandbox="read-only",
                    cwd=tmp,
                    prompt=f"task {idx}",
                    session_key="sess-alpha" if idx % 3 == 0 else "sess-beta",
                    profile_id="software_engineering",
                )
                store.finish_call(
                    cid,
                    status="completed" if idx % 5 != 0 else "failed",
                    duration_ms=100 + idx * 10,
                    token_usage={"input_tokens": 100, "cached_input_tokens": 40, "output_tokens": 50, "total_tokens": 150},
                    review_verdict="pass" if idx % 2 == 1 else None,
                    review_round=1 if idx % 2 == 1 else None,
                    blocker_count=0 if idx % 2 == 1 else None,
                )

            # Start an active call to simulate live polling while history stays fixed
            live_id = store.start_call(
                tool="codex_run_task",
                model="gpt-6.3-astra",
                reasoning_effort="high",
                sandbox="workspace-write",
                cwd=tmp,
                prompt="live running task",
                session_key="sess-alpha",
            )
            snap1 = store.get_snapshot(limit=20, session_key="sess-alpha", session_only=True)
            snap1_copy = copy.deepcopy(snap1)

            # Caller mutating returned snapshot must NEVER pollute subsequent calls
            snap1["stats"]["total_calls"] = -999
            snap1["stats"]["daily_7d"][0]["calls"] = -999
            snap1["stats"]["by_model"][0]["calls"] = -999
            snap1["history"][0]["prompt_preview"] = "CORRUPTED"

            store.record_step(live_id, kind="tool", label="step 1")
            snap2 = store.get_snapshot(limit=20, session_key="sess-alpha", session_only=True)
            self.assertEqual(snap2["stats"], snap1_copy["stats"])
            self.assertEqual(len(snap2["history"]), len(snap1_copy["history"]))
            self.assertEqual(snap2["history"][0]["prompt_preview"], snap1_copy["history"][0]["prompt_preview"])

            # Finishing a call must immediately invalidate cached history stats
            store.finish_call(live_id, status="completed", duration_ms=250)
            snap3 = store.get_snapshot(limit=20, session_key="sess-alpha", session_only=True)
            self.assertEqual(snap3["stats"]["total_calls"], snap1_copy["stats"]["total_calls"] + 1)

            # Clearing must immediately reset stats to 0
            store.clear()
            snap4 = store.get_snapshot(limit=20)
            self.assertEqual(snap4["stats"]["total_calls"], 0)
            self.assertEqual(snap4["history"], [])


class TestUiBundleSecurity(unittest.TestCase):
    def test_dist_bundles_include_active_zod_jitless_config_and_no_script_breakout(self) -> None:
        dist = REPO_ROOT / "ui" / "dist"
        for name in ("card.html", "sidebar.html", "dashboard.html"):
            html = (dist / name).read_text(encoding="utf-8")
            self.assertRegex(
                html,
                r"\{\s*jitless\s*:\s*(?:!0|true)\s*\}",
                f"{name} must actively call jitless:true config for strict CSP",
            )
            scripts = re.findall(r"<script\b[^>]*>([\s\S]*?)</script>", html, re.IGNORECASE)
            self.assertEqual(len(scripts), 1, f"{name} should contain exactly one inline module script")

    def test_csp_build_gate_rejects_missing_or_disabled_jitless(self) -> None:
        import shutil
        import subprocess

        if shutil.which("node") is None:
            self.skipTest("node executable not available in standalone Python environment")

        # Imports zero-dependency ./csp-gate.mjs (works even when ui/node_modules is not installed)
        node_script = (
            "import { verifyBundleCspAndIntegrity } from './csp-gate.mjs';"
            "const baseHtml = '<script type=\"module\">console.log(1)</script>';"
            "let failed1 = false;"
            "try { verifyBundleCspAndIntegrity('x.html', baseHtml, 'if(cfg.jitless){}', { inputs: { 'src/zod-csp.ts': {} } }); } catch { failed1 = true; }"
            "let failed2 = false;"
            "try { verifyBundleCspAndIntegrity('x.html', baseHtml, 'cfg({jitless:!1})', { inputs: { 'src/zod-csp.ts': {} } }); } catch { failed2 = true; }"
            "let failed3 = false;"
            "try { verifyBundleCspAndIntegrity('x.html', baseHtml, 'cfg({jitless:!0})', { inputs: { 'src/card.ts': {} } }); } catch { failed3 = true; }"
            "let failed4 = false;"
            "try { verifyBundleCspAndIntegrity('x.html', baseHtml, 'cfg({jitless:!0})', {}); } catch { failed4 = true; }"
            "verifyBundleCspAndIntegrity('x.html', baseHtml, 'cfg({jitless:!0})', { inputs: { 'src/zod-csp.ts': {} } });"
            "if (!failed1 || !failed2 || !failed3 || !failed4) process.exit(1);"
            "console.log('CSP_GATE_NEGATIVE_TESTS_OK');"
        )
        res = subprocess.run(
            ["node", "--input-type=module", "-e", node_script],
            cwd=str(REPO_ROOT / "ui"),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr or res.stdout)
        self.assertIn("CSP_GATE_NEGATIVE_TESTS_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
