import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import run_server
from codex_mcp.client import CodexAppServerClient
from codex_mcp.tool_registry import TOOL_SPECS


class TestEngineManagement(unittest.TestCase):
    def setUp(self):
        self.cwd = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, CODEX_TELEMETRY_FILE=str(Path(self.cwd) / "telemetry.jsonl")))
        self.client = CodexAppServerClient()
        self.addCleanup(self.client.shutdown)
        self.config = dict(id="test_cli", name="Test CLI", executable=sys.executable, supports_readonly=True,
                           args=["-c", "import sys;print('OK' if sys.stdin.read() else 'missing')"])

    def call(self, action, **args):
        response = run_server.handle_message(self.client, {
            "jsonrpc": "2.0", "id": "test", "method": "tools/call",
            "params": {"name": "codex-app-pi-agent", "arguments": dict(action=action, **args)},
        })
        self.assertFalse(response.get("isError"), response)
        return response["structuredContent"]

    def test_public_contract(self):
        self.assertEqual(len(run_server.TOOLS), len(TOOL_SPECS))
        self.assertIn("codex-app-pi-agent", {tool["name"] for tool in run_server.TOOLS})

    def test_status_and_actions(self):
        with patch("codex_mcp.client.get_pi_status", return_value=dict(ok=True, ready=False, installed=False)):
            status = self.call("status", session_key=None)
            self.assertIn("codex_runtime", status)
            self.assertEqual(status["active_engine"], "codex")
            self.assertEqual(len(status["engines"]), 5)
            saved = self.call("engine_save", engine=self.config, expected_revision=0, create_only=True)
            self.assertEqual(saved["engine"]["id"], "test_cli")
            self.assertEqual(saved["revision"], 1)
            with self.assertRaisesRegex(ValueError, "ENGINE_ALREADY_EXISTS"):
                self.client.manage_pi_agent(action="engine_save", engine=self.config, expected_revision=1, create_only=True)
            self.assertEqual(len(self.call("engine_list")["engines"]), 6)
            selected = self.call("engine_select", engine_id="test_cli", session_key="chat")
            self.assertEqual(selected["active_engine"], "test_cli")
            self.assertEqual(self.call("status", session_key="chat")["execution_engine"], "test_cli")
            self.assertEqual(self.client.get_prefs()["execution_engine"], "codex")
            for action in ("engine_probe", "engine_test"):
                with patch.object(self.client, "_execute_external_turn") as smoke:
                    result = self.call(action, engine_id="test_cli")
                    self.assertTrue(result["ok"], result)
                    self.assertIn("Python", result["version"])
                    smoke.assert_not_called()
            result = self.call("engine_test", engine_id="test_cli", run_smoke_prompt=True, cwd=self.cwd)
            self.assertEqual(result["output_preview"].strip(), "OK")
            self.assertFalse(self.client.external_thread_store.list_all())
            self.call("engine_delete", engine_id="test_cli", expected_revision=1)
            with self.assertRaisesRegex(ValueError, "deleted"):
                self.client.ask(prompt="test", session_key="chat")
            self.assertEqual(self.call("engine_reset", session_key="chat")["active_engine"], "codex")

    def test_models_edit_discover_and_smoke(self):
        store = self.client.custom_engine_store
        store.save(dict(self.config, model_flag="-m", models_args=["-c", "print('connected')"],
                        args=["-c", "import sys;sys.stdin.read();print(sys.argv[-1])"]))
        edited = self.call("engine_models", engine_id="test_cli", models=["mine"], default_model="mine",
                           expected_revision=1)
        self.assertEqual(edited["engines_revision"], 2)
        self.assertEqual(edited["engine"]["default_model"], "mine")
        self.assertEqual(edited["engines"][-1]["configured_models"], ["mine"])
        result = self.call("engine_models", engine_id="test_cli", refresh=True, cwd=self.cwd)
        self.assertEqual(result["models"], ["mine", "connected"])
        smoke = self.call("engine_test", engine_id="test_cli", run_smoke_prompt=True, test_model="other", cwd=self.cwd)
        self.assertEqual(smoke["tested_model"], "other")
        self.assertEqual(smoke["confirmed_model"], "other")
        self.assertEqual(smoke["output_preview"].strip(), "other")
        self.call("engine_models", engine_id="opencode", models=["org/own"], expected_revision=2)
        res = self.call("engine_models", engine_id="opencode", default_model="org/own", expected_revision=3)
        self.assertEqual(res["configured_models"], ["org/own"])
        self.assertEqual(res["default_model"], "org/own")
        with self.assertRaisesRegex(ValueError, "ENGINE_REVISION_CONFLICT"):
            self.client.manage_pi_agent(action="engine_models", engine_id="test_cli", models=[], expected_revision=1)
        with patch.object(self.client, "list_models", return_value={"models": [{"id": "live"}]}), \
             patch("codex_mcp.client.get_pi_status", return_value={"installed": True, "ready": True}), \
             patch("codex_mcp.engines.registry.discover_pi_custom_providers", return_value={"providers": [], "models": []}), \
             patch("codex_mcp.engines.registry.discover_codex_custom_providers", return_value={"providers": [], "models": []}):
            for eid in ("pi", "codex"):
                result = self.call("engine_models", engine_id=eid)
                self.assertEqual(result["models"], ["live"])
                self.assertEqual(result["discovered_models"], ["live"])
                self.assertEqual(result["candidate_models"], ["live"])
                self.assertEqual(result["selected_models"], ["live"])
                self.assertEqual(result["model_selection_mode"], "auto")
                self.assertEqual(result["preset_models"], [])
                self.assertEqual(result["supported_efforts"][-1], "persistent")

    def test_engine_models_selection_fields_on_save_and_read(self):
        saved = self.call("engine_models", engine_id="claude-code", models=["private"], default_model="opus",
                          model_selection_mode="selected", selected_models=["opus"], expected_revision=0)
        self.assertEqual(saved["engines_revision"], 1)
        self.assertIn(saved["engine"], saved["engines"])
        for result in (saved, self.call("engine_models", engine_id="claude-code", refresh=True)):
            for field in ("models", "discovered_models", "configured_models", "preset_models", "candidate_models",
                          "model_selection_mode", "selected_models", "default_model", "supported_efforts"):
                self.assertEqual(result[field], result["engine"][field])
            self.assertEqual(result["models"], ["opus"])
            self.assertIn("private", result["candidate_models"])
            self.assertIn("sonnet", result["candidate_models"])
        cleared = self.call("engine_models", engine_id="claude-code", default_model="", selected_models=[])
        self.assertEqual(cleared["models"], [])
        auto = self.call("engine_models", engine_id="claude-code", model_selection_mode="auto")
        self.assertIn("sonnet", auto["models"])

    def test_model_visible_agents_dispatch_and_session_scope(self):
        self.enterContext(patch("codex_mcp.client.get_pi_status", return_value={"installed": False, "ready": False}))

        def call(action, **args):
            response = run_server.handle_message(self.client, {
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "agy-codex-agents", "arguments": dict(action=action, session_key="chat", **args)},
            })
            self.assertFalse(response.get("isError"), response)
            self.assertIn(action, response["content"][0]["text"])
            data = response["structuredContent"]
            self.assertEqual(data["action"], action)
            self.assertTrue(data["ok"])
            return data

        initial = call("list")
        self.assertEqual(initial["active_engine"], "codex")
        self.assertEqual(initial["sidebar_engine_visibility"], {"mode": "all", "ids": []})
        config = dict(self.config, enabled=True, model_flag="--model", models_args=["-c", "print('connected')"])
        saved = call("save_agent", engine=config, create_only=True, expected_revision=0)
        self.assertEqual(saved["engine"]["id"], "test_cli")
        self.assertFalse(saved["engine"]["enabled"])
        self.assertEqual(saved["engines_revision"], 1)
        # Newly model-saved custom agent starts disabled so model cannot execute it before user enables via UI.
        with self.assertRaisesRegex(ValueError, "disabled"):
            run_server._call_tool(self.client, "agy-codex-agents",
                                  {"action": "discover_models", "engine_id": "test_cli", "refresh": True})
        visibility = {"mode": "selected", "ids": []}
        updated = call("set_sidebar_visibility", sidebar_engine_visibility=visibility)
        self.assertEqual(updated["sidebar_engine_visibility"], visibility)
        self.assertEqual(updated["engines_revision"], 1)
        self.assertEqual(len(updated["engines"]), 6)
        self.assertEqual(self.client.get_prefs()["sidebar_engine_visibility"], visibility)
        self.assertFalse(self.client.get_prefs("chat")["has_session_override"])
        # User explicitly enables the custom agent in the app-only UI tool.
        self.call("engine_save", engine=dict(config, enabled=True), expected_revision=1)
        self.call("engine_select", engine_id="test_cli", session_key="chat")
        self.assertEqual(call("list")["active_engine"], "test_cli")
        self.assertEqual(call("discover_models", refresh=True, cwd=self.cwd)["models"], ["connected"])
        # Saving in auto mode keeps cached dynamic discovered models across the revision bump.
        auto_saved = call("set_models", engine_id="test_cli", model_selection_mode="auto", expected_revision=2, cwd=self.cwd)
        self.assertEqual(auto_saved["engines_revision"], 3)
        self.assertIn("connected", auto_saved["discovered_models"])
        self.assertIn("connected", auto_saved["models"])
        res = call("set_models", engine_id="test_cli", models=["mine"], default_model="mine",
                   selected_models=["mine"], expected_revision=3)
        self.assertEqual(res["engines_revision"], 4)
        self.assertEqual(res["model_selection_mode"], "selected")
        discovered = call("discover_models", engine_id="test_cli", refresh=True, cwd=self.cwd)
        self.assertEqual(discovered["models"], ["mine"])
        self.assertEqual(discovered["candidate_models"], ["connected", "mine"])
        # Unchecked model is rejected by stage binding resolution when mode == "selected", while selected model resolves.
        from codex_mcp.engines.bindings import resolve_stage_binding
        prefs_with_stale = {**self.client.get_prefs("chat"), "stage_bindings": {"plan": {"engine_id": "test_cli", "model": "connected"}}}
        with self.assertRaisesRegex(ValueError, "recognized model catalog"):
            resolve_stage_binding(self.client.engine_registry, prefs_with_stale, "plan")
        prefs_with_valid = {**self.client.get_prefs("chat"), "stage_bindings": {"plan": {"engine_id": "test_cli", "model": "mine"}}}
        self.assertEqual(resolve_stage_binding(self.client.engine_registry, prefs_with_valid, "plan").model, "mine")
        # Updating an already-enabled custom agent via model-visible save_agent unconditionally forces enabled=False.
        re_saved = call("save_agent", engine=dict(config, description="edited", enabled=True), expected_revision=4)
        self.assertFalse(re_saved["engine"]["enabled"])
        self.assertIn("opus", call("discover_models", engine_id="claude-code")["preset_models"])

    def test_agents_reject_unsafe_actions_and_unregistered_discovery(self):
        self.client.custom_engine_store.save(dict(self.config, enabled=False, models_args=["models"]))
        with patch("codex_mcp.engines.registry.ExternalActiveTurn.execute") as execute:
            for args, error in [
                (dict(action="engine_delete"), "Unknown agent action"),
                (dict(action="engine_test"), "Unknown agent action"),
                (dict(action="list", run_smoke_prompt=True), "Unknown agent parameter"),
                (dict(action="discover_models", engine_id="unknown", engine=self.config), "Unknown"),
                (dict(action="discover_models", engine_id="test_cli"), "disabled"),
                (dict(action="save_agent", engine=dict(self.config, id="codex")), "reserved"),
                (dict(action="set_models", engine_id="pi", selected_models=[]), "Codex account"),
                (dict(action="set_sidebar_visibility", sidebar_engine_visibility={"mode": "invalid"}), "mode"),
            ]:
                with self.subTest(args=args), self.assertRaisesRegex(ValueError, error):
                    run_server._call_tool(self.client, "agy-codex-agents", args)
            execute.assert_not_called()
        self.assertEqual(self.client.custom_engine_store.load()["revision"], 1)

    def test_export_import_no_probe_disabled_and_occ(self):
        store = self.client.custom_engine_store
        store.save(dict(self.config, enabled=True, env_names=["PRIVATE"], models_args=["models"]))
        store.save_builtin_override("opencode", models=["org/x"])
        with patch.dict(os.environ, PRIVATE="do-not-export"):
            bundle = self.call("engine_export")["bundle"]
        self.assertNotIn("do-not-export", json.dumps(bundle))
        self.assertEqual(bundle["custom_engines"][0]["env_names"], ["PRIVATE"])
        self.assertEqual(bundle["schema_version"], 1)
        self.assertIn("exported_at", bundle)
        bundle["custom_engines"].append(dict(self.config, id="other", enabled=True))
        bundle["builtin_overrides"]["claude-code"] = dict(models=["sonnet"], default_model="sonnet")
        before = store.path.read_bytes()
        with patch("codex_mcp.engines.registry.resolve_cli_command", side_effect=AssertionError("probe")), \
             patch("subprocess.Popen", side_effect=AssertionError("command")):
            preview = self.call("engine_import", bundle=bundle, dry_run=True)
            self.assertEqual(preview["preview"]["to_skip"], ["test_cli", "opencode"])
            self.assertEqual(preview["preview"]["to_create"], ["other"])
            self.assertEqual(preview["preview"]["builtin_overrides"], ["claude-code"])
            self.assertEqual(store.path.read_bytes(), before)
            result = self.call("engine_import", bundle=bundle, expected_revision=2, force_probe=True)
            self.assertEqual(result["created"], ["other"])
            self.assertEqual(result["engines_revision"], 3)
            self.assertTrue(store.get("test_cli")["enabled"])
            self.assertFalse(store.get("other")["enabled"])
            self.assertEqual(result["engines"][-1]["id"], "other")
            with self.assertRaisesRegex(ValueError, "ENGINE_REVISION_CONFLICT"):
                store.import_engines(bundle, expected_revision=2)
            overwrite = self.call("engine_import", bundle=bundle, conflict_policy="overwrite", expected_revision=3)
            self.assertEqual(overwrite["overwritten"], ["test_cli", "other"])
            self.assertEqual(overwrite["updated_builtins"], ["opencode", "claude-code"])
            self.assertFalse(store.get("test_cli")["enabled"])
            self.assertEqual(store.get("test_cli")["revision"], 4)

    def test_no_fallback_and_delete_running(self):
        c = self.client
        with self.assertRaisesRegex(ValueError, "built-in"):
            c.manage_pi_agent(action="engine_delete", engine_id="codex")
        c.custom_engine_store.save({**self.config, "enabled": False})
        with self.assertRaisesRegex(ValueError, "disabled"):
            c.manage_pi_agent(action="engine_select", engine_id="test_cli")
        c.custom_engine_store.save({**self.config, "executable": "missing-engine-command"})
        c.set_prefs({"codex_enabled": True, "execution_engine": "test_cli"})
        with self.assertRaisesRegex(FileNotFoundError, "Install"):
            c.ask(prompt="test", cwd=self.cwd)
        job = c.job_manager.create_job("codex_ask", engine="test_cli", account_policy="independent")
        with self.assertRaisesRegex(ValueError, "running jobs"):
            c.manage_pi_agent(action="engine_delete", engine_id="test_cli")
        c.job_manager.complete(job, {})

    def test_engine_test_model_flag_honesty(self):
        c = self.client
        c.custom_engine_store.save({
            **self.config,
            "id": "no_flag_cli",
            "model_flag": "",
            "default_model": "pretend-model",
            "supports_readonly": True,
            "output_format": "text",
        })
        # Explicit test_model must be rejected when model_flag is empty (BOTH probe-only and smoke_prompt)
        with self.assertRaisesRegex(ValueError, "missing model_flag"):
            c.manage_pi_agent(action="engine_test", engine_id="no_flag_cli", run_smoke_prompt=False, test_model="requested")
        with self.assertRaisesRegex(ValueError, "missing model_flag"):
            c.manage_pi_agent(action="engine_test", engine_id="no_flag_cli", run_smoke_prompt=True, test_model="requested")
        # Smoke test without test_model must NOT claim default_model was tested
        with patch.object(c, "_execute_external_turn", return_value={"text": "OK", "model": None}):
            res = self.call("engine_test", engine_id="no_flag_cli", run_smoke_prompt=True)
            self.assertTrue(res["ok"])
            self.assertIsNone(res["tested_model"])
            self.assertIsNone(res["confirmed_model"])
