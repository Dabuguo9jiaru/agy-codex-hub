import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from codex_mcp.engines.contracts import BUILTIN_ENGINE_IDS
from codex_mcp.engines.registry import EngineRegistry
from codex_mcp.engines.store import CustomEngineStore
from codex_mcp.prefs import BUILTIN_EXECUTION_ENGINES, EXECUTION_ENGINES, read_prefs, write_prefs


class TestRegistry(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = CustomEngineStore(self.root / "engines.json")
        self.registry = EngineRegistry(self.store)
        self.config = dict(name="Local Test", executable=sys.executable)

    def test_builtin_summaries_and_prefs(self):
        self.assertEqual(EXECUTION_ENGINES, ("codex", "pi"))
        self.assertEqual(BUILTIN_ENGINE_IDS, BUILTIN_EXECUTION_ENGINES)
        engines = self.registry.list_engines({"primary_model": "gpt-6.3-astra"})
        self.assertEqual(tuple(s["id"] for s in engines), BUILTIN_ENGINE_IDS)
        for i, summary in enumerate(engines):
            self.assertEqual(set(summary), set((
                "id name name_zh description description_zh builtin kind account_policy enabled installed ready "
                "version executable resolved_command auth_hint auth_hint_zh default_model models pool_models "
                "custom_models custom_providers capabilities warnings error revision custom_config discovered_models "
                "configured_models supported_efforts supports_model_discovery preset_models candidate_models "
                "model_selection_mode selected_models"
            ).split()))
            self.assertTrue(summary["builtin"])
            self.assertEqual(summary["capabilities"]["image_generation"], i == 0)
            self.assertEqual(summary["account_policy"], "codex_pool" if i < 2 else "independent")
            if i >= 2:
                self.assertIsNone(summary["default_model"])
        path = self.root / "prefs.json"
        write_prefs(path, {"execution_engine": "gemini-cli"})
        write_prefs(path, {"execution_engine": "custom_local"}, session_key="chat")
        self.assertEqual(read_prefs(path, session_key="chat")["execution_engine"], "custom_local")
        self.assertEqual(read_prefs(path)["execution_engine"], "gemini-cli")
        with self.assertRaises(ValueError):
            write_prefs(path, {"execution_engine": "Bad name"})

    def test_crud_and_conflict(self):
        cfg = self.store.save(self.config, expected_revision=0)
        self.assertEqual(cfg["id"], "custom_local-test")
        self.assertEqual(cfg["prompt_transport"], "stdin")
        self.assertFalse(cfg["supports_readonly"])
        self.assertEqual(self.registry.resolve(cfg["id"]).account_policy, "independent")
        other = CustomEngineStore(self.store.path)
        self.assertEqual(other.get(cfg["id"]), cfg)
        with self.assertRaisesRegex(ValueError, "ENGINE_REVISION_CONFLICT"):
            other.save(cfg, expected_revision=0)
        other.save({**cfg, "enabled": False}, expected_revision=1)
        with self.assertRaisesRegex(ValueError, "disabled"):
            self.registry.resolve(cfg["id"])
        with self.assertRaisesRegex(ValueError, "ENGINE_REVISION_CONFLICT"):
            self.store.delete(cfg["id"], expected_revision=1)
        self.store.delete(cfg["id"], expected_revision=2)
        with self.assertRaisesRegex(ValueError, "deleted"):
            self.registry.resolve(cfg["id"])
        self.assertEqual(json.loads(self.store.path.read_text()), {
            "schema_version": 1, "revision": 3, "custom_engines": [], "builtin_overrides": {}, "model_selections": {},
        })

    def test_invalid_config(self):
        for key, value in [
            ("name", ""), ("name", "x" * 61), ("description", "x" * 241), ("id", "a"), ("id", "pi"),
            ("id", "../abc"), ("executable", "a\0"), ("enabled", 1), ("supports_readonly", "true"),
            ("args", [""] * 33), ("readonly_args", [1]), ("write_args", ["a"] * 17), ("models", ["m"] * 121),
            ("models_args", ["a"] * 17), ("models_args", ["a\0"]), ("models_args", "models"),
            ("prompt_transport", "shell"), ("output_format", "yaml"), ("version_args", "--help"),
            ("timeout_sec", 9), ("timeout_sec", 7201), ("env_names", ["KEY=value"]), ("env", {"KEY": "value"}),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.store.save({**self.config, key: value})
        self.assertFalse(self.store.path.exists())

    def test_presets_settings_and_builtin_occ(self):
        self.store.path.write_text('{"schema_version":1,"revision":4,"custom_engines":[]}', encoding="utf8")
        self.assertEqual(self.store.load()["builtin_overrides"], {})
        self.assertEqual(self.store.load()["model_selections"], {})
        self.store.save_builtin_override("claude-code", default_model="opus", models=["private", "opus"],
                                         expected_revision=4)
        with self.assertRaisesRegex(ValueError, "ENGINE_REVISION_CONFLICT"):
            self.store.save_builtin_override("opencode", models=["other"], expected_revision=4)
        for eid in ("codex", "pi", "local"):
            with self.assertRaises(ValueError):
                self.store.save_builtin_override(eid)
        for invalid in (["x"] * 121, ["bad\0"], [1]):
            with self.assertRaises(ValueError):
                self.store.save_builtin_override("opencode", models=invalid)
        with patch.object(Path, "home", return_value=self.root):
            for folder, model in ((".claude", "private-cli"), (".gemini", {"name": "connected"})):
                (self.root / folder).mkdir()
                (self.root / folder / "settings.json").write_text(json.dumps({"model": model}), encoding="utf8")
            summaries = {e["id"]: e for e in self.registry.list_engines({})}
            claude = summaries["claude-code"]
            self.assertEqual(claude["configured_models"], ["private", "opus"])
            self.assertEqual(claude["models"][:4], ["private", "opus", "private-cli", "sonnet"])
            self.assertIn("claude-haiku-4-5", claude["models"])
            self.assertEqual(claude["default_model"], "opus")
            self.assertEqual(claude["supported_efforts"][-1], "max")
            self.assertTrue(claude["supports_model_discovery"])
            self.assertTrue(summaries["gemini-cli"]["supports_model_discovery"])
            self.assertEqual(summaries["gemini-cli"]["discovered_models"], ["connected"])
            self.assertEqual(summaries["gemini-cli"]["supported_efforts"], [])
            self.assertIn("gemini-2.5-pro", summaries["gemini-cli"]["models"])
            (self.root / ".gemini/settings.json").write_text("{", encoding="utf8")
            self.assertEqual(self.registry.discover_models("gemini-cli"), [])

    def test_settings_only_read_model_ids_and_selected_catalog_survives_refresh(self):
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        claude = self.root / ".claude/settings.json"
        gemini = self.root / ".gemini/settings.json"
        for path in (claude, gemini):
            path.parent.mkdir()
        env = {"ANTHROPIC_MODEL": " top ", "ANTHROPIC_DEFAULT_OPUS_MODEL": "a",
               "ANTHROPIC_DEFAULT_SONNET_MODEL": "b", "ANTHROPIC_DEFAULT_HAIKU_MODEL": "c",
               "ANTHROPIC_SMALL_FAST_MODEL": "d", "ANTHROPIC_API_KEY": "key",
               "ANTHROPIC_AUTH_TOKEN": "token", "ANTHROPIC_BASE_URL": "url", "OTHER_MODEL": "other"}
        claude.write_text(json.dumps({"model": "top", "env": env}), encoding="utf-8-sig")
        self.assertEqual(self.registry.discover_models("claude-code"), ["top", "a", "b", "c", "d"])
        for model in ("gem", {"name": "gem"}):
            gemini.write_text(json.dumps({"model": model, "env": env}), encoding="utf-8-sig")
            self.assertEqual(self.registry.discover_models("gemini-cli"), ["gem"])
        self.store.save_engine_models("claude-code", models=["local"], selected_models=[" a ", "opus", "a"])
        claude.write_text(json.dumps({"model": "fresh", "env": env}), encoding="utf-8")
        registry = EngineRegistry(CustomEngineStore(self.store.path))
        summary = registry.summary(registry.get("claude-code"), {}, refresh=True)
        self.assertEqual(summary["model_selection_mode"], "selected")
        self.assertEqual(summary["models"], ["a", "opus"])
        self.assertEqual(summary["selected_models"], summary["models"])
        self.assertEqual(summary["discovered_models"], ["fresh", "top", "a", "b", "c", "d"])
        self.assertEqual(summary["candidate_models"], [*summary["discovered_models"], "local", *summary["preset_models"]])
        self.assertIn("sonnet", summary["preset_models"])
        self.store.save_engine_models("claude-code", selected_models=[])
        self.assertEqual(registry.summary(registry.get("claude-code"), {})["models"], [])
        saved = self.store.save_engine_models("claude-code", model_selection_mode="auto")
        self.assertEqual(saved["model_selection"], {"mode": "auto", "ids": []})
        with patch.object(registry.store, "load", wraps=registry.store.load) as load:
            engines = registry.snapshot({})["engines"]
            load.assert_called_once_with()
        auto = next(e for e in engines if e["id"] == "claude-code")
        self.assertEqual(auto["models"], ["local", *summary["discovered_models"], *summary["preset_models"]])
        self.assertEqual(auto["selected_models"], auto["models"])

    def test_atomic_model_updates_limit_and_consistency(self):
        self.store.save(dict(self.config, id="local"))
        models = [f"org/{i}" for i in range(120)]
        for eid in ("local", "opencode"):
            revision = self.store.load()["revision"]
            saved = self.store.save_engine_models(eid, models=models, default_model=models[0],
                                                  selected_models=models, expected_revision=revision)
            self.assertEqual(saved, dict(revision=revision + 1, default_model=models[0], models=models,
                                          model_selection={"mode": "selected", "ids": models}))
            before = self.store.path.read_bytes()
            for update in (dict(selected_models=[]), dict(default_model="other")):
                with self.assertRaisesRegex(ValueError, "default_model must be empty or included"):
                    self.store.save_engine_models(eid, **update)
            for update in (dict(models=models + ["extra"]), dict(selected_models=models + ["extra"]),
                           dict(selected_models=[" "]), dict(selected_models=["bad\0"]), dict(selected_models=[1]),
                           dict(model_selection_mode="all"), dict(expected_revision=revision)):
                with self.assertRaises(ValueError):
                    self.store.save_engine_models(eid, **update)
            self.assertEqual(self.store.path.read_bytes(), before)
            self.store.save_engine_models(eid, default_model="", selected_models=[])
            self.assertEqual(list(self.registry.get(eid).models), models)
        for eid in ("codex", "pi", "missing"):
            with self.assertRaises(ValueError):
                self.store.save_engine_models(eid, selected_models=[])
        self.store.delete("local")
        self.assertNotIn("local", self.store.load()["model_selections"])

    def test_selection_bundle_preview_skip_and_overwrite(self):
        self.store.save(dict(self.config, id="local"))
        for eid in ("local", "gemini-cli"):
            self.store.save_engine_models(eid, selected_models=["mine"])
        bundle = self.store.export_bundle()
        expected = {eid: {"mode": "selected", "ids": ["mine"]} for eid in ("local", "gemini-cli")}
        self.assertEqual(bundle["model_selections"], expected)
        target = CustomEngineStore(self.root / "target.json")
        preview = target.import_engines(bundle, dry_run=True)["preview"]
        self.assertCountEqual(preview["model_selections"], expected)
        self.assertFalse(target.path.exists())
        result = target.import_engines(bundle)
        self.assertCountEqual(result["model_selections"], expected)
        self.assertEqual(target.export_bundle()["model_selections"], expected)
        target.save_engine_models("local", selected_models=["existing"])
        self.assertEqual(target.import_engines(bundle)["model_selections"], [])
        self.assertEqual(target.load()["model_selections"]["local"]["ids"], ["existing"])
        target.import_engines(bundle, conflict_policy="overwrite")
        self.assertEqual(target.load()["model_selections"], expected)
        before = target.path.read_bytes()
        for invalid in ([], {"codex": expected["local"]}, {"pi": expected["local"]}, {"!": expected["local"]},
                        {"local": dict(mode="invalid", ids=[])}, {"local": dict(mode="auto", ids=[], token="secret")},
                        {"local": dict(mode="auto", ids=["bad\0"])}):
            with self.assertRaises(ValueError):
                target.import_engines(dict(bundle, model_selections=invalid))
        self.assertEqual(target.path.read_bytes(), before)

    def test_dynamic_cache_scoped_to_cwd(self):
        def execute(argv, cwd, stdin, consume, timeout, idle_timeout):
            consume(f"org/{cwd}".encode())

        spec = self.registry.resolve("opencode")
        with patch("codex_mcp.engines.registry.ExternalActiveTurn.execute", side_effect=execute) as probe:
            for cwd in ("first", "first", "second"):
                models = self.registry.discover_models(spec, cwd=cwd, command=["opencode"])
                self.assertEqual(models, [f"org/{cwd}"])
            self.assertEqual(probe.call_count, 2)
            self.assertEqual(self.registry.discover_models(spec, cwd="first", command=["opencode"], cached_only=True), [])

    def test_dynamic_discovery_cmd_cache_and_limit(self):
        def execute(argv, cwd, stdin, consume, timeout, idle_timeout):
            if argv[-1] == "models":
                self.assertEqual(timeout, 8)
                consume(b"header\np/one\np/one\n\n" + b"".join(f"org/{i}\n".encode() for i in range(130)))
            else:
                consume(b"v1")
        with patch("codex_mcp.engines.registry.resolve_cli_command", return_value=["opencode"]), \
             patch("codex_mcp.engines.registry.ExternalActiveTurn.execute", side_effect=execute) as probe:
            spec = self.registry.resolve("opencode")
            self.assertEqual(self.registry.summary(spec, {})["models"], [])
            probe.assert_not_called()
            result = self.registry.summary(spec, {}, force_probe=True)
            self.assertEqual(result["discovered_models"][:2], ["p/one", "org/0"])
            self.assertEqual(len(result["models"]), 120)
            self.assertEqual(probe.call_args.args[0], ["opencode", "models"])
            self.assertEqual(self.registry.discover_models(spec), result["models"])
            self.assertEqual(probe.call_count, 2)
            self.registry.discover_models(spec, force=True)
            self.assertEqual(probe.call_count, 3)

    def test_custom_discovery_formats_and_revision(self):
        for output in ('["a","b","a"]', '{"models":["a","b"]}', '{"data":[{"id":"a"},{"id":"b"}]}', "a\nb\n"):
            cfg = self.store.save({**self.config, "id": "local", "models": ["a", "c"],
                                   "models_args": ["-c", f"print({output!r})"], "effort_flag": "--effort"})
            spec = self.registry.resolve(cfg["id"])
            result = self.registry.summary(spec, {}, discover=True)
            self.assertEqual(result["discovered_models"], ["a", "b"], result)
            self.assertEqual(result["models"], ["a", "c", "b"])
            self.assertTrue(result["supports_model_discovery"])
            self.assertEqual(result["supported_efforts"][-1], "max")
            with patch("codex_mcp.engines.registry.ExternalActiveTurn.execute") as execute:
                self.assertEqual(self.registry.discover_models(spec), ["a", "b"])
                execute.assert_not_called()
            self.store.save({**cfg, "enabled": False})
            self.assertEqual(self.registry.discover_models("local", force=True), [])

    def test_import_rejects_invalid_bundles_before_writing(self):
        engine = dict(self.config, id="custom_cli")
        base = dict(schema_version=1, custom_engines=[engine])
        for patch_data in (dict(schema_version=True), dict(schema_version=2), dict(custom_engines={}),
                           dict(custom_engines=[engine] * 33), dict(custom_engines=[engine, engine]),
                           dict(custom_engines=[dict(engine, id="codex")]), dict(builtin_overrides={"pi": {}}),
                           dict(builtin_overrides={"opencode": {"models": ["x"], "default_model": 2}})):
            with self.assertRaises(ValueError):
                self.store.import_engines({**base, **patch_data})
        with self.assertRaises(ValueError):
            self.store.import_engines(base, conflict_policy="merge")
        self.assertFalse(self.store.path.exists())

    def test_builtin_override_revision_isolated_from_unrelated_custom_edits(self):
        self.store.save_builtin_override("claude-code", default_model="opus", models=["opus", "sonnet"])
        rev_before = self.registry.get("claude-code").revision
        self.assertEqual(rev_before, 1)
        # Saving an unrelated custom engine must NOT bump claude-code's own revision
        self.store.save({**self.config, "id": "other_cli"})
        self.assertEqual(self.registry.get("claude-code").revision, rev_before)
        # Updating claude-code itself DOES bump its revision
        self.store.save_builtin_override("claude-code", default_model="sonnet", models=["sonnet"])
        self.assertGreater(self.registry.get("claude-code").revision, rev_before)
